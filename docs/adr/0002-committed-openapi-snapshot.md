# 0002: Commit the OpenAPI contract and test for drift

Status: Accepted

## Context

Generated clients need a stable contract file, and code-first APIs can change it silently.

## Decision

FastAPI stays code-first. `packages/contracts/openapi.json` is committed, with sorted keys for stable diffs. A test fails if it differs from the served schema. `just contract` regenerates it.

## Consequences

- Contract changes show up in pull request diffs.
- Developers must run `just contract` and `just gen-client` after API changes.
- Contract-first (writing the spec by hand) remains an option later if multiple teams need to agree before coding.
