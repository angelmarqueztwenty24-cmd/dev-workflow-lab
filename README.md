# dev-workflow-lab

A hands-on, turn-based learning repo. You clone it, work through one lab at a time, and report back what happened. Each lab is a branch, a pull request, and a tag.

## Roadmap

| Lab  | Topic                                                                 | Status  | Tag        |
| ---- | --------------------------------------------------------------------- | ------- | ---------- |
| 00   | Toolchain: mise, just, lefthook, Renovate                             | done    | `lab-00`   |
| 01   | Contracts-first walking skeleton (Postgres RLS, API, CLI)             | done    | `lab-01`   |
| 01.5 | Provenance of development (append-only log, trace ids)                | done    | `lab-01-5` |
| 02   | Access: roles, groups, ABAC, an OIDC identity provider                | done    | `lab-02`   |
| 03   | Events and OLAP: transactional outbox, DuckDB warehouse               | done    | `lab-03`   |
| 04   | Container engine pin, pnpm + Biome, TypeScript contracts, BFF         | done    | `lab-04`   |
| 05   | Web console (Vite, React, shadcn/ui, TanStack Query, msw, Playwright) | done    | `lab-05`   |
| 06   | Kafka and Kubernetes on Colima (KRaft, Strimzi, Helm), Terraform      | current |            |
| 07   | Observability (OpenTelemetry) and the security pipeline               | planned |            |
| 08   | Tauri, browser extension, Go SSH                                      | planned |            |

The numbers are a plan, not a promise. Ideas queued for later labs, each added only when it earns its place: gitleaks, osv-scanner, semgrep, trivy, checkov, syft, cosign, kubescape and kyverno (Lab 07, with the other pipeline work; gitleaks and osv-scanner need no infrastructure and could move earlier); a portable, git-excluded `.angel` agent file structure that asks and defers to the human (Cooperative Inverse Reinforcement Learning, Hadfield-Menell et al., NeurIPS 2016); Postgres, Redis, ARQ and Kafka kept ready for any Kubernetes; Clippy, golangci-lint and Ruff alongside Biome as those languages appear; a marimo notebook as the README for the FastAPI code; feature flags; sidecars; GraphQL only if several clients need aggregation; and a roadmap-and-drift agent skill that sets estimates, realigns when work drifts, and checks verify and harden steps.

## How to work through a lab

1. `git clone` the repo and `git checkout lab-01` (or the lab you are on).
2. Read `docs/labs/NN-*.md`. It explains the concepts, then walks the code.
3. Run the commands in it. Do the exercises.
4. Report back using the template below.

### Quick start (Lab 01)

```sh
mise install            # node, just, lefthook, uv
just setup              # pnpm + python deps, git hooks
just db-up              # Postgres in Docker (host port 47102)
just migrate && just seed
just test               # node tests + 63 python tests
just api-dev            # API on http://127.0.0.1:47101/docs
```

Then in another terminal. Since Lab 02 the API verifies real tokens, so start the identity
provider first (`just idp-up`, heavy: a JVM) and sign in:

```sh
export LAB_TOKEN=$(just token alice)
uv run lab whoami
uv run lab docs list
```

Offline, without Keycloak, you can still run the API with the old forgeable header. Dev only:

```sh
LAB_AUTH_MODE=dev-header just api-dev
LAB_USER_ID=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa uv run lab whoami   # alice
```

### Ports

This repo owns one block of host ports, `47100-47199`, all on `127.0.0.1`: API 47101, Postgres 47102, Keycloak 47103. The block sits below the operating system's ephemeral range and clear of the usual development ports (3000, 5432, 8000, 8080), so it can run next to your other projects. `infra/ports.env` is the registry, `just ports` shows what is listening in the block, and a test fails if any file strays outside it.

### Report-back template

```
Lab: 02
Ran: <commands>
Worked: <what passed>
Broke: <command + full error output>
Confusing: <anything unclear>
Exercises done: <which>
```

## Conventions

- Conventional commits (`feat:`, `fix:`, `docs:`, `chore:`). One lab = one branch `feat/lab-NN-...`.
- Merge by pull request only. `main` is protected by a GitHub ruleset (PR required, `ci` check must pass, no force push or deletion, linear history). The definition is versioned in `.github/rulesets/protect-main.json`; import it under Settings > Rules > Rulesets. Rulesets are enforced on public repos, or private repos on a Team plan.
- Tag each merged lab `lab-NN`.
- Decisions go in `docs/adr/`.
- Each lab marks tooling as **must** (the lab breaks without it) or **not necessary** (a choice you can swap).

## Layout

```
apps/api            FastAPI service (labapi)
packages/contracts  committed OpenAPI contract + client generator config
packages/cli        `lab` command, built on the generated client
db/                 SQL migrations and the users-matrix seed
infra/docker        local Postgres via Compose
docs/               lab guides, ADRs, import review
```
