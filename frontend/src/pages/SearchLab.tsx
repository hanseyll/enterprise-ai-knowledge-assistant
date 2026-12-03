import { useState, type FormEvent } from "react";
import { api, describeError } from "../api/client";
import type { SearchHit, SearchMode, SearchResponse } from "../api/types";
import { useSession } from "../auth/session";
import { SearchIcon } from "../components/icons";
import { formatMs } from "../lib/format";

const MODES: { mode: SearchMode; title: string; explain: string }[] = [
  { mode: "semantic", title: "Semantic", explain: "Cosine similarity between embeddings (pgvector HNSW)." },
  { mode: "keyword", title: "Keyword", explain: "PostgreSQL full-text search: stemming, stopwords, ts_rank." },
  { mode: "hybrid", title: "Hybrid (RRF)", explain: "Reciprocal Rank Fusion of both lists: rank-based, no score calibration." },
];

function score(hit: SearchHit, mode: SearchMode): number {
  if (mode === "semantic") return hit.similarity ?? 0;
  if (mode === "keyword") return hit.keyword_rank ?? 0;
  return hit.fused_score;
}

type Result = { response?: SearchResponse; error?: string };

export function SearchLab() {
  const { persona, me } = useSession();
  const [query, setQuery] = useState("time off I can move to next year");
  const [topK, setTopK] = useState(5);
  const [threshold, setThreshold] = useState(0);
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Partial<Record<SearchMode, Result>>>({});

  async function run(e: FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    const entries = await Promise.all(
      MODES.map(async ({ mode }) => {
        try {
          return [mode, { response: await api.search(query, { mode, top_k: topK, similarity_threshold: threshold }) }] as const;
        } catch (err) {
          return [mode, { error: describeError(err) }] as const;
        }
      }),
    );
    setResults(Object.fromEntries(entries));
    setBusy(false);
  }

  // Documents found by every mode are marked, to make agreement and disagreement visible.
  const docSets = MODES.map(({ mode }) => new Set(results[mode]?.response?.results.map((h) => h.document_id) ?? []));
  const inAll = (id: string) => docSets.every((s) => s.has(id));

  return (
    <div className="content">
      <div className="page">
        <div className="page-head">
          <div>
            <h1>Search lab</h1>
            <p>
              Retrieval only, no generation: compare what each strategy returns for the same query, under{" "}
              {persona?.name ?? me?.user_id}'s permissions.
            </p>
          </div>
        </div>

        <form className="card card-pad" onSubmit={(e) => void run(e)} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input className="input" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Try a paraphrase…" aria-label="Query" />
            <button className="btn btn-primary" type="submit" disabled={busy || !query.trim()}>
              {busy ? <span className="spinner" /> : <SearchIcon />} Compare
            </button>
          </div>
          <div className="row small muted">
            <label className="row" style={{ gap: 6 }}>
              Top-k
              <select className="select" style={{ width: "auto", padding: "3px 8px" }} value={topK} onChange={(e) => setTopK(Number(e.target.value))}>
                {[3, 5, 10].map((k) => (
                  <option key={k} value={k}>{k}</option>
                ))}
              </select>
            </label>
            <label className="row" style={{ gap: 6 }}>
              Similarity threshold
              <input type="range" min={0} max={0.6} step={0.05} value={threshold} onChange={(e) => setThreshold(Number(e.target.value))} />
              <span className="mono">{threshold.toFixed(2)}</span>
            </label>
            <span className="faint">Paraphrases ("time off" vs "vacation days") are where semantic search earns its keep.</span>
          </div>
        </form>

        <div className="lab-cols">
          {MODES.map(({ mode, title, explain }) => {
            const r = results[mode];
            const hits = r?.response?.results ?? [];
            const max = Math.max(...hits.map((h) => score(h, mode)), 1e-9);
            return (
              <section key={mode} className="card lab-col">
                <h3>
                  {title}
                  {r?.response && <span className="badge mono">{formatMs(r.response.timings_ms.total)}</span>}
                </h3>
                <div className="small faint">{explain}</div>
                {r?.error && <div className="notice notice-danger small">{r.error}</div>}
                {r?.response && hits.length === 0 && <div className="empty small">No results above the threshold.</div>}
                {hits.map((h, i) => (
                  <div key={h.chunk_id} className={`hit${inAll(h.document_id) ? " relevant-doc" : ""}`} title={inAll(h.document_id) ? "Found by all three modes" : undefined}>
                    <div className="row" style={{ justifyContent: "space-between", flexWrap: "nowrap" }}>
                      <strong>{i + 1}. {h.document_title}</strong>
                      <span className="mono faint">{score(h, mode).toFixed(mode === "hybrid" ? 4 : 3)}</span>
                    </div>
                    <div className="scorebar"><i style={{ width: `${Math.max(4, (score(h, mode) / max) * 100)}%` }} /></div>
                    {h.heading && <div className="small faint">{h.heading}</div>}
                    <div className="hit-content">{h.content}</div>
                  </div>
                ))}
                {!r && <div className="empty small">Run a query to compare.</div>}
              </section>
            );
          })}
        </div>
      </div>
    </div>
  );
}
