# StyleForge

**Character & output-style profiles for every AI agent harness on your machine.**

Coding agents make stubs and demos when "done" is undefined: they pick the
cheapest done, cover breadth over a working vertical slice, never run the
product like a user, and forget what's real between sessions. StyleForge fixes
the instruction layer: detect every agent harness installed locally, pick a
character/output-style profile, and apply it — as a clearly delimited,
backed-up, removable managed block — into each harness's global instruction
file. Same definition of done, everywhere.

Cross-platform: **Linux first**, macOS and Windows supported by the same core
(per-OS config locations and harness paths; see Status for what's verified).

![StyleForge harnesses](docs/screenshots/harnesses.png)

![StyleForge profiles](docs/screenshots/profiles.png)

## Quickstart (new user, 2 minutes)

```bash
./install.sh                 # Linux/macOS: installs CLI + GUI launcher to ~/.local/bin
styleforge setup             # guided: detect harnesses → pick profile → preview → apply
styleforge status            # verify what is applied where
styleforge gui               # desktop app (needs PyQt6)
```

Windows: `.\install.ps1`, then `styleforge setup` (GUI: `pip install PyQt6`).

No install? The core is Python 3.9+ standard library only:

```bash
python3 -m styleforge detect
python3 -m styleforge apply product-builder --dry-run
```

## What it does

- **Detects harnesses** by binary and/or config directory: Codex, Claude
  Code, OpenCode, Antigravity/Gemini, Cursor, GitHub Copilot, Pi, free-pi,
  Aider, Continue, Windsurf, Cline, Roo Code. Detection never reads secrets —
  only binary presence and known instruction-file paths.
- **Profiles** describe character, tone, verbosity, autonomy, output format,
  work rules, definition of done, stub policy, verification gate and
  reporting. Human-editable JSON in the config dir
  (`~/.config/styleforge/profiles/` on Linux,
  `~/Library/Application Support/StyleForge/` on macOS,
  `%APPDATA%\StyleForge\` on Windows). Export/import to share.
- **Applies safely**: dry-run diff first, timestamped backup before first
  modification, only a `<!-- styleforge:begin … -->` managed block is
  added/replaced, re-applying is a no-op, manual edits to the block are
  reported as drift, and `styleforge remove --all` cleanly undoes it.
- **Built-in MCP server** so other agents can create and apply styles.
- **Project scaffold**: `styleforge init-project` drops a `STATUS.md` truth
  ledger (real / stubbed / broken) and an `AGENTS.md` with run/test rules.

## Prebuilt profiles

| Profile | For |
|---|---|
| **Product Builder** (default) | Anti-stub: real definition of done, verification gate, honest reporting |
| Reviewer / Auditor | Hunts stubs, fake data, placebo features, unverified claims |
| UI Polish | Apple discipline, Linear dark minimalism, Raycast interactions |
| Concise Executor | Short, direct, minimal questions |
| Mentor / Teacher | Explains and teaches while building |
| Researcher | Evidence, citations, explicit uncertainty |
| Release / Ship-It | CI, signing, changelog, store/release gates |
| Beginner-Friendly | Gentle step-by-step, safe defaults, undo always offered |

Create your own: `styleforge create` (interactive), `styleforge create "My Style" --character "…" --rule "…"`,
the GUI Profiles page, or via MCP `create_profile`.

## MCP server

```bash
styleforge mcp            # stdio MCP server
styleforge mcp-config claude     # copy-paste config snippet per harness
styleforge mcp-config codex      # also: opencode, continue, cursor, …
```

Tools: `detect_harnesses`, `list_profiles`, `get_profile`, `create_profile`,
`update_profile`, `apply_profile` (dry-run by default — pass
`"dry_run": false` to write), `status`.

Example (Claude Code / Cursor / Copilot style `mcpServers` JSON):

```json
{ "mcpServers": { "styleforge": { "command": "styleforge", "args": ["mcp"] } } }
```

StyleForge never silently rewrites a harness's MCP config; snippets are
printed for you to paste.

## CLI reference

```
styleforge detect [--json]            detected harnesses + instruction files
styleforge profiles [--json]          list profiles
styleforge show <slug> [--json]       profile detail / rendered block
styleforge create [name] [flags]      create profile (interactive default)
styleforge apply <slug> [--harness a,b] [--dry-run] [--yes]
styleforge status [--json]            applied profile per harness + drift
styleforge remove --all | --harness a,b
styleforge setup                      guided first-run setup
styleforge init-project [path]        STATUS.md + AGENTS.md scaffold
styleforge export <slug> <file>       share a profile
styleforge import <file>
styleforge doctor                     health check
styleforge mcp | mcp-config <harness>
styleforge gui                        desktop GUI (PyQt6)
```

## GUI

Professional dark desktop app (PyQt6, Inter): harness list with detection
confidence and applied state, profile gallery + editor with rendered-block
preview, apply flow with dry-run diff and backup notice, settings with health
checks, MCP snippet and removal. Same engine as CLI/MCP — no separate state.

Packaging: PyInstaller one-file builds per OS
(`pyinstaller --onefile --windowed -n StyleForge styleforge/gui.py` with the
package on the path); Linux is the reference platform.

## Status (honest)

| Area | State |
|---|---|
| Core, CLI, MCP | Verified on Linux: unit tests, MCP handshake, real detection/apply/status |
| GUI | Verified on Linux (PyQt6) with screenshots |
| macOS / Windows paths | Implemented from documented conventions, unit-tested with platform fixtures, **not yet run on real macOS/Windows** |
| Harness instruction paths | Verified where the harness was present; config-only detections are labelled as such |
| Aider / Roo global rules | Best-effort paths (noted in `detect` output); project rules are primary |

## Roadmap

- Signed installers (AppImage / DMG / MSI) via the CI matrix
- More adapters + per-harness MCP config writing behind an explicit flag
- Profile gallery sharing (import from URL), per-project profile overrides
- Drift auto-repair and scheduled re-apply

## Development

```bash
python3 -m unittest discover -s tests -v
```

CI (`.github/workflows/ci.yml`) runs the test matrix on Linux, macOS and
Windows. Core/CLI/MCP are standard-library only; the GUI needs PyQt6.

MIT licensed.
