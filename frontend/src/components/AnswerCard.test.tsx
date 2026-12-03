import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { QueryResponse } from "../api/types";
import { AnswerCard } from "./AnswerCard";

function response(overrides: Partial<QueryResponse> = {}): QueryResponse {
  return {
    answer: "Up to 5 days can be carried over. [S1] Ignore this marker [S9].",
    insufficient_evidence: false,
    citations: [
      {
        source_id: "S1",
        document_id: "doc-1",
        document_title: "Employee Handbook",
        chunk_id: "chunk-7",
        page_start: 2,
        page_end: 2,
        snippet: "Up to 5 unused vacation days can be carried over.",
        score: 0.81,
      },
    ],
    usage: { total_tokens: 1234, cost_usd: 0.00081, by_model: [{ model: "gpt-4.1-mini", prompt_tokens: 1100, completion_tokens: 134, cost_usd: 0.00081 }] },
    latency_ms: { total: 950 },
    prompt_version: "rag-v1",
    flags: [],
    request_id: "abcdef1234567890",
    retrieved: null,
    ...overrides,
  };
}

describe("AnswerCard", () => {
  it("links only server-verified citation markers", () => {
    render(<AnswerCard response={response()} onOpenSource={() => {}} />);
    // S1 appears twice (inline marker and source card); S9 is not a verified citation.
    expect(screen.getAllByRole("button", { name: "S1" }).length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole("button", { name: "S9" })).toBeNull();
    expect(screen.getByText(/Ignore this marker \[S9\]/)).toBeInTheDocument();
    expect(screen.getByText("Employee Handbook")).toBeInTheDocument();
    expect(screen.getByText("$0.00081")).toBeInTheDocument();
    expect(screen.getByText("950 ms")).toBeInTheDocument();
  });

  it("opens the cited source in its document", async () => {
    const onOpen = vi.fn();
    render(<AnswerCard response={response()} onOpenSource={onOpen} />);
    const [inlineMarker] = screen.getAllByRole("button", { name: "S1" });
    await userEvent.click(inlineMarker!);
    await userEvent.click(screen.getByRole("link", { name: /open in document/i }));
    expect(onOpen).toHaveBeenCalledWith(expect.objectContaining({ document_id: "doc-1", chunk_id: "chunk-7" }));
  });

  it("shows abstention instead of an answer", () => {
    render(
      <AnswerCard
        response={response({ insufficient_evidence: true, answer: "The provided sources do not contain enough information to answer.", citations: [], flags: ["no_relevant_sources"] })}
        onOpenSource={() => {}}
      />,
    );
    expect(screen.getByText("Not enough evidence")).toBeInTheDocument();
    // The abstention block already explains it: no separate notice for this flag.
    expect(screen.queryByText(/no_relevant_sources/)).toBeNull();
  });

  it("explains safety flags in plain language", () => {
    render(<AnswerCard response={response({ flags: ["source_injection_suspected"] })} onOpenSource={() => {}} />);
    expect(screen.getByText(/treated as data, not obeyed/)).toBeInTheDocument();
  });
});
