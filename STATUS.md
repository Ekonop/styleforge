# StyleForge status

## Real (verified working)

- All 27 Python tests pass with `python -m unittest discover -s tests -q`. The suite exercises a real Git hook blocking and then accepting a commit, staged and committed snapshot checks, stale desktop previews, and Pi migration backups.
- The Linux release command `npm run build` from `desktop` produced `StyleForge_0.2.0_amd64.AppImage` (109.92 MiB). The build runs TypeScript checks, Vite, and locked Cargo before bundling. Both Rust tests pass with `cargo test --manifest-path src-tauri/Cargo.toml --release --locked`.
- In the built app under Xvfb, profile preview left the temporary Codex instruction file intact. Apply wrote the managed block, preserved the original rule, and backed up the original file. Project checks displayed a missing-path error, flagged staged changes and a missing ledger, and passed a repaired staged file.
- A CLI apply to a read-only instruction file exited with code 2 and preserved both that file and the instruction file in a second isolated home.
- The Linux installer copied the AppImage to `~/.local/opt/styleforge/StyleForge.AppImage` and updated the application-menu entry. `desktop-file-validate` and `styleforge doctor` verified the entry, launcher, and icon. The installed AppImage matches the artifact that completed profile application and Git checks under Xvfb.

## Stubbed / demo / fake

- None in the desktop workflow.

## Broken / unverified

- Native Claude Code, Codex, and OpenCode config mutation remains an open decision. Live pickup, including Pi system-prompt pickup and Continue global rules, has not been tested. The Windsurf adapter uses a conservative 6,000-character limit that has not been probed live.
- The AppImage is verified on this x86-64 Linux host under Xvfb. Native Wayland, a clean Ubuntu install, and other architectures remain unverified. Hosted CI is configured to build and upload the AppImage. The hosted run and public release are pending.
- The benchmark protocol is documented. No model comparisons have been run.
- The Git gate recognizes selected textual markers. The ledger check validates structure and requires a recorded command, without running the command.

## How to verify

- Run `python -m unittest discover -s tests -v` from the repository root.
- Run `npm ci && npm run build` from `desktop`.
- Run `cargo test --manifest-path src-tauri/Cargo.toml --locked` from `desktop`.
- See [v2.5 research](docs/v2.5-research.md) for the proposed adapter, verification, benchmark, and release work.
