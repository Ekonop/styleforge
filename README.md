# StyleForge

![Python](https://img.shields.io/badge/python-3.9%2B-1f2937?style=flat-square) ![MCP](https://img.shields.io/badge/MCP-supported-0284c7?style=flat-square) ![Platform](https://img.shields.io/badge/profiles-AI%20Agent%20Harnesses-0f766e?style=flat-square)


<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/architecture-light.svg" />
    <img src="docs/assets/architecture-dark.svg" width="900" alt="Apply reusable instruction profiles across local AI agent harnesses, audit configuration drift, and gate Git changes with a desktop UI and MCP server." />
  </picture>
  <br />
  <sub>Generated from <a href="diagrams/architecture.motion"><code>diagrams/architecture.motion</code></a> using <a href="https://github.com/Ekonop/readme-motion">readme-motion</a>.</sub>
</p>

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
styleforge apply product-builder --harness claude --select
styleforge default product-builder
styleforge assign claude concise-executor
styleforge sync --dry-run
styleforge status
styleforge audit
styleforge scan --harness codex --project .
styleforge remove --harness codex
styleforge doctor
```

StyleForge ships eight profiles. Use `styleforge create`, the desktop Profiles
page, or the MCP `create_profile` tool to make your own. The default Product
Builder profile has a short managed instruction block. Custom profiles retain
their authored fields. Applying a profile keeps unrelated rules and saves a
backup before editing. Pi uses its documented system-prompt append file.
Freehand reads global instructions from `$FREEHAND_HOME/AGENTS.md` (default
`~/.freehand/AGENTS.md`). The remaining adapters use Markdown rules unless noted
below. Check harness pickup before relying on a profile, especially with
config-only or best-effort adapters.

- **Claude Code** gets a StyleForge-owned output style at
  `~/.claude/output-styles/styleforge.md` with `keep-coding-instructions: true`.
  Selecting it globally in `~/.claude/settings.json` is opt-in: pass `--select`
  or tick the option in the desktop app. The preview shows the settings diff,
  and undo restores the previous `outputStyle` value while keeping unrelated
  settings and comments. A v2 managed block in `~/.claude/CLAUDE.md` is migrated
  out on apply. Restart Claude Code after installing or changing the style.
- **OpenCode** gets a StyleForge instruction file at
  `~/.config/opencode/instructions/styleforge.md`, registered in the
  `instructions` array of `~/.config/opencode/opencode.jsonc` (or
  `opencode.json` if that is the config present). Existing entries, formatting,
  and comments are preserved. Applying migrates out any v2 managed block in
  `~/.config/opencode/AGENTS.md`; undo removes only the StyleForge entry.
- **Codex** uses `~/.codex/AGENTS.md` by default. Passing `--select` writes the
  profile to `developer_instructions` in `~/.codex/config.toml`, keeps any
  existing developer instructions and comments, and migrates a managed block
  out of `AGENTS.md`. Undo restores the previous value or removes the key while
  preserving later edits. Applying again without `--select` returns Codex to
  Markdown and removes the StyleForge developer-instructions block.

### Global profile policy

`styleforge default <slug>` stores a default profile and
`styleforge assign <harness> <slug>` stores per-harness overrides in
`~/.config/styleforge/config.json`. `styleforge sync` previews or applies that
policy to every detected harness (overrides first, then the default) using the
same tokens, backups, and stale-preview checks as `apply`. `styleforge audit`
reports any detected harness whose applied profile differs from its policy.

`styleforge audit` is the machine-wide view across every detected harness:
applied profile, channel, pickup evidence (`documented` or `provisional`),
drift, selector state, instruction budget/duplicate/conflict findings, and
doctor checks. Apply previews also include advisory findings from existing
instructions, without blocking the change. Harnesses whose integration is
provisional are flagged in both CLI audit output and the desktop harness list.

```sh
styleforge mcp
styleforge mcp-config codex
```

MCP supports `detect_harnesses`, `list_profiles`, `get_profile`, `create_profile`,
`update_profile`, `apply_profile`, `status`, `check`, `scan`, `audit`,
`set_policy`, `sync`, `verify`, and `receipt`. The MCP apply and sync tools
preview by default. Add configuration snippets manually.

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

### Snapshot-bound verification receipts

Opt in by committing a `.styleforge-checks.json` file at the repository root:

```json
{"checks": [{"name": "unit tests", "command": ["python3", "-m", "unittest"], "timeout": 600}]}
```

```sh
styleforge verify
styleforge verify --staged
styleforge receipt
```

`styleforge verify` runs each configured command once in the repository root and
saves a local receipt under the Git directory (`styleforge-receipts/latest.json`
and a timestamped copy). The receipt records each command, duration, exit code,
and a short failure output tail, plus a digest of the inspected working-tree
snapshot (HEAD, staged and unstaged diffs, status, and untracked file contents).
`--staged` binds the receipt to the Git index and refuses when unstaged tracked
changes are present. `styleforge receipt` shows the latest receipt and reports
whether edits or a new commit made it stale. Exit status is `0` for a fresh
passing receipt, `1` for failed, stale, or missing receipts, and `2` for
configuration or Git errors. Commands are not retried.

## Verification

See [STATUS.md](STATUS.md) for what has been exercised and what remains open.
The [benchmark protocol](docs/benchmark.md) describes how to measure profile
effectiveness. No model benchmark results are available yet.

MIT licensed.
