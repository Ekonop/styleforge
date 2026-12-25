# StyleForge

StyleForge applies reusable instruction profiles across local AI agent harnesses
and checks Git changes for markers of unfinished work. A profile nudges; gates
catch; neither guarantees.

## Linux desktop

The desktop app uses Tauri 2, Rust, React, and TypeScript. It can detect agents,
manage profiles, show diffs and scan results before applying, and check a local
Git project. It uses the same Python profile engine and on-disk state as the
CLI and MCP server. Python 3.9 or newer and Git must be on your PATH at runtime.

On Ubuntu 24.04 or Debian 12, install the native build packages. Use Node.js 22
and Rust 1.97 or newer for the checked-in dependency versions.

```sh
sudo apt update
sudo apt install build-essential pkg-config libwebkit2gtk-4.1-dev libxdo-dev libayatana-appindicator3-dev librsvg2-dev python3 git
cd desktop
npm ci
npm run build
cd ..
./install.sh
~/.local/bin/styleforge-gui
```

`npm run build` produces an AppImage under `desktop/src-tauri/target/release/bundle/appimage/`.
You can run that file directly. The installer copies it to
`~/.local/opt/styleforge/StyleForge.AppImage` and adds a Linux application-menu
entry and icon. If the AppImage runtime cannot mount on your machine, launch it
with `APPIMAGE_EXTRACT_AND_RUN=1`. The launcher uses PyQt as a fallback when no
AppImage has been installed and PyQt6 is available.

Build release AppImages on the oldest Linux base you intend to support. See the
[Tauri AppImage guide](https://v2.tauri.app/distribute/appimage/) and
[Tauri Linux prerequisites](https://v2.tauri.app/start/prerequisites/).

## Python CLI and MCP

The CLI and MCP server require Python 3.9 or newer. Use `./install.sh` on Linux
or macOS, `.\install.ps1` on Windows, or invoke `python3 -m styleforge` directly.

```sh
styleforge detect
styleforge profiles
styleforge apply product-builder --harness codex --dry-run
styleforge apply product-builder --harness codex
styleforge status
styleforge scan --harness codex --project .
styleforge remove --harness codex
styleforge doctor
```

StyleForge ships eight profiles. Use `styleforge create`, the desktop Profiles
page, or the MCP `create_profile` tool to make your own. The default Product
Builder profile has a short managed instruction block. Custom profiles retain
their authored fields. Applying a profile keeps unrelated rules and saves a
backup before editing. Pi uses its documented system-prompt append file.
The other adapters use Markdown rules. Check harness pickup before relying on
a profile, especially with config-only or best-effort adapters.

```sh
styleforge mcp
styleforge mcp-config codex
```

MCP supports `detect_harnesses`, `list_profiles`, `get_profile`, `create_profile`,
`update_profile`, `apply_profile`, `status`, `check`, and `scan`. The MCP apply
tool previews by default. Add configuration snippets manually.

## Project checks

```sh
styleforge init-project
styleforge check --status
styleforge check --staged --status --json
styleforge install-hook
styleforge ci-snippet
styleforge reviewer-brief --staged --status
```

The gate checks added lines in tracked, unstaged changes by default. Use
`--staged` to inspect the index or `--base COMMIT` to compare committed changes
through HEAD. It reports file and line references for common TODO, stub, and
fake-data markers. Markdown and reStructuredText files, lockfiles, and Git-marked
binary files are skipped. Exit status `0` indicates a pass, `1` indicates
findings, and `2` indicates an error. With `--status`, the gate checks that the
truth ledger has the expected sections and records a verification command.

Use a same-line comment such as `# styleforge: allow intentional error fixture`
to exempt a line. For recurring cases, add a `.styleforge-allowlist.json` file
with entries containing a repository-relative `path`, a `rule` (`todo`,
`stub`, or `fake-data`), and a `reason`. Staged and committed checks read the
allowlist and ledger from the corresponding Git snapshot.

The installer preserves existing pre-commit hooks. To use the generated CI
step, install the CLI in the CI runner, check out enough history to resolve the
base revision, and set `STYLEFORGE_BASE` to that revision.

## Verification

See [STATUS.md](STATUS.md) for what has been exercised and what remains open.
The [benchmark protocol](docs/benchmark.md) describes how to measure profile
effectiveness. No model benchmark results are available yet.

MIT licensed.
