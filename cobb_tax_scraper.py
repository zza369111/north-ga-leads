"""
Cobb County Delinquent Property Tax Scraper
Extracts structured tax debt records, owners, parcel IDs, addresses, and cities.
"""

import os
import re
import sys
import sqlite3
import argparse
import requests
import pypdf
import pandas as pd
from datetime import datetime

PDF_URL = "https://cms9files.revize.com/cobbcounty/Cobb%20County%20Tax%20Commissioner%20Delinquent%20Tax%20List%2012.03.2026.pdf"
LOCAL_PDF = os.path.join(os.path.dirname(__file__), "cobb_delinquent_latest.pdf")
DB_PATH = os.path.join(os.path.dirname(__file__), "leads.db")

LINE_PATTERN = re.compile(r"^\s*(\d{10,12})\s+(.*?)\s+\$([\d,]+\.\d{2})\s+(\d{4})\s*$")
ADDR_SPLIT_PATTERN = re.compile(r"^(.*?[A-Za-z&])\s*(\d{1,6}\s+[A-Za-z0-9#\.\s]+)$")

ESTATE_KEYWORDS = ["ESTATE", "HEIR", "HEIRS", "DEC'D", "DECEASED", "ADMIN", "EXECUTOR"]
CORP_KEYWORDS = ["LLC", "INC", "CORP", "L.L.C.", "LP", "HOLDINGS", "PROPERTIES", "GROUP", "INVESTMENT", "BANK", "TRUST", "REVOCABLE"]

COBB_DISTRICTS = {
    "01": "East Cobb",
    "15": "Marietta",
    "16": "Marietta",
    "17": "Smyrna",
    "18": "Mableton / Austell",
    "19": "Powder Springs",
    "20": "Kennesaw / Acworth",
    "21": "Acworth"
}

def resolve_cobb_city(parcel_id):
    prefix = parcel_id[:2]
    return COBB_DISTRICTS.get(prefix, "Cobb County")

def init_db(conn):
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS tax_delinquents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            county TEXT,
            city TEXT,
            parcel_id TEXT,
            owner_name TEXT,
            property_address TEXT,
            amount_owed REAL,
            tax_year INTEGER,
            is_estate INTEGER,
            is_corporate INTEGER,
            is_individual INTEGER,
            is_absentee INTEGER DEFAULT 0,
            debt_tier TEXT,
            scraped_at TEXT,
            UNIQUE(parcel_id, tax_year, amount_owed)
        )
    """)
    # Check if city column exists
    c.execute("PRAGMA table_info(tax_delinquents)")
    cols = [col[1] for col in c.fetchall()]
    if "city" not in cols:
        c.execute("ALTER TABLE tax_delinquents ADD COLUMN city TEXT")
    if "is_absentee" not in cols:
        c.execute("ALTER TABLE tax_delinquents ADD COLUMN is_absentee INTEGER DEFAULT 0")

    c.execute("CREATE INDEX IF NOT EXISTS idx_parcel ON tax_delinquents(parcel_id)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_debt ON tax_delinquents(amount_owed)")
    c.execute("CREATE INDEX IF NOT EXISTS idx_city ON tax_delinquents(city)")
    conn.commit()

def download_pdf_if_needed():
    if os.path.exists(LOCAL_PDF) and os.path.getsize(LOCAL_PDF) > 1000000:
        return LOCAL_PDF

    print("[DOWNLOAD] Downloading official Cobb Delinquent Tax List...")
    headers = {"User-Agent": "Mozilla/5.0"}
    r = requests.get(PDF_URL, headers=headers, stream=True)
    r.raise_for_status()
    with open(LOCAL_PDF, "wb") as f:
        for chunk in r.iter_content(chunk_size=65536):
            if chunk:
                f.write(chunk)
    return LOCAL_PDF

def categorize_debt(amount):
    if amount <= 500:
        return "MICRO (<$500)"
    elif amount <= 2500:
        return "LOW ($500-$2.5K)"
    elif amount <= 10000:
        return "MID ($2.5K-$10K)"
    else:
        return "HIGH ($10K+)"

def parse_pdf(pdf_path, max_pages=None):
    reader = pypdf.PdfReader(pdf_path)
    total_pages = len(reader.pages)
    pages_to_process = min(total_pages, max_pages) if max_pages else total_pages
    print(f"[PARSE] Total Pages: {total_pages}. Processing: {pages_to_process} pages...")

    records = []
    scraped_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    for p_idx in range(pages_to_process):
        text = reader.pages[p_idx].extract_text()
        if not text:
            continue
        lines = text.split("\n")
        for line in lines:
            m = LINE_PATTERN.match(line)
            if not m:
                continue
            parcel_id, middle, amt_str, year_str = m.groups()
            amount = float(amt_str.replace(",", ""))
            tax_year = int(year_str)

            m_addr = ADDR_SPLIT_PATTERN.match(middle)
            if m_addr:
                owner, addr = m_addr.groups()
            else:
                owner, addr = middle, "UNKNOWN"

            owner = owner.strip()
            addr = addr.strip()
            city = resolve_cobb_city(parcel_id)

            is_estate = 1 if any(k in owner.upper() for k in ESTATE_KEYWORDS) else 0
            is_corp = 1 if any(k in owner.upper() for k in CORP_KEYWORDS) else 0
            is_indiv = 1 if (not is_corp and not is_estate) else (1 if is_estate else 0)

            records.append({
                "county": "Cobb",
                "city": city,
                "parcel_id": parcel_id,
                "owner_name": owner,
                "property_address": addr,
                "amount_owed": amount,
                "tax_year": tax_year,
                "is_estate": is_estate,
                "is_corporate": is_corp,
                "is_individual": is_indiv,
                "is_absentee": 0,
                "debt_tier": categorize_debt(amount),
                "scraped_at": scraped_at
            })

    return records

def save_to_db(records, conn):
    c = conn.cursor()
    inserted = 0
    for r in records:
        try:
            c.execute("""
                INSERT OR REPLACE INTO tax_delinquents 
                (county, city, parcel_id, owner_name, property_address, amount_owed, tax_year, is_estate, is_corporate, is_individual, is_absentee, debt_tier, scraped_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                r["county"], r["city"], r["parcel_id"], r["owner_name"], r["property_address"],
                r["amount_owed"], r["tax_year"], r["is_estate"], r["is_corporate"],
                r["is_individual"], r["is_absentee"], r["debt_tier"], r["scraped_at"]
            ))
            if c.rowcount > 0:
                inserted += 1
        except Exception:
            continue
    conn.commit()
    print(f"[DB] Synced {inserted} Cobb records with resolved cities into {DB_PATH}")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=None)
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)

    pdf_file = download_pdf_if_needed()
    records = parse_pdf(pdf_file, max_pages=args.pages)
    save_to_db(records, conn)
    conn.close()

if __name__ == "__main__":
    main()
