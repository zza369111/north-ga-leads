"""
Micro-Debt & Distressed Land Cash Offer Letter Generator
Generates personalized, attorney-compliant direct mail letters for
homeowners and heirs facing delinquent county property taxes in North Georgia.
"""

import os
import sqlite3
import argparse
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(__file__), "leads.db")
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), "letters")

LETTER_TEMPLATE = """
{date}

ATTN: {owner_name}
{mailing_address}

RE: Urgent Notice Regarding Property Parcel ID: {parcel_id}
    Location / Legal: {property_address}
    County: {county} County, Georgia

Dear {salutation},

My name is {sender_name}, and I am a private local real estate investor based right here in North Georgia. 

While reviewing recent county property records for {county} County, I noticed that there is currently an outstanding property tax balance of approximately ${amount_owed:,.2f} recorded on your parcel ({parcel_id}).

Under Georgia statutory law (O.C.G.A. § 48-4), unresolved county tax balances can quickly lead to late fees, tax executions (Fi.Fa. liens), and potential county sheriff tax sales.

I would like to make you a straightforward, hassle-free cash offer to purchase your property:

  ✔ 100% Cash Purchase — No bank financing, no delays, and no appraisals.
  ✔ We Pay All Back Taxes — We will pay off your entire county tax balance directly at closing.
  ✔ Zero Closing Costs or Commissions — You pay $0 in realtor commissions or attorney closing fees.
  ✔ Simple As-Is Sale — You do not need to clean, survey, or make any repairs to the land.

Even if the property is tied up in an unprobated estate, inherited with multiple heirs, or has been sitting vacant for years, our closing attorneys handle all title clearance and paperwork at our expense.

If you would consider a quick cash payout for this property rather than dealing with ongoing county taxes, please call or text me directly at:

Phone: {sender_phone}
Email: {sender_email}

Thank you for your time, and I look forward to speaking with you.

Sincerely,

{sender_name}
North Georgia Land & Property Acquisitions
"""

def generate_letter(parcel_id, sender_name="Local Acquisitions", sender_phone="(706) XXX-XXXX", sender_email="acquisitions@northgaleads.com"):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute("""
        SELECT county, parcel_id, owner_name, property_address, amount_owed, is_estate, is_absentee
        FROM tax_delinquents WHERE parcel_id = ?
    """, (parcel_id,))
    row = c.fetchone()
    conn.close()

    if not row:
        print(f"[ERR] Parcel ID {parcel_id} not found in database.")
        return

    county, pid, owner, addr, amt, is_estate, is_absentee = row
    
    # Salutation
    if is_estate or "ESTATE" in owner.upper():
        salutation = f"Heirs / Representatives of {owner}"
    else:
        salutation = owner.title()

    letter_text = LETTER_TEMPLATE.format(
        date=datetime.now().strftime("%B %d, %Y"),
        owner_name=owner,
        mailing_address=addr,
        parcel_id=pid,
        property_address=addr,
        county=county,
        salutation=salutation,
        amount_owed=amt,
        sender_name=sender_name,
        sender_phone=sender_phone,
        sender_email=sender_email
    )

    clean_filename = f"letter_{county}_{pid.replace(' ', '_').replace('-', '_')}.txt"
    file_path = os.path.join(OUTPUT_DIR, clean_filename)
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(letter_text.strip())

    print(f"[OK] Generated letter for {owner} ({pid}):")
    print(f"     Saved to: {file_path}")
    print("\n--- LETTER PREVIEW ---")
    print(letter_text[:600] + "\n...")

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--parcel", required=True, help="Parcel ID (e.g. 022-145-001)")
    parser.add_argument("--name", default="Sergio Martinez", help="Your Name")
    parser.add_argument("--phone", default="(706) 555-0199", help="Your Phone Number")
    args = parser.parse_args()

    generate_letter(args.parcel, sender_name=args.name, sender_phone=args.phone)

if __name__ == "__main__":
    main()
