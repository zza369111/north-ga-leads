"""
Georgia Public Notice Scraper - North Georgia Editions
Scrapes official statutory legal advertisements across:
Cherokee, Cobb, Forsyth, Gwinnett, Hall, Bartow, Paulding, and Fulton.

Categories:
- Tax Sales (First Tuesday Tax Deeds / O.C.G.A. § 48-4)
- Notice to Debtors and Creditors (Deceased estates / pre-probate / O.C.G.A. § 53-7-41)
- Mortgage Foreclosures (Sheriff & Trustee auctions)
Source: georgiapublicnotice.com (Official Georgia Press Association Legal Organ Portal)
"""

import os
import re
import time
import sqlite3
import argparse
import pandas as pd
from datetime import datetime
from bs4 import BeautifulSoup

from selenium import webdriver
from selenium.webdriver.edge.options import Options
from selenium.webdriver.common.by import By

DB_PATH = os.path.join(os.path.dirname(__file__), "leads.db")

CATEGORY_MAP = {
    "tax_sale": "25",
    "probate": "12",       # Debtors and Creditors
    "foreclosure": "16",   # Foreclosures
    "probate_notice": "23" # Probate Citations
}

COUNTY_CHECKBOX_IDS = {
    "bartow": "ctl00_ContentPlaceHolder1_as1_lstCounty_7",
    "cherokee": "ctl00_ContentPlaceHolder1_as1_lstCounty_27",
    "cobb": "ctl00_ContentPlaceHolder1_as1_lstCounty_32",
    "dawson": "ctl00_ContentPlaceHolder1_as1_lstCounty_41",
    "forsyth": "ctl00_ContentPlaceHolder1_as1_lstCounty_57",
    "fulton": "ctl00_ContentPlaceHolder1_as1_lstCounty_59",
    "gwinnett": "ctl00_ContentPlaceHolder1_as1_lstCounty_66",
    "hall": "ctl00_ContentPlaceHolder1_as1_lstCounty_68",
    "lumpkin": "ctl00_ContentPlaceHolder1_as1_lstCounty_92",
    "paulding": "ctl00_ContentPlaceHolder1_as1_lstCounty_109",
    "white": "ctl00_ContentPlaceHolder1_as1_lstCounty_154"
}

def init_db(conn):
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS public_notices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT,
            county TEXT,
            publication TEXT,
            notice_date TEXT,
            notice_text TEXT,
            parcel_id TEXT,
            owner_or_decedent TEXT,
            property_address TEXT,
            amount TEXT,
            scraped_at TEXT,
            UNIQUE(category, county, publication, notice_date, owner_or_decedent)
        )
    """)
    c.execute("CREATE INDEX IF NOT EXISTS idx_notice_cat ON public_notices(category)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_notice_county ON public_notices(county)")
    conn.commit()

def create_driver():
    opts = Options()
    opts.add_argument("--headless")
    opts.add_argument("--disable-gpu")
    opts.add_argument("--log-level=3")
    opts.add_argument("--window-size=1920,1080")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
    return webdriver.Edge(options=opts)

def parse_notice_text(text):
    parcel_id = None
    address = None
    amount = None
    name = None

    # Parcel ID match
    m_parcel = re.search(r"(?:Map\s*(?:and|/|&)?\s*Parcel|Parcel\s*ID|Tax\s*ID|PID|TMS)[:\s#]*([A-Za-z0-9\-\.\s]{5,20})", text, re.I)
    if m_parcel:
        parcel_id = m_parcel.group(1).strip()

    # Dollar Amount match
    m_amt = re.search(r"\$([0-9]{1,3}(?:,[0-9]{3})*(?:\.[0-9]{2})?)", text)
    if m_amt:
        amount = m_amt.group(1).strip()

    # Address match
    m_addr = re.search(r"(\d{1,6}\s+[A-Za-z0-9\.\s]+(?:Road|Rd|Street|St|Avenue|Ave|Drive|Dr|Lane|Ln|Trail|Trl|Boulevard|Blvd|Highway|Hwy|Way|Circle|Cir|Court|Ct|Trace|Trce)[\w\s,]*)", text, re.I)
    if m_addr:
        address = m_addr.group(1).strip().split("\n")[0][:80]

    # Deceased / Estate Name match
    m_estate = re.search(r"(?:ESTATE OF|IN RE:\s*ESTATE OF|ESTATE OF DECEASED:?)\s+([A-Z\s,\.\'\-]+?)(?:,|DECEASED|\.|\n|LATE OF)", text, re.I)
    if m_estate:
        name = m_estate.group(1).strip()
    else:
        m_def = re.search(r"(?:DEFENDANT|TAXPAYER|OWNER|KNOWN AS)[:\s]+([A-Z\s,\.\'\-]+?)(?:,|\.|\n|AND)", text, re.I)
        if m_def:
            name = m_def.group(1).strip()

    return parcel_id, name, address, amount

def scrape_category(driver, conn, category_name="tax_sale", max_pages=3, counties=None):
    cat_code = CATEGORY_MAP.get(category_name, "25")
    print(f"\n[START] Scraping {category_name.upper()} notices (Category code {cat_code})...")

    driver.get("https://www.georgiapublicnotice.com/default.aspx")
    time.sleep(2)

    # Select Category in Popular Searches dropdown
    sel_box = driver.find_element(By.ID, "ctl00_ContentPlaceHolder1_as1_ddlPopularSearches")
    for opt in sel_box.find_elements(By.TAG_NAME, "option"):
        if opt.get_attribute("value") == cat_code:
            opt.click()
            break

    # Select target counties
    if counties:
        for c_name in counties:
            c_key = c_name.lower().strip()
            if c_key in COUNTY_CHECKBOX_IDS:
                cb_id = COUNTY_CHECKBOX_IDS[c_key]
                try:
                    cb = driver.find_element(By.ID, cb_id)
                    driver.execute_script("arguments[0].checked = true;", cb)
                    print(f"  [FILTER] Selected County: {c_name.capitalize()}")
                except Exception as e:
                    print(f"  [WARN] Could not select {c_name}: {e}")

    # Click Search
    btn = driver.find_element(By.ID, "ctl00_ContentPlaceHolder1_as1_btnGo")
    driver.execute_script("arguments[0].click();", btn)
    time.sleep(3)

    records = []
    scraped_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    for page_num in range(1, max_pages + 1):
        print(f"[PAGE {page_num}] Extracting legal notices...")
        soup = BeautifulSoup(driver.page_source, "html.parser")
        grid = soup.find(id="ctl00_ContentPlaceHolder1_WSExtendedGridNP1_updateWSGrid")
        if not grid:
            print("  No grid found.")
            break

        rows = grid.find_all("tr")
        page_records = 0
        for r in rows:
            txt = r.text.strip()
            if len(txt) < 80 or "Page 1 of" in txt or "Sort By:" in txt:
                continue

            # Identify County from notice text or newspaper
            found_county = "North Georgia"
            for c_candidate in COUNTY_CHECKBOX_IDS.keys():
                if c_candidate in txt.lower():
                    found_county = c_candidate.capitalize()
                    break

            pub = "Georgia Legal Organ"
            m_pub = re.search(r"^(.*?)\s+(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})", txt)
            notice_date = datetime.utcnow().strftime("%Y-%m-%d")
            if m_pub:
                pub = m_pub.group(1).strip()
                notice_date = m_pub.group(2).strip()

            parcel_id, name, address, amount = parse_notice_text(txt)

            records.append({
                "category": category_name,
                "county": found_county,
                "publication": pub,
                "notice_date": notice_date,
                "notice_text": txt,
                "parcel_id": parcel_id,
                "owner_or_decedent": name,
                "property_address": address,
                "amount": amount,
                "scraped_at": scraped_at
            })
            page_records += 1

        print(f"  Extracted {page_records} notices from page {page_num}.")

        # Check for Next Page button
        try:
            next_links = driver.find_elements(By.XPATH, "//a[contains(text(), 'Next') or contains(@id, 'lnkNext')]")
            if next_links and page_num < max_pages:
                driver.execute_script("arguments[0].click();", next_links[0])
                time.sleep(3)
            else:
                break
        except Exception:
            break

    # Save to SQLite
    c = conn.cursor()
    saved = 0
    for r in records:
        try:
            c.execute("""
                INSERT OR IGNORE INTO public_notices 
                (category, county, publication, notice_date, notice_text, parcel_id, owner_or_decedent, property_address, amount, scraped_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                r["category"], r["county"], r["publication"], r["notice_date"],
                r["notice_text"], r["parcel_id"], r["owner_or_decedent"],
                r["property_address"], r["amount"], r["scraped_at"]
            ))
            if c.rowcount > 0:
                saved += 1
        except Exception:
            continue
    conn.commit()
    print(f"[DB] Saved {saved} new {category_name} records to {DB_PATH}")

    # Export to CSV
    csv_path = os.path.join(os.path.dirname(__file__), f"ga_{category_name}_leads.csv")
    df = pd.read_sql_query(f"SELECT county, owner_or_decedent, property_address, parcel_id, amount, notice_date, publication FROM public_notices WHERE category='{category_name}'", conn)
    df.to_csv(csv_path, index=False)
    print(f"[EXPORT] CSV saved: {csv_path} ({len(df)} records)")

def main():
    parser = argparse.ArgumentParser(description="Georgia Public Notices Legal Scraper")
    parser.add_argument("--category", choices=["tax_sale", "probate", "foreclosure", "all"], default="all")
    parser.add_argument("--pages", type=int, default=3, help="Pages to scrape per category")
    parser.add_argument("--counties", nargs="+", default=["cherokee", "cobb", "forsyth", "gwinnett", "hall"])
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    driver = create_driver()
    try:
        if args.category == "all":
            for cat in ["tax_sale", "probate", "foreclosure"]:
                scrape_category(driver, conn, category_name=cat, max_pages=args.pages, counties=args.counties)
        else:
            scrape_category(driver, conn, category_name=args.category, max_pages=args.pages, counties=args.counties)
    finally:
        driver.quit()
        conn.close()

if __name__ == "__main__":
    main()
