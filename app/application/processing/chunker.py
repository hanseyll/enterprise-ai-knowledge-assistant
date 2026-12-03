"""Token-aware, structure-aware chunking with overlap.

Algorithm
---------
1. Flatten blocks into sentence-level *units*, each carrying page and section heading.
   Sentences longer than the chunk size are hard-split on token boundaries.
2. Greedily pack units into chunks of at most ``chunk_size`` tokens.
3. When a chunk closes, the next one starts with the trailing units of the previous chunk
   totalling at most ``overlap`` tokens, so facts straddling a boundary stay retrievable.
4. A new section heading closes the current chunk (without overlap) once the chunk is at
   least ``min_section_tokens`` long, so chunks rarely mix unrelated sections.

Sentence boundaries are never broken except for over-long sentences, which keeps chunks
readable as citations.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.domain.ports import Tokenizer
from app.domain.text import ExtractedText

_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+(?=[\"'(\[A-Z0-9])|\n+")


@dataclass(frozen=True, slots=True)
class ChunkDraft:
    index: int
    content: str
    token_count: int
    page_start: int | None
    page_end: int | None
    heading: str | None


@dataclass(frozen=True, slots=True)
class _Unit:
    text: str
    tokens: int
    page: int | None
    heading: str | None
    block: int
    section_start: bool


class Chunker:
    def __init__(self, tokenizer: Tokenizer, *, chunk_size: int, overlap: int) -> None:
        if chunk_size <= 0 or not 0 <= overlap < chunk_size:
            raise ValueError("require chunk_size > 0 and 0 <= overlap < chunk_size")
        self._tok = tokenizer
        self._size = chunk_size
        self._overlap = overlap
        self._min_section = max(1, chunk_size // 4)

    def chunk(self, extracted: ExtractedText) -> list[ChunkDraft]:
        units = self._units(extracted)
        groups: list[list[_Unit]] = []
        current: list[_Unit] = []
        tokens = 0
        for unit in units:
            section_break = unit.section_start and tokens >= self._min_section
            if current and (tokens + unit.tokens > self._size or section_break):
                groups.append(current)
                current = [] if section_break else self._tail(current, unit.tokens)
                tokens = sum(u.tokens for u in current)
            current.append(unit)
            tokens += unit.tokens
        if current:
            groups.append(current)
        return [self._draft(i, g) for i, g in enumerate(groups)]

    # ------------------------------------------------------------------ helpers

    def _units(self, extracted: ExtractedText) -> list[_Unit]:
        units: list[_Unit] = []
        heading: str | None = None
        pending_section = False
        for block_index, block in enumerate(extracted.blocks):
            if block.is_heading:
                heading = block.text
                pending_section = True
                continue
            for sentence in _SENTENCE_END.split(block.text):
                sentence = sentence.strip()
                if not sentence:
                    continue
                count = self._tok.count(sentence)
                pieces = (
                    [sentence] if count <= self._size else self._tok.split(sentence, self._size)
                )
                for piece in pieces:
                    units.append(
                        _Unit(
                            text=piece,
                            tokens=self._tok.count(piece),
                            page=block.page,
                            heading=heading,
                            block=block_index,
                            section_start=pending_section,
                        )
                    )
                    pending_section = False
        return units

    def _tail(self, units: list[_Unit], incoming: int) -> list[_Unit]:
        """Trailing units for overlap, trimmed so overlap + incoming unit fits the budget."""
        budget = min(self._overlap, self._size - incoming)
        tail: list[_Unit] = []
        total = 0
        for unit in reversed(units):
            if total + unit.tokens > budget:
                break
            tail.insert(0, unit)
            total += unit.tokens
        if len(tail) == len(units):  # never repeat an entire chunk
            tail = tail[1:]
        return tail

    def _draft(self, index: int, units: list[_Unit]) -> ChunkDraft:
        parts: list[str] = []
        previous_block: int | None = None
        for unit in units:
            if previous_block is not None:
                parts.append("\n\n" if unit.block != previous_block else " ")
            parts.append(unit.text)
            previous_block = unit.block
        content = "".join(parts)
        pages = [u.page for u in units if u.page is not None]
        return ChunkDraft(
            index=index,
            content=content,
            token_count=self._tok.count(content),
            page_start=min(pages) if pages else None,
            page_end=max(pages) if pages else None,
            heading=units[0].heading,
        )
