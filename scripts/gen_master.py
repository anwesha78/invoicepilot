"""Generate realistic synthetic master data (deterministic). All entities are fictional.

Outputs data/master/{vendors,pos,po_amendments,grn,paid_invoices,contracts,contacts,employees}.csv
paid_invoices sha256/phash/fingerprint for the 'original' invoices used by duplicate cases are
filled in later by gen_invoices.py (it renders those originals).
"""
from __future__ import annotations

import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.config import MASTER_DIR  # noqa: E402
from app.normalize import gstin_checksum, iban_check  # noqa: E402

R = random.Random(20261221)
TODAY = date(2026, 12, 21)

BANKS_IN = {"HDFC": ("HDFC Bank", "HDFCINBB"), "ICIC": ("ICICI Bank", "ICICINBB"),
            "SBIN": ("State Bank of India", "SBININBB"), "UTIB": ("Axis Bank", "AXISINBB"),
            "KKBK": ("Kotak Mahindra Bank", "KKBKINBB"), "YESB": ("Yes Bank", "YESBINBB"),
            "PUNB": ("Punjab National Bank", "PUNBINBB")}


def gstin(state: str, pan_letters: str) -> str:
    pan = pan_letters + f"{R.randint(1000, 9999)}" + R.choice("ABCDEFGHJKLMNPRSTUVWXYZ")
    first14 = f"{state}{pan}1Z"
    return first14 + gstin_checksum(first14)


def acct_in() -> str:
    return "".join(str(R.randint(0, 9)) for _ in range(R.choice([12, 13, 14]))).lstrip("0").rjust(12, "5")


def ifsc(code: str) -> str:
    return f"{code}0{R.randint(100000, 999999)}"


def iban(country: str, n: int) -> str:
    bban = "".join(str(R.randint(0, 9)) for _ in range(n))
    return f"{country}{iban_check(country, bban)}{bban}"


# (id, legal name, short, state/country, city, domain, bank code / foreign, currency, tax rate, kind, prefix)
VENDOR_SPECS = [
    ("V001", "Kestrel Fasteners Pvt Ltd", "27", "Pune, Maharashtra", "kestrelfasteners.in", "HDFC", "INR", 18, "goods", "KF"),
    ("V002", "Saraswati Packaging Industries", "24", "Ahmedabad, Gujarat", "saraswatipack.co.in", "ICIC", "INR", 12, "goods", "SPI"),
    ("V003", "Nilgiri Office Supplies LLP", "33", "Chennai, Tamil Nadu", "nilgirioffice.in", "SBIN", "INR", 18, "goods", "NOS"),
    ("V004", "Deccan Industrial Electricals Pvt Ltd", "36", "Hyderabad, Telangana", "deccanelectricals.com", "UTIB", "INR", 18, "goods", "DIE"),
    ("V005", "Brahmaputra Logistics Pvt Ltd", "18", "Guwahati, Assam", "brahmaputralogistics.in", "KKBK", "INR", 18, "services", "BL"),
    ("V006", "Vindhya Safety Gear Pvt Ltd", "23", "Indore, Madhya Pradesh", "vindhyasafety.in", "YESB", "INR", 12, "goods", "VSG"),
    ("V007", "Konark IT Services Pvt Ltd", "21", "Bhubaneswar, Odisha", "konarkit.co.in", "HDFC", "INR", 18, "services", "KIT"),
    ("V008", "Malabar Chemicals Ltd", "32", "Kochi, Kerala", "malabarchem.com", "PUNB", "INR", 18, "goods", "MCL"),
    ("V009", "Aravalli Steel Traders", "08", "Jaipur, Rajasthan", "aravallisteel.in", "SBIN", "INR", 18, "goods", "AST"),
    ("V010", "Himalaya Lab Instruments Pvt Ltd", "05", "Dehradun, Uttarakhand", "himalayalab.in", "ICIC", "INR", 18, "goods", "HLI"),
    ("V011", "Nordhafen Maschinenbau GmbH", "DE", "Hamburg, Germany", "nordhafen-mb.de", "COBADEFFXXX|Commerzbank AG", "EUR", 19, "goods", "NM"),
    ("V012", "Lumiere Composants SAS", "FR", "Lyon, France", "lumiere-composants.fr", "BNPAFRPPXXX|BNP Paribas", "EUR", 20, "goods", "LC"),
    ("V013", "Harbor Point Analytics Inc", "US", "Boston, MA, USA", "harborpointanalytics.com", "CHASUS33XXX|JPMorgan Chase Bank", "USD", 0, "services", "HPA"),
    ("V014", "Tamsin & Hale Ltd", "GB", "Leeds, United Kingdom", "tamsinhale.co.uk", "BARCGB22XXX|Barclays Bank UK", "GBP", 20, "goods", "TH"),
]

CATALOG = {
    "V001": [("KF-HB-M12", "Hex bolt M12 x 50 zinc plated (box of 100)", 1450), ("KF-NT-M12", "Hex nut M12 grade 8 (box of 100)", 620),
             ("KF-WS-12", "Flat washer 12 mm (box of 200)", 380), ("KF-AN-10", "Anchor fastener 10 mm (pack of 50)", 2150)],
    "V002": [("SPI-CB-5P", "Corrugated box 5-ply 18x12x12 in", 46), ("SPI-ST-48", "BOPP tape 48 mm x 65 m", 72),
             ("SPI-SW-500", "Stretch wrap film 500 mm roll", 890), ("SPI-BW-1", "Bubble wrap roll 1 m x 100 m", 1650)],
    "V003": [("NOS-A4-75", "A4 copier paper 75 gsm (ream)", 265), ("NOS-TN-26A", "Toner cartridge 26A compatible", 3450),
             ("NOS-FL-BX", "Box file lever arch", 145), ("NOS-PN-BL", "Ball pen blue (box of 50)", 375)],
    "V004": [("DIE-MCB-32", "MCB 32A 3-pole C-curve", 1890), ("DIE-CBL-4", "Armoured cable 4 sq mm 4-core (per m)", 312),
             ("DIE-LED-40", "LED panel light 40W 2x2", 1325), ("DIE-DB-8", "Distribution board 8-way TPN", 5600)],
    "V005": [("BL-RET-M", "Monthly logistics retainer - Guwahati hub", 85000), ("BL-FTL-32", "FTL trip 32 ft container Guwahati-Kolkata", 42000)],
    "V006": [("VSG-HLM-W", "Safety helmet ISI white ratchet", 285), ("VSG-SHO-S3", "Safety shoes S3 steel toe", 1240),
             ("VSG-GLV-C", "Cut-resistant gloves level 5 (pair)", 310), ("VSG-VST-R", "Reflective vest class 2", 195)],
    "V007": [("KIT-AMC-M", "IT support AMC - monthly fee (50 seats)", 65000), ("KIT-LAP-RF", "Laptop refurbishment service", 3800)],
    "V008": [("MCL-IPA-35", "Isopropyl alcohol 99% (35 L drum)", 7400), ("MCL-NaOH-25", "Caustic soda flakes (25 kg bag)", 1980),
             ("MCL-HCL-30", "Hydrochloric acid 30% (35 kg can)", 1150)],
    "V009": [("AST-MS-8", "MS plate 8 mm (per tonne)", 61500), ("AST-ANG-50", "MS angle 50x50x6 (per tonne)", 58900),
             ("AST-TMT-12", "TMT bar Fe500D 12 mm (per tonne)", 56400)],
    "V010": [("HLI-PH-01", "Benchtop pH meter with probe", 18500), ("HLI-BAL-220", "Analytical balance 220 g / 0.1 mg", 96000),
             ("HLI-PIP-SET", "Micropipette set (3 pcs)", 14200)],
    "V011": [("NM-SP-2210", "Spindle bearing assembly SB-2210", 1840.00), ("NM-GR-118", "Helical gear module 2.5, 118 T", 612.50),
             ("NM-SL-40", "Linear guide rail 40 mm x 1 m", 389.90)],
    "V012": [("LC-PCB-7A", "Controller PCB assembly rev 7A", 248.00), ("LC-HAR-12", "Wiring harness 12-pin 1.5 m", 36.40),
             ("LC-SNS-T3", "Temperature sensor T3 (PT100)", 58.75)],
    "V013": [("HPA-DSH-M", "Analytics dashboard subscription - monthly", 4200.00), ("HPA-CON-H", "Data consulting (per hour)", 185.00)],
    "V014": [("TH-VLV-25", "Stainless ball valve DN25", 64.20), ("TH-FLG-50", "Weld-neck flange DN50 PN16", 41.75),
             ("TH-GSK-50", "Spiral wound gasket DN50", 9.80)],
}

OWNERS = ["C-PO1", "C-PO2", "C-PO3"]


def main():
    MASTER_DIR.mkdir(parents=True, exist_ok=True)
    vendors = []
    for vid, name, region, city, domain, bank, cur, tax, kind, prefix in VENDOR_SPECS:
        if cur == "INR":
            letters = (name[0] + "".join(R.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(4)))[:5].upper()
            letters = letters[:3] + "C" + letters[4]  # 4th PAN char 'C' = company
            tax_id = gstin(region, letters)
            bname, swift = BANKS_IN[bank]
            acct, code, country = acct_in(), ifsc(bank), "IN"
        else:
            swift, bname = bank.split("|")
            code = ""
            country = region
            if region == "DE":
                acct, tax_id = iban("DE", 18), f"DE{R.randint(100000000, 999999999)}"
            elif region == "FR":
                acct, tax_id = iban("FR", 23), f"FR{R.randint(10, 99)}{R.randint(100000000, 999999999)}"
            elif region == "GB":
                bb = f"BARC200000{R.randint(10000000, 99999999)}"
                acct, tax_id = f"GB{iban_check('GB', bb)}{bb}", f"GB{R.randint(100000000, 999999999)}"
            else:
                acct, tax_id = str(R.randint(100000000, 999999999)) + str(R.randint(100, 999)), f"{R.randint(10, 99)}-{R.randint(1000000, 9999999)}"
        last_change = TODAY - timedelta(days=R.randint(200, 900))
        vendors.append(dict(vendor_id=vid, legal_name=name, tax_id=tax_id, address=city, email_domain=domain,
                            phone=(f"+91 {R.randint(70, 99)}{R.randint(100, 999)} {R.randint(10000, 99999)}" if cur == "INR" else f"+{ {'DE': 49, 'FR': 33, 'US': 1, 'GB': 44}[region] } {R.randint(100, 999)} {R.randint(1000000, 9999999)}"),
                            bank_account=acct, ifsc=code, swift=swift, bank_name=bname, bank_country=country,
                            last_bank_change_date=last_change.isoformat(), currency=cur, default_tax_rate=tax,
                            category=kind, invoice_prefix=prefix, payment_terms=R.choice(["Net 30", "Net 45", "2/10 Net 30", "Net 30"]) if cur == "INR" else "Net 30"))
    # one vendor changed bank recently (legit, verified) -> behavioural signal only
    vendors[7]["last_bank_change_date"] = (TODAY - timedelta(days=12)).isoformat()

    # --- POs ------------------------------------------------------------------------------
    pos, grn, amend, contracts = [], [], [], []
    po_seq = 4500
    for v in vendors:
        vid = v["vendor_id"]
        cat = CATALOG[vid]
        n_pos = 3 if v["category"] == "goods" else 2
        for k in range(n_pos):
            po_seq += R.randint(3, 17)
            po_id = f"PO-{po_seq}"
            po_date = TODAY - timedelta(days=R.randint(25, 120))
            owner = OWNERS[(int(vid[1:]) + k) % 3]
            if v["category"] == "services" and k == 0:
                # annual recurring contract: qty 12 months
                item = cat[0]
                lines = [(1, item[0], item[1], 12, item[2])]
                po_date = date(2026, 1, 5)
                contracts.append(dict(contract_id=f"CT-{vid}", vendor_id=vid, po_id=po_id, description=item[1],
                                      billing_cycle="monthly", amount=item[2], start_date="2026-01-01", end_date="2026-12-31",
                                      invoice_prefix=v["invoice_prefix"]))
            else:
                chosen = R.sample(cat, k=min(len(cat), R.choice([2, 3, 3, 4])))
                lines = []
                for i, (code, desc, price) in enumerate(chosen, 1):
                    if price > 20000:
                        qty = R.choice([2, 3, 4, 5])
                    elif price > 1000:
                        qty = R.choice([10, 12, 20, 25, 40])
                    elif price > 100:
                        qty = R.choice([50, 100, 120, 200])
                    else:
                        qty = R.choice([200, 500, 1000, 1500])
                    if v["currency"] != "INR":
                        qty = R.choice([10, 20, 25, 40, 50, 100])
                    lines.append((i, code, desc, qty, price))
            total = sum(q * p for _, _, _, q, p in lines)
            for ln, code, desc, qty, price in lines:
                pos.append(dict(po_id=po_id, po_date=po_date.isoformat(), vendor_id=vid, currency=v["currency"],
                                line_no=ln, item_code=code, description=desc, qty=qty, unit_price=price,
                                tax_rate=v["default_tax_rate"], amount=round(qty * price, 2), po_total=round(total, 2),
                                owner_contact_id=owner, status="open", qty_billed_to_date=0))
    # GRNs: by default everything received in full; tweak below in invoice generator via scenarios
    grn_seq = 8800
    for p in pos:
        grn_seq += 1
        if p["vendor_id"] in ("V005", "V007", "V013") and p["qty"] == 12:
            rec, billed = 11, 10   # Jan-Nov delivered, Jan-Oct billed
            p["qty_billed_to_date"] = billed
        else:
            rec = p["qty"]
        grn.append(dict(grn_id=f"GRN-{grn_seq}", po_id=p["po_id"], line_no=p["line_no"], item_code=p["item_code"],
                        qty_received=rec, received_date=(date.fromisoformat(p["po_date"]) + timedelta(days=R.randint(7, 20))).isoformat(),
                        received_by="C-WH"))
    # A PO amendment (approved price increase) for one EUR PO line
    nm = [p for p in pos if p["vendor_id"] == "V011"][0]
    amend.append(dict(amendment_id="AM-0101", po_id=nm["po_id"], line_no=nm["line_no"], field="unit_price",
                      old_value=nm["unit_price"], new_value=round(nm["unit_price"] * 1.06, 2), approved_by="C-FC",
                      approved_date=(TODAY - timedelta(days=9)).isoformat(), reason="Steel surcharge Q4 approved by procurement"))
    kf = [p for p in pos if p["vendor_id"] == "V001"][1]
    amend.append(dict(amendment_id="AM-0102", po_id=kf["po_id"], line_no=kf["line_no"], field="qty",
                      old_value=kf["qty"], new_value=kf["qty"] + 20, approved_by="C-PO1",
                      approved_date=(TODAY - timedelta(days=15)).isoformat(), reason="Additional quantity for line 4 expansion"))

    # --- paid history (for z-scores and duplicate originals) ------------------------
    paid = []
    utr = 600100
    for v in vendors:
        n = R.randint(6, 9)
        base = {"goods": 120000, "services": 85000}[v["category"]] if v["currency"] == "INR" else 6000
        for i in range(n):
            d = TODAY - timedelta(days=30 * (i + 2) + R.randint(0, 20))
            amt = round(base * R.uniform(0.7, 1.3), 2)
            utr += R.randint(10, 99)
            seq = 900 + 37 * (n - i)
            paid.append(dict(vendor_id=v["vendor_id"], invoice_no=f"{v['invoice_prefix']}-{d.year}-{seq:04d}",
                             invoice_date=d.isoformat(), po_id="", amount=amt, currency=v["currency"],
                             payment_ref=("UTR" if v["currency"] == "INR" else "SWIFT") + f"{d.year}{utr:08d}",
                             paid_date=(d + timedelta(days=28)).isoformat(), bank_account=v["bank_account"],
                             sha256="", phash="", fingerprint="", billing_period=""))
    # recurring contract history: Jan..Oct monthly invoices on the contract PO
    for c in contracts:
        v = next(x for x in vendors if x["vendor_id"] == c["vendor_id"])
        for m in range(1, 11):
            d = date(2026, m, 28 if m != 2 else 26)
            utr += R.randint(10, 99)
            paid.append(dict(vendor_id=v["vendor_id"], invoice_no=f"{v['invoice_prefix']}-2026-{100 + m:04d}",
                             invoice_date=d.isoformat(), po_id=c["po_id"], amount=round(float(c["amount"]) * 1.18 if v["currency"] == "INR" else float(c["amount"]), 2),
                             currency=v["currency"], payment_ref=("UTR" if v["currency"] == "INR" else "SWIFT") + f"2026{utr:08d}",
                             paid_date=(d + timedelta(days=25)).isoformat(), bank_account=v["bank_account"],
                             sha256="", phash="", fingerprint="", billing_period=d.strftime("%b %Y")))

    contacts = [
        dict(contact_id="C-AP1", role="ap", name="Riya Menon", alias="ap", phone="+91 80 4100 2201", vendor_id=""),
        dict(contact_id="C-FC", role="finance_controller", name="Vikram Rao", alias="controller", phone="+91 80 4100 2202", vendor_id=""),
        dict(contact_id="C-FH", role="finance_head", name="Meera Iyer", alias="financehead", phone="+91 80 4100 2203", vendor_id=""),
        dict(contact_id="C-WH", role="warehouse", name="Suresh Patil", alias="warehouse", phone="+91 80 4100 2204", vendor_id=""),
        dict(contact_id="C-PO1", role="po_owner", name="Arjun Kulkarni", alias="po.arjun", phone="+91 80 4100 2211", vendor_id=""),
        dict(contact_id="C-PO2", role="po_owner", name="Neha Bhatt", alias="po.neha", phone="+91 80 4100 2212", vendor_id=""),
        dict(contact_id="C-PO3", role="po_owner", name="Farhan Qureshi", alias="po.farhan", phone="+91 80 4100 2213", vendor_id=""),
    ]
    first = ["Anil", "Priya", "Rahul", "Sneha", "Karthik", "Divya", "Mohit", "Lena", "Claire", "Daniel", "Ruth", "Omar", "Ishaan", "Tara"]
    for v, fn in zip(vendors, first):
        contacts.append(dict(contact_id=f"C-{v['vendor_id']}", role="vendor", name=f"{fn} (Accounts, {v['legal_name'].split()[0]})",
                             alias=f"vendor.{v['vendor_id'].lower()}", phone=v["phone"], vendor_id=v["vendor_id"]))
    employees = [dict(employee_id=f"E{100 + i}", name=n, bank_account=acct_in(), ifsc=ifsc(R.choice(list(BANKS_IN))))
                 for i, n in enumerate(["Rohan Das", "Kavya Nair", "Amit Shah", "Pooja Reddy", "Sanjay Gupta"])]

    def dump(name, rows):
        with open(MASTER_DIR / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    dump("vendors", vendors)
    dump("pos", pos)
    dump("po_amendments", amend)
    dump("grn", grn)
    dump("paid_invoices", paid)
    dump("contracts", contracts)
    dump("contacts", contacts)
    dump("employees", employees)
    print(f"vendors={len(vendors)} po_lines={len(pos)} pos={len({p['po_id'] for p in pos})} grn={len(grn)} paid={len(paid)} contracts={len(contracts)}")


if __name__ == "__main__":
    main()
