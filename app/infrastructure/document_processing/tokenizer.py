"""Tokenizer adapters. Chunk sizes are measured in model tokens, not characters."""

from __future__ import annotations

import re

import structlog

log = structlog.get_logger(__name__)

_APPROX_TOKEN = re.compile(r"\w+|[^\w\s]", re.UNICODE)


class TiktokenTokenizer:
    """Exact BPE token counts for OpenAI models (o200k_base for the gpt-4.1/4o families)."""

    def __init__(self, encoding_name: str) -> None:
        import tiktoken

        self._encoding = tiktoken.get_encoding(encoding_name)

    def count(self, text: str) -> int:
        return len(self._encoding.encode(text, disallowed_special=()))

    def split(self, text: str, max_tokens: int) -> list[str]:
        ids = self._encoding.encode(text, disallowed_special=())
        return [
            self._encoding.decode(ids[i : i + max_tokens]) for i in range(0, len(ids), max_tokens)
        ]


class ApproximateTokenizer:
    """Regex word/punctuation tokenizer. Used when the BPE vocabulary cannot be loaded
    (e.g. no network on first run). Counts are within ~10-30% of BPE for English prose."""

    def count(self, text: str) -> int:
        return len(_APPROX_TOKEN.findall(text))

    def split(self, text: str, max_tokens: int) -> list[str]:
        matches = list(_APPROX_TOKEN.finditer(text))
        if not matches:
            return [text] if text.strip() else []
        pieces: list[str] = []
        for i in range(0, len(matches), max_tokens):
            window = matches[i : i + max_tokens]
            pieces.append(text[window[0].start() : window[-1].end()])
        return pieces


def build_tokenizer(encoding_name: str) -> TiktokenTokenizer | ApproximateTokenizer:
    try:
        return TiktokenTokenizer(encoding_name)
    except Exception as exc:  # network/cache failures surface as various exception types
        log.warning("tokenizer.fallback", encoding=encoding_name, error=str(exc))
        return ApproximateTokenizer()
