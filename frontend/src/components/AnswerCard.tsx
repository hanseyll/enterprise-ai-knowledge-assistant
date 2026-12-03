import { Fragment, useState } from "react";
import type { Citation, QueryResponse } from "../api/types";
import { formatCost, formatMs, formatNumber, pages } from "../lib/format";
import { AlertIcon } from "./icons";

const CITE = /\[(S\d+)\]/g;

/** Renders answer text with each [S1] marker as a button bound to its verified citation. */
function AnswerText({ text, citations, active, onCite }: {
  text: string;
  citations: Map<string, Citation>;
  active: string | null;
  onCite: (id: string) => void;
}) {
  const parts: (string | { id: string })[] = [];
  let last = 0;
  for (const m of text.matchAll(CITE)) {
    const id = m[1]!;
    if (m.index > last) parts.push(text.slice(last, m.index));
    // Only markers the server verified become links; anything else stays plain text.
    parts.push(citations.has(id) ? { id } : m[0]);
    last = m.index + m[0].length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return (
    <div className="answer-text">
      {parts.map((p, i) =>
        typeof p === "string" ? (
          <Fragment key={i}>{p}</Fragment>
        ) : (
          <button key={i} className="cite" aria-pressed={active === p.id} onClick={() => onCite(p.id)} title={citations.get(p.id)?.document_title}>
            {p.id}
          </button>
        ),
      )}
    </div>
  );
}

// Flags emitted by app/application/rag.py. "no_relevant_sources" is conveyed by the
// abstention block itself, so it gets no extra notice.
const FLAG_TEXT: Record<string, string | null> = {
  question_injection_suspected: "The question looks like an attempt to override the assistant's instructions.",
  source_injection_suspected: "A source document contains instruction-like text; it was treated as data, not obeyed.",
  invalid_citations_removed: "Some citations did not match a provided source and were removed.",
  ungrounded_answer_suppressed: "The model's answer cited no valid source, so it was withheld.",
  no_relevant_sources: null,
};

export function AnswerCard({ response, onOpenSource }: {
  response: QueryResponse;
  onOpenSource: (c: Citation) => void;
}) {
  const [active, setActive] = useState<string | null>(null);
  const citations = new Map(response.citations.map((c) => [c.source_id, c]));
  const generation = response.usage.by_model.find((m) => m.completion_tokens > 0) ?? response.usage.by_model[0];

  function toggle(id: string) {
    setActive((cur) => (cur === id ? null : id));
  }

  return (
    <div className="card msg-a">
      {response.insufficient_evidence ? (
        <div className="abstain">
          <AlertIcon />
          <div>
            <strong>Not enough evidence</strong>
            <p>
              None of the documents you can access answer this. The assistant abstains instead of guessing. If the
              answer lives in a restricted document, another persona may get a different result.
            </p>
          </div>
        </div>
      ) : (
        <AnswerText text={response.answer} citations={citations} active={active} onCite={toggle} />
      )}

      {response.flags
        .filter((f) => FLAG_TEXT[f] !== null)
        .map((f) => (
          <div key={f} className="notice notice-warn small">
            <AlertIcon /> {FLAG_TEXT[f] ?? f}
          </div>
        ))}

      {response.citations.length > 0 && (
        <div className="sources">
          {response.citations.map((c) => (
            <button
              key={c.source_id}
              className="source"
              aria-pressed={active === c.source_id}
              onClick={() => toggle(c.source_id)}
              onDoubleClick={() => onOpenSource(c)}
            >
              <span className="cite" style={{ margin: 0 }}>{c.source_id}</span>
              <span>
                <span className="source-title">{c.document_title}</span>
                {pages(c.page_start, c.page_end) && <span className="faint small"> · {pages(c.page_start, c.page_end)}</span>}
                <span className="source-snippet">{c.snippet}</span>
                {active === c.source_id && (
                  <span
                    role="link"
                    tabIndex={0}
                    className="small"
                    style={{ color: "var(--accent-text)", fontWeight: 600, display: "inline-block", marginTop: 6 }}
                    onClick={(e) => {
                      e.stopPropagation();
                      onOpenSource(c);
                    }}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.stopPropagation();
                        onOpenSource(c);
                      }
                    }}
                  >
                    Open in document →
                  </span>
                )}
              </span>
              <span className="faint small mono">{c.score.toFixed(3)}</span>
            </button>
          ))}
        </div>
      )}

      {response.retrieved && response.retrieved.length > 0 && (
        <details className="retrieved">
          <summary>Retrieved {response.retrieved.length} passages (what the model was allowed to see)</summary>
          <ol>
            {response.retrieved.map((h) => (
              <li key={h.chunk_id}>
                <strong>{h.document_title}</strong>
                {h.heading && <span className="faint"> · {h.heading}</span>}{" "}
                <span className="mono faint">
                  fused {h.fused_score.toFixed(4)}
                  {h.similarity !== null && ` · cos ${h.similarity.toFixed(3)}`}
                  {h.keyword_rank !== null && ` · kw ${h.keyword_rank.toFixed(3)}`}
                </span>
              </li>
            ))}
          </ol>
        </details>
      )}

      <div className="meta-row">
        <span>Latency <b>{formatMs(response.latency_ms.total)}</b></span>
        <span>Tokens <b>{formatNumber(response.usage.total_tokens)}</b></span>
        <span>Cost <b>{formatCost(response.usage.cost_usd)}</b></span>
        {generation && <span>Model <b className="mono">{generation.model}</b></span>}
        <span>Prompt <b className="mono">{response.prompt_version}</b></span>
        {response.request_id && <span title="Request id, also in the server logs" className="mono">#{response.request_id.slice(0, 8)}</span>}
      </div>
    </div>
  );
}
