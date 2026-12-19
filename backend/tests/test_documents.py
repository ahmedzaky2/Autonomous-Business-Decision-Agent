from __future__ import annotations

from pathlib import Path

from app.documents.extractor import extract_document
from app.documents.validator import UploadValidationError, validate_upload
from app.services.parsing import extract_vendor_facts

SAMPLES = Path(__file__).resolve().parents[2] / "samples"


def test_validate_rejects_bad_extension():
    try:
        validate_upload("notes.txt", b"hello")
        assert False, "expected validation error"
    except UploadValidationError as exc:
        assert "Unsupported" in str(exc)


def test_pdf_extraction_preserves_pages():
    path = SAMPLES / "vendor_a_northstar_proposal.pdf"
    result = extract_document(path, ".pdf")
    assert result["status"] == "extracted"
    assert result["page_count"] == 2
    assert result["pages"][1]["page_number"] == 2
    assert "99.0%" in result["full_text"]


def test_scanned_pdf_is_explicitly_unsupported():
    path = SAMPLES / "scanned_unsupported.pdf"
    result = extract_document(path, ".pdf")
    assert result["status"] == "insufficient_text"
    assert "OCR" in (result["error"] or "")


def test_docx_and_xlsx_extraction():
    docx = extract_document(SAMPLES / "vendor_b_helios_proposal.docx", ".docx")
    xlsx = extract_document(SAMPLES / "vendor_b_helios_pricing.xlsx", ".xlsx")
    assert docx["status"] == "extracted"
    assert "Helios Digital" in docx["full_text"]
    assert xlsx["status"] == "extracted"
    assert "742900" in xlsx["full_text"]


def test_structured_extraction_distinguishes_missing_pricing():
    extracted = extract_document(SAMPLES / "vendor_c_vertex_proposal.pdf", ".pdf")
    facts = extract_vendor_facts(
        "vendor_c",
        [
            {
                "document_id": "doc_c",
                "filename": "vendor_c_vertex_proposal.pdf",
                "pages": extracted["pages"],
                "full_text": extracted["full_text"],
            }
        ],
    )
    assert "implementation_fee_usd" in facts["missing_information"]
    assert facts["vendor_name"]["status"] == "extracted"


def test_workflow_baseline_keeps_deterministic_extraction():
    from app.services.analysis import extract_vendor
    from app.schemas import DEFAULT_REQUIREMENTS, DocumentRecord, EvaluationRecord, VendorRef, new_id
    from app.store import store
    from app.documents.extractor import extract_document
    from app.config import get_settings
    import json

    evaluation_id = new_id("eval")
    record = EvaluationRecord(
        evaluation_id=evaluation_id,
        name="Deterministic extraction baseline",
        project_description="Confirm workflow extraction remains regex-based.",
        business_request="Extract vendor facts using the deterministic baseline.",
        requirements=DEFAULT_REQUIREMENTS,
        vendors=[VendorRef(vendor_id="vendor_c", display_name="Vertex Enterprise")],
    )
    store.save(record)
    source = SAMPLES / "vendor_c_vertex_proposal.pdf"
    extracted = extract_document(source, ".pdf")
    settings = get_settings()
    upload_dir = settings.data_dir / "uploads" / evaluation_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    stored = "doc_c.pdf"
    (upload_dir / stored).write_bytes(source.read_bytes())
    (upload_dir / f"{stored}.extracted.json").write_text(json.dumps(extracted), encoding="utf-8")
    record.documents.append(
        DocumentRecord(
            document_id="doc_c",
            vendor_id="vendor_c",
            original_filename="vendor_c_vertex_proposal.pdf",
            stored_filename=stored,
            content_type="application/pdf",
            extension=".pdf",
            size_bytes=source.stat().st_size,
            extraction_status="extracted",
        )
    )
    store.save(record)
    facts = extract_vendor(record, "vendor_c", method="deterministic")
    assert facts["extraction_method"] == "deterministic"
    assert facts["vendor_name"]["status"] == "extracted"
