import { Fragment, useState } from "react";
import type { Citation, QueryResponse } from "../api/types";
import { formatCost, formatMs, formatNumber, pages } from "../lib/format";
import { AlertIcon } from "./icons";

const CITE = /\[(S\d+)\]/g;

/** "S3" -> "3": markers read like footnote numbers; the accessible name keeps the id. */
const footnote = (id: string) => id.replace(/^S/, "");

function Marker({ id, active, onCite, title }: { id: string; active: boolean; onCite: (id: string) => void; title?: string }) {
  return (
    <button className="cite" aria-label={id} aria-pressed={active} onClick={() => onCite(id)} title={title}>
      {footnote(id)}
    </button>
  );
}

/** Renders answer text with each [S1] marker as a footnote bound to its verified citation. */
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
          // A footnote sits right after its word: drop the space before a marker.
          <Fragment key={i}>{typeof parts[i + 1] === "object" ? p.replace(/ +$/, "") : p}</Fragment>
        ) : (
          <Marker key={i} id={p.id} active={active === p.id} onCite={onCite} title={citations.get(p.id)?.document_title} />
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

/** One answer, laid out like a page: the text on the left, its sources as margin notes. */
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
    <div className="answer">
      <div className="answer-main">
        {response.insufficient_evidence ? (
          <div className="abstain">
            <span className="label">Not enough evidence</span>
            <p>
              None of the documents you can read answer this, so the assistant does not guess. If the answer is in a
              restricted document, another persona may get a different result.
            </p>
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

        {response.retrieved && response.retrieved.length > 0 && (
          <details className="retrieved">
            <summary>The {response.retrieved.length} passages the model was allowed to read</summary>
            <ol>
              {response.retrieved.map((h) => (
                <li key={h.chunk_id}>
                  <strong>{h.document_title}</strong>
                  {h.heading && <span className="faint">, {h.heading}</span>}{" "}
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
      </div>

      <aside className="notes" aria-label="Sources">
        <span className="label">Sources</span>
        {response.citations.length === 0 && <p className="notes-none">No source qualified.</p>}
        {response.citations.map((c) => {
          const where = [pages(c.page_start, c.page_end), `relevance ${c.score.toFixed(2)}`].filter(Boolean).join(" · ");
          return (
            <div key={c.source_id} className={`note${active === c.source_id ? " on" : ""}`}>
              <div className="note-head">
                <Marker id={c.source_id} active={active === c.source_id} onCite={toggle} />
                <span className="note-title">{c.document_title}</span>
              </div>
              <span className="note-where">{where}</span>
              <blockquote>{c.snippet}</blockquote>
              <span
                role="link"
                tabIndex={0}
                className="note-open"
                onClick={() => onOpenSource(c)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") onOpenSource(c);
                }}
              >
                Open in document
              </span>
            </div>
          );
        })}
      </aside>

      <div className="colophon">
        <span>Answered in <b>{formatMs(response.latency_ms.total)}</b></span>
        <span>Tokens <b>{formatNumber(response.usage.total_tokens)}</b></span>
        <span>Cost <b>{formatCost(response.usage.cost_usd)}</b></span>
        {generation && <span>Model <b>{generation.model}</b></span>}
        <span>Prompt <b>{response.prompt_version}</b></span>
        {response.request_id && <span title="Request id, also in the server logs">Request <b>{response.request_id.slice(0, 8)}</b></span>}
      </div>
    </div>
  );
}
