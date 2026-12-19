from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class DocumentChunk(BaseModel):
    document_id: str
    filename: str
    page_number: int
    chunk_index: int
    text: str
    char_count: int = 0
    entity_id: str | None = None


class ChunkingConfig(BaseModel):
    max_chars: int = Field(default=3500, ge=400)
    overlap_chars: int = Field(default=250, ge=0)


def chunk_documents(
    documents: list[dict[str, Any]],
    config: ChunkingConfig | None = None,
) -> list[DocumentChunk]:
    """Split extracted pages into page-aware chunks without dropping source references."""
    settings = config or ChunkingConfig()
    chunks: list[DocumentChunk] = []
    for document in documents:
        pages = document.get("pages") or [
            {"page_number": 1, "text": document.get("full_text") or ""}
        ]
        for page in pages:
            page_number = int(page.get("page_number") or 1)
            text = str(page.get("text") or "")
            page_chunks = _split_text(text, settings.max_chars, settings.overlap_chars)
            if not page_chunks:
                page_chunks = [""]
            for index, piece in enumerate(page_chunks):
                chunks.append(
                    DocumentChunk(
                        document_id=str(document["document_id"]),
                        filename=str(document.get("filename") or document["document_id"]),
                        page_number=page_number,
                        chunk_index=index,
                        text=piece,
                        char_count=len(piece),
                        entity_id=document.get("vendor_id") or document.get("entity_id"),
                    )
                )
    return chunks


def _split_text(text: str, max_chars: int, overlap_chars: int) -> list[str]:
    cleaned = text or ""
    if len(cleaned) <= max_chars:
        return [cleaned] if cleaned else [""]
    overlap = min(overlap_chars, max_chars // 4)
    pieces: list[str] = []
    start = 0
    while start < len(cleaned):
        end = min(len(cleaned), start + max_chars)
        if end < len(cleaned):
            split_at = cleaned.rfind("\n", start + max_chars // 2, end)
            if split_at <= start:
                split_at = cleaned.rfind(" ", start + max_chars // 2, end)
            if split_at > start:
                end = split_at
        pieces.append(cleaned[start:end].strip())
        if end >= len(cleaned):
            break
        start = max(end - overlap, start + 1)
    return [piece for piece in pieces if piece]
