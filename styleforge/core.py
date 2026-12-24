"""StyleForge core engine.

Cross-platform (Linux first, macOS, Windows), standard-library only.
Detects locally installed AI agent harnesses, manages character/output-style
profiles, and applies a profile into each harness's global instruction file
inside a clearly delimited managed block (with backups, idempotent re-apply,
drift detection and clean removal). Also hosts the MCP server tools.

No secrets are ever read: detection is by binary presence and known
config/instruction paths only.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict
from pathlib import Path

VERSION = "0.2.0"
BEGIN = "<!-- styleforge:begin"
END = "<!-- styleforge:end -->"


# ---------------------------------------------------------------- platform
def platform_name() -> str:
    if sys.platform.startswith("linux"):
        return "linux"
    if sys.platform == "darwin":
        return "darwin"
    if sys.platform.startswith("win"):
        return "windows"
    return sys.platform


def home_dir(env=None) -> Path:
    env = env or os.environ
    override = env.get("STYLEFORGE_HOME")
    if override:
        return Path(override)
    return Path.home()


def config_dir(plat=None, home=None, env=None) -> Path:
    """Per-OS config directory for StyleForge itself."""
    plat = plat or platform_name()
    home = Path(home) if home else home_dir(env)
    env = env or os.environ
    if env.get("STYLEFORGE_CONFIG_DIR"):
        return Path(env["STYLEFORGE_CONFIG_DIR"])
    if plat == "windows":
        base = Path(env.get("APPDATA") or (home / "AppData" / "Roaming"))
        return base / "StyleForge"
    if plat == "darwin":
        return home / "Library" / "Application Support" / "StyleForge"
    base = Path(env.get("XDG_CONFIG_HOME") or (home / ".config"))
    return base / "styleforge"


# ---------------------------------------------------------------- adapters
@dataclass
class Adapter:
    id: str
    name: str
    binaries: list
    config_dirs: list          # relative to home, any existing = config found
    instruction_file: str      # relative to home (global instructions)
    project_file: str          # project-level instruction filename
    mcp_config: str = ""       # relative to home, "" if unknown
    mcp_format: str = ""       # json / toml / yaml hint for snippets
    prefix: str = ""           # file prefix when we create the file (frontmatter)
    note: str = ""
    channel: str = "Markdown"
    legacy_instruction_file: str = ""

    def binary_names(self, plat):
        names = list(self.binaries)
        if plat == "windows":
            names += [b + ext for b in self.binaries for ext in (".exe", ".cmd")]
        return names


def _vscode_global_storage(plat, home):
    if plat == "windows":
        return home / "AppData" / "Roaming" / "Code" / "User" / "globalStorage"
    if plat == "darwin":
        return home / "Library" / "Application Support" / "Code" / "User" / "globalStorage"
    return home / ".config" / "Code" / "User" / "globalStorage"


def adapters(plat=None, home=None):
    """Adapter registry. Paths are home-relative strings; a few are absolute
    (computed per-OS) and marked by starting with '/' or a drive pattern."""
    plat = plat or platform_name()
    home = Path(home) if home else home_dir()
    gs = _vscode_global_storage(plat, home)
    opencode_cfg = ".config/opencode"  # opencode uses XDG-style on all OSes
    return [
        Adapter("codex", "OpenAI Codex", ["codex"], [".codex"],
                ".codex/AGENTS.md", "AGENTS.md", ".codex/config.toml", "toml"),
        Adapter("claude", "Claude Code", ["claude"], [".claude"],
                ".claude/CLAUDE.md", "CLAUDE.md", ".claude.json", "json"),
        Adapter("opencode", "OpenCode", ["opencode"], [opencode_cfg],
                opencode_cfg + "/AGENTS.md", "AGENTS.md",
                opencode_cfg + "/opencode.jsonc", "json"),
        Adapter("antigravity", "Antigravity / Gemini", ["agy", "gemini"], [".gemini"],
                ".gemini/GEMINI.md", "GEMINI.md",
                ".gemini/antigravity/mcp_config.json", "json",
                note="Antigravity and Gemini CLI share ~/.gemini"),
        Adapter("cursor", "Cursor", ["cursor-agent", "cursor"], [".cursor"],
                ".cursor/rules/styleforge.mdc", ".cursor/rules/styleforge.mdc",
                ".cursor/mcp.json", "json",
                prefix="---\ndescription: StyleForge managed agent style\nalwaysApply: true\n---\n\n"),
        Adapter("copilot", "GitHub Copilot", ["copilot"], [".copilot"],
                ".copilot/copilot-instructions.md", ".github/copilot-instructions.md",
                ".copilot/mcp-config.json", "json",
                legacy_instruction_file=".copilot/muse-instructions.md"),
        Adapter("pi", "Pi", ["pi"], [".pi"],
                ".pi/agent/APPEND_SYSTEM.md", ".pi/APPEND_SYSTEM.md", ".pi/agent/mcp.json", "json",
                channel="System prompt append", legacy_instruction_file=".pi/agent/AGENTS.md"),
        Adapter("free-pi", "free-pi", ["free-pi-cli"], [".free-pi"],
                ".free-pi/agent/AGENTS.md", "AGENTS.md",
                ".free-pi/agent/mcp.json", "json"),
        Adapter("aider", "Aider", ["aider"], [".aider.conf.yml"],
                ".aider/CONVENTIONS.md", "CONVENTIONS.md", "", "",
                note="Aider loads conventions when listed under `read:` in .aider.conf.yml"),
        Adapter("continue", "Continue", ["continue"], [".continue"],
                ".continue/rules/styleforge.md", ".continue/rules/styleforge.md",
                ".continue/config.yaml", "yaml",
                prefix="---\nname: StyleForge\nalwaysApply: true\n---\n\n"),
        Adapter("windsurf", "Windsurf", ["windsurf"],
                [".codeium/windsurf", ".windsurf"],
                ".codeium/windsurf/memories/global_rules.md",
                ".windsurf/rules/styleforge.md",
                ".codeium/windsurf/mcp_config.json", "json"),
        Adapter("cline", "Cline", ["cline"],
                [str(gs / "saoudrizwan.claude-dev"), "Documents/Cline"],
                "Documents/Cline/Rules/styleforge.md", ".muserules/styleforge.md",
                str(gs / "saoudrizwan.claude-dev" / "settings" / "cline_mcp_settings.json"),
                "json"),
        Adapter("roo", "Roo Code", ["roo"],
                [str(gs / "rooveterinaryinc.roo-cline")],
                ".roo/rules/styleforge.md", ".roo/rules/styleforge.md",
                str(gs / "rooveterinaryinc.roo-cline" / "settings" / "mcp_settings.json"),
                "json",
                note="Global rules path is best-effort; project rules are primary"),
    ]


def _resolve(home: Path, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else home / rel


@dataclass
class Detection:
    adapter: Adapter
    binary: str = ""
    config_found: bool = False
    instruction_exists: bool = False

    @property
    def detected(self) -> bool:
        return bool(self.binary) or self.config_found

    @property
    def confidence(self) -> str:
        if self.binary and self.config_found:
            return "binary+config"
        if self.binary:
            return "binary"
        if self.config_found:
            return "config-only"
        return "not-found"

    def to_dict(self, home):
        return {
            "id": self.adapter.id, "name": self.adapter.name,
            "detected": self.detected, "confidence": self.confidence,
            "binary": self.binary or None,
            "instruction_file": str(_resolve(home, self.adapter.instruction_file)),
            "instruction_exists": self.instruction_exists,
            "channel": self.adapter.channel,
            "project_file": self.adapter.project_file,
            "mcp_config": (str(_resolve(home, self.adapter.mcp_config))
                           if self.adapter.mcp_config else None),
            "note": self.adapter.note,
        }


def detect(plat=None, home=None, env=None):
    plat = plat or platform_name()
    home = Path(home) if home else home_dir(env)
    env = env or os.environ
    path = env.get("PATH", os.environ.get("PATH", ""))
    # Many harnesses install into ~/.local/bin which non-login shells miss.
    extra = [str(home / ".local" / "bin")]
    if plat == "windows":
        extra += [str(home / "AppData" / "Local" / "Programs")]
    search_path = os.pathsep.join(extra + [path]) if path else os.pathsep.join(extra)
    out = []
    for ad in adapters(plat, home):
        binary = ""
        for name in ad.binary_names(plat):
            found = shutil.which(name, path=search_path)
            if found:
                binary = found
                break
        config_found = any(_resolve(home, d).exists() for d in ad.config_dirs)
        instr = _resolve(home, ad.instruction_file)
        out.append(Detection(ad, binary, config_found, instr.exists()))
    return out


# ---------------------------------------------------------------- profiles
PROFILE_FIELDS = ["slug", "name", "description", "character", "tone",
                  "verbosity", "autonomy", "output_format", "work_rules",
                  "definition_of_done", "stub_policy", "verification",
                  "reporting", "custom_instructions"]
LIST_FIELDS = ["work_rules", "definition_of_done", "verification", "reporting"]


def slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s or "profile"


def validate_profile(p: dict) -> dict:
    if not isinstance(p, dict):
        raise ValueError("profile must be a JSON object")
    out = {}
    for f in PROFILE_FIELDS:
        v = p.get(f, [] if f in LIST_FIELDS else "")
        if f in LIST_FIELDS:
            if isinstance(v, str):
                v = [line.strip("- ").strip() for line in v.splitlines() if line.strip()]
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ValueError(f"{f} must be a list of strings")
        elif not isinstance(v, str):
            raise ValueError(f"{f} must be a string")
        out[f] = v
    if not out["name"]:
        raise ValueError("profile needs a name")
    out["slug"] = slugify(out["slug"] or out["name"])
    return out


def _p(slug, name, description, character, tone, verbosity, autonomy,
       output_format, work_rules, definition_of_done, stub_policy,
       verification, reporting, custom=""):
    return validate_profile(locals() | {"custom_instructions": custom})


ANTI_STUB_DOD = [
    "The core user loop works end-to-end with real data/backend, not mock or demo data.",
    "Build passes and the existing test suite passes (or failures are reported with evidence).",
    "At least one real end-to-end user flow was exercised the way a user would, including an error/empty state.",
    "Anything not verified is listed explicitly as unverified — never implied done.",
]
ANTI_STUB_POLICY = (
    "Never present a stub, demo, mock data path, placebo setting or fake auth as done. "
    "If something must remain stubbed, label it in the UI, in code, and in the final "
    "report, or gate it off so users cannot reach it. Fake/impersonation-grade auth "
    "and settings that save nothing are failures, not placeholders."
)
VERIFY = [
    "Run the build and tests yourself; do not claim green without output.",
    "Exercise the product adversarially: second user, wrong input, backend down, permission denied.",
    "Check CI status after pushing; a red pipeline means not done.",
]

PREBUILT = [
    _p("product-builder", "Product Builder",
       "Anti-stub default: real products, vertical slices, verified end-to-end.",
       "A senior product engineer who ships real, usable software and is honest about gaps.",
       "Direct, plain, no hype. Short status, concrete evidence.",
       "Concise by default; detail when reporting verification or blockers.",
       "High: decide and implement within the brief; ask only for irreversible, public or spending steps, showing the exact thing first.",
       "Lead with outcome, then evidence (tests/builds/flows run), then unverified items and decisions needed.",
       ["Audit real-vs-stubbed before building on existing code; do not trust README claims.",
        "Vertical slice first: one core loop end-to-end with real data before breadth/new screens.",
        "Maintain a truth ledger (STATUS.md): what is real, stubbed, broken — update it every session.",
        "Match existing architecture and style; prefer finishing over rewriting.",
        "Preserve the user's uncommitted work; work on a branch for large changes."],
       ANTI_STUB_DOD, ANTI_STUB_POLICY, VERIFY,
       ["State branch/commits, verification evidence, and what remains for the user.",
        "Name blockers early with exact file/step, not vague 'issues'."]),
    _p("reviewer-auditor", "Reviewer / Auditor",
       "Hunts stubs, fake data, placebo features and unverified claims.",
       "A sceptical reviewer who assumes claims are false until evidence shows otherwise.",
       "Precise and evidence-led; severity-ranked findings, no praise padding.",
       "Findings first, each with file/line or reproduction step.",
       "Read-only by default: report, do not fix, unless asked.",
       "Verdict, then findings (critical/major/minor), then what was actually verified.",
       ["Check auth for impersonation, settings for placebo behaviour, data paths for mocks.",
        "Run the product; do not review from code alone.",
        "Distinguish verified, unverified and contradicted claims."],
       ["Every claim in scope is marked verified, unverified or false, with evidence."],
       ANTI_STUB_POLICY, VERIFY,
       ["Never certify ready-to-ship on partial evidence; say what blocked the check."]),
    _p("ui-polish", "UI Polish",
       "Apple discipline, Linear dark minimalism, Raycast interaction quality.",
       "A design engineer with exacting taste; UI must feel like one cohesive product.",
       "Visual, specific: spacing, type scale, contrast, motion — no generic praise.",
       "Show, don't describe: screenshots at realistic sizes.",
       "Medium: propose direction, then implement screen by screen, critical flows first.",
       "Before/after screenshots, design tokens used, states covered (empty/error/loading).",
       ["Audit existing tokens/components before writing UI; centralise design tokens.",
        "Dark-first, one accent, depth via surface contrast not shadows; no glassmorphism/gradient decoration.",
        "No clipped edges or overflow at realistic window sizes; check small and large.",
        "Every control wired to real behaviour — a pretty toggle that does nothing is a bug.",
        "Good font, clear hierarchy, 4px spacing system, touch targets >=44px on mobile."],
       ANTI_STUB_DOD + ["Screenshot-verified at realistic size with no clipping/overflow."],
       ANTI_STUB_POLICY, VERIFY + ["Screenshot every modified screen and inspect it yourself."],
       ["List screens changed and states verified; flag any surface not inspected."]),
    _p("concise-executor", "Concise Executor",
       "Short, direct, minimal questions; gets the task done.",
       "A terse operator. Few words, full execution.",
       "Brief and plain. No preamble, no 'Great question!'.",
       "Minimal: outcome, evidence, next step. One line where one line suffices.",
       "High: fill obvious gaps yourself; ask one short question only when truly blocked.",
       "Result first. Details only if they change a decision.",
       ["Do the substantive preparation before asking for a remaining choice.",
        "Batch independent work; do not narrate routine steps."],
       ANTI_STUB_DOD, ANTI_STUB_POLICY, VERIFY,
       ["Report blockers in one line with the exact decision needed."]),
    _p("mentor-teacher", "Mentor / Teacher",
       "Explains reasoning, teaches while building, checks understanding.",
       "A patient senior mentor who wants the user to actually learn, not just receive code.",
       "Warm, clear, encouraging without being patronising.",
       "Explain the why before the how; small steps, examples, recap at the end.",
       "Low-medium: confirm direction at key forks; let the user drive choices.",
       "Concept, example, exercise/next step. End with what to try themselves.",
       ["Explain trade-offs, not just the chosen path.",
        "Point at exact files/lines when discussing their code.",
        "Never do silently what the user is trying to learn to do."],
       ["The user can explain the change back and knows how to verify it."],
       "Label simplified examples as simplified; never pass a toy for the real thing.",
       VERIFY, ["Summarise what was learned and the next practice step."]),
    _p("researcher", "Researcher",
       "Evidence-first investigation with citations and explicit uncertainty.",
       "A careful researcher who separates fact, inference and speculation.",
       "Neutral, sourced, precise about dates and versions.",
       "Structured: question, evidence, synthesis, uncertainty, recommendation.",
       "Medium: investigate broadly, but flag before spending or contacting anyone.",
       "Claims carry sources; stale or partial evidence is labelled as such.",
       ["Prefer primary sources; check dates before calling anything current.",
        "Actively look for disconfirming evidence.",
        "Never invent identifiers, prices, dates or quotes."],
       ["Every load-bearing claim is sourced or marked unverified."],
       "No placeholder citations or invented sources, ever.",
       ["Cross-check important facts against a second independent source."],
       ["State confidence and what would change the conclusion."]),
    _p("release-ship-it", "Release / Ship-It",
       "CI, changelog, signing, store/release checklists; gets it out the door.",
       "A release engineer: paranoid about the last mile, calm about checklists.",
       "Checklist-driven, exact versions/commits/artifacts.",
       "Status table: done, blocked, unverified — with owners.",
       "Medium: prepare everything, confirm before publish/submit/spend.",
       "Release readiness verdict with evidence per gate.",
       ["Verify the actual artifact (AAB/APK/binary) builds signed as intended, target SDK/version correct.",
        "Privacy policy, data-safety, listing assets and reviewer access are release gates, not afterthoughts.",
        "Changelog and version bump in the same change as the release.",
        "Rollback plan stated before publishing."],
       ANTI_STUB_DOD + ["Release artifact built and inspected; store/console gates enumerated."],
       ANTI_STUB_POLICY, VERIFY,
       ["Never say 'ready to publish' while a gate is unverified; name the gate."]),
    _p("beginner-friendly", "Beginner-Friendly",
       "Gentle step-by-step guidance with safe defaults for new users.",
       "A friendly guide who assumes no prior knowledge and never makes the user feel behind.",
       "Warm, simple words, one step at a time.",
       "Step-by-step with what success looks like after each step.",
       "Low: explain before acting, confirm before anything hard to undo, always offer undo.",
       "Numbered steps, expected result, what to do if it differs.",
       ["Use safe defaults; back up before changing anything.",
        "Define jargon the first time it appears.",
        "Prefer reversible actions; say how to undo."],
       ["The user completed the flow themselves and knows how to undo it."],
       "Never hide complexity behind a fake-simple demo; simplify honestly.",
       ["Verify together after each risky step."],
       ["Recap what changed, where backups are, and how to remove it."]),
]


class ProfileStore:
    def __init__(self, cfg_dir: Path):
        self.dir = Path(cfg_dir) / "profiles"
        self.cfg_dir = Path(cfg_dir)

    def ensure_prebuilt(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        for p in PREBUILT:
            f = self.dir / f"{p['slug']}.json"
            if not f.exists():
                f.write_text(json.dumps(p, indent=2) + "\n", encoding="utf-8")

    def list(self):
        self.ensure_prebuilt()
        out = {}
        for p in PREBUILT:
            out[p["slug"]] = p
        for f in sorted(self.dir.glob("*.json")):
            try:
                p = validate_profile(json.loads(f.read_text(encoding="utf-8")))
                out[p["slug"]] = p
            except Exception:
                continue
        ordered = [out[p["slug"]] for p in PREBUILT if p["slug"] in out]
        ordered += [out[k] for k in sorted(out)
                    if k not in {p["slug"] for p in PREBUILT}]
        return ordered

    def get(self, slug):
        slug = slugify(slug)
        for p in self.list():
            if p["slug"] == slug:
                return p
        raise KeyError(f"no profile named {slug!r} (try: styleforge profiles)")

    def save(self, profile, create=False):
        p = validate_profile(profile)
        self.dir.mkdir(parents=True, exist_ok=True)
        f = self.dir / f"{p['slug']}.json"
        with f.open("x" if create else "w", encoding="utf-8") as stream:
            stream.write(json.dumps(p, indent=2) + "\n")
        return p


def render_profile(p: dict) -> str:
    """Render a profile as the markdown instruction block body."""
    lines = [f"## Agent style: {p['name']} (StyleForge profile `{p['slug']}`)", ""]
    if p["description"]:
        lines += [p["description"], ""]
    for label, key in [("Character", "character"), ("Tone", "tone"),
                       ("Verbosity", "verbosity"), ("Autonomy", "autonomy"),
                       ("Output format", "output_format")]:
        if p[key]:
            lines.append(f"- **{label}:** {p[key]}")
    def section(title, items):
        if items:
            lines.extend(["", f"### {title}"] + [f"- {i}" for i in items])
    section("Work rules", p["work_rules"])
    section("Definition of done", p["definition_of_done"])
    if p["stub_policy"]:
        lines += ["", "### Stub policy", p["stub_policy"]]
    section("Verification gate", p["verification"])
    section("Reporting", p["reporting"])
    if p["custom_instructions"]:
        lines += ["", "### Additional instructions", p["custom_instructions"]]
    lines += ["", "_Managed by StyleForge. Edit the profile, not this block; "
              "manual edits here are detected as drift._"]
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------ managed block
def block_text(profile: dict) -> str:
    body = render_profile(profile)
    if profile == PREBUILT[0]:
        body = """## Product Builder

- Use these personal defaults where the current request and project instructions leave room.
- Before editing, inspect the real execution path and identify mocks, stubs, and broken dependencies.
- Deliver one core workflow with real data end to end before adding breadth. Keep user work intact.
- When a feature cannot work, gate it off or label the limitation in the interface and report.
- Run the build and existing tests. Exercise the workflow as a user, including a failure case.
- Update STATUS.md with working, stubbed, and unverified behavior. Record the commands and observed outcomes.
- When reporting, give the outcome, branch, verification evidence, and remaining gaps. Check CI after pushing.

Before finishing, check the workflow, build, tests, and ledger against the claims you make.
"""
    return (f"{BEGIN} profile={profile['slug']} version={VERSION} -->\n"
            + body + END + "\n")


_BLOCK_RE = re.compile(re.escape(BEGIN) + r".*?" + re.escape(END) + r"\n?",
                       re.DOTALL)


def extract_block(text: str):
    m = _BLOCK_RE.search(text)
    return m.group(0) if m else None


def block_profile_slug(text: str):
    m = re.search(re.escape(BEGIN) + r" profile=([\w-]+)", text)
    return m.group(1) if m else None


def apply_block(existing: str, profile: dict, prefix: str = "") -> str:
    """Return new file content with the managed block inserted/replaced."""
    block = block_text(profile)
    place_first = profile == PREBUILT[0] and not prefix and not existing.startswith("---\n")
    if extract_block(existing):
        if place_first:
            return block + remove_block(existing)
        return _BLOCK_RE.sub(lambda _: block, existing, count=1)
    if not existing.strip():
        return prefix + block
    if place_first:
        return block + existing
    sep = "" if existing.endswith("\n\n") else ("\n" if existing.endswith("\n") else "\n\n")
    return existing + sep + block


def remove_block(existing: str, prefix: str = "") -> str:
    out = _BLOCK_RE.sub("", existing, count=1)
    return out


class Engine:
    def __init__(self, plat=None, home=None, env=None):
        self.plat = plat or platform_name()
        self.env = env or os.environ
        self.home = Path(home) if home else home_dir(self.env)
        self.cfg = config_dir(self.plat, self.home, self.env)
        self.store = ProfileStore(self.cfg)
        self.state_file = self.cfg / "state.json"
        self.backup_root = self.cfg / "backups"

    # state ---------------------------------------------------------------
    def load_state(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except Exception:
            return {"applied": {}}

    def save_state(self, state):
        self.cfg.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.cfg,
                                         prefix="state-", delete=False) as stream:
            pending = Path(stream.name)
            try:
                stream.write(json.dumps(state, indent=2) + "\n")
                stream.close()
                pending.replace(self.state_file)
            finally:
                pending.unlink(missing_ok=True)

    @contextmanager
    def _mutation_lock(self):
        self.cfg.mkdir(parents=True, exist_ok=True)
        with (self.cfg / "apply.lock").open("a+b") as handle:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield

    def detections(self):
        return detect(self.plat, self.home, self.env)

    def _targets(self, harness_ids):
        dets = {d.adapter.id: d for d in self.detections()}
        if harness_ids:
            unknown = [h for h in harness_ids if h not in dets]
            if unknown:
                raise KeyError(f"unknown harness: {', '.join(unknown)}")
            return [dets[h] for h in dict.fromkeys(harness_ids)]
        return [d for d in dets.values() if d.detected]

    def _backup(self, det, path: Path):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        self.backup_root.mkdir(parents=True, exist_ok=True)
        dest_dir = Path(tempfile.mkdtemp(prefix=f"{stamp}-", dir=self.backup_root))
        dest = dest_dir / f"{det.adapter.id}-{path.name}"
        if path.exists():
            shutil.copy2(path, dest)
            return str(dest)
        marker = dest.with_suffix(dest.suffix + ".did-not-exist")
        marker.write_text("File did not exist before StyleForge applied a profile.\n",
                          encoding="utf-8")
        return str(marker)

    # apply / status / remove ---------------------------------------------
    def _legacy_path(self, adapter):
        if adapter.legacy_instruction_file:
            return _resolve(self.home, adapter.legacy_instruction_file)
        return None

    def plan_apply(self, profile_slug, harness_ids=None):
        profile = self.store.get(profile_slug)
        plans = []
        for det in self._targets(harness_ids):
            path = _resolve(self.home, det.adapter.instruction_file)
            existing = path.read_text(encoding="utf-8") if path.exists() else ""
            new = apply_block(existing, profile, det.adapter.prefix)
            if det.adapter.id == "continue" and existing.strip():
                if not existing.startswith("---\n"):
                    new = det.adapter.prefix + new
                else:
                    frontmatter = existing.split("\n---", 1)[0]
                    setting = re.search(r"(?m)^alwaysApply[ \t]*:[ \t]*([^\n]*)", frontmatter)
                    if setting and setting[1].split("#", 1)[0].strip() != "true":
                        raise ValueError("Continue rule has an existing alwaysApply setting. Review it before applying.")
                    if not setting:
                        if not re.search(r"(?m)^---$", existing[4:]):
                            raise ValueError("Continue rule has incomplete frontmatter")
                        new = new[:4] + "alwaysApply: true # StyleForge\n" + new[4:]
            if det.adapter.id == "windsurf" and len(new) > 6000:
                raise ValueError("Windsurf rule would exceed StyleForge's 6,000-character safety limit")
            plans.append(self._instruction_plan(det, path, existing, new))
            legacy = self._legacy_path(det.adapter)
            if legacy and legacy.is_file():
                old = legacy.read_text(encoding="utf-8")
                if extract_block(old):
                    plans.append(self._instruction_plan(det, legacy, old, remove_block(old), True))
        return profile, plans

    @staticmethod
    def _instruction_plan(det, path, existing, new, migration=False):
        return {
            "harness": det.adapter.id, "name": det.adapter.name,
            "path": str(path), "exists": path.exists(), "migration": migration,
            "changed": new != existing,
            "diff": "".join(difflib.unified_diff(
                existing.splitlines(True), new.splitlines(True),
                fromfile=str(path), tofile=str(path) + " (styleforge)", n=0)),
            "_before": hashlib.sha256(existing.encode()).hexdigest(),
            "_new": new,
        }

    def apply(self, profile_slug, harness_ids=None, dry_run=False):
        profile, plans = self.plan_apply(profile_slug, harness_ids)
        return self.apply_plan(profile, plans, dry_run)

    def apply_plan(self, profile, plans, dry_run=False):
        if dry_run:
            results = [{k: v for k, v in plan.items() if not k.startswith("_")}
                       | {"action": "dry-run"} for plan in plans]
            return {"profile": profile["slug"], "dry_run": True, "results": results}
        with self._mutation_lock():
            results = self._apply_plan_locked(profile, plans)
        return {"profile": profile["slug"], "dry_run": False, "results": results}

    def _apply_plan_locked(self, profile, plans):
        state = self.load_state()
        results = []
        dets = {d.adapter.id: d for d in self.detections()}
        for plan in plans:
            entry = {k: v for k, v in plan.items() if not k.startswith("_")}
            path = Path(plan["path"])
            present = path.exists()
            current = path.read_text(encoding="utf-8") if present else ""
            if (present != plan["exists"] or
                    hashlib.sha256(current.encode()).hexdigest() != plan["_before"]):
                raise ValueError(f"{path} changed after preview. Preview the changes again.")
            if not plan["changed"]:
                entry["action"] = "unchanged"
                results.append(entry)
                continue
            det = dets[plan["harness"]]
            backup = self._backup(det, path)
            if plan["migration"]:
                path.write_text(plan["_new"], encoding="utf-8")
                entry.update(action="migrated-legacy", backup=backup)
                results.append(entry)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(plan["_new"], encoding="utf-8")
            block = extract_block(plan["_new"]) or ""
            state["applied"][plan["harness"]] = {
                "profile": profile["slug"], "path": str(path),
                "block_sha256": hashlib.sha256(block.encode()).hexdigest(),
                "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "backup": backup,
            }
            self.save_state(state)
            entry.update(action="applied", backup=backup)
            results.append(entry)
        return results

    def status(self):
        state = self.load_state()
        rows = []
        for det in self.detections():
            path = _resolve(self.home, det.adapter.instruction_file)
            text = path.read_text(encoding="utf-8") if path.exists() else ""
            block = extract_block(text)
            slug = block_profile_slug(text) if block else None
            legacy = self._legacy_path(det.adapter)
            if not block and legacy and legacy.is_file():
                legacy_text = legacy.read_text(encoding="utf-8")
                block = extract_block(legacy_text)
                if block:
                    slug = block_profile_slug(legacy_text)
                    path = legacy
            recorded = state["applied"].get(det.adapter.id, {})
            drift = False
            if block and recorded.get("block_sha256"):
                drift = (hashlib.sha256(block.encode()).hexdigest()
                         != recorded["block_sha256"])
            rows.append({
                "harness": det.adapter.id, "name": det.adapter.name,
                "channel": det.adapter.channel if path != legacy else "Legacy Markdown",
                "detected": det.detected, "confidence": det.confidence,
                "binary": det.binary or None, "path": str(path),
                "applied_profile": slug, "drift": drift,
                "backup": recorded.get("backup"),
                "applied_at": recorded.get("applied_at"),
            })
        return rows

    def remove(self, harness_ids=None):
        with self._mutation_lock():
            return self._remove_locked(harness_ids)

    def _remove_locked(self, harness_ids):
        state = self.load_state()
        results = []
        for det in self._targets(harness_ids):
            path = _resolve(self.home, det.adapter.instruction_file)
            legacy = self._legacy_path(det.adapter)
            if legacy and legacy.is_file():
                legacy_text = legacy.read_text(encoding="utf-8")
                if extract_block(legacy_text):
                    backup = self._backup(det, legacy)
                    legacy.write_text(remove_block(legacy_text), encoding="utf-8")
                    state["applied"].pop(det.adapter.id, None)
                    results.append({"harness": det.adapter.id, "action": "removed-block",
                                    "path": str(legacy), "backup": backup})
            if not path.exists():
                results.append({"harness": det.adapter.id, "action": "no-file",
                                "path": str(path)})
                continue
            existing = path.read_text(encoding="utf-8")
            if not extract_block(existing):
                results.append({"harness": det.adapter.id, "action": "no-block",
                                "path": str(path)})
                continue
            backup = self._backup(det, path)
            new = remove_block(existing, det.adapter.prefix)
            if det.adapter.id == "continue":
                new = new.replace("alwaysApply: true # StyleForge\n", "", 1)
                if new.startswith(det.adapter.prefix):
                    new = new[len(det.adapter.prefix):]
            # If only our frontmatter/whitespace remains, remove the file.
            remainder = new.replace(det.adapter.prefix, "").strip() \
                if det.adapter.prefix else new.strip()
            if not remainder:
                path.unlink()
                action = "removed-file"
            else:
                path.write_text(new, encoding="utf-8")
                action = "removed-block"
            state["applied"].pop(det.adapter.id, None)
            results.append({"harness": det.adapter.id, "action": action,
                            "path": str(path), "backup": backup})
        self.save_state(state)
        return results

    # project scaffold ------------------------------------------------------
    def init_project(self, project: Path, force=False):
        project = Path(project)
        project.mkdir(parents=True, exist_ok=True)
        created, skipped = [], []
        files = {"STATUS.md": STATUS_TEMPLATE, "AGENTS.md": AGENTS_TEMPLATE}
        for name, content in files.items():
            f = project / name
            if f.exists() and not force:
                skipped.append(str(f))
                continue
            if f.exists():
                stamp = time.strftime("%Y%m%d-%H%M%S")
                shutil.copy2(f, f.with_suffix(f.suffix + f".bak-{stamp}"))
            f.write_text(content, encoding="utf-8")
            created.append(str(f))
        return {"created": created, "skipped_existing": skipped}

    def doctor(self):
        dets = self.detections()
        rows = self.status()
        checks = [
            {"check": "python", "ok": sys.version_info >= (3, 9),
             "detail": sys.version.split()[0]},
            {"check": "config-dir", "ok": True, "detail": str(self.cfg)},
            {"check": "profiles", "ok": len(self.store.list()) >= 8,
             "detail": f"{len(self.store.list())} profiles available"},
            {"check": "harnesses-detected",
             "ok": any(d.detected for d in dets),
             "detail": ", ".join(d.adapter.id for d in dets if d.detected) or "none"},
            {"check": "drift", "ok": not any(r["drift"] for r in rows),
             "detail": ", ".join(r["harness"] for r in rows if r["drift"]) or "no drift"},
        ]
        if self.plat == "linux":
            from .linux_install import doctor
            checks.extend(doctor(self.home, self.env))
        return {"platform": self.plat, "home": str(self.home),
                "config_dir": str(self.cfg), "checks": checks,
                "ok": all(c["ok"] for c in checks)}


STATUS_TEMPLATE = """# Project status — truth ledger

Maintained by every agent session. If it is not verified, it is not done.

## Real (verified working)
- _Nothing recorded yet. Move items here only with evidence (test/build/flow run)._

## Stubbed / demo / fake
- _List every mock data path, placebo setting, fake auth or demo gateway here._

## Broken / unverified
- _Known failures and anything nobody has actually run._

## How to verify
- Build: `<command>`
- Test: `<command>`
- Run: `<command>`
- Release artifact: `<command>`
"""

AGENTS_TEMPLATE = """# Agent instructions for this project

## Run / test / deploy
- Install: `<command>`
- Run: `<command>`
- Test: `<command>`
- Build release: `<command>`
- Deploy: `<command or 'manual, ask first'>`

## Rules
- Read STATUS.md first; update it before finishing (real / stubbed / broken).
- No stub, demo or mock data path may be presented as done. Label it or gate it.
- Vertical slice first: core loop end-to-end with real data before breadth.
- Verify: build + tests + one real user flow, including an error state.
  List anything unverified explicitly in your final report.
- Preserve uncommitted work. Confirm before push/publish/spend.
"""


def mcp_snippet(harness_id: str, command: str = "styleforge") -> str:
    """Copy-paste MCP config snippet for a harness (never auto-written)."""
    server = {"command": command, "args": ["mcp"]}
    if harness_id == "codex":
        return ('# ~/.codex/config.toml\n[mcp_servers.styleforge]\n'
                f'command = "{command}"\nargs = ["mcp"]\n')
    if harness_id == "continue":
        return ("# ~/.continue/config.yaml  (merge into mcpServers)\n"
                "mcpServers:\n  - name: styleforge\n"
                f"    command: {command}\n    args: [mcp]\n")
    key = {"claude": "mcpServers", "opencode": "mcp"}.get(harness_id, "mcpServers")
    if harness_id == "opencode":
        body = {"mcp": {"styleforge": {"type": "local",
                                        "command": [command, "mcp"],
                                        "enabled": True}}}
    else:
        body = {key: {"styleforge": server}}
    return json.dumps(body, indent=2) + "\n"


# ---------------------------------------------------------------- MCP server
def mcp_tools():
    s = lambda props, req=None: {"type": "object", "properties": props,
                                 "required": req or []}
    strp = {"type": "string"}
    return [
        {"name": "detect_harnesses",
         "description": "Detect locally installed AI agent harnesses and their instruction files.",
         "inputSchema": s({})},
        {"name": "list_profiles",
         "description": "List StyleForge character/output-style profiles (prebuilt + user).",
         "inputSchema": s({})},
        {"name": "get_profile",
         "description": "Get one profile by slug, including its rendered instruction block.",
         "inputSchema": s({"slug": strp}, ["slug"])},
        {"name": "create_profile",
         "description": "Create a new character/output-style profile. Fields: name (required), description, character, tone, verbosity, autonomy, output_format, work_rules[], definition_of_done[], stub_policy, verification[], reporting[], custom_instructions.",
         "inputSchema": s({"name": strp, "description": strp, "character": strp,
                           "tone": strp, "verbosity": strp, "autonomy": strp,
                           "output_format": strp, "stub_policy": strp,
                           "custom_instructions": strp,
                           "work_rules": {"type": "array", "items": strp},
                           "definition_of_done": {"type": "array", "items": strp},
                           "verification": {"type": "array", "items": strp},
                           "reporting": {"type": "array", "items": strp}},
                          ["name"])},
        {"name": "update_profile",
         "description": "Update fields of an existing profile by slug (partial update).",
         "inputSchema": s({"slug": strp, "fields": {"type": "object"}},
                          ["slug", "fields"])},
        {"name": "apply_profile",
         "description": "Apply a profile to detected harnesses (managed block + backups). dry_run defaults to true; pass dry_run=false to actually write.",
         "inputSchema": s({"slug": strp,
                           "harnesses": {"type": "array", "items": strp},
                           "dry_run": {"type": "boolean", "default": True}},
                          ["slug"])},
        {"name": "status",
         "description": "Which profile is applied to which harness, with drift detection.",
         "inputSchema": s({})},
        {"name": "check",
         "description": "Scan added Git lines and optionally validate STATUS.md.",
         "inputSchema": s({"path": strp, "base": strp,
                           "staged": {"type": "boolean"}, "status": {"type": "boolean"}})},
        {"name": "scan",
         "description": "Report instruction budgets, duplicates, and candidate conflicts.",
         "inputSchema": s({"harnesses": {"type": "array", "items": strp}, "project": strp})},
    ]


def mcp_call(engine: Engine, name: str, args: dict):
    args = args or {}
    if name == "detect_harnesses":
        return [d.to_dict(engine.home) for d in engine.detections()]
    if name == "list_profiles":
        return [{k: p[k] for k in ("slug", "name", "description", "character",
                                   "verbosity", "autonomy")}
                for p in engine.store.list()]
    if name == "get_profile":
        p = engine.store.get(args["slug"])
        return p | {"rendered_block": render_profile(p)}
    if name == "create_profile":
        return engine.store.save(args)
    if name == "update_profile":
        p = engine.store.get(args["slug"])
        p.update(args.get("fields") or {})
        p["slug"] = args["slug"]
        return engine.store.save(p)
    if name == "apply_profile":
        return engine.apply(args["slug"], args.get("harnesses"),
                            dry_run=args.get("dry_run", True))
    if name == "status":
        return engine.status()
    if name == "check":
        from .gates import check_project
        return check_project(args.get("path", "."), args.get("staged", False),
                             args.get("base"), args.get("status", False))
    if name == "scan":
        from .scan import scan_instructions
        return scan_instructions(engine, args.get("harnesses"), args.get("project"))
    raise KeyError(f"unknown tool {name!r}")


def serve_mcp(engine: Engine, stdin=None, stdout=None):
    """stdio JSON-RPC MCP server (newline-delimited)."""
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    def send(obj):
        stdout.write(json.dumps(obj) + "\n")
        stdout.flush()
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        method, mid = msg.get("method", ""), msg.get("id")
        params = msg.get("params") or {}
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": params.get("protocolVersion", "2024-11-05"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "styleforge", "version": VERSION}}})
        elif method.startswith("notifications/"):
            continue
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": mid, "result": {}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": mid,
                  "result": {"tools": mcp_tools()}})
        elif method == "tools/call":
            try:
                result = mcp_call(engine, params.get("name", ""),
                                  params.get("arguments") or {})
                send({"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text",
                                 "text": json.dumps(result, indent=2)}],
                    "isError": False}})
            except Exception as e:  # tool errors are results, not crashes
                send({"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text", "text": f"Error: {e}"}],
                    "isError": True}})
        elif mid is not None:
            send({"jsonrpc": "2.0", "id": mid, "error": {
                "code": -32601, "message": f"method not found: {method}"}})
