import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { App } from "./App";
import type { Persona, QueryResponse, ServiceInfo } from "./api/types";
import { SessionProvider } from "./auth/session";
import { ConversationProvider } from "./state/conversation";
import { mockApi } from "./test/fetch";

const INFO: ServiceInfo = {
  version: "0.1.0",
  environment: "test",
  embedding_model: "text-embedding-3-small",
  chat_model: "gpt-4.1-mini",
  offline_providers: false,
  search_modes: ["semantic", "keyword", "hybrid"],
  default_search_mode: "hybrid",
  uploads_enabled: true,
  max_upload_mb: 20,
  uploads_private: false,
  upload_retention_hours: null,
  uploads_per_day: null,
  demo_auth_enabled: true,
};

const CAROL: Persona = {
  id: "carol",
  name: "Carol Diaz",
  title: "Sales · Viewer",
  description: "Sales group.",
  roles: ["viewer"],
  groups: ["sales"],
};

// A JWT whose payload only carries exp (the UI never trusts it beyond scheduling sign-out).
const TOKEN = `x.${btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600 }))}.y`;

const ANSWER: QueryResponse = {
  answer: "The Business plan costs 199 USD per user per month. [S1]",
  insufficient_evidence: false,
  citations: [
    { source_id: "S1", document_id: "d1", document_title: "Product Pricing 2026", chunk_id: "c1", page_start: null, page_end: null, snippet: "Business: 199 USD per user per month", score: 0.9 },
  ],
  usage: { total_tokens: 900, cost_usd: 0.0005, by_model: [] },
  latency_ms: { total: 420 },
  prompt_version: "rag-v1",
  flags: [],
  request_id: "req-1",
  retrieved: null,
};

const ALICE: Persona = {
  id: "alice",
  name: "Alice Moreno",
  title: "People Ops · Editor",
  description: "Can upload documents.",
  roles: ["editor"],
  groups: ["hr"],
};

function renderApp(path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <SessionProvider>
        <ConversationProvider>
          <App />
        </ConversationProvider>
      </SessionProvider>
    </MemoryRouter>,
  );
}

describe("App", () => {
  it("signs in as a persona and answers with a citation", async () => {
    const { calls } = mockApi({
      "GET /v1/info": () => ({ body: INFO }),
      "GET /v1/demo/personas": () => ({ body: [CAROL] }),
      "POST /v1/demo/token": () => ({ body: { access_token: TOKEN, token_type: "bearer", expires_in: 3600, persona: "carol" } }),
      "GET /v1/me": () => ({ body: { user_id: "carol", tenant_id: "acme", roles: ["viewer"], groups: ["sales"], can_upload: false } }),
      "POST /v1/query": () => ({ body: ANSWER }),
    });
    renderApp();

    await userEvent.click(await screen.findByRole("button", { name: /Carol Diaz/ }));
    const box = await screen.findByRole("textbox", { name: "Question" });
    expect(calls.find((c) => c.path === "/v1/demo/token")?.body).toEqual({ persona: "carol" });

    await userEvent.type(box, "How much is the Business plan?{Enter}");
    expect(await screen.findByText(/199 USD per user per month\./)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "How much is the Business plan?" })).toBeInTheDocument();
    expect(screen.getByText("Carol Diaz", { selector: ".byline em" })).toBeInTheDocument();
    expect(screen.getByText("Product Pricing 2026")).toBeInTheDocument();
    const query = calls.find((c) => c.path === "/v1/query")!;
    expect(query.headers.Authorization).toBe(`Bearer ${TOKEN}`);
    expect(query.body).toMatchObject({ question: "How much is the Business plan?", mode: "hybrid" });
    // The session survives a reload of the tab.
    expect(sessionStorage.getItem("knowledge-assistant.session")).toContain("carol");
  });

  it("returns to sign-in when the token is rejected", async () => {
    sessionStorage.setItem(
      "knowledge-assistant.session",
      JSON.stringify({ token: TOKEN, personaId: "carol", expiresAt: Date.now() + 60_000 }),
    );
    mockApi({
      "GET /v1/info": () => ({ body: INFO }),
      "GET /v1/demo/personas": () => ({ body: [CAROL] }),
      "GET /v1/me": () => ({ status: 401, body: { error: { code: "unauthenticated", message: "invalid token" } } }),
    });
    renderApp();
    expect(await screen.findByRole("button", { name: /Carol Diaz/ })).toBeInTheDocument();
    await waitFor(() => expect(sessionStorage.getItem("knowledge-assistant.session")).toBeNull());
  });

  it("offers token sign-in when demo personas are disabled", async () => {
    mockApi({ "GET /v1/info": () => ({ body: { ...INFO, demo_auth_enabled: false } }) });
    renderApp();
    expect(await screen.findByLabelText("Access token")).toBeInTheDocument();
  });

  it("keeps one identity per persona when switching back and forth", async () => {
    let issued = 0;
    const { calls } = mockApi({
      "GET /v1/info": () => ({ body: INFO }),
      "GET /v1/demo/personas": () => ({ body: [ALICE, CAROL] }),
      "POST /v1/demo/token": (call) => {
        issued += 1;
        const persona = (call.body as { persona: string }).persona;
        return { body: { access_token: `${TOKEN}${issued}`, token_type: "bearer", expires_in: 3600, persona } };
      },
      "GET /v1/me": (call) => ({
        body: { user_id: `visitor-${call.headers.Authorization}`, tenant_id: "acme", roles: ["viewer"], groups: [], can_upload: false },
      }),
    });
    renderApp();
    const user = userEvent.setup();

    await user.click(await screen.findByRole("button", { name: /Alice Moreno/ }));
    async function switchTo(name: RegExp) {
      await user.click(await screen.findByRole("button", { expanded: false }));
      await user.click(screen.getByRole("menuitem", { name }));
      await waitFor(() => expect(screen.queryByRole("menu")).toBeNull());
    }
    await switchTo(/Carol Diaz/);
    await switchTo(/Alice Moreno/);

    // Two personas, two tokens: returning to Alice reuses hers instead of a new identity.
    expect(calls.filter((c) => c.path === "/v1/demo/token").map((c) => c.body)).toEqual([{ persona: "alice" }, { persona: "carol" }]);
    const lastMe = calls.filter((c) => c.path === "/v1/me").at(-1)!;
    expect(lastMe.headers.Authorization).toBe(`Bearer ${TOKEN}1`);
  });

  it("tells visitors their uploads are private and temporary", async () => {
    sessionStorage.setItem(
      "knowledge-assistant.session",
      JSON.stringify({ token: TOKEN, personaId: "alice", expiresAt: Date.now() + 60_000 }),
    );
    mockApi({
      "GET /v1/info": () => ({ body: { ...INFO, uploads_private: true, upload_retention_hours: 24, uploads_per_day: 5 } }),
      "GET /v1/demo/personas": () => ({ body: [ALICE] }),
      "GET /v1/me": () => ({ body: { user_id: "alice-1a2b", tenant_id: "acme", roles: ["editor"], groups: ["hr"], can_upload: true } }),
      "GET /v1/documents": () => ({ body: { items: [], limit: 200, offset: 0 } }),
    });
    renderApp();
    await userEvent.click(await screen.findByRole("link", { name: /Catalogue/ }));
    const note = await screen.findByRole("note");
    expect(note).toHaveTextContent("Private to you.");
    expect(note).toHaveTextContent("deleted after 24 hours");
    expect(note).toHaveTextContent("5 uploads per day");
    expect(screen.queryByLabelText("Who can read it")).toBeNull();
  });

  it("shows a not-found page for unknown paths", async () => {
    sessionStorage.setItem(
      "knowledge-assistant.session",
      JSON.stringify({ token: TOKEN, personaId: "carol", expiresAt: Date.now() + 60_000 }),
    );
    mockApi({
      "GET /v1/info": () => ({ body: INFO }),
      "GET /v1/demo/personas": () => ({ body: [CAROL] }),
      "GET /v1/me": () => ({ body: { user_id: "carol-1a2b", tenant_id: "acme", roles: ["viewer"], groups: ["sales"], can_upload: false } }),
    });
    renderApp("/nowhere");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
    expect(screen.getByText("/nowhere")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Go to Ask" })).toHaveAttribute("href", "/");
  });
});
