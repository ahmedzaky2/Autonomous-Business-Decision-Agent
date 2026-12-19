from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf as fitz
import pandas as pd
from docx import Document
from openpyxl import load_workbook

MIN_PDF_TEXT_CHARS = 80


def extract_document(path: Path, extension: str) -> dict[str, Any]:
    if extension == ".pdf":
        return _extract_pdf(path)
    if extension == ".docx":
        return _extract_docx(path)
    if extension == ".xlsx":
        return _extract_xlsx(path)
    return {
        "status": "unsupported",
        "pages": [],
        "full_text": "",
        "page_count": 0,
        "char_count": 0,
        "error": f"Unsupported extension {extension}",
    }


def _extract_pdf(path: Path) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    with fitz.open(path) as doc:
        for index, page in enumerate(doc, start=1):
            text = page.get_text("text") or ""
            pages.append({"page_number": index, "text": text.strip()})
        page_count = doc.page_count
    full_text = "\n\n".join(page["text"] for page in pages if page["text"])
    char_count = len(full_text.strip())
    if char_count < MIN_PDF_TEXT_CHARS:
        return {
            "status": "insufficient_text",
            "pages": pages,
            "full_text": full_text,
            "page_count": page_count,
            "char_count": char_count,
            "error": (
                "PDF text extraction produced insufficient content. "
                "The file may be scanned or image-only. OCR is not available in this demo."
            ),
        }
    return {
        "status": "extracted",
        "pages": pages,
        "full_text": full_text,
        "page_count": page_count,
        "char_count": char_count,
        "error": None,
    }


def _extract_docx(path: Path) -> dict[str, Any]:
    document = Document(path)
    paragraphs = [p.text.strip() for p in document.paragraphs if p.text.strip()]
    tables: list[str] = []
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                tables.append(" | ".join(cells))
    full_text = "\n".join(paragraphs + tables)
    return {
        "status": "extracted" if full_text.strip() else "insufficient_text",
        "pages": [{"page_number": 1, "text": full_text}],
        "full_text": full_text,
        "page_count": 1,
        "char_count": len(full_text),
        "error": None if full_text.strip() else "DOCX contained no extractable text.",
    }


def _extract_xlsx(path: Path) -> dict[str, Any]:
    workbook = load_workbook(path, data_only=True)
    pages: list[dict[str, Any]] = []
    texts: list[str] = []
    for index, sheet_name in enumerate(workbook.sheetnames, start=1):
        frame = pd.read_excel(path, sheet_name=sheet_name, header=None)
        rows = []
        for _, row in frame.fillna("").iterrows():
            values = [str(value).strip() for value in row.tolist() if str(value).strip()]
            if values:
                rows.append(" | ".join(values))
        text = f"Sheet: {sheet_name}\n" + "\n".join(rows)
        pages.append({"page_number": index, "text": text, "sheet_name": sheet_name})
        texts.append(text)
    full_text = "\n\n".join(texts)
    return {
        "status": "extracted" if full_text.strip() else "insufficient_text",
        "pages": pages,
        "full_text": full_text,
        "page_count": len(pages),
        "char_count": len(full_text),
        "error": None if full_text.strip() else "XLSX contained no extractable values.",
    }
