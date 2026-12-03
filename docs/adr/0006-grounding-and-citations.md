# ADR 0006: Grounded generation with structured outputs and server-side citation checks

**Status:** Accepted

## Context
Users must be able to verify answers. Prompt instructions alone ("cite your sources") are
probabilistic: models invent source ids, cite nothing, or answer from prior knowledge.

## Decision
1. **No evidence, no LLM call.** If retrieval returns nothing above threshold, return the
   insufficient-evidence answer directly (zero cost, zero hallucination surface).
2. **Context packing** in rank order within `MAX_CONTEXT_TOKENS`; chunks that do not fit are
   dropped whole (never truncated) so every citation points at a complete chunk.
3. **Strict structured outputs** (`response_format: json_schema, strict: true`):
   `{answer, citations[], insufficient_evidence}`. Decoding is constrained to the schema, so
   parsing never fails on well-formed responses; truncation (`finish_reason=length`) and
   refusals are surfaced as provider errors.
4. **Verification in code:** inline `[S#]` markers and declared citations are intersected
   with the ids actually provided; unknown ids are stripped (`invalid_citations_removed`);
   an answer with no valid citation is replaced by a fallback (`ungrounded_answer_suppressed`).
5. Citations are returned with document id/title, chunk id, page range and snippet.
6. Prompts are versioned (`PROMPT_VERSION=rag-v1`) and logged with every answer.

## Consequences
+ Citation integrity is guaranteed structurally, not hoped for.
+ The flags make grounding failures measurable in logs/metrics.
- Citation verification proves *attribution to a provided source*, not *entailment*;
  faithfulness is measured offline with Ragas (docs/EVALUATION.md). An NLI/LLM-judge check
  in the request path is a roadmap item (latency/cost trade-off).
