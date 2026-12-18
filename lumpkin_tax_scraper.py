"""
Lumpkin County (Dahlonega, GA) Delinquent Tax Roll Scraper
Extracts delinquent property taxes, parcel map IDs, legal descriptions,
owner names, mailing addresses, city, and absentee flags.
"""

import os
import re
import sqlite3
import requests
import pypdf
import pandas as pd
from datetime import datetime

PDF_URL = "https://images-governmentwindow.s3.dualstack.us-east-1.amazonaws.com/resources/sites/lumpkincountyga/docs/Delinquent%20Property%20List.pdf"
LOCAL_PDF = os.path.join(os.path.dirname(__file__), "lumpkin_delinquent_latest.pdf")
DB_PATH = os.path.join(os.path.dirname(__file__), "leads.db")

SKIP_PATTERNS = [
    re.compile(r"^Delinquent\s*$", re.I),
    re.compile(r"^Taxes\s+By\s+Net", re.I),
    re.compile(r"^YEAR\(S\):", re.I),
    re.compile(r"^BILL\s+TYPE:", re.I),
    re.compile(r"^DIGEST\s+TYPE:", re.I),
    re.compile(r"^Minimum\s+Balance:", re.I),
    re.compile(r"^Tax\s+Sale:", re.I),
    re.compile(r"^Status:", re.I),
    re.compile(r"^Map\s+ID\s+Owners", re.I),
    re.compile(r"^Page\s+\d+\s+of\s+\d+", re.I)
]

MAP_PAT = re.compile(r"^(\d{2,4}\s+\d{2,4}\s+\d{2,4})\s+(\d{1,2}/\d{1,2}/\d{4})\s+(\d+)\s+(\d{4})\s+(.*?)\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})")
TOTAL_PAT = re.compile(r"^TOTAL:\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+([\d,]+\.\d{2})\s+(.*)$")

ESTATE_KEYWORDS = ["ESTATE", "HEIR", "HEIRS", "DEC'D", "DECEASED", "ADMIN", "EXECUTOR"]
CORP_KEYWORDS = ["LLC", "INC", "CORP", "L.L.C.", "LP", "HOLDINGS", "PROPERTIES", "GROUP", "INVESTMENT", "BANK", "TRUST", "HOSPITALITY"]

def download_pdf():
    if os.path.exists(LOCAL_PDF) and os.path.getsize(LOCAL_PDF) > 50000:
        return LOCAL_PDF
    r = requests.get(PDF_URL, headers={"User-Agent": "Mozilla/5.0"}, stream=True)
    r.raise_for_status()
    with open(LOCAL_PDF, "wb") as f:
        for chunk in r.iter_content(chunk_size=32768):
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

def parse_lumpkin_pdf(pdf_path):
    reader = pypdf.PdfReader(pdf_path)
    raw_lines = []
    for p in reader.pages:
        txt = p.extract_text()
        if txt:
            raw_lines.extend(txt.split("\n"))

    clean_lines = []
    for l in raw_lines:
        s = l.strip()
        if not s or any(p.search(s) for p in SKIP_PATTERNS):
            continue
        clean_lines.append(s)

    records = []
    scraped_at = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    i = 0
    while i < len(clean_lines):
        m_map = MAP_PAT.match(clean_lines[i])
        if m_map:
            map_id, due_date, bill_no, year, legal, orig, fees, paid, bal = m_map.groups()
            addr = clean_lines[i+1] if i + 1 < len(clean_lines) else "Dahlonega, GA"
            owner = "UNKNOWN"
            if i + 2 < len(clean_lines):
                m_tot = TOTAL_PAT.match(clean_lines[i+2])
                if m_tot:
                    owner = m_tot.group(5).strip()

            balance = float(bal.replace(",", ""))
            tax_year = int(year)

            # Absentee check: If mailing address is outside Dahlonega
            is_absentee = 1 if ("DAHLONEGA" not in addr.upper() and any(st in addr.upper() for st in [", GA", ", NC", ", FL", ", TN", ", AL", ", SC"])) else 0

            is_estate = 1 if any(k in owner.upper() for k in ESTATE_KEYWORDS) else 0
            is_corp = 1 if any(k in owner.upper() for k in CORP_KEYWORDS) else 0
            is_indiv = 1 if (not is_corp and not is_estate) else (1 if is_estate else 0)

            clean_parcel = map_id.replace(" ", "-")

            records.append({
                "county": "Lumpkin",
                "city": "Dahlonega",
                "parcel_id": clean_parcel,
                "owner_name": owner,
                "property_address": f"{addr} (Legal: {legal.strip()[:60]})",
                "amount_owed": balance,
                "tax_year": tax_year,
                "is_estate": is_estate,
                "is_corporate": is_corp,
                "is_individual": is_indiv,
                "is_absentee": is_absentee,
                "debt_tier": categorize_debt(balance),
                "scraped_at": scraped_at
            })
            i += 3
        else:
            i += 1

    return records

def save_to_db(records):
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # Ensure columns exist
    c.execute("PRAGMA table_info(tax_delinquents)")
    cols = [col[1] for col in c.fetchall()]
    if "city" not in cols:
        c.execute("ALTER TABLE tax_delinquents ADD COLUMN city TEXT")
    if "is_absentee" not in cols:
        c.execute("ALTER TABLE tax_delinquents ADD COLUMN is_absentee INTEGER DEFAULT 0")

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
    print(f"[DB] Synced {inserted} Lumpkin records (City: Dahlonega) into {DB_PATH}")
    conn.close()

def main():
    pdf = download_pdf()
    recs = parse_lumpkin_pdf(pdf)
    save_to_db(recs)

if __name__ == "__main__":
    main()
