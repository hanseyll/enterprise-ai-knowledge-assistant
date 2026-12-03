from __future__ import annotations

import io
import itertools
import zipfile

import docx
import pytest
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from app.application.processing.chunker import Chunker
from app.application.processing.normalizer import normalize, normalize_text
from app.application.processing.validation import (
    DOCX,
    MARKDOWN,
    PDF,
    TXT,
    sanitize_filename,
    validate_upload,
)
from app.domain.errors import (
    ExtractionError,
    FileTooLargeError,
    UnsupportedFileTypeError,
    ValidationFailedError,
)
from app.domain.text import ExtractedText, TextBlock
from app.infrastructure.document_processing.extractors import extractor_for
from app.infrastructure.document_processing.tokenizer import (
    ApproximateTokenizer,
    build_tokenizer,
)

TOK = build_tokenizer("o200k_base")


def make_pdf(pages: list[str]) -> bytes:
    buf = io.BytesIO()
    pdf = canvas.Canvas(buf, pagesize=letter)
    for text in pages:
        y = 750
        for line in text.split("\n"):
            pdf.drawString(72, y, line)
            y -= 14
        pdf.showPage()
    pdf.save()
    return buf.getvalue()


def make_docx() -> bytes:
    document = docx.Document()
    document.add_heading("Expense Policy", level=1)
    document.add_paragraph("Meals are reimbursed up to 50 USD per day.")
    table = document.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Item"
    table.cell(0, 1).text = "Limit"
    table.cell(1, 0).text = "Hotel"
    table.cell(1, 1).text = "200 USD"
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ validation


class TestValidation:
    def test_accepts_supported_types_by_content(self) -> None:
        assert validate_upload("a.pdf", make_pdf(["hi"]), max_bytes=10**7).content_type == PDF
        assert validate_upload("a.docx", make_docx(), max_bytes=10**7).content_type == DOCX
        assert validate_upload("a.txt", b"hello", max_bytes=100).content_type == TXT
        assert validate_upload("a.md", b"# hi", max_bytes=100).content_type == MARKDOWN

    @pytest.mark.parametrize("name", ["evil.exe", "script.js", "noext", "archive.zip"])
    def test_rejects_unsupported_extensions(self, name: str) -> None:
        with pytest.raises(UnsupportedFileTypeError):
            validate_upload(name, b"data", max_bytes=100)

    def test_rejects_spoofed_pdf(self) -> None:
        with pytest.raises(UnsupportedFileTypeError):
            validate_upload("report.pdf", b"MZ\x90\x00 not a pdf", max_bytes=100)

    def test_rejects_zip_that_is_not_docx(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("hello.txt", "x")
        with pytest.raises(UnsupportedFileTypeError):
            validate_upload("x.docx", buf.getvalue(), max_bytes=10**6)

    def test_rejects_binary_text(self) -> None:
        with pytest.raises(UnsupportedFileTypeError):
            validate_upload("x.txt", b"abc\x00def", max_bytes=100)

    def test_size_limits(self) -> None:
        with pytest.raises(FileTooLargeError):
            validate_upload("x.txt", b"a" * 101, max_bytes=100)
        with pytest.raises(ValidationFailedError):
            validate_upload("x.txt", b"", max_bytes=100)

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("../../etc/passwd.txt", "passwd.txt"),
            ("C:\\Users\\x\\report.pdf", "report.pdf"),
            ("we<ird>|name.md", "we_ird_name.md"),
            ("...", "upload"),
        ],
    )
    def test_sanitize_filename(self, raw: str, expected: str) -> None:
        assert sanitize_filename(raw) == expected


# ------------------------------------------------------------------ extraction


class TestExtractors:
    def test_pdf_preserves_page_numbers(self) -> None:
        data = make_pdf(["Page one talks about vacation.", "Page two covers expenses."])
        extracted = extractor_for(PDF).extract(data)
        assert extracted.page_count == 2
        pages = {b.page for b in extracted.blocks}
        assert pages == {1, 2}
        assert "expenses" in " ".join(b.text for b in extracted.blocks if b.page == 2)

    def test_pdf_without_text_is_an_extraction_error(self) -> None:
        with pytest.raises(ExtractionError):
            extractor_for(PDF).extract(make_pdf([""]))

    def test_corrupt_pdf(self) -> None:
        with pytest.raises(ExtractionError):
            extractor_for(PDF).extract(b"%PDF-1.4 garbage")

    def test_docx_headings_and_tables(self) -> None:
        extracted = extractor_for(DOCX).extract(make_docx())
        assert extracted.blocks[0] == TextBlock("Expense Policy", is_heading=True)
        texts = [b.text for b in extracted.blocks]
        assert "Meals are reimbursed up to 50 USD per day." in texts
        assert "Hotel | 200 USD" in texts

    def test_text_cp1252_fallback(self) -> None:
        extracted = extractor_for(TXT).extract("Café policy – naïve".encode("cp1252"))
        assert extracted.blocks[0].text == "Café policy – naïve"

    def test_markdown_headings(self) -> None:
        md = b"# Security\nUse MFA everywhere.\n\n## Passwords\nRotate yearly."
        blocks = extractor_for(MARKDOWN).extract(md).blocks
        assert [(b.text, b.is_heading) for b in blocks] == [
            ("Security", True),
            ("Use MFA everywhere.", False),
            ("Passwords", True),
            ("Rotate yearly.", False),
        ]


# ------------------------------------------------------------------ normalization


def test_normalize_text_repairs_pdf_artifacts() -> None:
    raw = "The reim-\nbursement\npolicy\u200b  applies.\r\n\r\nNew   paragraph\x07."
    assert normalize_text(raw) == "The reimbursement policy applies.\n\nNew paragraph."


def test_normalize_drops_empty_blocks() -> None:
    extracted = ExtractedText([TextBlock("  \u200b "), TextBlock("ok", page=3)], page_count=3)
    assert normalize(extracted).blocks == [TextBlock("ok", page=3)]


# ------------------------------------------------------------------ chunking


def _sentences(n: int, prefix: str = "Fact") -> str:
    return " ".join(f"{prefix} number {i} is about topic {i % 7}." for i in range(n))


class TestChunker:
    def test_respects_size_and_overlap(self) -> None:
        chunker = Chunker(TOK, chunk_size=60, overlap=15)
        chunks = chunker.chunk(ExtractedText([TextBlock(_sentences(40))]))
        assert len(chunks) > 3
        assert all(c.token_count <= 60 for c in chunks)
        for previous, current in itertools.pairwise(chunks):
            # the first sentence of each chunk repeats the tail of the previous chunk
            first_sentence = current.content.split(".")[0]
            assert first_sentence in previous.content
        assert [c.index for c in chunks] == list(range(len(chunks)))

    def test_zero_overlap_has_no_repetition(self) -> None:
        chunks = Chunker(TOK, chunk_size=60, overlap=0).chunk(
            ExtractedText([TextBlock(_sentences(30))])
        )
        joined = " ".join(c.content for c in chunks)
        assert joined.count("Fact number 5 is") == 1

    def test_page_ranges_are_tracked(self) -> None:
        blocks = [TextBlock(_sentences(4, f"P{p}"), page=p) for p in (1, 2, 3)]
        chunks = Chunker(TOK, chunk_size=500, overlap=0).chunk(ExtractedText(blocks))
        assert len(chunks) == 1
        assert (chunks[0].page_start, chunks[0].page_end) == (1, 3)

    def test_new_heading_starts_new_chunk(self) -> None:
        blocks = [
            TextBlock("Vacation", is_heading=True),
            TextBlock(_sentences(8, "Vacation")),
            TextBlock("Expenses", is_heading=True),
            TextBlock(_sentences(8, "Expense")),
        ]
        chunks = Chunker(TOK, chunk_size=200, overlap=30).chunk(ExtractedText(blocks))
        assert [c.heading for c in chunks] == ["Vacation", "Expenses"]
        assert "Expense" not in chunks[0].content
        assert "Vacation number" not in chunks[1].content

    def test_tiny_sections_are_merged(self) -> None:
        blocks = [
            TextBlock("A", is_heading=True),
            TextBlock("Short section one."),
            TextBlock("B", is_heading=True),
            TextBlock("Short section two."),
        ]
        chunks = Chunker(TOK, chunk_size=200, overlap=30).chunk(ExtractedText(blocks))
        assert len(chunks) == 1
        assert chunks[0].heading == "A"

    def test_oversized_sentence_is_hard_split(self) -> None:
        long_sentence = "word " * 500
        chunks = Chunker(TOK, chunk_size=100, overlap=10).chunk(
            ExtractedText([TextBlock(long_sentence)])
        )
        assert len(chunks) >= 5
        assert all(c.token_count <= 100 for c in chunks)

    def test_invalid_configuration(self) -> None:
        with pytest.raises(ValueError, match="chunk_size"):
            Chunker(TOK, chunk_size=50, overlap=50)

    def test_approximate_tokenizer_fallback(self) -> None:
        tok = ApproximateTokenizer()
        assert tok.count("Hello, world!") == 4
        assert tok.split("a b c d e", 2) == ["a b", "c d", "e"]
