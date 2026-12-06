# dev-workflow-lab

A small Node project that shows a clean dev workflow:

| Tool                                                | Job                                     | Config          |
| --------------------------------------------------- | --------------------------------------- | --------------- |
| [mise](https://mise.jdx.dev/)                       | Pins Node, just and lefthook; sets env  | `mise.toml`     |
| [just](https://just.systems/man/en/)                | One name for every project command      | `justfile`      |
| [lefthook](https://lefthook.dev/)                   | Runs checks on commit and push          | `lefthook.yml`  |
| [Renovate](https://github.com/renovatebot/renovate) | Opens PRs when pinned versions go stale | `renovate.json` |

## Quick start

1. Install mise and activate it in your shell: <https://mise.jdx.dev/getting-started.html>
2. Then:

```bash
git clone <this-repo-url> && cd dev-workflow-lab
mise trust        # mise asks before loading a config that can run code
mise install      # Node, just and lefthook at the pinned versions
mise lock         # optional: writes mise.lock with checksums; commit it
just setup        # npm install + git hooks
just              # list every recipe
just ci           # what CI runs
```

## Try the hooks

- Commit a badly formatted file: the pre-commit hook formats and re-stages it.
- Break the assertion in `src/greet.test.js`: the commit is blocked.
- `git push` runs `just ci` first.

## Turn on Renovate

Install the [Renovate GitHub app](https://github.com/apps/renovate) on this repository and merge its onboarding PR. Then pin an older Node on purpose (`mise use --pin node@24.0.0`, then `mise lock`) and wait for the update PR.

## Notes

- `mise.lock` is not committed yet because it is generated per platform. Run `mise lock` and commit it.
- Windows without Git Bash or WSL: see <https://just.systems/man/en/shell.html>.
