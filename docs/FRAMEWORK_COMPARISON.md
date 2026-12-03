# Custom RAG pipeline vs LangChain

Both implementations live in this repository and share retrieval, prompts and citation
verification, so the comparison is about *orchestration*, not about retrieval quality.

| | Custom (`app/application/rag.py`) | LangChain LCEL (`app/infrastructure/langchain_rag/pipeline.py`) |
|---|---|---|
| Lines of orchestration code | ~250 (incl. verification, logging, metrics) | ~150 (reuses our prompts, retriever and verification) |
| Retrieval | `RetrievalService` (ACL in SQL, hybrid, RRF, rerank) | Same service wrapped as `AclRetriever(BaseRetriever)` |
| Prompt | Plain strings, versioned, nonce-delimited sources | `ChatPromptTemplate` with the same strings |
| Structured output | `response_format=json_schema` (strict) via the SDK | `llm.with_structured_output(GroundedAnswer)` (Pydantic) |
| Model abstraction | `ChatModel` port (~1 method) | `BaseChatModel`: dozens of providers available |
| Retries / timeouts | OpenAI SDK settings, explicit | Provider class settings (`max_retries`, `timeout`) |
| Token + cost accounting | Explicit per stage, persisted to `query_logs` | Callbacks (`get_openai_callback`) or LangSmith; needs wiring to match |
| Tracing | structlog + Prometheus + request id | LangSmith tracing is nearly free to turn on |
| Testing | Protocol fakes, mocked HTTP | `RunnableLambda` stubs; fake chat models lack structured output |
| Typing | mypy `--strict` clean | Runnable generics are loose; needed explicit annotations |
| Failure modes visible in code | Yes: every branch is ours | Partly hidden in framework internals |
| Upgrade risk | Low: few dependencies | High: LangChain's APIs have changed several times in two years (0.1 → 0.2 → 0.3 → 1.x) |

## What LangChain makes easier
- Swapping providers (Anthropic, Bedrock, Azure, local models) without writing adapters.
- Structured output across providers with different native mechanisms.
- Composition of multi-step chains (multi-query, map-reduce summarisation) and agents.
- Observability through LangSmith with little code.

## What it does not (and should not) do here
- **Authorization.** A LangChain `VectorStore` retriever would query the vector table
  without our tenant/ACL predicate unless every call site remembered a metadata filter.
  Wrapping our own retriever keeps the security boundary in one audited place (ADR 0005).
- **Grounding guarantees.** Citation verification is domain logic; we reuse ours.
- **Cost accounting per tenant/user.** Still custom.

## Recommendation
For a production system of this scope I would keep the custom pipeline on the request path:
it is small, explicit, strictly typed and has fewer moving dependencies. LangChain (or
LangGraph) earns its place when we add agentic flows, many providers, or need LangSmith
tracing and evaluation workflows quickly. Whichever framework is used, retrieval and
authorization stay behind our own port.

## Verified vs not verified
- Verified by tests: the LCEL chain composes, renders the same system prompt and
  nonce-delimited sources, strips hallucinated citations, rejects uncited answers, and the
  `AclRetriever` never returns restricted chunks to unauthorized principals
  (`tests/unit/test_langchain_pipeline.py`).
- Not verified: behaviour with a real `ChatOpenAI` model (needs an API key).
