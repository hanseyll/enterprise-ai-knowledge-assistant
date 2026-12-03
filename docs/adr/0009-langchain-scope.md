# ADR 0009: LangChain for orchestration only

**Status:** Accepted

## Context
The core RAG pipeline was built from first principles to make every step explicit and
testable. LangChain is widely used and expected knowledge; we want an honest comparison.

## Decision
`app/infrastructure/langchain_rag` implements the same flow with LCEL:
`{docs: AclRetriever, question} | assign(answer = prompt | llm.with_structured_output) | verify`.
- Retrieval stays ours (`AclRetriever` wraps `RetrievalService`), so tenant/ACL enforcement
  and hybrid search are identical and cannot be bypassed by swapping a LangChain vector store.
- Prompt text, injection-hardened source formatting and citation verification are reused.
- It is an optional extra (`.[langchain]`), not on the request path.

## Consequences
+ Apples-to-apples comparison (docs/FRAMEWORK_COMPARISON.md).
+ Demonstrates where a framework adds value (model abstraction, structured output plumbing,
  tracing via LangSmith) and where it should not own responsibilities (authorization).
- Two implementations to maintain if both were used in production; we would pick one.
