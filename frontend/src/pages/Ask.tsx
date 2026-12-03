import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import type { Citation, SearchMode } from "../api/types";
import { useSession } from "../auth/session";
import { AnswerCard } from "../components/AnswerCard";
import { DocumentDrawer } from "../components/DocumentDrawer";
import { InfoIcon } from "../components/icons";
import { useConversation, type Asker } from "../state/conversation";

const SUGGESTIONS = [
  { q: "How many vacation days can I carry over to next year?", hint: "HR handbook" },
  { q: "What must I do if my laptop is stolen?", hint: "Security policy" },
  { q: "How much does the Business plan cost per user per month?", hint: "Sales group only" },
  { q: "Who has to approve an expense above 5,000 USD?", hint: "Expense policy" },
  { q: "What is the policy on bringing pets to the office?", hint: "In no document, so it abstains" },
];

export function Ask() {
  const { me, persona, info } = useSession();
  const { turns, busy, ask, clear } = useConversation();
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<SearchMode>(info?.default_search_mode ?? "hybrid");
  const [topK, setTopK] = useState(5);
  const [rerank, setRerank] = useState(false);
  const [openSource, setOpenSource] = useState<Citation | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Only follow the conversation; an empty chat should open at the top.
    if (turns.length) endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  const asker: Asker = persona
    ? { id: persona.id, name: persona.name, title: persona.title }
    : { id: "custom", name: me?.user_id ?? "you", title: me?.groups.join(", ") ?? "" };

  function submit(text: string) {
    const q = text.trim();
    if (!q || busy) return;
    setQuestion("");
    void ask(q, asker, { mode, top_k: topK, rerank });
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    submit(question);
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit(question);
    }
  }

  return (
    <div className="chat">
      <div className="chat-scroll">
        <div className="chat-inner">
          {turns.length === 0 ? (
            <div className="welcome">
              <div className="welcome-head">
                <h1>What do you want to know?</h1>
                <p>
                  Answers come only from documents <em>{asker.name}</em> is allowed to read. Each claim carries a numbered
                  note that points to the passage it came from.
                </p>
              </div>
              {info?.offline_providers && (
                <div className="notice notice-warn">
                  <InfoIcon />
                  <span>
                    This instance runs <strong>offline stand-in models</strong>: answers are sentences extracted from the
                    retrieved passages, not text written by an LLM. Retrieval, access control and citation checks are the
                    real pipeline.
                  </span>
                </div>
              )}
              <div className="contents">
                <span className="label">Questions that show how it behaves</span>
                <ol className="suggestions">
                  {SUGGESTIONS.map((s, i) => (
                    <li key={s.q}>
                      <button className="suggestion" onClick={() => submit(s.q)} disabled={busy}>
                        <span className="num">{String(i + 1).padStart(2, "0")}</span>
                        <span className="text">{s.q}</span>
                        <span className="hint">{s.hint}</span>
                      </button>
                    </li>
                  ))}
                </ol>
              </div>
            </div>
          ) : (
            turns.map((t) => (
              <article key={t.id} className="entry">
                <header className="entry-head">
                  <h2 className="q">{t.question}</h2>
                  <p className="byline">
                    <span>
                      Asked as <em>{t.askedBy.name}</em>
                      {t.askedBy.title && `, ${t.askedBy.title}`}
                    </span>
                    <span aria-hidden="true">·</span>
                    <span>
                      {t.params.mode} retrieval{t.params.rerank ? " with rerank" : ""}, {t.params.top_k} passages
                    </span>
                  </p>
                </header>
                {t.status === "pending" && (
                  <p className="thinking" role="status">
                    <span className="spinner" /> Reading the sources and checking each citation…
                  </p>
                )}
                {t.status === "error" && <div className="notice notice-danger" role="status">{t.error}</div>}
                {t.response && <AnswerCard response={t.response} onOpenSource={setOpenSource} />}
              </article>
            ))
          )}
          <div ref={endRef} />
        </div>
      </div>

      <div className="composer-wrap">
        <form className="composer" onSubmit={onSubmit}>
          <div className="composer-box">
            <label>
              <span className="label">Your question</span>
              <textarea
                rows={1}
                value={question}
                maxLength={2000}
                placeholder={`Ask as ${asker.name.split(" ")[0]}…`}
                title="Enter to send, Shift+Enter for a new line"
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={onKeyDown}
                aria-label="Question"
              />
            </label>
            <button className="btn btn-primary" type="submit" disabled={!question.trim() || busy}>
              {busy ? <span className="spinner" /> : null} Ask
            </button>
          </div>
          <div className="composer-opts">
            <span>Retrieval</span>
            <div className="segmented" role="group" aria-label="Retrieval mode">
              {(info?.search_modes ?? ["semantic", "keyword", "hybrid"]).map((m) => (
                <button type="button" key={m} aria-pressed={mode === m} onClick={() => setMode(m)}>
                  {m}
                </button>
              ))}
            </div>
            <label>
              Passages
              <select className="select" value={topK} onChange={(e) => setTopK(Number(e.target.value))}>
                {[3, 5, 8, 10].map((k) => (
                  <option key={k} value={k}>{k}</option>
                ))}
              </select>
            </label>
            <label>
              <input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} /> Rerank
            </label>
            <span className="spacer" />
            {turns.length > 0 && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={clear} disabled={busy}>
                Clear conversation
              </button>
            )}
          </div>
        </form>
      </div>

      {openSource && (
        <DocumentDrawer documentId={openSource.document_id} highlightChunkId={openSource.chunk_id} onClose={() => setOpenSource(null)} />
      )}
    </div>
  );
}
