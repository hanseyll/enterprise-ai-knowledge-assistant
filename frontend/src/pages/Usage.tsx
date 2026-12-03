import { useEffect, useState } from "react";
import { api, describeError } from "../api/client";
import type { UsageReport } from "../api/types";
import { useSession } from "../auth/session";
import { formatCost, formatMs, formatNumber } from "../lib/format";

const RANGES = [7, 30, 90];

export function Usage() {
  const { me, persona, info } = useSession();
  const [days, setDays] = useState(30);
  const [report, setReport] = useState<UsageReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setReport(null);
    api
      .usage(days)
      .then((r) => !cancelled && setReport(r))
      .catch((e: unknown) => !cancelled && setError(describeError(e)));
    return () => {
      cancelled = true;
    };
  }, [days, me?.user_id]);

  const rows = report?.rows ?? [];
  const tokens = rows.reduce((n, r) => n + r.prompt_tokens + r.completion_tokens + r.embedding_tokens, 0);
  const abstained = rows.reduce((n, r) => n + r.insufficient_evidence, 0);
  const avgLatency = report && report.total_queries
    ? rows.reduce((n, r) => n + r.avg_latency_ms * r.queries, 0) / report.total_queries
    : undefined;

  return (
    <div className="content">
      <div className="page">
        <div className="page-head">
          <div>
            <h1>Usage &amp; cost</h1>
            <p>
              Every answer is logged with its token counts and estimated cost (from the server's price table). Showing{" "}
              {persona?.name ?? me?.user_id}'s queries.
            </p>
          </div>
          <div className="segmented" role="group" aria-label="Period">
            {RANGES.map((d) => (
              <button key={d} aria-pressed={days === d} onClick={() => setDays(d)}>
                {d} days
              </button>
            ))}
          </div>
        </div>

        {info?.offline_providers && (
          <div className="notice small">Offline models cost nothing, so cost stays at $0 here. Token counts are still real.</div>
        )}
        {error && <div className="notice notice-danger">{error}</div>}

        <div className="stats">
          <div className="stat"><span className="stat-label">Questions</span><span className="stat-value">{report ? formatNumber(report.total_queries) : "–"}</span></div>
          <div className="stat"><span className="stat-label">Estimated cost</span><span className="stat-value">{report ? formatCost(report.total_cost_usd) : "–"}</span></div>
          <div className="stat"><span className="stat-label">Tokens</span><span className="stat-value">{report ? formatNumber(tokens) : "–"}</span></div>
          <div className="stat"><span className="stat-label">Avg latency</span><span className="stat-value">{formatMs(avgLatency)}</span></div>
          <div className="stat"><span className="stat-label">Abstained</span><span className="stat-value">{report ? formatNumber(abstained) : "–"}</span></div>
        </div>

        <div className="card table-wrap">
          {report === null && !error ? (
            <div className="empty"><span className="spinner" /></div>
          ) : rows.length === 0 ? (
            <div className="empty"><strong>No questions in this period</strong><span>Answers you get on the Ask page are logged here with their tokens and cost.</span></div>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Day</th>
                  <th>Model</th>
                  <th className="num">Questions</th>
                  <th className="num">Prompt</th>
                  <th className="num">Completion</th>
                  <th className="num">Embedding</th>
                  <th className="num">Avg latency</th>
                  <th className="num">Cost</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={`${r.day}-${r.chat_model}`} style={{ cursor: "default" }}>
                    <td>{r.day}</td>
                    <td className="mono">{r.chat_model}</td>
                    <td className="num">{formatNumber(r.queries)}</td>
                    <td className="num">{formatNumber(r.prompt_tokens)}</td>
                    <td className="num">{formatNumber(r.completion_tokens)}</td>
                    <td className="num">{formatNumber(r.embedding_tokens)}</td>
                    <td className="num">{formatMs(r.avg_latency_ms)}</td>
                    <td className="num">{formatCost(r.cost_usd)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}
