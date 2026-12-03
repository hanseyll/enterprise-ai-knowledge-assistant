from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("langchain_core", reason="install the [langchain] extra")

from langchain_core.prompt_values import ChatPromptValue
from langchain_core.runnables import RunnableLambda

from app.container import Container
from app.domain.entities import Role, Visibility
from app.infrastructure.langchain_rag.pipeline import (
    AclRetriever,
    GroundedAnswer,
    build_chain,
)
from tests.conftest import principal

ALICE = principal("alice", roles=(Role.EDITOR,))
OUTSIDER = principal("carol", roles=(Role.VIEWER,))


async def seed(c: Container) -> None:
    for name, body, vis, groups in [
        (
            "travel.md",
            "# Travel\nBusiness class is allowed for flights longer than 6 hours.",
            Visibility.TENANT,
            (),
        ),
        (
            "m&a.md",
            "# Acquisition\nProject Falcon acquires Initech for 40M.",
            Visibility.RESTRICTED,
            ("board",),
        ),
    ]:
        doc = await c.documents.upload(
            ALICE,
            filename=name,
            data=body.encode(),
            title=None,
            visibility=vis,
            allowed_groups=groups,
            tags=(),
        )
        await c.ingestion.process_document(doc.id)


class RecordingLLM:
    """Deterministic structured-output stand-in that records the rendered prompt."""

    def __init__(self, answer: GroundedAnswer) -> None:
        self.answer = answer
        self.prompts: list[ChatPromptValue] = []

    def runnable(self) -> RunnableLambda[Any, GroundedAnswer]:
        def _call(prompt: ChatPromptValue) -> GroundedAnswer:
            self.prompts.append(prompt)
            return self.answer

        return RunnableLambda(_call)


async def test_chain_answers_with_verified_citations(container: Container) -> None:
    await seed(container)
    llm = RecordingLLM(
        GroundedAnswer(
            answer="Allowed over 6 hours [S1] [S7].",
            citations=["S1", "S7"],
            insufficient_evidence=False,
        )
    )
    retriever = AclRetriever(
        service=container.retrieval, principal=ALICE, top_k=3, similarity_threshold=0.0
    )
    result = await build_chain(retriever, llm.runnable()).ainvoke("When is business class allowed?")
    assert result["insufficient_evidence"] is False
    assert [c["source_id"] for c in result["citations"]] == ["S1"]  # S7 was never provided
    messages = llm.prompts[0].to_messages()
    assert messages[0].type == "system" and "ONLY the sources" in messages[0].content
    assert "<sources nonce=" in messages[1].content


async def test_acl_still_enforced_through_langchain(container: Container) -> None:
    await seed(container)
    retriever = AclRetriever(
        service=container.retrieval, principal=OUTSIDER, top_k=5, similarity_threshold=0.0
    )
    docs = await retriever.ainvoke("Project Falcon acquisition Initech")
    assert all("Initech" not in d.page_content for d in docs)


async def test_uncited_answer_is_rejected(container: Container) -> None:
    await seed(container)
    llm = RecordingLLM(
        GroundedAnswer(answer="Always business class.", citations=[], insufficient_evidence=False)
    )
    retriever = AclRetriever(service=container.retrieval, principal=ALICE, similarity_threshold=0.0)
    result = await build_chain(retriever, llm.runnable()).ainvoke("When is business class allowed?")
    assert result["insufficient_evidence"] is True and result["citations"] == []
