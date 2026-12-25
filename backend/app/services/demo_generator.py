from __future__ import annotations

import csv
import io
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
import openpyxl
import xlwt
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas


@dataclass
class SyntheticInvoiceSpec:
    invoice_number: Optional[str]
    invoice_date: Optional[str]
    supplier_name: Optional[str]
    customer_name: Optional[str]
    currency: Optional[str]
    line_items: List[Dict[str, Any]]
    subtotal: Optional[float]
    tax: Optional[float]
    total: Optional[float]


def render_invoice_pdf_bytes(spec: SyntheticInvoiceSpec, extra_pages: int = 0) -> bytes:
    """Render a clean digital invoice PDF (with optional extra continuation pages up to 1000+ pages)."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    width, height = letter

    _draw_pdf_invoice_page(c, spec, width, height, page_label="Page 1")
    c.showPage()

    for p in range(2, extra_pages + 2):
        c.setFont("Helvetica-Bold", 13)
        c.drawString(50, height - 55, f"{spec.supplier_name or 'Enterprise Billing'} - Detailed Statement Appendix")
        c.setFont("Helvetica", 10)
        c.drawString(
            50,
            height - 75,
            f"Reference Invoice: {spec.invoice_number or 'N/A'}   |   Appendix Page {p} of {extra_pages + 1}",
        )
        y = height - 110
        for row_i in range(1, 16):
            c.drawString(
                50,
                y,
                f"Shift Log #{(p - 2) * 15 + row_i:04d}  |  Home Health Aide Service Verification  |  Verified OK",
            )
            y -= 20
        c.showPage()

    c.save()
    return buf.getvalue()


def _draw_pdf_invoice_page(
    c: canvas.Canvas,
    spec: SyntheticInvoiceSpec,
    width: float,
    height: float,
    page_label: str = "Page 1",
) -> None:
    c.setFillColor(colors.HexColor("#1e293b"))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(50, height - 55, "INVOICE")

    c.setFont("Helvetica", 10)
    y = height - 85
    if spec.supplier_name:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(50, y, f"Supplier: {spec.supplier_name}")
        y -= 18
    if spec.customer_name:
        c.setFont("Helvetica", 10)
        c.drawString(50, y, f"Bill To: {spec.customer_name}")
        y -= 18

    ry = height - 85
    c.setFont("Helvetica", 10)
    if spec.invoice_number:
        c.drawString(360, ry, f"Invoice Number: {spec.invoice_number}")
        ry -= 18
    if spec.invoice_date:
        c.drawString(360, ry, f"Invoice Date: {spec.invoice_date}")
        ry -= 18
    if spec.currency:
        c.drawString(360, ry, f"Currency: {spec.currency}")
        ry -= 18

    table_y = min(y, ry) - 25
    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.line(50, table_y + 14, width - 50, table_y + 14)

    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, table_y, "Description")
    c.drawString(330, table_y, "Qty")
    c.drawString(405, table_y, "Unit Price")
    c.drawString(495, table_y, "Amount")
    c.line(50, table_y - 6, width - 50, table_y - 6)

    sym = "$" if spec.currency == "USD" else (f"{spec.currency} " if spec.currency else "")
    c.setFont("Helvetica", 10)
    row_y = table_y - 24
    for li in spec.line_items:
        c.drawString(50, row_y, str(li.get("description", "")))
        if li.get("quantity") is not None:
            c.drawString(330, row_y, f"{li['quantity']}")
        if li.get("unit_price") is not None:
            c.drawString(405, row_y, f"{sym}{li['unit_price']:.2f}")
        if li.get("amount") is not None:
            c.drawString(495, row_y, f"{sym}{li['amount']:.2f}")
        row_y -= 20

    c.line(340, row_y - 4, width - 50, row_y - 4)
    tot_y = row_y - 24
    if spec.subtotal is not None:
        c.drawString(370, tot_y, "Subtotal:")
        c.drawString(495, tot_y, f"{sym}{spec.subtotal:.2f}")
        tot_y -= 18
    if spec.tax is not None:
        c.drawString(370, tot_y, "Tax:")
        c.drawString(495, tot_y, f"{sym}{spec.tax:.2f}")
        tot_y -= 18
    if spec.total is not None:
        c.setFont("Helvetica-Bold", 11)
        c.drawString(370, tot_y, "Total:")
        c.drawString(495, tot_y, f"{sym}{spec.total:.2f}")


def render_scanned_invoice_image_bytes(
    spec: SyntheticInvoiceSpec,
    fmt: str = "PNG",
    degrade: bool = False,
    skew_angle: float = 0.0,
    multi_frame_tiff: bool = False,
) -> bytes:
    """
    Render a rasterized invoice scan (PNG, JPEG, or multi-page TIFF).
    Optionally simulates real-world poor scan quality (low contrast, Gaussian noise, slight blur & tilt).
    """
    img = _build_pil_invoice_canvas(spec)

    if skew_angle != 0.0:
        img = img.rotate(skew_angle, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=(247, 246, 242))

    if degrade:
        arr = np.array(img).astype(np.float32)
        # Compress contrast + add paper grain noise + mild blur
        arr = arr * 0.72 + 52.0
        rng = np.random.default_rng(123)
        noise = rng.normal(0, 9.5, arr.shape)
        arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
        arr = cv2.GaussianBlur(arr, (3, 3), 0.65)
        img = Image.fromarray(arr)

    buf = io.BytesIO()
    upper_fmt = fmt.upper()
    if upper_fmt in ("JPG", "JPEG"):
        img.convert("RGB").save(buf, format="JPEG", quality=72 if degrade else 92)
    elif upper_fmt == "TIFF":
        if multi_frame_tiff:
            page2 = Image.new("RGB", (1200, 900), (250, 250, 248))
            d2 = ImageDraw.Draw(page2)
            font = _load_clean_font(24)
            d2.text((70, 80), f"Attachment Frame 2 for Invoice {spec.invoice_number or ''}", fill=(30, 30, 30), font=font)
            d2.text((70, 140), "Caregiver Timesheet Sign-Off: Approved by Clinical Supervisor", fill=(50, 50, 50), font=font)
            img.save(buf, format="TIFF", save_all=True, append_images=[page2])
        else:
            img.save(buf, format="TIFF")
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _load_clean_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in (
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ):
        try:
            return ImageFont.truetype(candidate, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def _build_pil_invoice_canvas(spec: SyntheticInvoiceSpec) -> Image.Image:
    img = Image.new("RGB", (1300, 1050), (252, 252, 250))
    draw = ImageDraw.Draw(img)
    f_title = _load_clean_font(38)
    f_bold = _load_clean_font(25)
    f_reg = _load_clean_font(23)

    draw.text((70, 55), "INVOICE", fill=(20, 28, 45), font=f_title)

    y = 130
    if spec.supplier_name:
        draw.text((70, y), f"Supplier: {spec.supplier_name}", fill=(25, 25, 25), font=f_bold)
        y += 42
    if spec.customer_name:
        draw.text((70, y), f"Bill To: {spec.customer_name}", fill=(40, 40, 40), font=f_reg)
        y += 42
    if spec.invoice_number:
        draw.text((70, y), f"Invoice Number: {spec.invoice_number}", fill=(25, 25, 25), font=f_reg)
        y += 38
    if spec.invoice_date:
        draw.text((70, y), f"Invoice Date: {spec.invoice_date}", fill=(25, 25, 25), font=f_reg)
        y += 38
    if spec.currency:
        draw.text((70, y), f"Currency: {spec.currency}", fill=(25, 25, 25), font=f_reg)
        y += 38

    ty = max(y + 30, 380)
    draw.line((70, ty - 10, 1220, ty - 10), fill=(150, 150, 150), width=2)
    draw.text((70, ty), "Description", fill=(15, 23, 42), font=f_bold)
    draw.text((720, ty), "Qty", fill=(15, 23, 42), font=f_bold)
    draw.text((870, ty), "Unit Price", fill=(15, 23, 42), font=f_bold)
    draw.text((1065, ty), "Amount", fill=(15, 23, 42), font=f_bold)
    draw.line((70, ty + 38, 1220, ty + 38), fill=(150, 150, 150), width=2)

    sym = "$" if spec.currency == "USD" else ""
    ry = ty + 58
    for li in spec.line_items:
        draw.text((70, ry), str(li.get("description", "")), fill=(35, 35, 35), font=f_reg)
        if li.get("quantity") is not None:
            draw.text((720, ry), str(li["quantity"]), fill=(35, 35, 35), font=f_reg)
        if li.get("unit_price") is not None:
            draw.text((870, ry), f"{sym}{li['unit_price']:.2f}", fill=(35, 35, 35), font=f_reg)
        if li.get("amount") is not None:
            draw.text((1065, ry), f"{sym}{li['amount']:.2f}", fill=(35, 35, 35), font=f_reg)
        ry += 44

    draw.line((740, ry + 8, 1220, ry + 8), fill=(160, 160, 160), width=2)
    ry += 26
    if spec.subtotal is not None:
        draw.text((830, ry), "Subtotal:", fill=(30, 30, 30), font=f_reg)
        draw.text((1065, ry), f"{sym}{spec.subtotal:.2f}", fill=(30, 30, 30), font=f_reg)
        ry += 40
    if spec.tax is not None:
        draw.text((830, ry), "Tax:", fill=(30, 30, 30), font=f_reg)
        draw.text((1065, ry), f"{sym}{spec.tax:.2f}", fill=(30, 30, 30), font=f_reg)
        ry += 40
    if spec.total is not None:
        draw.text((830, ry), "Total:", fill=(15, 23, 42), font=f_bold)
        draw.text((1065, ry), f"{sym}{spec.total:.2f}", fill=(15, 23, 42), font=f_bold)

    return img


def render_multisheet_xlsx_bytes(sheets_records: Dict[str, List[Dict[str, Any]]]) -> bytes:
    wb = openpyxl.Workbook()
    first = True
    headers = [
        "Invoice Number",
        "Invoice Date",
        "Supplier Name",
        "Customer Name",
        "Description",
        "Quantity",
        "Unit Price",
        "Subtotal",
        "Tax",
        "Total",
        "Currency",
    ]
    for sheet_title, rows in sheets_records.items():
        if first:
            ws = wb.active
            ws.title = sheet_title
            first = False
        else:
            ws = wb.create_sheet(title=sheet_title)
        ws.append(headers)
        for r in rows:
            ws.append(
                [
                    r.get("invoice_number", ""),
                    r.get("invoice_date", ""),
                    r.get("supplier_name", ""),
                    r.get("customer_name", ""),
                    r.get("description", ""),
                    r.get("quantity", ""),
                    r.get("unit_price", ""),
                    r.get("subtotal", ""),
                    r.get("tax", ""),
                    r.get("total", ""),
                    r.get("currency", "USD"),
                ]
            )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_legacy_xls_bytes(rows: List[Dict[str, Any]], sheet_name: str = "Q4_Invoices") -> bytes:
    wb = xlwt.Workbook()
    ws = wb.add_sheet(sheet_name)
    headers = [
        "Invoice Number",
        "Invoice Date",
        "Supplier Name",
        "Customer Name",
        "Description",
        "Subtotal",
        "Tax",
        "Total",
        "Currency",
    ]
    for c_idx, h in enumerate(headers):
        ws.write(0, c_idx, h)
    for r_idx, r in enumerate(rows, start=1):
        vals = [
            r.get("invoice_number", ""),
            r.get("invoice_date", ""),
            r.get("supplier_name", ""),
            r.get("customer_name", ""),
            r.get("description", ""),
            r.get("subtotal", ""),
            r.get("tax", ""),
            r.get("total", ""),
            r.get("currency", "USD"),
        ]
        for c_idx, val in enumerate(vals):
            ws.write(r_idx, c_idx, val)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def render_csv_bytes(rows: List[Dict[str, Any]]) -> bytes:
    sio = io.StringIO()
    headers = [
        "Invoice Number",
        "Invoice Date",
        "Supplier Name",
        "Customer Name",
        "Description",
        "Quantity",
        "Unit Price",
        "Subtotal",
        "Tax",
        "Total",
        "Currency",
    ]
    writer = csv.DictWriter(sio, fieldnames=headers)
    writer.writeheader()
    for r in rows:
        writer.writerow(
            {
                "Invoice Number": r.get("invoice_number", ""),
                "Invoice Date": r.get("invoice_date", ""),
                "Supplier Name": r.get("supplier_name", ""),
                "Customer Name": r.get("customer_name", ""),
                "Description": r.get("description", ""),
                "Quantity": r.get("quantity", ""),
                "Unit Price": r.get("unit_price", ""),
                "Subtotal": r.get("subtotal", ""),
                "Tax": r.get("tax", ""),
                "Total": r.get("total", ""),
                "Currency": r.get("currency", "USD"),
            }
        )
    return sio.getvalue().encode("utf-8")


def generate_demo_pack_files() -> List[Tuple[str, str, bytes]]:
    """
    Returns [(filename, mime_type, content_bytes), ...] demonstrating every assessment capability:
    1. Clean Digital Healthcare Invoice PDF (INV-CG-2026-101)
    2. Degraded/Tilted Scanned OCR Image PNG (INV-CG-2026-102)
    3. Multi-Sheet Excel Master Ledger XLSX (reconciles INV-CG-2026-101 as MATCHED and flags INV-CG-2026-102 with a PDF-to-Excel cross-verification discrepancy!)
    4. Arithmetic Calculation Mismatch PDF (INV-CG-2026-103 — subtotal + tax != total, auto-flagged for Manual Review!)
    5. Missing Fields Partial Receipt JPG (no invoice_number/customer — verifies zero hallucination!)
    """
    spec1 = SyntheticInvoiceSpec(
        invoice_number="INV-CG-2026-101",
        invoice_date="2026-12-15",
        supplier_name="MedEquip Clinical Supplies LLC",
        customer_name="Cottage Home Care Operations",
        currency="USD",
        line_items=[
            {"description": "Home Health Aide Vital Sign Monitors", "quantity": 10, "unit_price": 85.00, "amount": 850.00},
            {"description": "Sterile Home Care Wound Dressing Kits", "quantity": 20, "unit_price": 22.50, "amount": 450.00},
        ],
        subtotal=1300.00,
        tax=104.00,
        total=1404.00,
    )

    spec2 = SyntheticInvoiceSpec(
        invoice_number="INV-CG-2026-102",
        invoice_date="2026-12-18",
        supplier_name="CloudScale Healthcare SaaS Inc",
        customer_name="Care Guide Back-Office Division",
        currency="USD",
        line_items=[
            {"description": "HIPAA Cloud EHR Scheduling Portal Seats", "quantity": 25, "unit_price": 32.00, "amount": 800.00},
            {"description": "Automated Shift Dispatch SMS Add-on", "quantity": 1, "unit_price": 150.00, "amount": 150.00},
        ],
        subtotal=950.00,
        tax=76.00,
        total=1026.00,
    )

    # Ledger has INV-CG-2026-101 matching ($1404.00) and INV-CG-2026-102 with a $50 ledger discrepancy ($1076.00 vs $1026.00)!
    xlsx_bytes = render_multisheet_xlsx_bytes(
        {
            "December_Healthcare_Ledger": [
                {
                    "invoice_number": "INV-CG-2026-101",
                    "invoice_date": "2026-12-15",
                    "supplier_name": "MedEquip Clinical Supplies LLC",
                    "customer_name": "Cottage Home Care Operations",
                    "description": "Clinical Monitors & Dressing Kits",
                    "quantity": 30,
                    "unit_price": 43.33,
                    "subtotal": 1300.00,
                    "tax": 104.00,
                    "total": 1404.00,
                    "currency": "USD",
                },
                {
                    "invoice_number": "INV-CG-2026-102",
                    "invoice_date": "2026-12-18",
                    "supplier_name": "CloudScale Healthcare SaaS Inc",
                    "customer_name": "Care Guide Back-Office Division",
                    "description": "HIPAA EHR Portal & SMS Dispatch",
                    "quantity": 26,
                    "unit_price": 36.54,
                    "subtotal": 950.00,
                    "tax": 126.00,
                    "total": 1076.00,
                    "currency": "USD",
                },
            ],
            "Facility_Maintenance": [
                {
                    "invoice_number": "INV-CG-2026-205",
                    "invoice_date": "2026-12-19",
                    "supplier_name": "New Millennium Property Services",
                    "customer_name": "Exclusive Home Rental Management",
                    "description": "HVAC Preventive Maintenance",
                    "quantity": 4,
                    "unit_price": 175.00,
                    "subtotal": 700.00,
                    "tax": 56.00,
                    "total": 756.00,
                    "currency": "USD",
                }
            ],
        }
    )

    # Deliberate math error: 600 + 48 = 648, but invoice prints 698.00!
    spec3_math_err = SyntheticInvoiceSpec(
        invoice_number="INV-CG-2026-103",
        invoice_date="2026-12-20",
        supplier_name="Metro Office Logistics Ltd",
        customer_name="Brooklyn Vocational HHA Institute",
        currency="USD",
        line_items=[
            {"description": "Training Classroom Ergonomic Chairs", "quantity": 6, "unit_price": 100.00, "amount": 600.00},
        ],
        subtotal=600.00,
        tax=48.00,
        total=698.00,
    )

    # Partial receipt missing invoice_number and customer_name (tests zero-hallucination + manual review flag)
    spec4_partial = SyntheticInvoiceSpec(
        invoice_number=None,
        invoice_date="2026-12-21",
        supplier_name="Express Courier Dispatch",
        customer_name=None,
        currency="USD",
        line_items=[
            {"description": "Overnight Medical Document Courier", "quantity": 3, "unit_price": 28.00, "amount": 84.00},
        ],
        subtotal=84.00,
        tax=0.00,
        total=84.00,
    )

    return [
        ("01_clinical_supplies_digital.pdf", "application/pdf", render_invoice_pdf_bytes(spec1)),
        (
            "02_cloudscale_saas_scanned_noisy.png",
            "image/png",
            render_scanned_invoice_image_bytes(spec2, fmt="PNG", degrade=True, skew_angle=1.4),
        ),
        (
            "03_december_master_ledger_multisheet.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            xlsx_bytes,
        ),
        ("04_office_logistics_math_mismatch.pdf", "application/pdf", render_invoice_pdf_bytes(spec3_math_err)),
        (
            "05_partial_courier_receipt_scan.jpg",
            "image/jpeg",
            render_scanned_invoice_image_bytes(spec4_partial, fmt="JPG", degrade=False),
        ),
    ]
