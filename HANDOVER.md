# StyleForge — Handover Doc

**Date:** 2026-12-25 (IST) · **Owner:** Vansh Pratap Singh (Ekonop) · **Status:** published as v0.2.0 at https://github.com/Ekonop/styleforge (see STATUS.md for verified vs unverified state). The sections below are the original v1→v2 handover and research; the implementation now also includes v2.5 work (native OpenCode/Codex channels, global profile policy/sync, machine audit, snapshot-bound verification receipts).

---

## 1. What StyleForge is

A character / output-style configuration tool for locally detected AI agent harnesses. One profile, applied everywhere, instead of copy-pasting rules into every harness's instruction file. Cross-platform (Linux first priority, then macOS/Windows), professional GUI, prebuilt profiles for new users, built-in MCP server so other agents can create/apply profiles.

Origin: Vansh's desktop agents kept producing stubs/demos instead of real products. Root cause analysis: "done" was undefined, breadth beat depth, no adversarial verification, no truth ledger between sessions. StyleForge's default **Product Builder** profile encodes the fix.

## 2. Current state (verified 2026-12-25 ~03:44 IST)

- Repo: `~/Projects/styleforge` on cachyhp (HP EliteBook, CachyOS/KDE), branch `main`, commit `235b25f` "StyleForge 0.1.0", **clean tree, not pushed anywhere**.
- Stack: stdlib-only Python core/CLI/MCP (Linux XDG / macOS Application Support / Windows %APPDATA% paths, per-OS harness paths, CI matrix ubuntu/macos/windows) + PyQt6 GUI (Inter, Linear-dark).
- Launchers: `~/.local/bin/styleforge`, `~/.local/bin/styleforge-gui`. Config/profiles/backups: `~/.config/styleforge/`.
- App-menu entry hand-created 2026-12-25: `~/.local/share/applications/styleforge.desktop` + `~/.local/share/icons/hicolor/scalable/apps/styleforge.svg` (validated). **The repo installer does not yet create this — P0 fix (§5.6).**
- 8 prebuilt profiles: Product Builder (anti-stub default), Reviewer/Auditor, UI Polish, Concise Executor, Mentor/Teacher, Researcher, Release/Ship-It, Beginner-Friendly. JSON storage, export/import, interactive create, GUI editor, `styleforge setup` onboarding, `init-project` (STATUS.md + AGENTS.md scaffold).
- CLI: detect / apply (dry-run diff, backups, idempotent) / status / remove / doctor / setup / init-project / mcp / mcp-config. MCP stdio server, 7 tools: detect_harnesses, list_profiles, get_profile, create_profile, update_profile, apply_profile (dry-run default), status. Handshake verified. MCP configs are **never auto-written** — snippets only.
- 17 unit tests pass; GUI screenshot-verified at 1180×760 (screenshots in `docs/screenshots/`).
- System docs: entry in `~/Documents/system-changes-log.md`, pointer in `~/AGENTS.md` (backup: `~/.config/styleforge/backups/20261225-033518/home-AGENTS.md`).
- Full v1 report: `~/workspace/your_files/agent-style-tool-report.md` (Muse workspace).

### Applied state on Vansh's machine

Product Builder applied as appended delimited managed blocks to 10 detected harnesses: Codex, OpenCode, Antigravity/Gemini, Cursor, Copilot, Pi, free-pi (binary+config), Claude Code, Continue, Windsurf (config-only). Adapters exist but undetected: Aider, Cline, Roo. Idempotent (second apply = all unchanged), doctor green, no drift at apply time.

**Nothing was overwritten.** Only two instruction files pre-existed: OpenCode `~/.config/opencode/AGENTS.md` (196 lines preserved, +38-line block = 234) and home `~/AGENTS.md`. Both backed up before touching: `~/.config/styleforge/backups/20261225-033458/opencode-AGENTS.md` and `.../20261225-033518/home-AGENTS.md`. Other 8 files were created new with `.did-not-exist` markers in the backup dir so removal deletes rather than restores. Undo: `styleforge remove --all`.

## 3. The open product question (drives v2)

Vansh: *"When changing style, will it really have any effect over the agent with little addition to its agent doc?"* Honest answer: yes, some effect (files load at session start; tone/format shift; agents confess stubs more), but an appended block is the weakest form — dilution (38 lines after 196), conflicts with existing rules, no enforcement, harness variance. v2 exists to fix exactly this.

## 4. Research findings (with sources)

- **Context files are followed but don't reliably improve outcomes.** ETH Zurich: no general task-success improvement, >20% higher inference cost; instructions well followed; useful for non-standard practices (anti-stub/verification rules qualify), harmful when redundant. https://arxiv.org/abs/2602.11988
- **Presence changes trajectory/cost.** AGENTS.md ≈28.6% lower median runtime, ≈16.6% fewer output tokens (124 PRs) — efficiency, not correctness. https://arxiv.org/html/2601.20404
- **Dilution/conflict documented.** Anthropic: target <200 lines per CLAUDE.md; longer files reduce adherence; CLAUDE.md is context, not enforced configuration; contradictory instructions may be picked between arbitrarily; write concrete, verifiable instructions. https://code.claude.com/docs/en/memory — Vansh's OpenCode file (196 + 38 appended) is near the worst combination.
- **Deterministic > non-deterministic.** "If you keep emphasising a CLAUDE.md line and it still gets missed, that's a sign the line belongs in a hook." https://code.claude.com/docs/en/best-practices
- **Instruction count is the enemy.** Lost-in-the-Middle (U-shaped attention) https://arxiv.org/abs/2307.03172, Chroma context rot https://www.trychroma.com/research/context-rot, instruction-count degradation https://arxiv.org/html/2510.14842 — all point one way: cutting 38 lines to ~8 beats moving 38 lines to the top. Position/repetition are weak levers.
- **A precedence statement cannot promote itself.** Hierarchy is a property of message roles; user-level text claiming to override everything is still user-level text. Scoped disambiguation wording is honest; override-everything wording is theatre (project instructions / current request should win over personal defaults).

### Native mechanisms worth using (channel changes, not prose rewrites)

| Harness | Mechanism | Source |
|---|---|---|
| Claude Code | Custom output styles `~/.claude/output-styles/`, `keep-coding-instructions: true` critical, `outputStyle` in settings.json | https://code.claude.com/docs/en/output-styles |
| Pi | `APPEND_SYSTEM.md` — true system-prompt append | https://docs.earendil.com/pi/latest/configuration |
| Codex | `developer_instructions` in config.toml (developer role, outside 32 KiB AGENTS.md cap) | https://learn.chatgpt.com/docs/agent-configuration/agents-md |
| OpenCode | `instructions` array + StyleForge-owned file | https://opencode.ai/docs/config |
| Gemini CLI, Windsurf global, Continue, Cline, Roo, Copilot | Markdown is already the strongest channel | — |

### v1 bugs found by research

1. **Copilot adapter wrote `~/.copilot/muse-instructions.md`, which matches no documented load path.** Correct: `~/.copilot/copilot-instructions.md`. That adapter likely never loaded. https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-custom-instructions
2. **Continue needs explicit `alwaysApply: true` frontmatter.** https://docs.continue.dev/customize/deep-dives/rules
3. **Windsurf global needs a size guard** (6,000-char cap reported, unverified — probe).

### Unverified — probe live before shipping claims

Cursor `~/.cursor/rules` loading (official docs describe User Rules as account/UI-managed) https://cursor.com/docs/rules · free-pi `APPEND_SYSTEM.md` parity · Antigravity modular rules (docs mirrors only) · Windsurf cap · Continue global rules dir · OpenCode `instructions` path expansion · Gemini `@import` resolution.

## 5. v2 design (agreed by 3-agent discussion: skeptic / native architect / product+enforcement)

Consensus: **prompt + proof + gate** — not better prose alone. Rules-sync is commodity; enforcement + honesty is the moat. README positioning line: *"A profile nudges; gates catch; neither guarantees."*

1. **Short core.** ≤8 imperative trigger→action→evidence lines (~120–180 words) at top + one-line closing checklist. **No detail appendix in the always-loaded file** (it cancels compression; detail belongs in on-demand rules/skills). Precedence = scoped disambiguation. Full profile text stays in StyleForge store/GUI.
2. **Native adapters only where the channel changes** (table in §4). Markdown elsewhere. Fix the 3 v1 bugs. Config merges (settings.json, config.toml) must backup + merge, never clobber; remove restores exactly.
3. **Conflict + budget scan** — possibly the most valuable layer for a 196-line file. Deterministic checks: line budget, double-loading via fallback files, duplicates. Advisory candidate-conflict report with line citations. **Never auto-delete user rules.** Success metric: net lines removed.
4. **Mechanical gates (build first — only real enforcement).** `styleforge check`: diff/staged stub/TODO/mock/fake-data scan with exemptions + allowlist-with-reason, exit codes, JSON output. STATUS.md *checker* (agent-written STATUS.md alone is theatre; machine-validated is evidence). Hook installer that never overwrites existing hooks (chain or refuse with instructions). CI snippet generator. Fresh-context reviewer brief generator. Comparable prior art: https://github.com/deAYS/cutcorners
5. **Benchmark-lite.** Automated model benchmark deferred (cost/keys/nondeterminism; promptfoo exists). Ship recorded A/B protocol: arms = none / v1-append / short-core / core+gates (ideally placebo), stub-trap tasks, vector scoring (hidden tests, stub markers, verification actually run, false-done claims, cost), **n shown prominently, no percentages without counts, publish mixed results**, pilot labelled underpowered. No fake numbers, don't burn paid quotas.
6. **Installer P0.** Auto-create Linux `.desktop` + icon; doctor verifies entry/Exec/icon. macOS `.app` / Windows `.lnk` generated but labelled unverified.
7. **Parity + standards.** GUI surfaces conflicts/budget/check results/adapter channel per harness; CLI+MCP parity (add check/scan tools); tests per mechanism with fake-HOME fixtures; idempotent apply; timestamped backups before any config change; dry-run diffs; never read/quote secrets; never auto-write MCP configs. The tool must obey its own Product Builder profile. Version 0.2.0.

## 6. Decisions still open for Vansh

- Approve config-mutation native adapters (Claude settings.json, Codex config.toml) vs markdown-only?
- Product Builder on every harness vs per-harness profiles (e.g. Reviewer on one, UI Polish on another)?
- Wire StyleForge MCP into harness configs (currently snippets only, by design)?
- Benchmark: run a small recorded A/B on which harness/quota?

## 7. Publish checklist (approved by Vansh, not done)

Secret scan (no tokens/personal paths/backups in repo) → LICENSE (MIT, match deskprint/sshd-monitor; copyright Vansh Pratap Singh) → README honest (Linux verified; macOS/Windows untested on real machines; benchmark limits; positioning line §5) → CONTRIBUTING (+ issue templates) → create public `Ekonop/styleforge` via `gh` (check name availability first) → push `main` → description + topics (ai-agents, agent-tools, mcp, model-context-protocol, developer-tools, python, qt, cross-platform) → release v0.2.0 with honest notes → watch CI matrix (ubuntu/macos/windows), fix real failures → update `~/Documents/system-changes-log.md`.

## 8. Known limitations (v1, honest list)

macOS/Windows untested on real machines (fixture-tested + CI matrix only) · config-only harnesses' pickup unconfirmed (and Copilot path was wrong, §4) · Aider/Roo global paths best-effort · GUI offscreen/screenshot-verified, not clicked through on live Wayland · no signed installers · appended-block effectiveness modest by design (§3).

---

*Handover written 2026-12-25 at Vansh's request. Research/discussion synthesis from three agents (effectiveness skeptic, harness-native architect, product/UX+enforcement); v2 build and publish remain to be done by whoever picks this up.*
