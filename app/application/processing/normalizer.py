"""Text normalization applied between extraction and chunking."""

from __future__ import annotations

import re
import unicodedata

from app.domain.text import ExtractedText, TextBlock

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​-‍﻿]")
_HYPHEN_BREAK = re.compile(r"(\w)-\n(\w)")
_SOFT_BREAK = re.compile(r"(?<!\n)\n(?!\n)")
_SPACES = re.compile(r"[ \t ]+")


def normalize_text(text: str) -> str:
    """NFKC, strip control/zero-width chars, re-join hyphenated line breaks (PDF artefact),
    unwrap hard-wrapped lines and collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text)
    text = _HYPHEN_BREAK.sub(r"\1\2", text)
    text = _SOFT_BREAK.sub(" ", text)
    text = _SPACES.sub(" ", text)
    return "\n".join(line.strip() for line in text.split("\n")).strip()


def normalize(extracted: ExtractedText) -> ExtractedText:
    blocks = []
    for block in extracted.blocks:
        text = normalize_text(block.text)
        if text:
            blocks.append(TextBlock(text, page=block.page, is_heading=block.is_heading))
    return ExtractedText(
        blocks=blocks, page_count=extracted.page_count, metadata=extracted.metadata
    )
