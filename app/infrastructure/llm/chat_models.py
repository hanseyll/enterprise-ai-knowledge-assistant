"""Chat model adapters: OpenAI (structured outputs) and an offline extractive stand-in."""

from __future__ import annotations

import json
import re
from typing import Any

import openai

from app.domain.entities import TokenUsage
from app.domain.errors import ProviderError
from app.domain.ports import ChatResult, Tokenizer


class OpenAIChatModel:
    """Chat Completions with ``response_format=json_schema`` (strict).

    Strict structured outputs constrain decoding to the schema, so the response is always
    parseable JSON with the required keys; we still validate semantics (e.g. that cited ids
    exist) in the application layer, because a schema cannot express grounding.
    """

    def __init__(
        self, client: openai.AsyncOpenAI, *, model: str, temperature: float | None
    ) -> None:
        self._client = client
        self._model = model
        # Reasoning models reject a temperature parameter.
        self._temperature = None if model.startswith(("o1", "o3", "o4", "gpt-5")) else temperature

    @property
    def model(self) -> str:
        return self._model

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_output_tokens: int,
    ) -> ChatResult:
        try:
            response = await self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "schema": schema, "strict": True},
                },
                temperature=self._temperature if self._temperature is not None else openai.omit,
                max_completion_tokens=max_output_tokens,
            )
        except openai.APIError as exc:
            raise ProviderError(f"chat completion failed: {type(exc).__name__}") from exc

        choice = response.choices[0]
        if choice.finish_reason == "length":
            raise ProviderError("chat completion truncated (max_output_tokens too low)")
        if getattr(choice.message, "refusal", None):
            raise ProviderError("model refused the request")
        try:
            data = json.loads(choice.message.content or "")
        except json.JSONDecodeError as exc:
            raise ProviderError("model returned invalid JSON") from exc
        usage = response.usage
        return ChatResult(
            data=data,
            usage=TokenUsage(
                model=response.model or self._model,
                prompt_tokens=usage.prompt_tokens if usage else 0,
                completion_tokens=usage.completion_tokens if usage else 0,
            ),
        )


_SOURCE = re.compile(
    r'<source id="(?P<id>S\d+)"[^>]*>\n(?P<body>.*?)\n</source id="(?P=id)"', re.DOTALL
)
_PASSAGE = re.compile(r'<passage id="(?P<id>[^"]+)">\n(?P<body>.*?)\n</passage>', re.DOTALL)
_WORDS = re.compile(r"[a-z0-9]+")
_SENTENCES = re.compile(r"(?<=[.!?])\s+")
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "to",
        "was",
        "we",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
        "you",
        "your",
        "our",
        "my",
    ]
)


def _terms(text: str) -> set[str]:
    return {w for w in _WORDS.findall(text.lower()) if w not in _STOP and len(w) > 1}


class ExtractiveChatModel:
    """Deterministic offline stand-in for an LLM. **It is not a language model.**

    It reads the real prompt produced by the application layer (so the prompt format is
    exercised end to end), selects the source sentences with the highest term overlap with the
    question and returns them verbatim with [S#] citations. Used for tests, CI and keyless
    local demos; production configuration rejects it.
    """

    def __init__(self, tokenizer: Tokenizer, *, max_sentences: int = 3) -> None:
        self._tok = tokenizer
        self._max_sentences = max_sentences

    @property
    def model(self) -> str:
        return "extractive-offline-v1"

    async def complete_json(
        self,
        *,
        system: str,
        user: str,
        schema_name: str,
        schema: dict[str, Any],
        max_output_tokens: int,
    ) -> ChatResult:
        if schema_name == "grounded_answer":
            data = self._answer(user)
        elif schema_name == "rerank_scores":
            data = self._rerank(user)
        elif schema_name == "query_rewrite":
            query = user.split("Question:", 1)[-1].strip()
            data = {"query": query}
        else:
            raise ProviderError(f"extractive model does not support schema {schema_name}")
        usage = TokenUsage(
            self.model,
            prompt_tokens=self._tok.count(system) + self._tok.count(user),
            completion_tokens=self._tok.count(json.dumps(data)),
        )
        return ChatResult(data=data, usage=usage)

    def _answer(self, prompt: str) -> dict[str, Any]:
        question = prompt.rsplit("Question:", 1)[-1].strip()
        q_terms = _terms(question)
        scored: list[tuple[float, int, str, str]] = []
        for order, match in enumerate(_SOURCE.finditer(prompt)):
            for sentence in _SENTENCES.split(match.group("body")):
                overlap = len(q_terms & _terms(sentence))
                if overlap:
                    # prefer higher overlap, then earlier (better-ranked) sources
                    scored.append((overlap / (len(q_terms) or 1), -order, match["id"], sentence))
        scored.sort(reverse=True)
        best = [s for s in scored if s[0] >= 0.34][: self._max_sentences]
        if not best:
            return {
                "answer": "The provided sources do not contain enough information to answer.",
                "citations": [],
                "insufficient_evidence": True,
            }
        answer = " ".join(f"{sentence.strip()} [{sid}]" for _, _, sid, sentence in best)
        citations = sorted({sid for _, _, sid, _ in best}, key=lambda s: int(s[1:]))
        return {"answer": answer, "citations": citations, "insufficient_evidence": False}

    def _rerank(self, prompt: str) -> dict[str, Any]:
        query = prompt.split("\n", 1)[0].removeprefix("Query:").strip()
        q_terms = _terms(query)
        scores = []
        for match in _PASSAGE.finditer(prompt):
            overlap = len(q_terms & _terms(match.group("body")))
            scores.append(
                {"id": match["id"], "score": round(10 * overlap / (len(q_terms) or 1), 2)}
            )
        return {"scores": scores}
