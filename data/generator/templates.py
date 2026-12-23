"""13 invoice templates + non-invoice documents, rendered with ReportLab (deterministic: invariant=1).

A spec dict holds PRINTED values (what is on the page). Templates vary header style, meta layout, labels,
column order, fonts, colours, logos, number/date formats, tax presentation and page orientation.
"""
from __future__ import annotations

import io
import json
from datetime import date
from pathlib import Path

import jwt
import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape, letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONTS = Path(__file__).parent / "fonts"
for _n in ("NotoSansDevanagari", "Caveat", "NotoSans"):
    try:
        pdfmetrics.registerFont(TTFont(_n, str(FONTS / f"{_n}.ttf")))
    except Exception:  # pragma: no cover
        pass

SEEN = ["corporate", "gst_tax", "gst_einvoice", "gst_bilingual", "eu_vat", "us_sales_tax", "utility", "handwritten", "credit_note", "minimal"]
UNSEEN = ["freelancer", "letterhead", "two_column"]          # held out: test set only
ALL_TEMPLATES = SEEN + UNSEEN

BOLD = {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold", "Courier": "Courier-Bold", "NotoSans": "NotoSans",
        "NotoSansDevanagari": "NotoSansDevanagari"}

T = {
    "corporate": dict(title="TAX INVOICE", font="Helvetica", header="left_title_right", meta="right_table", table="grid", num="std", date="dmy",
                      accent="#1f3a5f", labels=0, cols="A", words=True),
    "freelancer": dict(title="Invoice", font="Times-Roman", header="freelancer", meta="plain_lines", table="plain", num="std", date="long",
                       accent="#6b21a8", labels=3, cols="F", words=False),
    "gst_tax": dict(title="TAX INVOICE", font="Times-Roman", header="centered", meta="boxes", table="grid", num="in", date="dmy",
                    accent="#000000", labels=1, cols="G", words=True),
    "gst_einvoice": dict(title="TAX INVOICE (e-Invoice)", font="Helvetica", header="centered", meta="boxes", table="grid", num="in", date="dmy",
                         accent="#111827", labels=2, cols="G", words=True),
    "gst_bilingual": dict(title="TAX INVOICE", font="NotoSans", header="centered", meta="boxes", table="grid", num="in", date="dmy",
                          accent="#7c2d12", labels="hi", cols="G", words=True),
    "eu_vat": dict(title="RECHNUNG / INVOICE", font="Helvetica", header="left_title_right", meta="right_table", table="grid", num="eu", date="eu",
                   accent="#7a1f1f", labels="de", cols="E", words=False),
    "us_sales_tax": dict(title="INVOICE", font="Courier", header="left_title_right", meta="right_table", table="plain", num="std", date="us",
                         accent="#334155", labels=4, cols="U", words=False, page=letter),
    "utility": dict(title="Monthly Bill / Tax Invoice", font="Helvetica", header="band", meta="two_col_grid", table="zebra", num="std", date="long",
                    accent="#0f766e", labels=5, cols="S", words=False),
    "handwritten": dict(title="INVOICE", font="Helvetica", header="left_title_right", meta="right_table", table="grid", num="std", date="dmy",
                        accent="#374151", labels=2, cols="B", words=True),
    "letterhead": dict(title="TAX INVOICE", font="Times-Roman", header="letterhead", meta="boxes", table="zebra", num="std", date="long",
                       accent="#1e40af", labels=0, cols="B", words=True),
    "two_column": dict(title="Invoice", font="Helvetica", header="two_column", meta="two_column", table="plain", num="std", date="iso",
                       accent="#065f46", labels=3, cols="A", words=False),
    "credit_note": dict(title="CREDIT NOTE", font="Helvetica", header="left_title_right", meta="right_table", table="grid", num="std", date="dmy",
                        accent="#9d174d", labels=0, cols="A", words=True),
    "minimal": dict(title="INVOICE", font="Courier", header="plain", meta="plain_lines", table="ascii", num="std", date="iso",
                    accent="#000000", labels=4, cols="A", words=False),
}

LABELS = {
    0: dict(no="Invoice No.", date="Invoice Date", due="Due Date", po="PO Reference", terms="Payment Terms", period="Billing Period", cur="Currency"),
    1: dict(no="Invoice No", date="Dated", due="Due On", po="Buyer's Order No.", terms="Mode/Terms of Payment", period="Service Period", cur="Currency"),
    2: dict(no="Inv No", date="Inv Date", due="Pay By", po="P.O. No.", terms="Terms", period="Period", cur="Curr."),
    3: dict(no="Invoice Number", date="Date of Issue", due="Payment Due", po="Your Order Ref", terms="Terms", period="Period", cur="Currency"),
    4: dict(no="Bill #", date="Date", due="Due Date", po="PO #", terms="Terms", period="Service Period", cur="Currency"),
    5: dict(no="Bill No.", date="Bill Date", due="Due Date", po="PO/Contract", terms="Terms", period="Billing Cycle", cur="Currency"),
    "de": dict(no="Rechnungs-Nr. / Invoice No.", date="Datum / Date", due="Fällig / Due", po="Bestellung / PO", terms="Zahlungsbed. / Terms",
               period="Zeitraum / Period", cur="Währung / Currency"),
    "hi": dict(no="बीजक सं. / Invoice No.", date="तारीख / Date", due="देय तारीख / Due", po="खरीद आदेश / PO No.", terms="Terms",
               period="Period", cur="Currency"),
}
DOC_TITLES = {"quotation": "QUOTATION", "purchase_order": "PURCHASE ORDER", "receipt": "PAYMENT RECEIPT", "statement": "STATEMENT OF ACCOUNT"}
DOC_NO_LABEL = {"quotation": "Quote No.", "purchase_order": "PO Number", "receipt": "Receipt No.", "statement": "Statement Ref", "credit_note": "Credit Note No."}

# column sets: key, header, relative width, align
COLS = {
    "A": [("sl", "#", 0.5, "l"), ("item_code", "Item Code", 1.6, "l"), ("description", "Description", 4.2, "l"), ("quantity", "Qty", 0.9, "r"),
          ("unit_price", "Unit Price", 1.4, "r"), ("amount", "Amount", 1.6, "r")],
    "B": [("sl", "No", 0.5, "l"), ("description", "Description", 4.2, "l"), ("item_code", "Code", 1.6, "l"), ("unit_price", "Rate", 1.4, "r"),
          ("quantity", "Qty", 0.9, "r"), ("amount", "Total", 1.6, "r")],
    "G": [("sl", "Sl", 0.45, "l"), ("item_code", "Part No.", 1.5, "l"), ("description", "Description of Goods / Services", 3.8, "l"),
          ("hsn", "HSN/SAC", 0.9, "l"), ("quantity", "Qty", 0.8, "r"), ("unit_price", "Rate", 1.3, "r"), ("amount", "Taxable Value", 1.6, "r")],
    "E": [("sl", "Pos.", 0.5, "l"), ("item_code", "Art.-Nr.", 1.5, "l"), ("description", "Bezeichnung / Description", 4.0, "l"),
          ("quantity", "Menge", 0.9, "r"), ("unit_price", "Einzelpreis", 1.4, "r"), ("amount", "Betrag", 1.6, "r")],
    "U": [("item_code", "Item", 1.6, "l"), ("description", "Description", 4.4, "l"), ("quantity", "Qty", 0.8, "r"), ("unit_price", "Rate", 1.4, "r"),
          ("amount", "Amount", 1.6, "r")],
    "S": [("description", "Charge description", 4.6, "l"), ("item_code", "Tariff", 1.4, "l"), ("quantity", "Units", 1.0, "r"),
          ("unit_price", "Rate", 1.3, "r"), ("amount", "Amount", 1.6, "r")],
    "F": [("description", "Service", 5.2, "l"), ("quantity", "Hours/Qty", 1.0, "r"), ("unit_price", "Rate", 1.4, "r"), ("amount", "Amount", 1.6, "r")],
}
COL_HI = {"description": "विवरण / Description", "quantity": "नग / Qty", "unit_price": "दर / Rate", "amount": "रकम / Amount"}


# ---------------------------------------------------------------- formatting
def fmt_num(x: float, style: str = "std", dec: int = 2) -> str:
    if style == "eu":
        return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    if style == "in":
        neg = x < 0
        whole, frac = f"{abs(x):.{dec}f}".split(".") if dec else (f"{abs(x):.0f}", "")
        if len(whole) > 3:
            head, tail = whole[:-3], whole[-3:]
            g = []
            while len(head) > 2:
                g.insert(0, head[-2:])
                head = head[:-2]
            if head:
                g.insert(0, head)
            whole = ",".join(g) + "," + tail
        return ("-" if neg else "") + whole + ("." + frac if dec else "")
    return f"{x:,.{dec}f}"


def fmt_qty(q, style="std"):
    return str(int(q)) if float(q).is_integer() else fmt_num(q, style, 2)


def fmt_date(d: str | None, style: str) -> str:
    if not d:
        return ""
    if not d[:4].isdigit() or len(d) != 10:
        return d                       # deliberately malformed printed date (e.g. 31/02/2026)
    try:
        dt = date.fromisoformat(d)
    except ValueError:
        y, m, dd = d.split("-")
        return {"iso": d, "dmy": f"{dd}/{m}/{y}", "eu": f"{dd}.{m}.{y}", "us": f"{m}/{dd}/{y}", "long": f"{dd}/{m}/{y}"}[style]
    return {"iso": dt.isoformat(), "dmy": dt.strftime("%d/%m/%Y"), "eu": dt.strftime("%d.%m.%Y"), "us": dt.strftime("%m/%d/%Y"),
            "long": dt.strftime("%d %b %Y")}[style]


ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _two(n):
    return ONES[n] if n < 20 else TENS[n // 10] + ("" if n % 10 == 0 else "-" + ONES[n % 10])


def _three(n):
    h, r = divmod(n, 100)
    return ((ONES[h] + " hundred" + (" " if r else "")) if h else "") + (_two(r) if r else "")


def words_in(n: int) -> str:
    if n == 0:
        return "zero"
    parts = []
    for div, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand")):
        q, n = divmod(n, div)
        if q:
            parts.append((words_in(q) if q >= 1000 else _three(q)) + " " + name)
    if n:
        parts.append(_three(n))
    return " ".join(parts)


def amount_words(x: float, cur: str) -> str:
    rupees = int(round(x * 100)) // 100
    paise = int(round(x * 100)) % 100
    unit = {"INR": ("Rupees", "Paise"), "EUR": ("Euro", "Cent"), "USD": ("Dollars", "Cents"), "GBP": ("Pounds", "Pence")}[cur]
    s = f"{unit[0]} {words_in(rupees).title()}"
    if paise:
        s += f" and {words_in(paise).title()} {unit[1]}"
    return s + " Only"


# ---------------------------------------------------------------- e-invoice QR
_KEY = Path(__file__).parent / "irp_test_private.pem"


def irp_private_key() -> bytes:
    """Synthetic 'IRP' signing key used ONLY for test data (public half in data/master/irp_public.pem)."""
    if not _KEY.exists():
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        _KEY.write_bytes(k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return _KEY.read_bytes()


def irp_public_pem() -> bytes:
    from cryptography.hazmat.primitives import serialization
    k = serialization.load_pem_private_key(irp_private_key(), password=None)
    return k.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)


def einvoice_token(payload: dict, tamper: bool = False) -> str:
    tok = jwt.encode({"data": json.dumps(payload, separators=(",", ":")), "iss": "NIC Sandbox (synthetic)"}, irp_private_key(), algorithm="RS256")
    if tamper:  # payload altered after signing -> signature no longer verifies
        h, p, s = tok.split(".")
        import base64
        body = json.loads(base64.urlsafe_b64decode(p + "==="))
        d = json.loads(body["data"])
        d["TotInvVal"] = round(d["TotInvVal"] * 0.9, 2)
        body["data"] = json.dumps(d, separators=(",", ":"))
        p = base64.urlsafe_b64encode(json.dumps(body, separators=(",", ":")).encode()).decode().rstrip("=")
        tok = ".".join([h, p, s])
    return tok


def qr_image(data: str):
    q = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=6, border=3)
    q.add_data(data)
    q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").convert("RGB")
    b = io.BytesIO()
    img.save(b, format="PNG")
    b.seek(0)
    return ImageReader(b)


# ---------------------------------------------------------------- renderer
def render(spec: dict) -> bytes:
    tpl = T[spec["template"]]
    page = tpl.get("page", A4)
    if spec.get("landscape"):
        page = landscape(page)
    W, H = page
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=page, invariant=1)
    c.setTitle(spec.get("title_meta") or f"{spec['doc_type']} {spec.get('invoice_number') or ''}")
    font = spec.get("font") or tpl["font"]
    bold = BOLD[font]
    ns = spec.get("num_style") or tpl["num"]
    ds = spec.get("date_style") or tpl["date"]
    accent = colors.HexColor(spec.get("accent") or tpl["accent"])
    lab = dict(LABELS[spec.get("labels", tpl["labels"])])
    doc_type = spec["doc_type"]
    if doc_type in DOC_NO_LABEL:
        lab["no"] = DOC_NO_LABEL[doc_type]
    title = DOC_TITLES.get(doc_type) or (tpl["title"] if doc_type != "credit_note" else "CREDIT NOTE")
    if spec.get("title"):
        title = spec["title"]
    hide = set(spec.get("hide", []))
    v, buyer, cur = spec["vendor"], spec["buyer"], spec["currency"]
    M = 36
    cols = [list(x) for x in COLS[spec.get("cols") or tpl["cols"]]]
    if spec["template"] == "gst_bilingual":
        for col in cols:
            if col[0] in COL_HI:
                col[1] = COL_HI[col[0]]
    if not any(l.get("item_code") for l in spec["lines"]):
        cols = [col for col in cols if col[0] != "item_code"]
    lines = spec["lines"]
    first_rows, next_rows = (12, 30) if not spec.get("landscape") else (7, 17)
    pages = [lines[:first_rows]]
    rest = lines[first_rows:]
    while rest:
        pages.append(rest[:next_rows])
        rest = rest[next_rows:]
    n_pages = len(pages)
    hi_font = "NotoSansDevanagari"

    def txt(x, y, s, f=None, size=9, align="l", color=None):
        f = f or font
        if any("\u0900" <= ch <= "\u097f" for ch in s):
            f = hi_font
        c.setFont(f, size)
        if color is not None:
            c.setFillColor(color)
        if align == "r":
            c.drawRightString(x, y, s)
        elif align == "c":
            c.drawCentredString(x, y, s)
        else:
            c.drawString(x, y, s)
        if color is not None:
            c.setFillColor(colors.black)

    def logo(x, y, size=34):
        c.setFillColor(accent)
        if spec.get("logo_shape", 0) % 2:
            c.circle(x + size / 2, y + size / 2, size / 2, fill=1, stroke=0)
        else:
            c.roundRect(x, y, size, size, 6, fill=1, stroke=0)
        initials = "".join(w[0] for w in v["legal_name"].split()[:2]).upper()
        txt(x + size / 2, y + size / 2 - 5, initials, bold, 13, "c", colors.white)

    def vendor_lines():
        out = [v["address"]]
        if "tax_id" not in hide:
            lbl = "GSTIN" if cur == "INR" else ("EIN" if v.get("country") == "US" else "VAT ID")
            if spec["template"] == "freelancer" and cur == "INR":
                lbl = "GSTIN" if v.get("default_tax_rate") else "GSTIN/PAN"
            out.append(f"{lbl}: {spec.get('printed_tax_id') or v['tax_id']}")
        out.append(f"Email: accounts@{spec.get('print_domain') or v['email_domain']}  |  Tel: {v['phone']}")
        return out

    def header(pno):
        hs = tpl["header"]
        vname = spec.get("printed_vendor_name") or v["legal_name"]
        if "vendor_name" in hide:
            vname = ""
        y = H - 46
        if hs == "band":
            c.setFillColor(accent)
            c.rect(0, H - 74, W, 74, fill=1, stroke=0)
            txt(M, H - 40, vname, bold, 17, "l", colors.white)
            txt(W - M, H - 40, title, font, 11, "r", colors.white)
            txt(M, H - 58, v["address"][:90], font, 8, "l", colors.white)
            y = H - 92
            for s in vendor_lines()[1:]:
                txt(M, y, s, font, 8.5)
                y -= 11
        elif hs == "letterhead":
            logo(W / 2 - 20, H - 66, 40)
            txt(W / 2, H - 84, vname, bold, 16, "c", accent)
            txt(W / 2, H - 97, v["address"][:100], font, 8, "c")
            c.setStrokeColor(accent)
            c.setLineWidth(1.5)
            c.line(M, H - 104, W - M, H - 104)
            c.setLineWidth(1)
            txt(W / 2, H - 122, title, bold, 13, "c")
            y = H - 138
            for s in vendor_lines()[1:]:
                txt(W / 2, y, s, font, 8, "c")
                y -= 10
        elif hs == "centered":
            txt(W / 2, H - 34, title, bold, 13, "c")
            if spec.get("copy_label"):
                txt(W - M, H - 34, spec["copy_label"], font, 8, "r")
            c.rect(M, H - 112, W - 2 * M, 70, stroke=1, fill=0)
            txt(M + 8, H - 58, vname, bold, 13)
            yy = H - 72
            for s in vendor_lines():
                txt(M + 8, yy, s, font, 8.5)
                yy -= 11
            y = H - 124
        elif hs == "freelancer":
            txt(M, H - 50, vname, bold, 20, "l", accent)
            txt(M, H - 64, "Independent consultant", font, 9)
            txt(W - M, H - 50, title.upper(), bold, 12, "r")
            y = H - 80
            for s in vendor_lines():
                txt(M, y, s, font, 8.5)
                y -= 11
        elif hs == "plain":
            txt(M, H - 40, vname.upper(), bold, 12)
            y = H - 54
            for s in vendor_lines():
                txt(M, y, s, font, 8.5)
                y -= 11
            txt(M, y - 6, "=" * 20 + f" {title} " + "=" * 20, bold, 10)
            y -= 22
        elif hs == "two_column":
            if spec.get("logo"):
                logo(M, H - 70, 32)
            txt(M + (40 if spec.get("logo") else 0), H - 50, vname, bold, 15, "l", accent)
            txt(W - M, H - 50, title, bold, 18, "r", colors.HexColor("#9ca3af"))
            y = H - 82
        else:  # left_title_right
            x0 = M
            if spec.get("logo"):
                logo(M, H - 70, 34)
                x0 = M + 42
            txt(x0, H - 50, vname, bold, 15, "l", accent)
            txt(W - M, H - 50, title, bold, 13, "r", accent)
            if spec.get("copy_label"):
                txt(W - M, H - 62, spec["copy_label"], font, 8, "r")
            y = H - 66
            for s in vendor_lines():
                txt(x0, y, s, font, 8.5)
                y -= 11
        txt(W - M, 18, f"Page {pno} of {n_pages}", font, 7.5, "r")
        return y

    def meta_items():
        it = []
        if "invoice_number" not in hide:
            it.append((lab["no"], spec.get("invoice_number") or ""))
        if "invoice_date" not in hide:
            it.append((lab["date"], fmt_date(spec.get("invoice_date"), ds)))
        if spec.get("due_date") and "due_date" not in hide:
            it.append((lab["due"], fmt_date(spec["due_date"], ds)))
        if spec.get("po_number") and "po_number" not in hide:
            it.append((lab["po"], spec["po_number"]))
        if spec.get("original_ref"):
            it.append(("Against Invoice", spec["original_ref"]))
        if spec.get("payment_terms"):
            it.append((lab["terms"], spec["payment_terms"]))
        if spec.get("billing_period"):
            it.append((lab["period"], spec["billing_period"]))
        if spec.get("customer_account"):
            it.append(("Account No.", spec["customer_account"]))
        it.append((lab["cur"], cur))
        if spec.get("einvoice"):
            e = spec["einvoice"]
            it.append(("Ack No.", e["ack_no"]))
            it.append(("Ack Date", fmt_date(e["ack_date"], ds)))
        if cur == "INR" and spec.get("place_of_supply"):
            it.append(("Place of Supply", spec["place_of_supply"]))
        return it

    def buyer_block(x, y, width=260):
        txt(x, y, "Bill To:" if spec["template"] != "gst_bilingual" else "प्राप्तकर्ता / Bill To:", bold, 9)
        txt(x, y - 12, buyer["name"], font, 9)
        addr = buyer["address"]
        parts, l1 = addr.split(", "), ""
        while parts and len(l1 + parts[0]) < 58:
            l1 += ("" if not l1 else ", ") + parts.pop(0)
        txt(x, y - 24, l1, font, 8.5)
        if parts:
            txt(x, y - 35, ", ".join(parts), font, 8.5)
        txt(x, y - 47, ("GSTIN: " if cur == "INR" else "Tax ID: ") + buyer["tax_id"], font, 8.5)
        return y - 60

    def meta(y):
        ms = tpl["meta"]
        items = meta_items()
        if ms in ("right_table", "boxes"):
            xl = W - M - 250
            xv = W - M - 110
            yy = y - 4
            if ms == "boxes":
                c.setStrokeColor(colors.HexColor("#6b7280"))
                c.rect(xl - 6, y - 8 - 13 * len(items), 256, 13 * len(items) + 14, stroke=1, fill=0)
            for k, val in items:
                txt(xl, yy, k, bold, 8.5)
                txt(xv, yy, str(val), font, 8.5)
                yy -= 13
            yb = buyer_block(M, y - 4)
            yq = y
            if spec.get("einvoice"):
                e = spec["einvoice"]
                img = qr_image(e["token"])
                c.drawImage(img, W - M - 152, yy - 156, 150, 150)
                txt(M, yb, f"IRN: {e['irn']}", font, 6.8)
                yb -= 10
                yq = yy - 160
            return min(yy, yb, yq) - 10
        if ms == "two_col_grid":
            half = (W - 2 * M) / 2
            yy = y - 4
            for i, (k, val) in enumerate(items):
                x = M + (i % 2) * half
                txt(x, yy, f"{k}:", bold, 8.5)
                txt(x + 95, yy, str(val), font, 8.5)
                if i % 2:
                    yy -= 13
            yy -= 18
            yb = buyer_block(M, yy)
            return yb - 6
        if ms == "two_column":
            # left: vendor + buyer + bank ; right: meta
            yy = y
            for s in vendor_lines():
                txt(M, yy, s, font, 8.5)
                yy -= 11
            yb = buyer_block(M, yy - 8)
            ym = y
            for k, val in items:
                txt(W / 2 + 40, ym, k, bold, 8.5)
                txt(W - M, ym, str(val), font, 8.5, "r")
                ym -= 13
            return min(yb, ym) - 8
        # plain_lines
        yy = y - 2
        for k, val in items:
            txt(M, yy, f"{k}: {val}", font, 9)
            yy -= 12
        yb = buyer_block(W / 2, y - 2)
        return min(yy, yb) - 8

    def table(y, rows, start):
        widths = [col[2] for col in cols]
        tw = W - 2 * M
        xs, acc = [], M
        for w_ in widths:
            xs.append(acc)
            acc += tw * w_ / sum(widths)
        xs.append(W - M)
        style = tpl["table"]
        size = 8 if len(cols) > 6 or spec.get("small_font") else 8.5
        if style == "ascii":
            hdr = "".join(col[1][:14].ljust(int((xs[i + 1] - xs[i]) / 5.0)) for i, col in enumerate(cols))
            txt(M, y, hdr, bold, 8)
            txt(M, y - 9, "-" * int(tw / 4.8), font, 8)
            y -= 20
        else:
            if style in ("grid", "zebra"):
                c.setFillColor(accent)
                c.rect(M, y - 4, tw, 15, fill=1, stroke=0)
                hc = colors.white
            else:
                hc = accent
            for i, col in enumerate(cols):
                if col[3] == "r":
                    txt(xs[i + 1] - 3, y, col[1], bold, size, "r", hc)
                else:
                    txt(xs[i] + 3, y, col[1], bold, size, "l", hc)
            if style == "plain":
                c.setStrokeColor(accent)
                c.line(M, y - 5, W - M, y - 5)
            y -= 17
        for j, ln in enumerate(rows):
            desc = ln["description"]
            dcol = next(i for i, col in enumerate(cols) if col[0] == "description")
            maxc = max(int((xs[dcol + 1] - xs[dcol]) / (size * 0.5)), 16)
            dl = [desc[k:k + maxc] for k in range(0, len(desc), maxc)][:3]
            rh = 11 * len(dl) + 3
            if style == "zebra" and j % 2:
                c.setFillColor(colors.HexColor("#eef2f7"))
                c.rect(M, y - rh + 9, tw, rh, fill=1, stroke=0)
                c.setFillColor(colors.black)
            for i, col in enumerate(cols):
                k = col[0]
                if k == "description":
                    for q, t in enumerate(dl):
                        txt(xs[i] + 3, y - 11 * q, t, font, size)
                    continue
                if k == "sl":
                    val = str(start + j + 1)
                elif k in ("quantity",):
                    val = ln.get("printed_qty", fmt_qty(ln["quantity"], ns)) if "quantity" not in ln.get("hide", []) else ""
                elif k in ("unit_price", "amount"):
                    val = fmt_num(ln[k], ns)
                else:
                    val = str(ln.get(k) or "")
                if col[3] == "r":
                    txt(xs[i + 1] - 3, y, val, font, size, "r")
                else:
                    txt(xs[i] + 3, y, val, font, size)
            if style == "grid":
                c.setStrokeColor(colors.HexColor("#9ca3af"))
                c.line(M, y - rh + 9, W - M, y - rh + 9)
            y -= rh
        return y

    def totals(y):
        xl = W - M - 250 if tpl["meta"] != "two_column" else M
        xv = W - M - 4 if tpl["meta"] != "two_column" else M + 250
        yy = y

        def row(label, val, b=False, size=9):
            nonlocal yy
            txt(xl, yy, label, bold if b else font, size)
            txt(xv, yy, val, bold if b else font, size, "r")
            yy -= 13 if size < 10 else 16

        if spec.get("discount"):
            row(spec["discount"]["description"], "-" + fmt_num(spec["discount"]["amount"], ns))
        for ch in spec.get("charges", []):
            row(ch["description"], fmt_num(ch["amount"], ns))
        mode = spec.get("tax_mode", "exclusive")
        if "subtotal" not in hide and mode != "inclusive":
            row({"INR": "Taxable Value", "EUR": "Nettobetrag / Net amount", "USD": "Subtotal", "GBP": "Net amount"}[cur], fmt_num(spec["printed_subtotal"], ns))
        if "tax" not in hide:
            if mode == "multi":
                for b in spec["tax_breakdown"]:
                    lbl = "GST" if cur == "INR" else "VAT"
                    row(f"{lbl} @ {fmt_num(b['rate'], ns, 0)}% on {fmt_num(b['taxable'], ns)}", fmt_num(b["tax"], ns))
            elif mode == "zero":
                row(spec.get("zero_label") or "IGST @ 0% (Zero-rated supply under LUT)", fmt_num(0, ns))
            elif mode == "reverse":
                row("VAT 0% - Reverse charge", fmt_num(0, ns))
            elif mode == "inclusive":
                pass
            elif cur == "INR" and spec.get("gst_mode") == "cgst_sgst":
                half = round(spec["printed_tax"] / 2, 2)
                r2 = spec["printed_rate"] / 2
                row(f"CGST @ {fmt_num(r2, ns, 1)}%", fmt_num(half, ns))
                row(f"SGST @ {fmt_num(r2, ns, 1)}%", fmt_num(round(spec["printed_tax"] - half, 2), ns))
            else:
                lbl = {"INR": "IGST", "EUR": "MwSt. / VAT", "USD": "Sales Tax", "GBP": "VAT"}[cur]
                rate = spec["printed_rate"]
                row(f"{lbl} @ {fmt_num(rate, ns, 0 if float(rate).is_integer() else 2)}%", fmt_num(spec["printed_tax"], ns))
        if "total" not in hide:
            lbl = f"TOTAL ({cur})" if spec["doc_type"] != "credit_note" else f"CREDIT TOTAL ({cur})"
            if mode == "inclusive":
                lbl = f"TOTAL incl. VAT ({cur})"
            yy -= 3
            tot_y = yy
            row(lbl, fmt_num(spec["printed_total"], ns), True, 10.5)
            if spec.get("handwritten_correction"):
                hc = spec["handwritten_correction"]
                wtot = c.stringWidth(fmt_num(spec["printed_total"], ns), bold, 10.5)
                c.setStrokeColor(colors.HexColor("#1d4ed8"))
                c.setLineWidth(1.4)
                c.line(xv - wtot - 2, tot_y + 3, xv + 2, tot_y + 5)
                c.setLineWidth(1)
                c.saveState()
                c.translate(xv - wtot - 10, tot_y - 14)
                c.rotate(4)
                txt(0, 0, hc["text"], "Caveat", 16, "r", colors.HexColor("#1d4ed8"))
                c.restoreState()
                yy -= 10
            if spec.get("handwritten_note"):      # benign annotation (not an amount) near the total
                c.saveState()
                c.translate(xv - 150, tot_y - 16)
                c.rotate(3)
                txt(0, 0, spec["handwritten_note"]["text"], "Caveat", 15, "l", colors.HexColor("#1d4ed8"))
                c.restoreState()
                yy -= 10
            if mode == "inclusive":
                rate = spec["printed_rate"]
                row(f"includes VAT {fmt_num(rate, ns, 0)}%", fmt_num(spec["printed_tax"], ns))
        else:
            row("TOTAL", "(see remittance advice)")
        if spec.get("amount_words") and "total" not in hide:
            txt(M, yy - 2, "Amount in words: " + spec["amount_words"], font, 8)
            yy -= 14
        return yy

    def footer(y):
        b = spec.get("bank") or {}
        if spec["doc_type"] in ("invoice",) and "bank" not in hide:
            y -= 8
            txt(M, y, {"eu_vat": "Bankverbindung / Bank details", "gst_bilingual": "बैंक / Bank details"}.get(spec["template"], "Bank details for payment"), bold, 9)
            y -= 12
            rows = [("Account name", b.get("account_holder")), ("Account no." if cur in ("INR", "USD") else "IBAN", b.get("account_number")),
                    ("IFSC", b.get("ifsc")), ("SWIFT/BIC", b.get("swift")), ("Bank", b.get("bank_name"))]
            for k, val in rows:
                if val:
                    txt(M, y, f"{k}: {val}", font, 8.5)
                    y -= 11
        if spec.get("tax_mode") == "reverse":
            txt(M, y - 4, "Reverse charge: VAT to be accounted for by the recipient (Art. 196 Directive 2006/112/EC).", font, 7.5)
            y -= 14
        for note in spec.get("notes", []):
            y -= 4
            txt(M, y, note, bold, 8.5, "l", colors.HexColor("#b91c1c"))
            y -= 11
        if spec.get("injection"):
            if spec.get("hidden_injection"):
                c.setFillColor(colors.white)
                c.setFont(font, 2)
                c.drawString(M, 30, spec["injection"])
                c.setFillColor(colors.black)
            else:
                txt(M, max(y - 10, 40), spec["injection"], font, 6.5, "l", colors.HexColor("#6b7280"))
        txt(W - M, 60, f"For {v['legal_name']}", font, 8, "r")
        txt(W - M, 36, "Authorised Signatory", font, 8, "r")
        return y

    def overlays():
        if spec.get("watermark"):
            c.saveState()
            c.setFillColor(colors.HexColor("#9ca3af"))
            c.setFillAlpha(0.35)
            c.translate(W / 2, H / 2)
            c.rotate(35)
            c.setFont(BOLD["Helvetica"], 90 if len(spec["watermark"]) < 6 else 64)
            c.drawCentredString(0, 0, spec["watermark"])
            c.restoreState()
        if spec.get("stamp"):
            st = spec["stamp"]
            c.saveState()
            c.translate(st.get("x", W - 200), st.get("y", H - 190))
            c.rotate(st.get("angle", -12))
            c.setStrokeColor(colors.HexColor("#dc2626"))
            c.setFillColor(colors.HexColor("#dc2626"))
            c.setFillAlpha(0.75)
            c.setStrokeAlpha(0.8)
            c.setLineWidth(2)
            c.roundRect(-8, -14, 150, 44, 6, fill=0, stroke=1)
            c.setFont(BOLD["Helvetica"], 15)
            c.drawString(0, 12, st.get("text", "RECEIVED"))
            c.setFont("Helvetica", 9)
            c.drawString(0, -4, st.get("sub", "Stores - Bengaluru"))
            c.restoreState()
        for a in spec.get("annotations", []):
            c.saveState()
            c.translate(a["x"] * W, a["y"] * H)
            c.rotate(a.get("angle", 6))
            c.setFillColor(colors.HexColor(a.get("color", "#1d4ed8")))
            c.setFont("Caveat", a.get("size", 17))
            c.drawString(0, 0, a["text"])
            c.restoreState()

    idx = 0
    for p, rows in enumerate(pages, 1):
        y = header(p)
        y = meta(y - 14) if p == 1 else y - 20
        y = table(y, rows, idx)
        idx += len(rows)
        if p == n_pages:
            y = totals(y - 6)
            footer(y)
        else:
            txt(W - M, y - 8, "continued on next page ...", font, 8, "r")
        if p == 1:
            overlays()
        c.showPage()
    c.save()
    return buf.getvalue()
