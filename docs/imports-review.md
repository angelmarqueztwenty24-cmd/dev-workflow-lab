# Review of the two zips (before importing into later labs)

Both projects were reviewed read-only. Nothing from them is in this repo yet.

## ssh-handshake-lab (lands in Lab 08, Go SSH)

- **Private keys exist in the zip.** They were not committed to git, but they are on disk and now in a zip that has moved. Do not import them. Regenerate fresh keys and rely on `.gitignore`.
- **Compiled binaries** are in the tree. Exclude them; build from source.
- **`InsecureIgnoreHostKey()`** in `cmd/client/main.go` disables host key verification, which defeats the point of an SSH handshake lab. Replace it with a `known_hosts` callback or a pinned key. Better still, show both so the lab teaches the difference.
- **Stale client or README.** The README and client do not fully match the current code. Reconcile before import.
- **gitleaks hook:** `gitleaks protect` is deprecated in current releases; use `gitleaks git --staged` (check your installed version's help).
- **Existing solutions to know about:** for real SSH access control use an SSH certificate authority (step-ca, Teleport, or Vault's SSH secrets engine) instead of hand-managed keys. The lab is for learning the protocol, not for production.

## agent-platform-lab (its UI ideas landed in Lab 05, its infra in Lab 06)

- `.env` is empty and Terraform state is clean: nothing secret found.
- **Empty placeholder files and directories.** Delete, or fill with a real purpose.
- **Port mismatch** between components. Pick one source of truth (a mise `[env]` entry or a compose variable).
- **Duplicated resolver blocks** in the GraphQL code. Extract one helper.
- **Decision needed: Next.js versus Vite + React.** You earlier said Vite + React. This project uses Next.js. Next.js adds server rendering and routing you may not need for an internal tool, and it overlaps with the BFF we plan. Vite + React is lighter. We should write ADR 0004 before Lab 04.
- **Decision needed: Terraform versus Compose locally.** See ADR 0003.

## Recommended order

1. Fix the items above in the zip copies, outside this repo.
2. Import in the lab that needs each piece, not all at once.
3. Add gitleaks to the pre-commit hook before the first import.

## Findings added in Lab 05 (reviewed read-only, nothing imported yet)

**agent-platform-lab (second look).** No secrets. Worth carrying into later labs, in this order:

- The **execution-event model** (actor types human, agent, service, machine, device, sensor, external system; principal, subject, resource, approver, origin, trace context; lifecycle started, succeeded, failed, denied, cancelled) is a richer cousin of our provenance log. Candidate for the Lab 07 observability work, mapped onto OpenTelemetry attributes rather than invented again.
- A **contract test suite run against two stores** (in-memory and SQLite) is a good pattern for our `SessionStore` stretch exercise in Lab 04.
- Terraform findings for Lab 06: the Docker ports have no `ip`, so they bind `0.0.0.0` (set `ip = "127.0.0.1"`); the `docker` provider uses the default host (pin `DOCKER_HOST` to Colima, ADR 0006); several README and compose files are empty placeholders.
- Next.js: not adopted (ADR 0009).

**k8.zip.** Only `kind-config.yaml`: one control plane, two workers, NodePort 30080 mapped to host 8080. For Lab 06: map to a port inside 47100-47199 (for example 47180) and keep one cluster name (`lab`).

**kafka.zip.** A FastAPI producer (aiokafka), an SSE consumer and a Next.js page. 27 MB because it included `.next`, `__MACOSX` and `__pycache__`; import only the source. Findings for Lab 06: the SSE consumer has no consumer group, so each browser tab re-reads from the start; the bootstrap server is `localhost:9092` (move into the port block); CORS is wide open to port 3000 (not needed if the web app proxies, ADR 0009). Prefer KRaft (no ZooKeeper) and Strimzi on the kind cluster.
