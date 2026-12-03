"""Text extraction adapters for PDF, DOCX, TXT and Markdown."""

from __future__ import annotations

import io
import re

from app.application.processing.validation import DOCX, MARKDOWN, PDF, TXT
from app.domain.errors import ExtractionError
from app.domain.text import ExtractedText, TextBlock, TextExtractor

_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n")
_MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*)$")


class PdfExtractor:
    """Per-page extraction with pypdf. Page numbers are preserved for citations.

    Scanned (image-only) PDFs yield no text; OCR is out of scope and reported as an error.
    """

    def extract(self, data: bytes) -> ExtractedText:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted:
                raise ExtractionError("encrypted PDFs are not supported")
            blocks: list[TextBlock] = []
            for page_number, page in enumerate(reader.pages, start=1):
                text = page.extract_text() or ""
                for paragraph in _PARAGRAPH_SPLIT.split(text):
                    if paragraph.strip():
                        blocks.append(TextBlock(paragraph, page=page_number))
            page_count = len(reader.pages)
            title = (reader.metadata.title if reader.metadata else None) or ""
        except PdfReadError as exc:
            raise ExtractionError(f"unreadable PDF: {exc}") from exc
        if not blocks:
            raise ExtractionError("PDF contains no extractable text (scanned PDFs need OCR)")
        meta = {"title": title} if title else {}
        return ExtractedText(blocks=blocks, page_count=page_count, metadata=meta)


class DocxExtractor:
    """Walks the body in document order; Heading styles become heading blocks, tables rows."""

    def extract(self, data: bytes) -> ExtractedText:
        import docx
        from docx.table import Table

        try:
            document = docx.Document(io.BytesIO(data))
        except Exception as exc:  # python-docx raises several unrelated types
            raise ExtractionError(f"unreadable DOCX: {exc}") from exc

        blocks: list[TextBlock] = []
        for item in document.iter_inner_content():
            if isinstance(item, Table):
                for row in item.rows:
                    cells = [c.text.strip() for c in row.cells]
                    line = " | ".join(c for c in cells if c)
                    if line:
                        blocks.append(TextBlock(line))
                continue
            text = item.text.strip()
            if not text:
                continue
            style = (item.style.name if item.style is not None else "") or ""
            is_heading = style.lower().startswith(("heading", "title"))
            blocks.append(TextBlock(text, is_heading=is_heading))
        if not blocks:
            raise ExtractionError("DOCX contains no text")
        title = document.core_properties.title or ""
        return ExtractedText(blocks=blocks, metadata={"title": title} if title else {})


class PlainTextExtractor:
    """UTF-8 (with BOM handling) and a cp1252 fallback for legacy Windows files.

    Markdown ``#`` headings are recognized so chunks keep their section context.
    """

    def __init__(self, *, markdown: bool) -> None:
        self._markdown = markdown

    def extract(self, data: bytes) -> ExtractedText:
        text = _decode(data)
        blocks: list[TextBlock] = []
        for paragraph in _PARAGRAPH_SPLIT.split(text):
            if not paragraph.strip():
                continue
            if self._markdown:
                blocks.extend(self._split_markdown(paragraph))
            else:
                blocks.append(TextBlock(paragraph))
        if not blocks:
            raise ExtractionError("text file is empty")
        return ExtractedText(blocks=blocks)

    @staticmethod
    def _split_markdown(paragraph: str) -> list[TextBlock]:
        out: list[TextBlock] = []
        body: list[str] = []
        for line in paragraph.splitlines():
            match = _MD_HEADING.match(line)
            if match:
                if body:
                    out.append(TextBlock("\n".join(body)))
                    body = []
                out.append(TextBlock(match.group(1).strip(), is_heading=True))
            else:
                body.append(line)
        if any(line.strip() for line in body):
            out.append(TextBlock("\n".join(body)))
        return out


def _decode(data: bytes) -> str:
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")  # total mapping, cannot fail


def extractor_for(content_type: str) -> TextExtractor:
    if content_type == PDF:
        return PdfExtractor()
    if content_type == DOCX:
        return DocxExtractor()
    if content_type == MARKDOWN:
        return PlainTextExtractor(markdown=True)
    if content_type == TXT:
        return PlainTextExtractor(markdown=False)
    raise ExtractionError(f"no extractor for content type {content_type}")
