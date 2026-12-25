"""Strict Pydantic extraction schema (used with Instructor)."""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .normalize import parse_date

_STRICT = ConfigDict(extra="forbid")


class LineItem(BaseModel):
    model_config = _STRICT
    item_code: Optional[str] = Field(None, description="Item/SKU/part code exactly as printed; null if none")
    description: str = Field(..., description="Line description as printed (join wrapped lines)")
    quantity: float = Field(..., description="Quantity billed")
    unit_price: float = Field(..., description="Unit price before tax")
    amount: float = Field(..., description="Line amount as printed")
    quantity_printed: bool = Field(True, description="false if the quantity cell is empty/unreadable (then quantity=0)")


class ExtraCharge(BaseModel):
    model_config = _STRICT
    description: str = Field(..., description="e.g. freight, handling fee, packing charges")
    amount: float


class TaxRow(BaseModel):
    model_config = _STRICT
    rate: float = Field(..., description="percent")
    taxable: Optional[float] = None
    tax: float


class BankDetails(BaseModel):
    model_config = _STRICT
    account_holder: Optional[str] = None
    account_number: Optional[str] = Field(None, description="Account number or IBAN exactly as printed")
    ifsc: Optional[str] = Field(None, description="Indian IFSC code, if printed")
    swift: Optional[str] = Field(None, description="SWIFT/BIC, if printed")
    bank_name: Optional[str] = None


class FieldConfidence(BaseModel):
    model_config = _STRICT
    vendor_name: float = Field(..., ge=0, le=1)
    invoice_number: float = Field(..., ge=0, le=1)
    invoice_date: float = Field(..., ge=0, le=1)
    po_number: float = Field(..., ge=0, le=1)
    line_items: float = Field(..., ge=0, le=1)
    total: float = Field(..., ge=0, le=1)
    bank: float = Field(..., ge=0, le=1)


DOC_TYPES = ["invoice", "credit_note", "quotation", "purchase_order", "receipt", "statement", "other"]


class InvoiceExtraction(BaseModel):
    model_config = _STRICT
    document_type: str = Field("invoice", description="invoice | credit_note | quotation | purchase_order | receipt | statement | other")
    vendor_name: Optional[str] = Field(None, description="Supplier (seller) legal name, not the buyer")
    vendor_tax_id: Optional[str] = Field(None, description="Supplier GSTIN / VAT ID / EIN; null if not printed")
    vendor_address: Optional[str] = None
    invoice_number: Optional[str] = Field(None, description="Invoice number exactly as printed; null if absent")
    invoice_date: Optional[str] = Field(None, description="ISO YYYY-MM-DD")
    due_date: Optional[str] = Field(None, description="ISO YYYY-MM-DD; null if not printed")
    payment_terms: Optional[str] = Field(None, description="e.g. 'Net 30', '2/10 Net 30'")
    po_number: Optional[str] = Field(None, description="Buyer purchase-order reference; null if none printed")
    currency: Optional[str] = Field(None, description="ISO 4217 code e.g. INR, EUR, USD, GBP")
    billing_period: Optional[str] = Field(None, description="Service period if printed, e.g. 'Nov 2026'")
    line_items: list[LineItem] = Field(default_factory=list)
    extra_charges: list[ExtraCharge] = Field(default_factory=list, description="Charges outside line items (freight, handling) before tax")
    subtotal: Optional[float] = Field(None, description="Taxable value before tax (lines + extra charges)")
    tax_rate: Optional[float] = Field(None, description="Total tax rate in percent; CGST 9% + SGST 9% => 18")
    tax_amount: Optional[float] = Field(None, description="Total tax amount (sum of all tax components)")
    tax_breakdown: list[TaxRow] = Field(default_factory=list, description="One row per tax rate when several rates are printed")
    prices_include_tax: bool = Field(False, description="true if line prices/total are tax-inclusive ('incl. VAT')")
    discount: Optional[float] = Field(None, description="Discount deducted before tax, as a positive number")
    total: Optional[float] = Field(None, description="Grand total payable")
    amount_in_words: Optional[str] = Field(None, description="Total written in words, exactly as printed")
    original_invoice_ref: Optional[str] = Field(None, description="For credit notes: the invoice it is against")
    irn: Optional[str] = Field(None, description="GST e-invoice IRN (64 hex chars) if printed")
    bank: BankDetails = Field(default_factory=BankDetails)
    confidence: FieldConfidence

    @field_validator("invoice_date", "due_date")
    @classmethod
    def _iso(cls, v):
        if v in (None, ""):
            return None
        d = parse_date(v)
        if d is None:
            # impossible printed dates (e.g. 2026-02-31) are kept verbatim so the rules can flag them
            import re
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v).strip()):
                return str(v).strip()
            raise ValueError(f"date must be YYYY-MM-DD, got {v!r}")
        return d.isoformat()

    @field_validator("document_type")
    @classmethod
    def _doc(cls, v):
        v = (v or "invoice").strip().lower().replace(" ", "_").replace("tax_invoice", "invoice")
        return v if v in DOC_TYPES else "other"

    @field_validator("currency")
    @classmethod
    def _cur(cls, v):
        if v is None:
            return None
        v = v.strip().upper().replace("₹", "INR").replace("€", "EUR").replace("$", "USD").replace("£", "GBP")
        if v in ("RS", "RS.", "INR."):
            v = "INR"
        if len(v) != 3 or not v.isalpha():
            raise ValueError("currency must be an ISO-4217 code")
        return v


# Fields scored in evaluation and grounded against the page.
SCALAR_FIELDS = ["vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "due_date",
                 "po_number", "currency", "subtotal", "tax_rate", "tax_amount", "total"]
BANK_FIELDS = ["account_holder", "account_number", "ifsc", "swift", "bank_name"]
CRITICAL_FIELDS = ["vendor_name", "invoice_number", "total", "bank.account_number", "po_number"]


# Gemini's response_schema rejects additionalProperties=false; it enforces the schema server-side instead.
# These "wire" twins drop extra="forbid" for transport only; every result is re-validated with the strict models.
_WIRE = ConfigDict(extra="ignore")


class WLineItem(LineItem):
    model_config = _WIRE


class WExtraCharge(ExtraCharge):
    model_config = _WIRE


class WTaxRow(TaxRow):
    model_config = _WIRE


class WBankDetails(BankDetails):
    model_config = _WIRE


class WFieldConfidence(FieldConfidence):
    model_config = _WIRE


class WireInvoice(InvoiceExtraction):
    model_config = _WIRE
    line_items: list[WLineItem] = Field(default_factory=list)
    extra_charges: list[WExtraCharge] = Field(default_factory=list)
    tax_breakdown: list[WTaxRow] = Field(default_factory=list)
    bank: WBankDetails = Field(default_factory=WBankDetails)
    confidence: WFieldConfidence


# ---------------------------------------------------------------- cloud reader mode: page transcription by a vision model (in place of OCR)
class TranscriptLine(BaseModel):
    text: str
    box_2d: Optional[list[float]] = None     # [ymin, xmin, ymax, xmax] in 0-1000 page coordinates, if the model gives one


class PageTranscript(BaseModel):
    lines: list[TranscriptLine] = Field(default_factory=list)
    upside_down: bool = False
