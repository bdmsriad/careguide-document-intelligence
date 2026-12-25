from __future__ import annotations

import csv
import io
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import pymupdf as fitz
import numpy as np
import pandas as pd
from PIL import Image, ImageOps, UnidentifiedImageError

ProgressCallback = Optional[Callable[[int, int, str], None]]

SUPPORTED_EXTENSIONS = {
    ".pdf": "pdf",
    ".jpg": "jpg",
    ".jpeg": "jpg",
    ".png": "png",
    ".tif": "tiff",
    ".tiff": "tiff",
    ".xlsx": "xlsx",
    ".xls": "xls",
    ".csv": "csv",
}


class DocumentProcessingError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class TextChunkData:
    chunk_index: int
    page_or_sheet: str
    text: str


@dataclass
class ProcessedDocumentResult:
    file_type: str
    extraction_mode: str
    page_count: int
    raw_text: str
    chunks: List[TextChunkData] = field(default_factory=list)
    ocr_confidence: Optional[float] = None
    image_quality_score: Optional[float] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    spreadsheet_records: List[Dict[str, Any]] = field(default_factory=list)


_OCR_ENGINE = None


def get_ocr_engine():
    """Lazy singleton initializer for RapidOCR (ONNX Runtime CPU)."""
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def detect_file_type(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise DocumentProcessingError(
            "UNSUPPORTED_FORMAT",
            f"Unsupported file extension '{ext or '(none)'}'. Supported: PDF, JPG, PNG, TIFF, XLSX, XLS, CSV.",
        )
    return SUPPORTED_EXTENSIONS[ext]


def assess_and_enhance_image(pil_img: Image.Image) -> Tuple[np.ndarray, np.ndarray, float]:
    """
    Compute an objective image quality score [0..1] and produce an enhanced BGR numpy array
    for OCR (upscaling small scans, denoising, CLAHE adaptive contrast, sharpening, and deskewing).
    Returns: (raw_rgb_np, enhanced_rgb_np, quality_score)
    """
    pil_img = ImageOps.exif_transpose(pil_img)
    if pil_img.mode not in ("RGB", "L"):
        if "A" in pil_img.mode:
            bg = Image.new("RGB", pil_img.size, (255, 255, 255))
            rgba = pil_img.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            pil_img = bg
        else:
            pil_img = pil_img.convert("RGB")
    elif pil_img.mode == "L":
        pil_img = pil_img.convert("RGB")

    raw_np = np.array(pil_img)
    h, w = raw_np.shape[:2]
    if h < 16 or w < 16:
        raise DocumentProcessingError("CORRUPTED_FILE", f"Image dimensions too small ({w}x{h}) to contain valid text.")

    gray = cv2.cvtColor(raw_np, cv2.COLOR_RGB2GRAY)

    # Sharpness via Laplacian variance, contrast via std dev, resolution adequacy
    lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_std = float(gray.std())
    sharp_score = min(1.0, math.log1p(max(0.0, lap_var)) / math.log1p(450.0))
    contrast_score = min(1.0, contrast_std / 62.0)
    res_score = min(1.0, max(w, h) / 1200.0)
    quality_score = round(max(0.05, min(1.0, 0.45 * sharp_score + 0.35 * contrast_score + 0.20 * res_score)), 3)

    work_gray = gray.copy()

    # Upscale low-resolution scans so small invoice digits become crisp
    max_dim = max(w, h)
    if max_dim < 1300:
        scale = min(2.5, 1500.0 / max_dim)
        work_gray = cv2.resize(work_gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    # Mild edge-preserving denoise when noisy or low quality
    if quality_score < 0.72:
        work_gray = cv2.fastNlMeansDenoising(work_gray, None, h=9, templateWindowSize=7, searchWindowSize=21)

    # Deskew tilted scans (> 0.7 degrees and < 25 degrees)
    work_gray = _deskew_grayscale(work_gray)

    # Adaptive local contrast enhancement (CLAHE) + light unsharp mask
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced_gray = clahe.apply(work_gray)
    blurred = cv2.GaussianBlur(enhanced_gray, (0, 0), 1.2)
    sharpened = cv2.addWeighted(enhanced_gray, 1.45, blurred, -0.45, 0)

    enhanced_rgb = cv2.cvtColor(sharpened, cv2.COLOR_GRAY2RGB)
    return raw_np, enhanced_rgb, quality_score


def _deskew_grayscale(gray: np.ndarray) -> np.ndarray:
    """Estimate text skew angle using morphological horizontal text-line projection and deskew cleanly."""
    try:
        inv = cv2.bitwise_not(gray)
        _, thresh = cv2.threshold(inv, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        # Connect characters horizontally into text lines
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 3))
        dilated = cv2.dilate(thresh, kernel, iterations=1)
        contours, _ = cv2.findContours(dilated, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        angles: List[float] = []
        for cnt in contours:
            x, y, cw, ch = cv2.boundingRect(cnt)
            if cw < 60 or cw < ch * 2.2:
                continue
            rect = cv2.minAreaRect(cnt)
            angle = rect[-1]
            rw, rh = rect[1]
            if rw < rh:
                angle = angle + 90.0
            if -25.0 <= angle <= 25.0:
                angles.append(angle)
        if len(angles) < 3:
            return gray
        median_angle = float(np.median(angles))
        if abs(median_angle) < 0.7:
            return gray
        h, w = gray.shape[:2]
        center = (w // 2, h // 2)
        rot_mat = cv2.getRotationMatrix2D(center, median_angle, 1.0)
        return cv2.warpAffine(gray, rot_mat, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    except Exception:
        return gray


def _format_ocr_boxes_into_rows(ocr_result: Optional[List[Any]]) -> Tuple[str, float]:
    """
    Reconstruct visual reading lines & invoice table columns from RapidOCR bounding boxes.
    Boxes sharing vertical Y-overlap are grouped onto the same horizontal line separated by ' | '.
    """
    if not ocr_result:
        return "", 0.0

    items = []
    confidences: List[float] = []
    for entry in ocr_result:
        if not entry or len(entry) < 3:
            continue
        box, text, conf = entry[0], str(entry[1]).strip(), float(entry[2])
        if not text:
            continue
        xs = [pt[0] for pt in box]
        ys = [pt[1] for pt in box]
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        y_center = (y_min + y_max) / 2.0
        height = max(4.0, y_max - y_min)
        items.append((y_center, x_min, x_max, height, text))
        confidences.append(conf)

    if not items:
        return "", 0.0

    items.sort(key=lambda t: (t[0], t[1]))
    rows: List[List[Tuple[float, float, float, float, str]]] = []
    for item in items:
        y_c, x_min, x_max, h, txt = item
        placed = False
        if rows:
            last_row = rows[-1]
            avg_y = sum(r[0] for r in last_row) / len(last_row)
            avg_h = sum(r[3] for r in last_row) / len(last_row)
            if abs(y_c - avg_y) <= max(avg_h, h) * 0.58:
                last_row.append(item)
                placed = True
        if not placed:
            rows.append([item])

    formatted_lines: List[str] = []
    for row in rows:
        row.sort(key=lambda t: t[1])
        parts: List[str] = []
        prev_x_max: Optional[float] = None
        for _, x_min, x_max, h, txt in row:
            if prev_x_max is not None and (x_min - prev_x_max) > h * 1.4:
                parts.append(f" | {txt}")
            elif prev_x_max is not None:
                parts.append(f" {txt}")
            else:
                parts.append(txt)
            prev_x_max = x_max
        formatted_lines.append("".join(parts).strip())

    avg_conf = round(sum(confidences) / len(confidences), 4) if confidences else 0.0
    return "\n".join(formatted_lines), avg_conf


def _classify_region_tag(text: str) -> str:
    low = text.lower()
    if re.search(r"\b(?:inv[\-_# ]|invoice\s*(?:no|number|#)|rcp[\-_])\b", low) or re.search(r"\bINV-[A-Z0-9\-]+\b", text):
        return "INVOICE_ID"
    if re.search(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}/\d{4}|date)\b", low):
        return "DATE"
    if re.search(r"(?:total|subtotal|tax|amount|[$€£৳]\s*\d|\b\d[\d,]*\.\d{2}\b)", low):
        return "TOTAL_MONEY"
    return "TEXT"


def _normalize_ocr_boxes(ocr_result: Optional[List[Any]], width: int, height: int) -> List[Dict[str, Any]]:
    if not ocr_result or width <= 0 or height <= 0:
        return []
    boxes: List[Dict[str, Any]] = []
    for entry in ocr_result[:160]:
        if not entry or len(entry) < 3:
            continue
        pts, txt, conf = entry[0], str(entry[1]).strip(), float(entry[2])
        if not txt:
            continue
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        x0, x1 = max(0.0, min(xs)), min(float(width), max(xs))
        y0, y1 = max(0.0, min(ys)), min(float(height), max(ys))
        boxes.append(
            {
                "x_pct": round((x0 / width) * 100.0, 2),
                "y_pct": round((y0 / height) * 100.0, 2),
                "w_pct": round(max(0.8, ((x1 - x0) / width) * 100.0), 2),
                "h_pct": round(max(0.8, ((y1 - y0) / height) * 100.0), 2),
                "text": txt,
                "confidence": round(conf, 3),
                "tag": _classify_region_tag(txt),
            }
        )
    return boxes


def render_document_page_png(file_path: Path, file_type: str, page_num: int = 1) -> bytes:
    """Render any PDF page or image/TIFF frame to crisp PNG bytes for visual X-Ray overlay."""
    if file_type == "pdf":
        doc = fitz.open(str(file_path))
        try:
            idx = max(0, min(doc.page_count - 1, page_num - 1))
            pix = doc.load_page(idx).get_pixmap(dpi=150, alpha=False)
            return pix.tobytes("png")
        finally:
            doc.close()
    elif file_type in ("jpg", "png", "tiff"):
        img = Image.open(str(file_path))
        try:
            n_frames = getattr(img, "n_frames", 1) or 1
            idx = max(0, min(n_frames - 1, page_num - 1))
            img.seek(idx)
            rgb = ImageOps.exif_transpose(img.copy()).convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, format="PNG")
            return buf.getvalue()
        finally:
            img.close()
    raise DocumentProcessingError("UNSUPPORTED_FORMAT", "Visual X-Ray preview only applies to PDF and image files.")


def extract_visual_bounding_boxes(
    file_path: Path,
    file_type: str,
    page_num: int = 1,
    cached_metadata: Optional[Dict[str, Any]] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """Return normalized (0..100%) bounding-box regions and total page count for X-Ray Inspector."""
    if cached_metadata and page_num == 1 and cached_metadata.get("visual_boxes"):
        total_p = int(cached_metadata.get("frames") or cached_metadata.get("total_pages") or 1)
        return cached_metadata["visual_boxes"], total_p

    if file_type == "pdf":
        doc = fitz.open(str(file_path))
        try:
            total_pages = doc.page_count
            idx = max(0, min(total_pages - 1, page_num - 1))
            page = doc.load_page(idx)
            pw, ph = float(page.rect.width), float(page.rect.height)
            blocks = page.get_text("blocks")
            regions: List[Dict[str, Any]] = []
            for b in blocks[:160]:
                if len(b) >= 5 and b[6] == 0:
                    x0, y0, x1, y1, txt = float(b[0]), float(b[1]), float(b[2]), float(b[3]), str(b[4]).strip()
                    clean_txt = " ".join(txt.split())
                    if not clean_txt:
                        continue
                    regions.append(
                        {
                            "x_pct": round((x0 / pw) * 100.0, 2),
                            "y_pct": round((y0 / ph) * 100.0, 2),
                            "w_pct": round(max(1.0, ((x1 - x0) / pw) * 100.0), 2),
                            "h_pct": round(max(1.0, ((y1 - y0) / ph) * 100.0), 2),
                            "text": clean_txt[:140],
                            "confidence": 0.99,
                            "tag": _classify_region_tag(clean_txt),
                        }
                    )
            if regions:
                return regions, total_pages
            # Scanned PDF page fallback -> run RapidOCR on rendered pixmap
            pix = page.get_pixmap(dpi=150, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
            res_ocr, _ = get_ocr_engine()(arr)
            return _normalize_ocr_boxes(res_ocr, pix.width, pix.height), total_pages
        finally:
            doc.close()

    if file_type in ("jpg", "png", "tiff"):
        img = Image.open(str(file_path))
        try:
            n_frames = getattr(img, "n_frames", 1) or 1
            idx = max(0, min(n_frames - 1, page_num - 1))
            img.seek(idx)
            rgb = ImageOps.exif_transpose(img.copy()).convert("RGB")
            arr = np.array(rgb)
            res_ocr, _ = get_ocr_engine()(arr)
            return _normalize_ocr_boxes(res_ocr, arr.shape[1], arr.shape[0]), n_frames
        finally:
            img.close()

    return [], 1


def run_ocr_on_pil_image(pil_img: Image.Image) -> Tuple[str, float, float]:
    """Run quality assessment, enhancement, and RapidOCR; pick highest-quality transcript."""
    raw_np, enhanced_np, quality_score = assess_and_enhance_image(pil_img)
    ocr = get_ocr_engine()

    res_enh, _ = ocr(enhanced_np)
    text_enh, conf_enh = _format_ocr_boxes_into_rows(res_enh)

    # If enhanced image yielded clean high-confidence text, return immediately; otherwise also check raw upscaled
    if text_enh and conf_enh >= 0.78 and quality_score >= 0.55:
        return text_enh, conf_enh, quality_score

    res_raw, _ = ocr(raw_np)
    text_raw, conf_raw = _format_ocr_boxes_into_rows(res_raw)

    if len(text_raw) > len(text_enh) * 1.15 and conf_raw >= conf_enh:
        return text_raw, conf_raw, quality_score
    if not text_enh and text_raw:
        return text_raw, conf_raw, quality_score
    return text_enh, conf_enh, quality_score


def process_document_file(
    file_path: Path,
    original_filename: Optional[str] = None,
    progress_cb: ProgressCallback = None,
) -> ProcessedDocumentResult:
    """Unified entry point for Task 1 across PDF, JPG, PNG, TIFF, XLSX, XLS, and CSV."""
    if not file_path.exists():
        raise DocumentProcessingError("FILE_NOT_FOUND", f"File does not exist: {file_path.name}")

    file_size = file_path.stat().st_size
    if file_size == 0:
        raise DocumentProcessingError("EMPTY_FILE", "Uploaded file is empty (0 bytes).")

    file_type = detect_file_type(original_filename or file_path.name)

    if file_type == "pdf":
        return _process_pdf(file_path, progress_cb)
    if file_type in ("jpg", "png", "tiff"):
        return _process_image(file_path, file_type, progress_cb)
    if file_type in ("xlsx", "xls", "csv"):
        return _process_spreadsheet(file_path, file_type, progress_cb)

    raise DocumentProcessingError("UNSUPPORTED_FORMAT", f"Unsupported file type: {file_type}")


def _process_pdf(file_path: Path, progress_cb: ProgressCallback = None) -> ProcessedDocumentResult:
    """
    Stream-process single or multi-page PDFs (tested up to 1000+ pages).
    Automatically extracts digital text per page and falls back to OCR for scanned pages.
    """
    head = file_path.read_bytes()[:1024]
    if b"%PDF-" not in head:
        raise DocumentProcessingError("CORRUPTED_FILE", "File lacks valid %PDF- header signature.")

    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        raise DocumentProcessingError("CORRUPTED_FILE", f"Corrupted or unreadable PDF structure: {exc}") from exc

    try:
        if doc.is_encrypted:
            raise DocumentProcessingError("ENCRYPTED_PDF", "PDF is password-protected and cannot be parsed.")

        total_pages = doc.page_count
        if total_pages == 0:
            raise DocumentProcessingError("EMPTY_DOCUMENT", "PDF contains 0 pages.")

        digital_pages = 0
        ocr_pages = 0
        ocr_confidences: List[float] = []
        quality_scores: List[float] = []

        chunks: List[TextChunkData] = []
        preview_sections: List[str] = []
        chunk_buffer: List[str] = []
        chunk_start_page = 1
        max_ocr_pages = 60  # Guard against 1000 blank pages consuming hours of CPU OCR

        report_step = max(1, total_pages // 25)

        for idx in range(total_pages):
            page_num = idx + 1
            page = doc.load_page(idx)
            page_text = _extract_clean_digital_pdf_page(page)
            alnum_count = sum(1 for c in page_text if c.isalnum())

            if alnum_count >= 20:
                digital_pages += 1
            else:
                # Scanned or image-only PDF page -> run OCR if page contains visual raster/drawings
                has_images = bool(page.get_images(full=False)) or len(page.get_drawings()) > 5
                if has_images and ocr_pages < max_ocr_pages:
                    pix = page.get_pixmap(dpi=200, alpha=False)
                    pil_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                    ocr_txt, conf, q_score = run_ocr_on_pil_image(pil_img)
                    if ocr_txt.strip():
                        page_text = ocr_txt
                        ocr_pages += 1
                        ocr_confidences.append(conf)
                        quality_scores.append(q_score)
                elif alnum_count > 0:
                    digital_pages += 1

            cleaned = page_text.strip()
            if cleaned:
                tagged = f"--- [Page {page_num}] ---\n{cleaned}"
                # Keep full text for standard PDFs; cap raw_text string to 350 KB on massive 1000-page PDFs while keeping chunks
                if len(preview_sections) < 120 or idx >= total_pages - 5:
                    preview_sections.append(tagged)
                elif len(preview_sections) == 120:
                    preview_sections.append(
                        f"\n... [Pages {page_num}..{total_pages - 5} indexed in searchable chunks ({total_pages} total pages)] ...\n"
                    )

                chunk_buffer.append(tagged)
                buffered_chars = sum(len(x) for x in chunk_buffer)
                if buffered_chars >= 1800 or len(chunk_buffer) >= 4:
                    label = (
                        f"Page {chunk_start_page}"
                        if chunk_start_page == page_num
                        else f"Pages {chunk_start_page}-{page_num}"
                    )
                    chunks.append(
                        TextChunkData(
                            chunk_index=len(chunks),
                            page_or_sheet=label,
                            text="\n\n".join(chunk_buffer),
                        )
                    )
                    chunk_buffer = []
                    chunk_start_page = page_num + 1
            else:
                if not chunk_buffer:
                    chunk_start_page = page_num + 1

            if progress_cb and (page_num % report_step == 0 or page_num == total_pages):
                progress_cb(page_num, total_pages, f"Processed page {page_num} of {total_pages}")

        if chunk_buffer:
            label = (
                f"Page {chunk_start_page}"
                if chunk_start_page >= total_pages
                else f"Pages {chunk_start_page}-{total_pages}"
            )
            chunks.append(
                TextChunkData(
                    chunk_index=len(chunks),
                    page_or_sheet=label,
                    text="\n\n".join(chunk_buffer),
                )
            )

        raw_text = "\n\n".join(preview_sections).strip()
        if not raw_text:
            raise DocumentProcessingError(
                "EMPTY_DOCUMENT",
                "No readable text or recognizable OCR content could be extracted from the PDF.",
            )

        if digital_pages > 0 and ocr_pages > 0:
            mode = "hybrid_pdf"
        elif ocr_pages > 0:
            mode = "ocr_pdf"
        else:
            mode = "digital_pdf"

        avg_conf = round(sum(ocr_confidences) / len(ocr_confidences), 4) if ocr_confidences else None
        avg_qual = round(sum(quality_scores) / len(quality_scores), 3) if quality_scores else None

        return ProcessedDocumentResult(
            file_type="pdf",
            extraction_mode=mode,
            page_count=total_pages,
            raw_text=raw_text,
            chunks=chunks,
            ocr_confidence=avg_conf,
            image_quality_score=avg_qual,
            metadata={
                "total_pages": total_pages,
                "digital_pages": digital_pages,
                "ocr_pages": ocr_pages,
                "chunk_count": len(chunks),
            },
        )
    finally:
        doc.close()


def _extract_clean_digital_pdf_page(page: fitz.Page) -> str:
    """Extract digital PDF text preserving visual row alignment across invoice columns."""
    words = page.get_text("words")
    if not words:
        return page.get_text("text") or ""

    # words tuple: (x0, y0, x1, y1, "word", block_no, line_no, word_no)
    sorted_words = sorted(words, key=lambda w: (round(w[1] / 4.0) * 4.0, w[0]))
    rows: List[List[Any]] = []
    for w in sorted_words:
        y_center = (w[1] + w[3]) / 2.0
        h = max(4.0, w[3] - w[1])
        if rows:
            last = rows[-1]
            avg_y = sum((item[1] + item[3]) / 2.0 for item in last) / len(last)
            if abs(y_center - avg_y) <= h * 0.55:
                last.append(w)
                continue
        rows.append([w])

    lines: List[str] = []
    for row in rows:
        row.sort(key=lambda w: w[0])
        parts: List[str] = []
        prev_x1: Optional[float] = None
        for w in row:
            x0, _, x1, y1, token = w[0], w[1], w[2], w[3], str(w[4]).strip()
            if not token:
                continue
            gap = (x0 - prev_x1) if prev_x1 is not None else 0.0
            if prev_x1 is not None and gap > 18.0:
                parts.append(f" | {token}")
            elif prev_x1 is not None:
                parts.append(f" {token}")
            else:
                parts.append(token)
            prev_x1 = x1
        if parts:
            lines.append("".join(parts))

    return "\n".join(lines)


def _process_image(
    file_path: Path, file_type: str, progress_cb: ProgressCallback = None
) -> ProcessedDocumentResult:
    """Process single or multi-frame images (JPG, PNG, multi-page TIFF) with preprocessing + OCR."""
    try:
        img = Image.open(str(file_path))
        img.verify()
        # Re-open after verify() to read pixel frames
        img = Image.open(str(file_path))
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise DocumentProcessingError("CORRUPTED_FILE", f"Corrupted or invalid image file: {exc}") from exc

    try:
        n_frames = getattr(img, "n_frames", 1) or 1
        frame_texts: List[str] = []
        chunks: List[TextChunkData] = []
        confidences: List[float] = []
        qualities: List[float] = []

        for frame_idx in range(n_frames):
            try:
                img.seek(frame_idx)
                frame_copy = img.copy()
            except Exception as exc:
                if frame_idx == 0:
                    raise DocumentProcessingError("CORRUPTED_FILE", f"Failed decoding image pixels: {exc}") from exc
                break

            txt, conf, qual = run_ocr_on_pil_image(frame_copy)
            qualities.append(qual)
            if txt.strip():
                confidences.append(conf)
                label = f"Frame {frame_idx + 1}" if n_frames > 1 else "Image Page 1"
                header = f"--- [{label}] ---\n{txt.strip()}" if n_frames > 1 else txt.strip()
                frame_texts.append(header)
                chunks.append(TextChunkData(chunk_index=len(chunks), page_or_sheet=label, text=txt.strip()))

            if progress_cb:
                progress_cb(frame_idx + 1, n_frames, f"OCR completed on frame {frame_idx + 1}/{n_frames}")

        raw_text = "\n\n".join(frame_texts).strip()
        avg_qual = round(sum(qualities) / len(qualities), 3) if qualities else 0.0
        avg_conf = round(sum(confidences) / len(confidences), 4) if confidences else 0.0

        if not raw_text:
            raise DocumentProcessingError(
                "OCR_EMPTY",
                "Image contained no recognizable text after adaptive enhancement and OCR.",
            )

        # Cache visual OCR bounding boxes on raw frame 1 so X-Ray Inspector loads instantaneously
        first_frame_boxes: List[Dict[str, Any]] = []
        try:
            img.seek(0)
            f0_rgb = ImageOps.exif_transpose(img.copy()).convert("RGB")
            f0_np = np.array(f0_rgb)
            raw_ocr_0, _ = get_ocr_engine()(f0_np)
            first_frame_boxes = _normalize_ocr_boxes(raw_ocr_0, f0_np.shape[1], f0_np.shape[0])
        except Exception:
            pass

        return ProcessedDocumentResult(
            file_type=file_type,
            extraction_mode="image_ocr",
            page_count=n_frames,
            raw_text=raw_text,
            chunks=chunks,
            ocr_confidence=avg_conf,
            image_quality_score=avg_qual,
            metadata={
                "frames": n_frames,
                "ocr_confidence": avg_conf,
                "image_quality_score": avg_qual,
                "low_quality_enhanced": avg_qual < 0.65,
                "visual_boxes": first_frame_boxes,
            },
        )
    finally:
        img.close()


def _process_spreadsheet(
    file_path: Path, file_type: str, progress_cb: ProgressCallback = None
) -> ProcessedDocumentResult:
    """Parse multi-sheet XLSX, legacy XLS, and CSV files into both structured records and searchable text."""
    sheets: Dict[str, pd.DataFrame] = {}

    if file_type == "csv":
        raw_bytes = file_path.read_bytes()
        # Reject binary garbage masquerading as CSV (null bytes or PDF/ZIP magic headers)
        if b"\x00" in raw_bytes[:4096] or raw_bytes.startswith((b"%PDF", b"PK\x03\x04", b"\x89PNG", b"\xff\xd8\xff")):
            raise DocumentProcessingError("CORRUPTED_FILE", "Binary or corrupted content detected in CSV file.")

        decoded_text: Optional[str] = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                decoded_text = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not decoded_text or not decoded_text.strip():
            raise DocumentProcessingError("EMPTY_DOCUMENT", "CSV file contains no readable text.")

        delimiter = ","
        try:
            sample = "\n".join(decoded_text.splitlines()[:15])
            sniffed = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = sniffed.delimiter
        except Exception:
            pass

        try:
            df = pd.read_csv(io.StringIO(decoded_text), sep=delimiter, dtype=str, keep_default_na=False)
        except Exception as exc:
            raise DocumentProcessingError("CORRUPTED_FILE", f"Malformed CSV structure: {exc}") from exc

        sheets["CSV_Data"] = df

    elif file_type == "xlsx":
        head = file_path.read_bytes()[:8]
        if not head.startswith(b"PK\x03\x04"):
            raise DocumentProcessingError("CORRUPTED_FILE", "Invalid XLSX archive header (corrupted ZIP container).")
        try:
            sheets = pd.read_excel(str(file_path), sheet_name=None, engine="openpyxl", dtype=str, keep_default_na=False)
        except Exception as exc:
            raise DocumentProcessingError("CORRUPTED_FILE", f"Corrupted XLSX workbook: {exc}") from exc

    elif file_type == "xls":
        head = file_path.read_bytes()[:8]
        if not head.startswith(b"\xd0\xcf\x11\xe0"):
            raise DocumentProcessingError("CORRUPTED_FILE", "Invalid legacy XLS OLE2 compound header.")
        try:
            import xlrd

            book = xlrd.open_workbook(str(file_path))
            sheets = {}
            for sh in book.sheets():
                if sh.nrows == 0:
                    sheets[sh.name] = pd.DataFrame()
                    continue
                raw_headers = [str(sh.cell_value(0, c)).strip() or f"Unnamed: {c}" for c in range(sh.ncols)]
                rows_data = []
                for r in range(1, sh.nrows):
                    row_vals = []
                    for c in range(sh.ncols):
                        val = sh.cell_value(r, c)
                        if isinstance(val, float) and val.is_integer():
                            row_vals.append(str(int(val)))
                        else:
                            row_vals.append(str(val).strip())
                    rows_data.append(row_vals)
                sheets[sh.name] = pd.DataFrame(rows_data, columns=raw_headers)
        except Exception as exc:
            raise DocumentProcessingError("CORRUPTED_FILE", f"Corrupted or unreadable XLS workbook: {exc}") from exc

    if not sheets:
        raise DocumentProcessingError("EMPTY_DOCUMENT", "Spreadsheet contains no sheets.")

    total_sheets = len(sheets)
    sheet_summaries: List[Dict[str, Any]] = []
    text_sections: List[str] = []
    chunks: List[TextChunkData] = []
    all_records: List[Dict[str, Any]] = []

    for idx, (sheet_name, df) in enumerate(sheets.items(), start=1):
        # Drop completely blank rows & columns
        df_clean = df.replace(r"^\s*$", "", regex=True)
        df_clean = df_clean.loc[(df_clean != "").any(axis=1)]
        if not df_clean.empty:
            non_empty_cols = [c for c in df_clean.columns if (df_clean[c] != "").any() or not str(c).startswith("Unnamed")]
            df_clean = df_clean[non_empty_cols]

        row_count = int(len(df_clean))
        col_count = int(len(df_clean.columns)) if not df_clean.empty else 0
        sheet_summaries.append({"sheet_name": str(sheet_name), "rows": row_count, "columns": col_count})

        if not df_clean.empty:
            records_from_sheet = _extract_records_from_dataframe(df_clean, str(sheet_name))
            all_records.extend(records_from_sheet)

            rendered_rows: List[str] = []
            headers = [str(c).strip() for c in df_clean.columns]
            rendered_rows.append(" | ".join(headers))
            for _, row in df_clean.head(300).iterrows():
                vals = [str(v).strip() for v in row.values]
                if any(vals):
                    rendered_rows.append(" | ".join(vals))
            if row_count > 300:
                rendered_rows.append(f"... ({row_count - 300} additional rows omitted from preview)")

            sheet_text = f"--- [Sheet: {sheet_name} ({row_count} rows)] ---\n" + "\n".join(rendered_rows)
            text_sections.append(sheet_text)

            # Chunk large sheets by batches of 35 rows for granular semantic search
            header_str = "Columns: " + " | ".join(headers)
            for start in range(0, min(row_count, 1000), 35):
                batch_df = df_clean.iloc[start : start + 35]
                batch_lines = [header_str]
                for _, r in batch_df.iterrows():
                    batch_lines.append(" | ".join(str(v).strip() for v in r.values))
                chunks.append(
                    TextChunkData(
                        chunk_index=len(chunks),
                        page_or_sheet=f"Sheet: {sheet_name} (rows {start + 1}-{start + len(batch_df)})",
                        text="\n".join(batch_lines),
                    )
                )

        if progress_cb:
            progress_cb(idx, total_sheets, f"Parsed sheet '{sheet_name}' ({idx}/{total_sheets})")

    raw_text = "\n\n".join(text_sections).strip()
    if not raw_text:
        raise DocumentProcessingError("EMPTY_DOCUMENT", "All sheets in spreadsheet are empty.")

    return ProcessedDocumentResult(
        file_type=file_type,
        extraction_mode="spreadsheet",
        page_count=total_sheets,
        raw_text=raw_text,
        chunks=chunks,
        metadata={
            "sheet_count": total_sheets,
            "sheets": sheet_summaries,
            "structured_record_count": len(all_records),
        },
        spreadsheet_records=all_records,
    )


_HEADER_ALIASES = {
    "invoice_number": {"invoice number", "invoice no", "invoice #", "inv no", "inv #", "invoice_id", "invoice id", "invoice", "bill no", "receipt no"},
    "invoice_date": {"invoice date", "date", "bill date", "issued date", "issue date", "invoice_date"},
    "supplier_name": {"supplier", "supplier name", "vendor", "vendor name", "seller", "from", "biller", "supplier_name", "provider"},
    "customer_name": {"customer", "customer name", "client", "client name", "bill to", "buyer", "customer_name", "patient", "agency"},
    "subtotal": {"subtotal", "sub total", "sub_total", "net amount", "amount before tax", "taxable amount"},
    "tax": {"tax", "vat", "sales tax", "tax amount", "gst", "tax_amount"},
    "total": {"total", "total amount", "grand total", "amount due", "invoice total", "balance due", "total_amount", "gross amount"},
    "currency": {"currency", "curr", "ccy"},
    "description": {"description", "item", "item description", "service", "product", "particulars", "line item"},
    "quantity": {"quantity", "qty", "hours", "units", "count"},
    "unit_price": {"unit price", "rate", "price", "unit_price", "unit cost", "hourly rate"},
    "amount": {"amount", "line total", "line amount", "ext price", "extended amount"},
}


def _normalize_col(col_name: str) -> Optional[str]:
    cleaned = re.sub(r"[^a-z0-9# ]+", " ", str(col_name).lower()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    for canonical, aliases in _HEADER_ALIASES.items():
        if cleaned in aliases:
            return canonical
    return None


def _parse_number(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"nan", "none", "null", "n/a", "-", "--"}:
        return None
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    cleaned = re.sub(r"[^0-9.\-]", "", s.replace(",", ""))
    if not cleaned or cleaned in {"-", ".", "-."}:
        return None
    try:
        num = float(cleaned)
        return -abs(num) if neg else num
    except ValueError:
        return None


def _detect_currency_token(val: str) -> Optional[str]:
    s = str(val).strip().upper()
    for code in ("USD", "EUR", "GBP", "BDT", "CAD", "AUD", "JPY", "INR"):
        if code in s:
            return code
    if "$" in s:
        return "USD"
    if "€" in s:
        return "EUR"
    if "£" in s:
        return "GBP"
    if "৳" in s or "TK" in s:
        return "BDT"
    return None


def _extract_records_from_dataframe(df: pd.DataFrame, sheet_name: str) -> List[Dict[str, Any]]:
    """
    Detect tabular invoice/line-item sheets and group rows by invoice_number (or treat each row as a record)
    so multi-sheet Excel & CSV files produce exact structured records without hallucination.
    """
    col_map: Dict[str, str] = {}
    for col in df.columns:
        mapped = _normalize_col(str(col))
        if mapped and mapped not in col_map.values():
            col_map[col] = mapped

    # If top header row wasn't the real table header (common in styled Excel templates), scan first 12 rows
    work_df = df
    if len(col_map) < 2 and len(df) > 1:
        for r_idx in range(min(12, len(df))):
            candidate_headers = [str(v).strip() for v in df.iloc[r_idx].values]
            temp_map = {}
            for idx_c, h_val in enumerate(candidate_headers):
                mapped = _normalize_col(h_val)
                if mapped and mapped not in temp_map.values():
                    temp_map[idx_c] = mapped
            if len(temp_map) >= 3:
                sub = df.iloc[r_idx + 1 :].copy()
                new_cols = [candidate_headers[i] or f"col_{i}" for i in range(len(candidate_headers))]
                sub.columns = new_cols
                work_df = sub
                col_map = {new_cols[i]: m for i, m in temp_map.items()}
                break

    if len(col_map) < 2:
        return []

    inv_col_map = {v: k for k, v in col_map.items()}
    grouped: Dict[str, Dict[str, Any]] = {}
    unnamed_seq = 0

    for _, row in work_df.iterrows():
        raw_inv = str(row[inv_col_map["invoice_number"]]).strip() if "invoice_number" in inv_col_map else ""
        if raw_inv.lower() in {"total", "grand total", "subtotal", ""}:
            if not raw_inv and "description" in inv_col_map and grouped:
                # Continuation line-item row under the previous invoice
                key = list(grouped.keys())[-1]
            elif not raw_inv and ("total" in inv_col_map or "amount" in inv_col_map):
                # Standalone row without invoice number (if supplier or description exists)
                sup_val = str(row[inv_col_map["supplier_name"]]).strip() if "supplier_name" in inv_col_map else ""
                desc_val = str(row[inv_col_map["description"]]).strip() if "description" in inv_col_map else ""
                if not sup_val and not desc_val:
                    continue
                unnamed_seq += 1
                key = f"__ROW_{sheet_name}_{unnamed_seq}"
            else:
                continue
        else:
            key = raw_inv

        if key not in grouped:
            raw_total_str = str(row[inv_col_map["total"]]) if "total" in inv_col_map else ""
            curr = (
                str(row[inv_col_map["currency"]]).strip().upper()
                if "currency" in inv_col_map and str(row[inv_col_map["currency"]]).strip()
                else _detect_currency_token(raw_total_str)
            )
            grouped[key] = {
                "sheet_name": sheet_name,
                "invoice_number": None if key.startswith("__ROW_") else raw_inv,
                "invoice_date": str(row[inv_col_map["invoice_date"]]).strip() or None
                if "invoice_date" in inv_col_map
                else None,
                "supplier_name": str(row[inv_col_map["supplier_name"]]).strip() or None
                if "supplier_name" in inv_col_map
                else None,
                "customer_name": str(row[inv_col_map["customer_name"]]).strip() or None
                if "customer_name" in inv_col_map
                else None,
                "subtotal": _parse_number(row[inv_col_map["subtotal"]]) if "subtotal" in inv_col_map else None,
                "tax": _parse_number(row[inv_col_map["tax"]]) if "tax" in inv_col_map else None,
                "total": _parse_number(row[inv_col_map["total"]]) if "total" in inv_col_map else None,
                "currency": curr or None,
                "line_items": [],
            }

        rec = grouped[key]
        if any(k in inv_col_map for k in ("description", "quantity", "unit_price", "amount")):
            desc = str(row[inv_col_map["description"]]).strip() if "description" in inv_col_map else None
            qty = _parse_number(row[inv_col_map["quantity"]]) if "quantity" in inv_col_map else None
            uprice = _parse_number(row[inv_col_map["unit_price"]]) if "unit_price" in inv_col_map else None
            amt = _parse_number(row[inv_col_map["amount"]]) if "amount" in inv_col_map else None
            if amt is None and "total" in inv_col_map and "description" in inv_col_map and desc:
                amt = _parse_number(row[inv_col_map["total"]])
            if desc or amt is not None:
                rec["line_items"].append(
                    {
                        "description": desc or None,
                        "quantity": qty,
                        "unit_price": uprice,
                        "amount": amt,
                    }
                )

    # Post-aggregate multi-line grouped invoices if subtotal/total wasn't repeated on a summary column
    results = list(grouped.values())
    for rec in results:
        if rec["line_items"] and rec["subtotal"] is None:
            item_amounts = [li["amount"] for li in rec["line_items"] if li.get("amount") is not None]
            if len(item_amounts) > 1 and rec["total"] is None:
                rec["subtotal"] = round(sum(item_amounts), 2)
    return results
