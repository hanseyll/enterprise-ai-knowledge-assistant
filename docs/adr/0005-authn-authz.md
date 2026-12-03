# ADR 0005: JWT verification and document-level ACL enforced in SQL

**Status:** Accepted

## Context
Enterprise knowledge is permissioned. A RAG system that retrieves a chunk the caller may not
read has already leaked it, whatever the prompt says. Identity is owned by the corporate IdP.

## Decision
- The API only *verifies* bearer JWTs: signature, `exp`/`nbf`, `iss`, `aud`; the algorithm is
  pinned (`algorithms=[...]`) to block `alg=none`/algorithm confusion. Claims map to a
  `Principal(user_id, tenant_id, roles, groups)`; unknown roles grant nothing.
- HS256 with a shared secret for this portfolio deployment; production would use RS256/ES256
  with the IdP's JWKS (a new `decode_access_token` implementation, no other change).
- Roles: `viewer` (query, read), `editor` (+ upload/manage own documents), `admin`
  (+ manage all tenant documents, tenant-wide usage).
- Document visibility: `private` (owner + admins), `tenant`, `restricted` (+ `allowed_groups`).
- **Enforcement point:** the ACL predicate is part of every SQL statement that reads
  documents or chunks (`acl_conditions`), so unauthorized chunks are never candidates and
  never reach the prompt. A pure-Python mirror (`Document.is_visible_to`) is used for single
  -resource checks; integration tests assert both agree.
- Invisible resources return 404, not 403, so existence is not disclosed.

## Consequences
+ Prompt injection cannot escalate privileges: the model only ever sees authorized text.
- ACL changes on a document apply immediately (join at query time), at the cost of a join
  in the hot path. Denormalising ACLs onto chunks would be faster but needs re-sync on change.
- Group membership is as fresh as the token (typical 1 h TTL).
