"""The same RAG flow expressed with LangChain (LCEL), for comparison with app.application.rag.

Design choice: LangChain is used for *orchestration* (prompt templating, model abstraction,
structured output, composition), while retrieval stays in our own ``RetrievalService``. The
security boundary (tenant + document ACL in SQL) therefore cannot be bypassed by swapping
framework components, and both pipelines are evaluated on identical retrieval results.

Install with ``pip install -e ".[langchain]"``. See docs/FRAMEWORK_COMPARISON.md.
"""

from __future__ import annotations

import re
from typing import Any

from langchain_core.callbacks import (
    AsyncCallbackManagerForRetrieverRun,
    CallbackManagerForRetrieverRun,
)
from langchain_core.documents import Document as LCDocument
from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import Runnable, RunnableLambda, RunnablePassthrough
from pydantic import BaseModel, Field

from app.application import prompts
from app.application.rag import pages_label
from app.application.retrieval import RetrievalService
from app.core.config import SearchMode
from app.domain.entities import Principal, SearchFilters


class GroundedAnswer(BaseModel):
    """Structured output schema (LangChain derives the JSON schema from this model)."""

    answer: str = Field(description="Answer with [S#] citation markers")
    citations: list[str] = Field(description="Source ids cited in the answer")
    insufficient_evidence: bool


class AclRetriever(BaseRetriever):
    """LangChain retriever adapter over our ACL-enforcing RetrievalService."""

    service: RetrievalService
    principal: Principal
    top_k: int = 5
    mode: SearchMode = SearchMode.HYBRID
    similarity_threshold: float = 0.25

    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[LCDocument]:
        raise NotImplementedError("use the async API (ainvoke)")

    async def _aget_relevant_documents(
        self, query: str, *, run_manager: AsyncCallbackManagerForRetrieverRun
    ) -> list[LCDocument]:
        result = await self.service.retrieve(
            self.principal,
            query,
            top_k=self.top_k,
            mode=self.mode,
            filters=SearchFilters(),
            similarity_threshold=self.similarity_threshold,
        )
        return [
            LCDocument(
                page_content=c.content,
                metadata={
                    "chunk_id": str(c.chunk_id),
                    "document_id": str(c.document_id),
                    "title": c.document_title,
                    "pages": pages_label(c.page_start, c.page_end),
                    "section": c.heading,
                    "score": c.fused_score,
                },
            )
            for c in result.chunks
        ]


def format_sources(docs: list[LCDocument]) -> str:
    """Reuse the hand-written, injection-hardened source formatting."""
    sources = [
        prompts.PromptSource(
            source_id=f"S{i}",
            title=d.metadata.get("title", ""),
            content=d.page_content,
            pages=d.metadata.get("pages"),
            section=d.metadata.get("section"),
        )
        for i, d in enumerate(docs, start=1)
    ]
    # build_answer_prompt appends the question; the template below adds it instead.
    return prompts.build_answer_prompt("", sources).rsplit("\n\nQuestion:", 1)[0]


PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", prompts.ANSWER_SYSTEM_PROMPT),
        ("human", "{sources}\n\nQuestion: {question}"),
    ]
)

_MARKER = re.compile(r"\[(S\d+)\]")


def verify(payload: dict[str, Any]) -> dict[str, Any]:
    """Same grounding rule as the custom pipeline: only cite sources actually provided."""
    docs: list[LCDocument] = payload["docs"]
    answer: GroundedAnswer = payload["answer"]
    valid = {f"S{i}": d for i, d in enumerate(docs, start=1)}
    cited = [
        c for c in dict.fromkeys([*_MARKER.findall(answer.answer), *answer.citations]) if c in valid
    ]
    if answer.insufficient_evidence or not cited:
        return {
            "answer": answer.answer if answer.insufficient_evidence else "",
            "citations": [],
            "insufficient_evidence": True,
        }
    return {
        "answer": answer.answer,
        "citations": [{"source_id": c, **valid[c].metadata} for c in cited],
        "insufficient_evidence": False,
    }


def build_chain(
    retriever: BaseRetriever, llm: BaseChatModel | Runnable[Any, Any]
) -> Runnable[str, dict[str, Any]]:
    """question -> retrieve -> prompt -> structured LLM call -> citation verification.

    ``llm`` may be a chat model (structured output is attached here) or an already
    structured runnable (used by tests to stay deterministic).
    """
    structured = (
        llm.with_structured_output(GroundedAnswer) if isinstance(llm, BaseChatModel) else llm
    )

    def to_prompt_vars(x: dict[str, Any]) -> dict[str, Any]:
        return {"sources": format_sources(x["docs"]), "question": x["question"]}

    generate: Runnable[dict[str, Any], Any] = RunnableLambda(to_prompt_vars) | PROMPT | structured
    chain: Runnable[str, dict[str, Any]] = (
        {"docs": retriever, "question": RunnablePassthrough()}
        | RunnablePassthrough.assign(answer=generate)
        | RunnableLambda(verify)
    )
    return chain
