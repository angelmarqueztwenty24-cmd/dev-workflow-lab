# 0001: Postgres RLS is the authorization source of truth

Status: Accepted

## Context

Authorization checks scattered across API handlers get forgotten, and every new client (CLI, BFF, worker) would need to repeat them.

## Decision

Row-level security policies in Postgres decide visibility and writes. The API connects as a non-owner, non-BYPASSRLS role (`app_user`), tables use `FORCE ROW LEVEL SECURITY`, and identity is set per transaction with `set_config(..., true)`.

## Consequences

- Every client inherits the same rules, including ones added later.
- Tests must run against real Postgres.
- Superusers and BYPASSRLS roles skip policies, so the app role must never be one. A test enforces this.
- Policies add a lookup cost, kept to O(log M) by indexes.
