"""Value objects for extracted text, shared by extractors (infrastructure) and chunking."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True, slots=True)
class TextBlock:
    """A paragraph-level unit of text with its provenance."""

    text: str
    page: int | None = None  # 1-based; None when the format has no pages (TXT/DOCX)
    is_heading: bool = False


@dataclass(frozen=True, slots=True)
class ExtractedText:
    blocks: list[TextBlock]
    page_count: int | None = None
    metadata: dict[str, str] = field(default_factory=dict)

    @property
    def char_count(self) -> int:
        return sum(len(b.text) for b in self.blocks)


class TextExtractor(Protocol):
    def extract(self, data: bytes) -> ExtractedText: ...
