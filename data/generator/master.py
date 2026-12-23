"""Fictional vendor pools (dev / test / demo are DISJOINT), catalogs, buyers and baseline history.

All names are generated combinations; any resemblance to a real company is coincidental.
"""
from __future__ import annotations

import random
from datetime import date, timedelta

from app.normalize import gstin_checksum, iban_check

TODAY = date(2026, 12, 21)

BUYERS = {
    "INR": dict(name="Aurora Precision Manufacturing Pvt Ltd", address="Plot 42, KIADB Industrial Area, Doddaballapur, Bengaluru 561203, Karnataka",
                tax_id="29AAPCA4821K1ZB", state="29", country="IN"),
    "EUR": dict(name="Aurora Precision GmbH", address="Industriestrasse 18, 70565 Stuttgart, Germany", tax_id="DE318845120", country="DE"),
    "USD": dict(name="Aurora Precision Inc.", address="4100 Burnet Road, Suite 300, Austin, TX 78756, USA", tax_id="EIN 86-2231457", country="US"),
    "GBP": dict(name="Aurora Precision GmbH", address="Industriestrasse 18, 70565 Stuttgart, Germany", tax_id="DE318845120", country="DE"),
}
# fix buyer GSTIN check digit
_b = BUYERS["INR"]["tax_id"][:14]
BUYERS["INR"]["tax_id"] = _b + gstin_checksum(_b)

STATES = {"27": ("Maharashtra", ["Pune", "Nashik", "Thane"]), "24": ("Gujarat", ["Ahmedabad", "Vadodara", "Rajkot"]),
          "33": ("Tamil Nadu", ["Chennai", "Coimbatore", "Hosur"]), "36": ("Telangana", ["Hyderabad", "Warangal"]),
          "29": ("Karnataka", ["Bengaluru", "Mysuru", "Hubballi", "Tumakuru"]), "07": ("Delhi", ["New Delhi"]),
          "19": ("West Bengal", ["Kolkata", "Howrah"]), "21": ("Odisha", ["Bhubaneswar", "Cuttack"]),
          "32": ("Kerala", ["Kochi", "Thrissur"]), "08": ("Rajasthan", ["Jaipur", "Udaipur"]), "09": ("Uttar Pradesh", ["Noida", "Kanpur"]),
          "23": ("Madhya Pradesh", ["Indore", "Bhopal"]), "06": ("Haryana", ["Gurugram", "Faridabad"])}
STREETS = ["MIDC Phase II", "GIDC Estate", "SIPCOT Industrial Park", "Peenya Industrial Area", "Okhla Phase III", "Sector 63",
           "Bommasandra Industrial Area", "Ambattur Industrial Estate", "Kalamassery Development Plot", "Sitapura Industrial Area",
           "Pithampur Sector 3", "Udyog Vihar Phase IV", "Mancheswar Industrial Estate", "Taratala Industrial Area"]
BANKS_IN = {"HDFC": ("HDFC Bank", "HDFCINBB"), "ICIC": ("ICICI Bank", "ICICINBB"), "SBIN": ("State Bank of India", "SBININBB"),
            "UTIB": ("Axis Bank", "AXISINBB"), "KKBK": ("Kotak Mahindra Bank", "KKBKINBB"), "YESB": ("Yes Bank", "YESBINBB"),
            "PUNB": ("Punjab National Bank", "PUNBINBB"), "IDFB": ("IDFC First Bank", "IDFBINBB"), "CNRB": ("Canara Bank", "CNRBINBB")}
FOREIGN = {
    "DE": dict(cur="EUR", cities=["Hamburg", "Bremen", "Dortmund", "Leipzig", "Augsburg"], banks=[("COBADEFFXXX", "Commerzbank AG"), ("DEUTDEFFXXX", "Deutsche Bank AG"), ("HYVEDEMMXXX", "UniCredit Bank GmbH")], vat=19.0, n=18, suffix="GmbH"),
    "FR": dict(cur="EUR", cities=["Lyon", "Lille", "Nantes", "Toulouse"], banks=[("BNPAFRPPXXX", "BNP Paribas"), ("SOGEFRPPXXX", "Societe Generale")], vat=0.0, n=23, suffix="SAS"),
    "NL": dict(cur="EUR", cities=["Eindhoven", "Utrecht", "Tilburg"], banks=[("INGBNL2AXXX", "ING Bank N.V."), ("RABONL2UXXX", "Rabobank")], vat=0.0, n=14, suffix="B.V."),
    "US": dict(cur="USD", cities=["Denver, CO", "Raleigh, NC", "Columbus, OH", "San Antonio, TX", "Austin, TX"], banks=[("CHASUS33XXX", "JPMorgan Chase Bank"), ("BOFAUS3NXXX", "Bank of America"), ("WFBIUS6SXXX", "Wells Fargo Bank")], vat=8.25, n=0, suffix="Inc."),
    "GB": dict(cur="GBP", cities=["Leeds", "Sheffield", "Bristol", "Coventry"], banks=[("BARCGB22XXX", "Barclays Bank UK"), ("NWBKGB2LXXX", "NatWest"), ("LOYDGB2LXXX", "Lloyds Bank")], vat=0.0, n=18, suffix="Ltd"),
}

# industry -> (category, [(code stub, description, base INR price, hsn)])
INDUSTRIES = {
    "Fasteners": ("goods", [("HB12", "Hex bolt M12 x 50 zinc plated (box of 100)", 1450, "7318"), ("NT12", "Hex nut M12 grade 8 (box of 100)", 620, "7318"),
                            ("WS12", "Flat washer 12 mm (box of 200)", 380, "7318"), ("AN10", "Anchor fastener 10 mm (pack of 50)", 2150, "7318"),
                            ("SS08", "Socket head cap screw M8 x 30 (box of 100)", 980, "7318"), ("TR10", "Threaded rod M10 x 1 m", 210, "7318")]),
    "Packaging": ("goods", [("CB5P", "Corrugated box 5-ply 18x12x12 in", 46, "4819"), ("TP48", "BOPP tape 48 mm x 65 m", 72, "3919"),
                            ("SW50", "Stretch wrap film 500 mm roll", 890, "3920"), ("BW01", "Bubble wrap roll 1 m x 100 m", 1650, "3921"),
                            ("PL12", "Wooden pallet 1200 x 1000 mm", 1150, "4415"), ("ST16", "PP strapping roll 16 mm", 640, "3926")]),
    "Office": ("goods", [("A475", "A4 copier paper 75 gsm (ream)", 265, "4802"), ("T26A", "Toner cartridge 26A compatible", 3450, "8443"),
                         ("LAF1", "Box file lever arch", 145, "4820"), ("PNBL", "Ball pen blue (box of 50)", 375, "9608"),
                         ("STPL", "Stapler heavy duty 24/6", 420, "8472"), ("NBA5", "Spiral notebook A5 200 pages", 85, "4820"),
                         ("WBM4", "Whiteboard marker set of 4", 160, "9608"), ("CALC", "Calculator 12-digit desktop", 520, "8470")]),
    "Electricals": ("goods", [("MCB32", "MCB 32A 3-pole C-curve", 1890, "8536"), ("CBL4", "Armoured cable 4 sq mm 4-core (per m)", 312, "8544"),
                              ("LED40", "LED panel light 40W 2x2", 1325, "9405"), ("DB8W", "Distribution board 8-way TPN", 5600, "8537"),
                              ("RCD63", "RCCB 63A 4-pole 30 mA", 3480, "8536"), ("SWB6", "Modular switch board 6-module", 410, "8536")]),
    "Logistics": ("services", [("RETM", "Monthly logistics retainer - hub operations", 85000, "9965"), ("FTL32", "FTL trip 32 ft container", 42000, "9965"),
                               ("LCL1", "LCL consolidation per CBM", 3800, "9965"), ("WHS1", "Warehousing per pallet-month", 650, "9967")]),
    "Safety": ("goods", [("HLMW", "Safety helmet ISI white ratchet", 285, "6506"), ("SHS3", "Safety shoes S3 steel toe", 1240, "6403"),
                         ("GLV5", "Cut-resistant gloves level 5 (pair)", 310, "6116"), ("VSTR", "Reflective vest class 2", 195, "6211"),
                         ("EARP", "Ear plugs corded (box of 100)", 1450, "3926"), ("GOGL", "Safety goggles anti-fog", 240, "9004")]),
    "IT Services": ("services", [("AMCM", "IT support AMC - monthly fee (50 seats)", 65000, "9987"), ("LAPR", "Laptop refurbishment service", 3800, "9987"),
                                 ("NETA", "Network audit (per site)", 28000, "9983"), ("BKUP", "Managed backup per TB-month", 2400, "9983")]),
    "Chemicals": ("goods", [("IPA35", "Isopropyl alcohol 99% (35 L drum)", 7400, "2905"), ("NAOH", "Caustic soda flakes (25 kg bag)", 1980, "2815"),
                            ("HCL30", "Hydrochloric acid 30% (35 kg can)", 1150, "2806"), ("DEGR", "Industrial degreaser (20 L)", 3650, "3402")]),
    "Steel": ("goods", [("MS08", "MS plate 8 mm (per tonne)", 61500, "7208"), ("ANG50", "MS angle 50x50x6 (per tonne)", 58900, "7216"),
                        ("TMT12", "TMT bar Fe500D 12 mm (per tonne)", 56400, "7214"), ("CHN75", "MS channel 75x40 (per tonne)", 60200, "7216")]),
    "Lab": ("goods", [("PHM1", "Benchtop pH meter with probe", 18500, "9027"), ("BAL220", "Analytical balance 220 g / 0.1 mg", 96000, "8423"),
                      ("PIP3", "Micropipette set (3 pcs)", 14200, "9027"), ("BKR5", "Borosilicate beaker set (5 pcs)", 1350, "7017")]),
    "Machine Parts": ("goods", [("SB2210", "Spindle bearing assembly SB-2210", 168000, "8482"), ("GR118", "Helical gear module 2.5, 118 T", 56000, "8483"),
                                ("LG40", "Linear guide rail 40 mm x 1 m", 35600, "8483"), ("CPL3", "Flexible coupling size 3", 9800, "8483")]),
    "Electronics": ("goods", [("PCB7A", "Controller PCB assembly rev 7A", 22600, "8537"), ("HAR12", "Wiring harness 12-pin 1.5 m", 3300, "8544"),
                              ("SNT3", "Temperature sensor T3 (PT100)", 5350, "9025"), ("PSU24", "DIN-rail power supply 24 V 5 A", 6900, "8504")]),
    "Analytics": ("services", [("DSHM", "Analytics dashboard subscription - monthly", 350000, "9983"), ("CONH", "Data consulting (per hour)", 15400, "9983")]),
    "Valves": ("goods", [("VLV25", "Stainless ball valve DN25", 6900, "8481"), ("FLG50", "Weld-neck flange DN50 PN16", 4500, "7307"),
                         ("GSK50", "Spiral wound gasket DN50", 1050, "8484"), ("CHK40", "Check valve DN40 PN16", 9200, "8481")]),
    "Printing": ("goods", [("LBL4", "Thermal labels 100x150 (roll of 500)", 520, "4821"), ("BRO8", "Product brochure A4 8-page (per 100)", 2850, "4911"),
                           ("VCRD", "Visiting cards 350 gsm (box of 100)", 340, "4911")]),
    "HVAC": ("services", [("AMCH", "HVAC preventive maintenance - monthly", 42000, "9987"), ("FLTR", "AHU filter replacement (per unit)", 2600, "8421"),
                          ("GASR", "Refrigerant top-up R32 (per kg)", 1150, "2903")]),
    "Furniture": ("goods", [("CHR1", "Ergonomic task chair mesh back", 8900, "9401"), ("DSK12", "Workstation desk 1200 x 600", 11800, "9403"),
                            ("CAB3", "Steel filing cabinet 3-drawer", 9600, "9403")]),
    "Facility": ("services", [("HKM", "Housekeeping services - monthly (12 staff)", 186000, "9985"), ("PST", "Pest control quarterly visit", 14500, "9985"),
                              ("GRDN", "Landscaping and garden upkeep - monthly", 22000, "9985")]),
    "Utilities": ("services", [("PWR", "Electricity supply - HT connection (per kWh)", 9, "2716"), ("WTR", "Treated water supply (per kL)", 62, "2201"),
                               ("BBND", "Leased line 200 Mbps - monthly rental", 38000, "9984")]),
    "Tooling": ("goods", [("DRL10", "Carbide drill 10 mm", 2450, "8207"), ("EMIL", "End mill 12 mm 4-flute", 3150, "8207"),
                          ("INS4", "Turning insert CNMG (box of 10)", 4800, "8209"), ("TAPM8", "Machine tap M8 (set of 3)", 1650, "8207")]),
}

PREFIX_WORDS = ["Kestrel", "Bhoomi", "Trivikram", "Sharavati", "Netravati", "Pench", "Kosi", "Tungabhadra", "Krishna", "Nandi", "Agastya", "Garuda", "Saraswati", "Nilgiri", "Deccan", "Brahmaputra", "Vindhya", "Konark", "Malabar", "Aravalli", "Himalaya", "Sahyadri",
                "Narmada", "Kaveri", "Godavari", "Tapti", "Ajanta", "Ellora", "Hampi", "Shivalik", "Satpura", "Chilika", "Sundarban",
                "Kanchan", "Meghdoot", "Tirupati", "Vaigai", "Pamba", "Mahanadi", "Lohit", "Bhima", "Indus", "Gomti", "Ganga", "Yamuna",
                "Amrit", "Suryoday", "Prithvi", "Vasudha", "Navkar", "Shubh"]
FOREIGN_WORDS = {"DE": ["Nordhafen", "Elbwerk", "Rheinmark", "Lindau", "Weserland", "Harzfeld"], "FR": ["Lumiere", "Rhonelec", "Bellecour", "Garonne"],
                 "NL": ["Dijkstra", "Veldhoven", "Maasbrug"], "US": ["Harbor Point", "Cedar Ridge", "Blue Mesa", "Granite Peak", "Prairie Line"],
                 "GB": ["Tamsin & Hale", "Pennine", "Calder Vale", "Ashby Crane"]}
IN_SUFFIX = ["Pvt Ltd", "Private Limited", "LLP", "Industries", "Enterprises", "Traders", "Ltd"]
FREELANCERS = ["Ishita Rao", "Kabir Menon", "Tanvi Deshpande", "Arnav Sethi", "Mira Kulkarni", "Rohit Bhandari"]


def _acct_in(r):
    return str(r.randint(10**11, 10**14 - 1))


def _gstin(r, state, first_letter):
    letters = first_letter.upper() + "".join(r.choice("ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(2)) + "C" + r.choice("ABCDEFGHJKLMNPRSTUVWXYZ")
    pan = letters + f"{r.randint(1000, 9999)}" + r.choice("ABCDEFGHJKLMNPRSTUVWXYZ")
    f14 = f"{state}{pan}1Z"
    return f14 + gstin_checksum(f14)


def _iban(r, cc, n):
    bban = "".join(str(r.randint(0, 9)) for _ in range(n))
    if cc == "GB":
        bban = "BARC" + bban[4:]
    return f"{cc}{iban_check(cc, bban)}{bban}"


def _domain(name):
    base = "".join(ch for ch in name.lower().replace("&", "and").split(" pvt")[0].split(" private")[0] if ch.isalnum())[:22]
    return base


def _name_key(name: str) -> str:
    return "NAME:" + " ".join(name.lower().split())


def _name_taken(name: str, used: set) -> bool:
    """Two vendor records may never share a legal name (the only deliberate exception, the duplicate-vendor-record scenario, builds its
    twin outside this function and with a different printed name). Test v2 had one such clash (WX3 / WX6), found in its error analysis."""
    return _name_key(name) in used


def _exhausted(country):
    raise ValueError(f"vendor name pool exhausted ({country}); extend the word list for this split")


def make_vendor(r: random.Random, vid: str, used: set, country="IN", industry=None, state=None, freelancer=False):
    ind = industry or r.choice(list(INDUSTRIES))
    cat, items = INDUSTRIES[ind]
    if country == "IN":
        if freelancer:
            person = r.choice([p for p in FREELANCERS if p not in used])
            used.add(person)
            name = f"{person} Design Studio" if r.random() < 0.5 else f"{person} Consulting"
            if _name_taken(name, used):
                name = next((n for n in (f"{person} Design Studio", f"{person} Consulting") if not _name_taken(n, used)), None) or _exhausted(country)
        else:
            for _ in range(500):
                w = r.choice(PREFIX_WORDS)
                if (w not in used) or (f"{w}|{ind}" not in used and r.random() < 0.02):
                    break
            used.add(w)
            used.add(f"{w}|{ind}")
            name = f"{w} {ind} {r.choice(IN_SUFFIX)}".replace("Lab ", "Lab Instruments ").replace("Office ", "Office Supplies ")
            if _name_taken(name, used):     # deterministic fallback (no extra random draws, so earlier pools regenerate unchanged)
                name = next((n for x in PREFIX_WORDS for sfx in IN_SUFFIX
                             for n in [f"{x} {ind} {sfx}".replace("Lab ", "Lab Instruments ").replace("Office ", "Office Supplies ")]
                             if x not in used and not _name_taken(n, used)), None) or _exhausted(country)
        st = state or r.choice(list(STATES))
        sname, cities = STATES[st]
        city = r.choice(cities)
        bank_code = r.choice(list(BANKS_IN))
        bname, swift = BANKS_IN[bank_code]
        dom = _domain(name) + r.choice([".in", ".co.in", ".com"])
        v = dict(vendor_id=vid, legal_name=name, tax_id=_gstin(r, st, name[0]),
                 address=f"{r.randint(1, 240)}, {r.choice(STREETS)}, {city} {r.randint(110001, 799999)}, {sname}",
                 email_domain=dom, phone=f"+91 {r.randint(70, 99)}{r.randint(100, 999)} {r.randint(10000, 99999)}",
                 bank_account=_acct_in(r), ifsc=f"{bank_code}0{r.randint(100000, 999999)}", swift=swift, bank_name=bname, bank_country="IN",
                 last_bank_change_date=(TODAY - timedelta(days=r.randint(200, 1100))).isoformat(), currency="INR",
                 default_tax_rate=0.0 if freelancer and r.random() < 0.3 else r.choice([18.0, 18.0, 12.0, 5.0]) if cat == "goods" else 18.0,
                 category=cat, industry=ind, invoice_prefix="".join(x[0] for x in name.split()[:3]).upper(),
                 payment_terms=r.choice(["Net 30", "Net 45", "2/10 Net 30", "Net 30", "Net 15"]), state=st, country="IN", freelancer=int(freelancer))
    else:
        spec = FOREIGN[country]
        w = r.choice([x for x in FOREIGN_WORDS[country] if x not in used] or FOREIGN_WORDS[country])
        used.add(w)
        label = ind if ind != 'Machine Parts' else 'Maschinenbau' if country == 'DE' else 'Machine Parts'
        name = f"{w} {label} {spec['suffix']}"
        if _name_taken(name, used):         # word list used up: take the first word that gives an unused legal name, else stop
            name = next((n for x in FOREIGN_WORDS[country] for n in [f"{x} {label} {spec['suffix']}"] if not _name_taken(n, used)), None) \
                or _exhausted(country)
        swift, bname = r.choice(spec["banks"])
        if country == "US":
            acct, tax = str(r.randint(10**9, 10**12)), f"{r.randint(10, 99)}-{r.randint(1000000, 9999999)}"
        else:
            acct = _iban(r, country, spec["n"])
            tax = {"DE": f"DE{r.randint(10**8, 10**9 - 1)}", "FR": f"FR{r.randint(10, 99)}{r.randint(10**8, 10**9 - 1)}",
                   "NL": f"NL{r.randint(10**8, 10**9 - 1)}B01", "GB": f"GB{r.randint(10**8, 10**9 - 1)}"}[country]
        v = dict(vendor_id=vid, legal_name=name, tax_id=tax, address=f"{r.randint(2, 180)} {r.choice(['Hafenstrasse', 'Rue de la Gare', 'Industrieweg', 'Commerce Drive', 'Mill Lane'])}, {r.choice(spec['cities'])}",
                 email_domain=_domain(name) + {"DE": ".de", "FR": ".fr", "NL": ".nl", "US": ".com", "GB": ".co.uk"}[country],
                 phone={"DE": "+49", "FR": "+33", "NL": "+31", "US": "+1", "GB": "+44"}[country] + f" {r.randint(100, 999)} {r.randint(1000000, 9999999)}",
                 bank_account=acct, ifsc="", swift=swift, bank_name=bname, bank_country=country,
                 last_bank_change_date=(TODAY - timedelta(days=r.randint(200, 1100))).isoformat(), currency=spec["cur"],
                 default_tax_rate=spec["vat"], category=cat, industry=ind, invoice_prefix="".join(x[0] for x in name.split()[:2]).upper(),
                 payment_terms=r.choice(["Net 30", "Net 30", "Net 45"]), state="", country=country, freelancer=0)
    used.add(_name_key(v["legal_name"]))
    # vendor-specific catalog: subset of industry items, price jitter so amounts never repeat across vendors
    fx = {"INR": 1.0, "EUR": 1 / 92.0, "USD": 1 / 84.0, "GBP": 1 / 107.0}[v["currency"]]
    chosen = r.sample(items, k=min(len(items), r.randint(min(3, len(items)), len(items))))
    v["catalog"] = []
    for stub, desc, price, hsn in chosen:
        p = price * fx * r.uniform(0.85, 1.2)
        p = round(p, 2) if v["currency"] != "INR" or p < 100 else round(p)
        v["catalog"].append(dict(item_code=f"{v['invoice_prefix']}-{stub}", description=desc, unit_price=p, hsn=hsn))
    return v


def vendor_pool(seed: int, prefix: str, n_in: int, foreign: list[str], used: set, freelancers: int = 0, karnataka: int = 2):
    r = random.Random(seed)
    out = []
    inds = list(INDUSTRIES)
    r.shuffle(inds)
    for i in range(n_in):
        st = "29" if i < karnataka else None
        ind = inds[i % len(inds)]
        if ind in ("Machine Parts", "Electronics", "Analytics", "Valves") and i % 3:
            ind = "Fasteners" if i % 2 else "Packaging"
        out.append(make_vendor(r, f"{prefix}{i + 1:02d}", used, "IN", ind, st))
    for j in range(freelancers):
        out.append(make_vendor(r, f"{prefix}F{j + 1}", used, "IN", "IT Services", None, freelancer=True))
    for k, cc in enumerate(foreign):
        ind = {"DE": "Machine Parts", "FR": "Electronics", "NL": "Electronics", "US": "Analytics", "GB": "Valves"}[cc]
        out.append(make_vendor(r, f"{prefix}X{k + 1}", used, cc, ind))
    return out


def baseline_history(r: random.Random, v: dict, n: int | None = None) -> list[dict]:
    """6-10 paid invoices per vendor around its typical invoice size (for z-scores)."""
    n = n or r.randint(6, 10)
    typ = sum(c["unit_price"] for c in v["catalog"]) * (8 if v["category"] == "goods" else 1.5)
    rows = []
    for i in range(n):
        dd = TODAY - timedelta(days=30 * (i + 2) + r.randint(0, 20))
        rows.append(dict(vendor_id=v["vendor_id"], invoice_no=f"{v['invoice_prefix']}/{dd.year % 100}-{(dd.year + 1) % 100}/{r.randint(100, 899)}",
                         invoice_date=dd.isoformat(), po_id="", amount=round(typ * r.uniform(0.75, 1.25), 2), currency=v["currency"],
                         payment_ref=("UTR" if v["currency"] == "INR" else "SWIFT") + f"{dd.year}{r.randint(10**7, 10**8 - 1)}",
                         paid_date=(dd + timedelta(days=28)).isoformat(), bank_account=v["bank_account"], sha256="", phash="", fingerprint="",
                         billing_period=""))
    return rows
