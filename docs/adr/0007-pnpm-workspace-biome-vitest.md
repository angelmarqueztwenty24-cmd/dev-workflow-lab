# 0007: pnpm workspace, Biome and Vitest for the JavaScript side

Status: Accepted (Lab 04)

## Context

Until now JavaScript was one demo file and Prettier, run with npm. Lab 04 adds real TypeScript: a generated client for the API contract, and a backend-for-frontend service (ADR 0008). Lab 05 adds a web app. That is several packages that must share one lockfile, one install, and one set of lint and format rules, next to Python packages managed by uv.

The same four questions as always: which package manager, which formatter and linter, which test runner, and do we need a task runner on top.

## Decisions

**Package manager: pnpm.** The alternatives, with what each costs:

| Option   | Strength                                                                                                                                                    | Weakness here                                                                                     |
| -------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| npm      | already installed; nothing to learn                                                                                                                         | workspaces work but are the slowest and the loosest (packages can import undeclared dependencies) |
| **pnpm** | strict by default (a package only sees what it declares), one content-addressed store, mature workspaces, the same tool Angel already uses in `projectflow` | one more tool to pin (mise does that)                                                             |
| Yarn     | plug'n'play and constraints                                                                                                                                 | a different mental model; no advantage for a small workspace                                      |
| Bun      | very fast, runtime and package manager in one                                                                                                               | ties the install to a runtime we do not run in production                                         |

The repo pins `pnpm` in `mise.toml` and in `packageManager`, and CI installs with `--frozen-lockfile` (the equivalent of `npm ci` and of `uv sync --locked`). Python stays on uv. The two ecosystems meet only at the contract file `packages/contracts/openapi.json`.

**Formatter and linter: Biome for code, Prettier for documents.** Biome formats and lints JavaScript and TypeScript in one fast tool and one config file (the same role Ruff plays for Python). It does not format Markdown or YAML, so Prettier keeps those. The split is explicit so two tools never fight over one file: Prettier ignores `*.ts` and `*.js`, Biome only looks at them.

**Test runner: Vitest.** It understands TypeScript with no build step, has the same `describe`/`it` shape as everything else, and runs the BFF's tests in-process with no network. The Lab 00 demo keeps `node --test`; it is a deliberate example of the built-in runner and is not worth migrating.

**Task runner: just, as before. Turborepo is not needed yet.** Turborepo earns its keep when many packages have slow builds that can be cached and run in parallel. With two TypeScript packages, `pnpm -r` does the job and `just` stays the one entry point for people and for agents. Revisit when `pnpm -r test` takes longer than about a minute, or when a web app and a UI package have a real build graph (Lab 05 onward).

**TypeScript is pinned to 5.9.x.** `openapi-typescript` declares a peer range of `^5.x`, and the 7.x native-port compiler is outside it. The pin is exact in `package.json`; lift it when the generator supports the new major.

**Supply chain.** pnpm denies dependency install scripts unless a package is allowed in `allowBuilds`, and we set a minimum release age (one day) so a version published an hour ago cannot enter the lockfile. `esbuild` is listed as `false`: its binary comes as a platform package, so its script is not needed, and listing it keeps `pnpm install` from failing with `ERR_PNPM_IGNORED_BUILDS`. Both settings are cheap and both are on the path to the security pipeline.

## Consequences

- `package-lock.json` is removed and `pnpm-lock.yaml` is committed. Renovate understands both without configuration.
- CI and the git hooks call `pnpm exec`, not `npx`.
- Python tooling is untouched. The Python and TypeScript test suites run side by side under `just test`.

## Revisit when

- The workspace grows past about five packages with a build graph: add Turborepo.
- Someone needs Yarn constraints or Bun's runtime: unlikely, but it is a one-day migration because the packages only declare dependencies.
