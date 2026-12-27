# StyleForge status

## Real (verified working)

- All 69 Python tests pass with `python -m unittest discover -s tests -q`. The suite exercises:
  - Git gates: a real hook blocking and then accepting a commit, staged and committed snapshot checks, allowlist and ledger validation.
  - Desktop engine: tokenized preview/apply stale-preview refusal, advisory instruction warnings in previews, Pi migration backups.
  - Claude Code native output style: install with `keep-coding-instructions: true`, v2 `CLAUDE.md` block migration, opt-in global selector preview with stale-token refusal, comment-preserving `settings.json` edits, undo restoring or removing `outputStyle` without clobbering later edits or user-changed selectors, invalid JSON refusal, CLI `--select`.
  - OpenCode native `instructions` array: managed instruction file, registration in `opencode.jsonc`/`opencode.json` preserving comments and other entries, v2 `AGENTS.md` block migration, preview diff, stale-token refusal, undo removing only the managed entry while preserving later edits, pre-existing entry kept, invalid config refusal, inline array add.
  - Codex native `developer_instructions` (opt-in `--select`): writes `config.toml` preserving existing developer instructions, comments, and tables; migrates a v2 `AGENTS.md` block; previews the config diff and refuses stale tokens; undo restores the prior value, removes the key, or strips the block while preserving later edits; invalid TOML refusal; applying without `--select` returns Codex to Markdown and removes the native block.
  - Global profile policy: `default`/`assign` config roundtrip and validation, `sync` applying per-harness overrides plus a default across detected harnesses (dry-run and idempotent), unmatched harness reporting, MCP `set_policy`/`sync`, CLI flow, audit policy-mismatch reporting.
  - Cross-harness audit: Freehand adapter detection/apply and documented pickup; audit combining status, scan, pickup evidence, selector state, doctor checks, and policy across harnesses via Engine, MCP `audit`, and CLI; desktop preview advisories; CLI dry-run advisories.
  - Snapshot-bound verification receipts: passing receipt with command, duration, exit code, and snapshot digest saved under the Git directory; staleness after file edits, untracked-file edits, and a new commit; failing check records command and output tail; invalid checks config refused; `--staged` binds the index and refuses unstaged changes; timeout handling; CLI and MCP `verify`/`receipt`.
- `styleforge audit` on this host found 11 detected harnesses (including Freehand), reported legacy Markdown channels for Claude/Pi/Copilot, flagged four provisional-pickup adapters, and surfaced the OpenCode 234-line budget finding.
- Desktop frontend typecheck/build and Rust fmt/clippy/tests pass.
- The Linux desktop release binary and frontend built on 27 Dec 2026. On this CachyOS host, Tauri's AppImage bundling step failed with `failed to run linuxdeploy`; running the bundled linuxdeploy GTK plugin manually on the Tauri-prepared AppDir succeeded, and appimagetool produced a local AppImage. That local AppImage started under Xvfb with a temporary HOME (12-second timeout, no crash; only MESA DRI3 warnings).
- Hosted CI run https://github.com/Ekonop/styleforge/actions/runs/52096992623 passed all jobs: 70 Python tests on ubuntu-latest, macos-latest, and windows-latest with Python 3.11 and 3.12, and the Ubuntu 24.04 Linux desktop job (frontend typecheck/build, Rust fmt, clippy with `-D warnings`, Rust tests, and `npm run build` AppImage bundling).
- Release v0.2.0 is published at https://github.com/Ekonop/styleforge/releases/tag/v0.2.0 with the CI-built `StyleForge_0.2.0_amd64.AppImage` (81,730,040 bytes, SHA-256 `6105501ac164a4a218fdbf7d5ca522cd0a903fbb7d75b9933aea0bdabb67b205`). The CI-built AppImage started under Xvfb with a temporary HOME (12-second timeout, profile directory created, no crash).

## Stubbed / demo / fake

- None in the desktop workflow.

## Broken / unverified

- Live pickup in a fresh session has not been verified for any harness on this host: the `claude` CLI is not installed, and OpenCode `instructions`, Codex `developer_instructions`, Pi system-prompt append, Continue global rules, corrected Copilot path, Freehand, and the other channels are fixture-tested only. Install/migration/preview/undo behavior is tested; actual harness reading of the files is not.
- The Windsurf adapter uses a conservative 6,000-character safety limit that has not been probed live. Muse has no known global instruction path on this host and remains unsupported.
- Native Wayland, a clean Ubuntu 24.04 install, and architectures other than x86-64 remain unverified. `npm run build` AppImage bundling failed at Tauri's linuxdeploy step on this host and was completed manually; hosted CI on Ubuntu 24.04 is the remaining check for that command.
- The rebuilt AppImage was smoke-tested for startup under Xvfb only; a full click-through of the new native channels and global policy/sync flows in the desktop window was not exercised (those flows are covered by Python and frontend tests).
- The benchmark protocol is documented. No model comparisons have been run; paid or provider-quota runs need an approved model budget.
- The Git gate recognizes selected textual markers. The ledger check validates structure and requires a recorded command without running it. Receipt checks run explicitly configured commands; a repository's `.styleforge-checks.json` is trusted input.

## How to verify

- Run `python -m unittest discover -s tests -v` from the repository root. If you launch it from inside an AppImage environment that exports `APPIMAGE`, unset `APPIMAGE` first so `sys.executable` resolves to the real Python interpreter.
- Run `npm run typecheck && npm run build:frontend` from `desktop` for the frontend, or `npm ci && npm run build` for the full AppImage.
- Run `cargo fmt --manifest-path src-tauri/Cargo.toml --check`, `cargo clippy --manifest-path src-tauri/Cargo.toml --release --locked --all-targets -- -D warnings`, and `cargo test --manifest-path src-tauri/Cargo.toml --release --locked` from `desktop`.
- Exercise the receipts flow in a throwaway Git repository: write `.styleforge-checks.json` with one command, run `python -m styleforge verify --path <repo> --json`, then edit a file and run `python -m styleforge receipt --path <repo> --json` to see `stale: true`.
- See [v2.5 research](docs/v2.5-research.md) for the remaining benchmark, live pickup, and clean-environment release work.
