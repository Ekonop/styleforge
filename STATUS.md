# StyleForge status

## Real (verified working)

- All 70 Python tests pass with `python -m unittest discover -s tests -q`. The suite exercises:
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
- Live pickup was verified with zero-cost harness diagnostics in isolated temporary HOMEs (27 Dec 2026):
  - GitHub Copilot CLI 1.0.129: after applying, `copilot instruction list --json` reported `home-copilot-instructions.md` at `~/.copilot/copilot-instructions.md` — the corrected path from v2 research.
  - Codex CLI 0.180.0: `codex debug prompt-input "hello"` included the Product Builder StyleForge block both from `~/.codex/AGENTS.md` (Markdown channel) and from `developer_instructions` in `~/.codex/config.toml` (opt-in `--select` channel).
  - OpenCode v2.6.7: `opencode --standalone debug config` in an isolated HOME showed the written `opencode.jsonc` with the StyleForge entry in its `instructions` array.
  - Pi 1.5.2 and Freehand 0.1.5 paths were confirmed from their installed sources (`~/.pi/agent/APPEND_SYSTEM.md` is the documented append file; Freehand reads `$FREEHAND_HOME/AGENTS.md`). Pi had no offline prompt-dump command found; Freehand has no configured credentials on this host.
- Clean Ubuntu 24.04 environment (Kiri container `ubuntu:24.04`, Ubuntu 24.04.5 LTS, host DNS/network): 70/70 Python tests passed under Python 3.12.3 and Git 2.43.0; the CI-built AppImage stayed alive for 14 s under Xvfb with only `libEGL` DRI3 warnings and created its profile directory; `install.sh` created the launchers, AppImage copy and `.desktop` entry, `desktop-file-validate` passed, and `styleforge doctor` verified the desktop entry, launcher and icon (the harness-detection check failed only because the clean container has no harnesses).

## Stubbed / demo / fake

- None in the desktop workflow.

## Broken / unverified

- Live pickup remains unverified for Claude Code (the `claude` CLI is not installed), Continue/Cursor/Windsurf/Cline/Roo/Aider (binaries or diagnostics unavailable here), and for actual model responses from any harness. Copilot, Codex, and OpenCode evidence is at the instruction-source/config level (Copilot instruction source, Codex model-visible prompt-input JSON, OpenCode merged config); no model turn was run.
- The Windsurf adapter uses a conservative 6,000-character safety limit that has not been probed live. Muse has no known global instruction path on this host and remains unsupported.
- Native Wayland, non-x86-64 architectures, and macOS/Windows desktop installers remain unverified. A full desktop-menu click-through was not exercised (AppImage startup and installer outputs were verified under Xvfb and in the container, and the new flows are covered by Python/frontend tests). On this CachyOS host `npm run build` AppImage bundling failed at Tauri's linuxdeploy step and was completed manually; hosted Ubuntu 24.04 CI ran `npm run build` successfully, and the clean Ubuntu 24.04 container passed the AppImage startup and installer checks.
- The benchmark protocol is documented. No model comparisons have been run: this host has no local model endpoint or model files (`lmstudio-lite` inactive, model directories empty), and paid/provider-quota runs need an approved model budget plus a chosen harness and model. No automated benchmark runner or task fixtures exist yet beyond the protocol.
- The Git gate recognizes selected textual markers. The ledger check validates structure and requires a recorded command without running it. Receipt checks run explicitly configured commands; a repository's `.styleforge-checks.json` is trusted input.

## How to verify

- Run `python -m unittest discover -s tests -v` from the repository root. If you launch it from inside an AppImage environment that exports `APPIMAGE`, unset `APPIMAGE` first so `sys.executable` resolves to the real Python interpreter.
- Run `npm run typecheck && npm run build:frontend` from `desktop` for the frontend, or `npm ci && npm run build` for the full AppImage.
- Run `cargo fmt --manifest-path src-tauri/Cargo.toml --check`, `cargo clippy --manifest-path src-tauri/Cargo.toml --release --locked --all-targets -- -D warnings`, and `cargo test --manifest-path src-tauri/Cargo.toml --release --locked` from `desktop`.
- Exercise the receipts flow in a throwaway Git repository: write `.styleforge-checks.json` with one command, run `python -m styleforge verify --path <repo> --json`, then edit a file and run `python -m styleforge receipt --path <repo> --json` to see `stale: true`.
- See [v2.5 research](docs/v2.5-research.md) for the remaining benchmark, live pickup, and clean-environment release work.
