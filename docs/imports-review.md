# Review of the two zips (before importing into later labs)

Both projects were reviewed read-only. Nothing from them is in this repo yet.

## ssh-handshake-lab (lands in Lab 07, Go SSH)

- **Private keys exist in the zip.** They were not committed to git, but they are on disk and now in a zip that has moved. Do not import them. Regenerate fresh keys and rely on `.gitignore`.
- **Compiled binaries** are in the tree. Exclude them; build from source.
- **`InsecureIgnoreHostKey()`** in `cmd/client/main.go` disables host key verification, which defeats the point of an SSH handshake lab. Replace it with a `known_hosts` callback or a pinned key. Better still, show both so the lab teaches the difference.
- **Stale client or README.** The README and client do not fully match the current code. Reconcile before import.
- **gitleaks hook:** `gitleaks protect` is deprecated in current releases; use `gitleaks git --staged` (check your installed version's help).
- **Existing solutions to know about:** for real SSH access control use an SSH certificate authority (step-ca, Teleport, or Vault's SSH secrets engine) instead of hand-managed keys. The lab is for learning the protocol, not for production.

## agent-platform-lab (lands in Lab 04 web, Lab 06 infra)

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
