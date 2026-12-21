"""Render synthetic invoices: 6 layouts (+ pagination), and scan/photo degradation."""
from __future__ import annotations

import io
import math
import random
from datetime import date

import cv2
import fitz
import numpy as np
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, letter
from reportlab.pdfgen import canvas

BUYER = {"name": "Aurora Precision Manufacturing Pvt Ltd", "address": "Plot 42, KIADB Industrial Area, Bengaluru 562114, Karnataka",
         "tax_id": "29AAPCA4821K1Z6", "email": "ap@aurora-precision.example"}


# ---------------- formatting ----------------
def fmt_num(x: float, style: str = "std", dec: int = 2) -> str:
    if style == "eu":
        s = f"{x:,.{dec}f}"
        return s.replace(",", "X").replace(".", ",").replace("X", ".")
    if style == "in":
        neg = x < 0
        x = abs(x)
        whole, frac = f"{x:.{dec}f}".split(".")
        if len(whole) > 3:
            head, tail = whole[:-3], whole[-3:]
            groups = []
            while len(head) > 2:
                groups.insert(0, head[-2:])
                head = head[:-2]
            if head:
                groups.insert(0, head)
            whole = ",".join(groups) + "," + tail
        return ("-" if neg else "") + whole + "." + frac
    return f"{x:,.{dec}f}"


def fmt_qty(q: float, style="std") -> str:
    return (str(int(q)) if float(q).is_integer() else fmt_num(q, style, 2))


def fmt_date(d: str | None, style: str) -> str:
    if not d:
        return ""
    dt = date.fromisoformat(d)
    return {"iso": dt.isoformat(), "dmy": dt.strftime("%d/%m/%Y"), "eu": dt.strftime("%d.%m.%Y"),
            "us": dt.strftime("%m/%d/%Y"), "long": dt.strftime("%d %b %Y")}[style]


ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def words_in(n: int) -> str:
    def two(n):
        return ONES[n] if n < 20 else TENS[n // 10] + ("" if n % 10 == 0 else "-" + ONES[n % 10])

    def three(n):
        h, r = divmod(n, 100)
        return ((ONES[h] + " hundred" + (" " if r else "")) if h else "") + (two(r) if r else "")
    if n == 0:
        return "zero"
    parts = []
    for div, name in ((10**7, "crore"), (10**5, "lakh"), (1000, "thousand")):
        q, n = divmod(n, div)
        if q:
            parts.append(three(q) + " " + name)
    if n:
        parts.append(three(n))
    return " ".join(parts)


# ---------------- layout definitions ----------------
LAYOUTS = {
    "classic": dict(title="TAX INVOICE", num="std", date="dmy", page=A4, grid=True, zebra=False, accent=colors.HexColor("#1f3a5f"),
                    labels=dict(no="Invoice No.", date="Invoice Date", due="Due Date", po="PO Reference", terms="Payment Terms", period="Billing Period"),
                    cols=["#", "Item Code", "Description", "Qty", "Unit Price", "Amount"], font="Helvetica"),
    "gst": dict(title="TAX INVOICE (GST)", num="in", date="dmy", page=A4, grid=True, zebra=False, accent=colors.black,
                labels=dict(no="Invoice #", date="Dated", due="Due On", po="Buyer's Order No.", terms="Mode/Terms of Payment", period="Service Period"),
                cols=["Sl", "Part No.", "Description of Goods / Services", "Qty", "Rate", "Taxable Value"], font="Times-Roman"),
    "modern": dict(title="Invoice", num="std", date="long", page=A4, grid=False, zebra=True, accent=colors.HexColor("#0f766e"),
                   labels=dict(no="Invoice number", date="Issue date", due="Payment due", po="Your PO", terms="Terms", period="Period"),
                   cols=["", "SKU", "Item", "Qty", "Price", "Total"], font="Helvetica"),
    "eu": dict(title="RECHNUNG / INVOICE", num="eu", date="eu", page=A4, grid=True, zebra=False, accent=colors.HexColor("#7a1f1f"),
               labels=dict(no="Rechnungs-Nr. / Invoice No.", date="Datum / Date", due="Fällig / Due", po="Bestellung / PO", terms="Zahlungsbed. / Terms", period="Zeitraum / Period"),
               cols=["Pos.", "Art.-Nr.", "Bezeichnung / Description", "Menge", "Einzelpreis", "Betrag"], font="Helvetica"),
    "us": dict(title="INVOICE", num="std", date="us", page=letter, grid=False, zebra=False, accent=colors.HexColor("#334155"),
               labels=dict(no="Invoice #", date="Date", due="Due Date", po="P.O. #", terms="Terms", period="Service Period"),
               cols=["", "Item", "Description", "Qty", "Rate", "Amount"], font="Courier"),
    "compact": dict(title="Bill of Supply / Invoice", num="std", date="iso", page=A4, grid=True, zebra=True, accent=colors.HexColor("#4b5563"),
                    labels=dict(no="Ref", date="Date", due="Pay by", po="Order ref", terms="Terms", period="Period"),
                    cols=["No", "Code", "Particulars", "Qty", "Rate", "Value"], font="Helvetica"),
}
CUR_SYM = {"INR": "INR", "EUR": "EUR", "USD": "USD", "GBP": "GBP"}


def render_pdf(spec: dict) -> bytes:
    L = LAYOUTS[spec["layout"]]
    hide = set(spec.get("hide", []))
    W, H = L["page"]
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=L["page"])
    c.setTitle(f"Invoice {spec.get('invoice_number') or ''}")
    font, bold = L["font"], {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold", "Courier": "Courier-Bold"}[L["font"]]
    ns = L["num"]
    v = spec["vendor"]
    cur = spec["currency"]
    M = 40
    rows_per_page_first, rows_per_page = (14, 26)
    lines = spec["lines"]
    pages = [lines[:rows_per_page_first]]
    rest = lines[rows_per_page_first:]
    while rest:
        pages.append(rest[:rows_per_page])
        rest = rest[rows_per_page:]
    n_pages = len(pages)

    def header(first: bool, pno: int):
        acc = L["accent"]
        if spec["layout"] == "modern":
            c.setFillColor(acc)
            c.rect(0, H - 70, W, 70, fill=1, stroke=0)
            c.setFillColor(colors.white)
            c.setFont(bold, 18)
            c.drawString(M, H - 42, v["legal_name"])
            c.setFont(font, 11)
            c.drawRightString(W - M, H - 42, L["title"])
            c.setFillColor(colors.black)
            y = H - 90
        else:
            c.setFillColor(acc)
            c.setFont(bold, 16)
            c.drawString(M, H - 50, v["legal_name"])
            c.setFont(bold, 13)
            c.drawRightString(W - M, H - 50, L["title"])
            c.setFillColor(colors.black)
            y = H - 66
        c.setFont(font, 9)
        c.drawString(M, y, v["address"])
        y -= 12
        if "tax_id" not in hide:
            c.drawString(M, y, ("GSTIN: " if cur == "INR" else ("EIN: " if cur == "USD" else "VAT ID: ")) + v["tax_id"])
            y -= 12
        c.drawString(M, y, f"Email: accounts@{spec.get('print_domain') or v['email_domain']}   Phone: {spec.get('print_phone') or v['phone']}")
        c.setFont(font, 8)
        c.drawRightString(W - M, 22, f"Page {pno} of {n_pages}")
        return y

    def meta_block(y0):
        lab = L["labels"]
        items = []
        if "invoice_number" not in hide:
            items.append((lab["no"], spec["invoice_number"]))
        items.append((lab["date"], fmt_date(spec["invoice_date"], L["date"])))
        if spec.get("due_date") and "due_date" not in hide:
            items.append((lab["due"], fmt_date(spec["due_date"], L["date"])))
        if spec.get("po_number") and "po_number" not in hide:
            items.append((lab["po"], spec["po_number"]))
        if spec.get("payment_terms"):
            items.append((lab["terms"], spec["payment_terms"]))
        if spec.get("billing_period"):
            items.append((lab["period"], spec["billing_period"]))
        items.append(("Currency", cur))
        x_l, x_v = W - M - 230, W - M - 95
        y = y0
        c.setFont(font, 9)
        for k, val in items:
            c.setFont(bold, 9)
            c.drawString(x_l, y, k)
            c.setFont(font, 9)
            c.drawString(x_v, y, str(val))
            y -= 13
        # bill to
        yb = y0
        c.setFont(bold, 9)
        c.drawString(M, yb, "Bill To:")
        c.setFont(font, 9)
        c.drawString(M, yb - 12, BUYER["name"])
        c.drawString(M, yb - 24, BUYER["address"][:58])
        c.drawString(M, yb - 36, "GSTIN: " + BUYER["tax_id"])
        return min(y, yb - 48) - 10

    def table(y, rows, start_idx):
        colx = [M, M + 28, M + 110, W - M - 190, W - M - 140, W - M - 70]
        right_cols = {3, 4, 5}
        c.setFillColor(L["accent"])
        c.rect(M, y - 4, W - 2 * M, 16, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont(bold, 8.5)
        for i, h in enumerate(L["cols"]):
            if i in right_cols:
                c.drawRightString(colx[i] + (48 if i < 5 else 68), y, h)
            else:
                c.drawString(colx[i] + 3, y, h)
        c.setFillColor(colors.black)
        y -= 18
        c.setFont(font, 8.5)
        for j, ln in enumerate(rows):
            desc = ln["description"]
            dl = [desc[:44]] + ([desc[44:88]] if len(desc) > 44 else [])
            rh = 13 * len(dl) + 3
            if L["zebra"] and j % 2 == 1:
                c.setFillColor(colors.HexColor("#f1f5f9"))
                c.rect(M, y - rh + 10, W - 2 * M, rh, fill=1, stroke=0)
                c.setFillColor(colors.black)
            code = ln.get("item_code") or ""
            vals = [str(start_idx + j + 1), code if spec["layout"] != "compact" else "", None,
                    fmt_qty(ln["quantity"], ns), fmt_num(ln["unit_price"], ns), fmt_num(ln["amount"], ns)]
            if spec["layout"] == "compact" and code:
                dl[-1] = dl[-1] + f" [{code}]"
            for i, val in enumerate(vals):
                if i == 2:
                    for k, t in enumerate(dl):
                        c.drawString(colx[2] + 3, y - 13 * k, t)
                elif i in right_cols:
                    c.drawRightString(colx[i] + (48 if i < 5 else 68), y, val)
                else:
                    c.drawString(colx[i] + 3, y, val)
            if L["grid"]:
                c.setStrokeColor(colors.HexColor("#9ca3af"))
                c.line(M, y - rh + 10, W - M, y - rh + 10)
            y -= rh
        return y

    def totals(y):
        x_l, x_v = W - M - 230, W - M - 2
        c.setFont(font, 9)
        for ch in spec.get("extra_charges", []):
            c.drawString(x_l, y, ch["description"])
            c.drawRightString(x_v, y, fmt_num(ch["amount"], ns))
            y -= 13
        if "subtotal" not in hide:
            c.drawString(x_l, y, "Taxable value" if cur == "INR" else "Subtotal / Net")
            c.drawRightString(x_v, y, fmt_num(spec["subtotal"], ns))
            y -= 13
        rate, tax = spec["tax_rate"], spec["tax_amount"]
        if "tax" not in hide:
            if cur == "INR" and spec.get("gst_split"):
                half = round(tax / 2, 2)
                c.drawString(x_l, y, f"CGST @ {fmt_num(rate / 2, ns, 1)}%")
                c.drawRightString(x_v, y, fmt_num(half, ns))
                y -= 13
                c.drawString(x_l, y, f"SGST @ {fmt_num(rate / 2, ns, 1)}%")
                c.drawRightString(x_v, y, fmt_num(round(tax - half, 2), ns))
                y -= 13
            else:
                label = "IGST" if cur == "INR" else ("Sales tax" if cur == "USD" else "VAT / MwSt.")
                c.drawString(x_l, y, f"{label} @ {fmt_num(rate, ns, 0 if float(rate).is_integer() else 1)}%")
                c.drawRightString(x_v, y, fmt_num(tax, ns))
                y -= 13
        if "total" not in hide:
            c.setFont(bold, 10.5)
            c.drawString(x_l, y - 3, f"TOTAL ({CUR_SYM[cur]})")
            c.drawRightString(x_v, y - 3, fmt_num(spec["total"], ns))
            y -= 18
            if cur == "INR" and spec["layout"] in ("gst", "classic"):
                c.setFont(font, 8)
                c.drawString(M, y, "Amount in words: INR " + words_in(int(spec["total"])).title() + " Only")
                y -= 12
        else:
            c.setFont(font, 8)
            c.drawString(x_l, y, "TOTAL: (see remittance advice)")
            y -= 14
        return y

    def bank_block(y):
        b = spec["bank"]
        y -= 10
        c.setFont(bold, 9)
        c.drawString(M, y, "Bank details for payment" if spec["layout"] != "eu" else "Bankverbindung / Bank details")
        c.setFont(font, 9)
        y -= 12
        rows = [("Account name", b.get("account_holder")), ("Account no." if cur in ("INR", "USD") else "IBAN", b.get("account_number")),
                ("IFSC", b.get("ifsc")), ("SWIFT/BIC", b.get("swift")), ("Bank", b.get("bank_name"))]
        for k, val in rows:
            if val and k.lower().split()[0] not in hide:
                c.drawString(M, y, f"{k}: {val}")
                y -= 12
        if spec.get("note"):
            c.setFont(bold, 9)
            c.setFillColor(colors.HexColor("#b91c1c"))
            for t in spec["note"].split("\n"):
                y -= 4
                c.drawString(M, y, t)
                y -= 12
            c.setFillColor(colors.black)
        return y

    idx = 0
    for p, rows in enumerate(pages, 1):
        y = header(p == 1, p)
        y = meta_block(y - 22) if p == 1 else y - 24
        y = table(y, rows, idx)
        idx += len(rows)
        if p == n_pages:
            y = totals(y - 8)
            bank_block(y)
        else:
            c.setFont(font, 8)
            c.drawRightString(W - M, y - 10, "continued on next page ...")
        c.showPage()
    c.save()
    return buf.getvalue()


# ---------------- scan / photo degradation ----------------
def pdf_to_images(pdf: bytes, dpi: int = 150) -> list[np.ndarray]:
    doc = fitz.open(stream=pdf, filetype="pdf")
    out = []
    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.h, pix.w, pix.n)
        out.append(cv2.cvtColor(img, cv2.COLOR_RGB2BGR) if pix.n == 3 else img[:, :, :3].copy())
    return out


def degrade(img: np.ndarray, rng: random.Random, skew: float = 0.0, rotate90: int = 0, blur: float = 0.0,
            noise: float = 6.0, jpeg: int = 70, shadow: bool = False) -> np.ndarray:
    h, w = img.shape[:2]
    if skew:
        M = cv2.getRotationMatrix2D((w / 2, h / 2), skew, 1.0)
        img = cv2.warpAffine(img, M, (w, h), borderValue=(245, 245, 245))
    if shadow:
        grad = np.tile(np.linspace(0.72, 1.0, w)[None, :, None], (h, 1, 3))
        img = (img.astype(np.float32) * grad).clip(0, 255).astype(np.uint8)
    if blur:
        k = int(blur) * 2 + 1
        img = cv2.GaussianBlur(img, (k, k), blur)
    if noise:
        nrng = np.random.default_rng(rng.randint(0, 10**6))
        img = (img.astype(np.int16) + nrng.normal(0, noise, img.shape).astype(np.int16)).clip(0, 255).astype(np.uint8)
    for _ in range(rotate90 % 4):
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, jpeg])
    return cv2.imdecode(enc, cv2.IMREAD_COLOR)


def images_to_pdf(imgs: list[np.ndarray]) -> bytes:
    doc = fitz.open()
    for img in imgs:
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        im = fitz.open(stream=enc.tobytes(), filetype="jpg")
        rect = im[0].rect
        pdfbytes = im.convert_to_pdf()
        imgpdf = fitz.open("pdf", pdfbytes)
        page = doc.new_page(width=rect.width, height=rect.height)
        page.show_pdf_page(rect, imgpdf, 0)
    return doc.tobytes()
