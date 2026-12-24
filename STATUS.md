# StyleForge status

## Real (verified working)

- All 27 Python tests pass with `python -m unittest discover -s tests -q`. The suite exercises a real Git hook blocking and then accepting a commit, staged and committed snapshot checks, stale desktop previews, and Pi migration backups.
- The Linux Tauri production build succeeds with `npm run build` and `cargo build --manifest-path src-tauri/Cargo.toml --release --locked` from `desktop`. The two Rust integration tests pass with `cargo test --manifest-path src-tauri/Cargo.toml --release --locked`.
- In the built app under Xvfb, profile preview left the temporary Codex instruction file intact. Apply wrote the managed block, preserved the original rule, and backed up the original file. Project checks displayed a missing-path error, flagged staged changes and a missing ledger, and passed a repaired staged file.
- A CLI apply to a read-only instruction file exited with code 2 and preserved both that file and the instruction file in a second isolated home.
- The Linux installer generated a menu entry in a temporary home. `desktop-file-validate` and `styleforge doctor` verified the entry, executable, and icon.

## Stubbed / demo / fake

- None in the desktop workflow.

## Broken / unverified

- Native Claude Code, Codex, and OpenCode config mutation remains an open decision. Live pickup, including Pi system-prompt pickup and Continue global rules, has not been tested. The Windsurf adapter uses a conservative 6,000-character limit that has not been probed live.
- Tauri is verified on Linux under Xvfb. Wayland, desktop installation on macOS/Windows, hosted CI, and the public release are pending.
- The benchmark protocol is documented. No model comparisons have been run.
- The Git gate recognizes selected textual markers. The ledger check validates structure and requires a recorded command, without running the command.

## How to verify

- Run `python -m unittest discover -s tests -v` from the repository root.
- Run `npm ci && npm run build` from `desktop`.
- Run `cargo test --manifest-path src-tauri/Cargo.toml --locked` from `desktop`.
