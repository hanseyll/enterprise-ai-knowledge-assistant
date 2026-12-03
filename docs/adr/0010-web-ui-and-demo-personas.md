# ADR 0010: Web UI served by the API; demo sign-in with server-defined personas

**Status:** Accepted

## Context
The project needs a browser UI that a visitor can use in seconds, and a public deployment.
Two questions: where the UI is hosted, and how a visitor authenticates when there is no
corporate identity provider (ADR 0005 assumes one).

## Decision
- **UI:** React + TypeScript + Vite single-page app in `frontend/`. No server-side rendering:
  all logic already lives behind the API.
- **Hosting:** FastAPI serves the production build (`frontend/dist`) from the same origin
  (`app/api/spa.py`). One container, one URL, no CORS. Fingerprinted assets are served
  from `/assets`. Every other non-API GET path falls back to `index.html`, so client
  routes survive a reload. API prefixes (`/v1`, `/docs`, `/health`, `/metrics`) are never
  shadowed. Paths are resolved and checked to stay inside the build directory. In
  development, Vite proxies `/v1` to the API, so the browser still sees one origin.
- **Demo sign-in:** `DEMO_AUTH_ENABLED=true` exposes `POST /v1/demo/token`, which mints a
  short-lived token (default 60 min) for one of a fixed list of personas defined in
  `app/demo.py`. Callers choose *which* persona, never the claims: extra fields are
  rejected (422) and unknown personas return 404. The personas exist to make
  document-level ACL visible: Carol (sales) can read the price list, Bob (finance) gets
  "insufficient evidence" for the same question.
- **Token storage in the browser:** `sessionStorage` (dies with the tab), sent as a bearer
  header (no cookies, so no CSRF surface). The UI returns to sign-in on 401 or expiry.
- **Public-deployment switches:** `DEMO_SEED_CORPUS` (idempotent sample-corpus ingestion at
  startup) and `UPLOADS_ENABLED` (turn uploads off and keep querying).
- **One identity per sign-in:** each demo token gets a fresh subject (`carol-3f9c1a2e`)
  with the persona's roles and groups. A persona is a set of claims, not an account, so
  visitors share what Carol may read but never each other's uploads or per-user quotas.
  The UI keeps one token per persona per tab so switching personas returns to the same
  identity.
- **Public uploads (amended):** with uploads open to the public, `UPLOADS_FORCE_PRIVATE`
  stores every upload as `private`, `UPLOAD_RETENTION_HOURS` purges uploads (not the seed
  corpus) in a background task, and daily per-identity and deployment-wide quotas bound
  LLM spend (docs/DEPLOYMENT.md). The quotas reuse the `RateLimiter` port with a 24 h
  fixed window.

## Consequences
+ A visitor can try the product, including the ACL behaviour, without an account.
+ One deployable unit; the UI cannot drift from the API version it was built with.
- Demo sign-in is *not* authentication: anyone can become any persona. It must stay off
  for real tenants, which use an IdP (RS256/JWKS, ADR 0005). Seeded documents are owned by
  a separate user, so editor personas can upload but cannot delete the sample corpus.
- Per-identity quotas can be sidestepped by signing in again; the deployment-wide daily
  caps and the OpenAI project budget are the actual ceiling. Retention deletes across all
  tenants, which is only acceptable because a demo deployment has no real tenants.
- `sessionStorage` is readable by injected script; the UI renders all API text as text
  (no `dangerouslySetInnerHTML`), and a Content-Security-Policy header is on the roadmap.
