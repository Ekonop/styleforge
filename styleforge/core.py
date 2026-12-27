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
CLAUDE_STYLE_NAME = "StyleForge"
CLAUDE_SETTINGS = ".claude/settings.json"
OPENCODE_INSTRUCTION_ENTRY = "~/.config/opencode/instructions/styleforge.md"
OPENCODE_CONFIG_CANDIDATES = (".config/opencode/opencode.jsonc",
                              ".config/opencode/opencode.json")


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
    env = os.environ if env is None else env
    override = env.get("STYLEFORGE_HOME")
    if override:
        return Path(override)
    return Path.home()


def config_dir(plat=None, home=None, env=None) -> Path:
    """Per-OS config directory for StyleForge itself."""
    plat = plat or platform_name()
    home = Path(home) if home else home_dir(env)
    env = os.environ if env is None else env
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
    pickup: str = "provisional"   # "documented" = follows official docs; else provisional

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
                ".codex/AGENTS.md", "AGENTS.md", ".codex/config.toml", "toml",
                pickup="documented"),
        Adapter("claude", "Claude Code", ["claude"], [".claude"],
                ".claude/output-styles/styleforge.md", "CLAUDE.md",
                ".claude.json", "json",
                prefix=("---\nname: StyleForge\ndescription: StyleForge managed agent style\n"
                        "keep-coding-instructions: true\n---\n\n"),
                channel="Output style",
                legacy_instruction_file=".claude/CLAUDE.md",
                pickup="documented"),
        Adapter("opencode", "OpenCode", ["opencode"], [opencode_cfg],
                opencode_cfg + "/instructions/styleforge.md", "AGENTS.md",
                opencode_cfg + "/opencode.jsonc", "json",
                channel="Instructions array",
                legacy_instruction_file=opencode_cfg + "/AGENTS.md",
                note="Registered in opencode.jsonc instructions array as "
                     "~/.config/opencode/instructions/styleforge.md",
                pickup="documented"),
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
                legacy_instruction_file=".copilot/muse-instructions.md",
                pickup="documented"),
        Adapter("pi", "Pi", ["pi"], [".pi"],
                ".pi/agent/APPEND_SYSTEM.md", ".pi/APPEND_SYSTEM.md", ".pi/agent/mcp.json", "json",
                channel="System prompt append", legacy_instruction_file=".pi/agent/AGENTS.md",
                pickup="documented"),
        Adapter("free-pi", "free-pi", ["free-pi-cli"], [".free-pi"],
                ".free-pi/agent/AGENTS.md", "AGENTS.md",
                ".free-pi/agent/mcp.json", "json"),
        Adapter("aider", "Aider", ["aider"], [".aider.conf.yml"],
                ".aider/CONVENTIONS.md", "CONVENTIONS.md", "", "",
                note="Aider loads conventions when listed under `read:` in .aider.conf.yml"),
        Adapter("continue", "Continue", ["continue"], [".continue"],
                ".continue/rules/styleforge.md", ".continue/rules/styleforge.md",
                ".continue/config.yaml", "yaml",
                prefix="---\nname: StyleForge\nalwaysApply: true\n---\n\n",
                pickup="documented"),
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
        Adapter("freehand", "Freehand", ["freehand"], [".freehand"],
                ".freehand/AGENTS.md", "AGENTS.md", "", "",
                note="Global instructions at $FREEHAND_HOME/AGENTS.md (default ~/.freehand/AGENTS.md)",
                pickup="documented"),
    ]


def _resolve(home: Path, rel: str) -> Path:
    p = Path(rel)
    return p if p.is_absolute() else home / rel


# ------------------------------------------------------------ JSONC helpers
# Small token-preserving helpers so a settings file keeps unrelated keys,
# formatting, and comments when StyleForge changes one top-level member.
def _jsonc_skip(text, index):
    length = len(text)
    while index < length:
        char = text[index]
        if char in " \t\r\n":
            index += 1
        elif text.startswith("//", index):
            end = text.find("\n", index)
            index = length if end < 0 else end + 1
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("unterminated comment")
            index = end + 2
        else:
            break
    return index


def _jsonc_string_end(text, index):
    index += 1
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
        elif char == '"':
            return index + 1
        else:
            index += 1
    raise ValueError("unterminated string")


def _jsonc_value_end(text, index):
    if index >= len(text):
        raise ValueError("missing value")
    if text[index] == '"':
        return _jsonc_string_end(text, index)
    if text[index] in "{[":
        depth = 0
        while index < len(text):
            char = text[index]
            if char == '"':
                index = _jsonc_string_end(text, index)
                continue
            if text.startswith("//", index):
                end = text.find("\n", index)
                index = len(text) if end < 0 else end + 1
                continue
            if text.startswith("/*", index):
                end = text.find("*/", index + 2)
                if end < 0:
                    raise ValueError("unterminated comment")
                index = end + 2
                continue
            if char in "{[":
                depth += 1
            elif char in "}]":
                depth -= 1
                if depth == 0:
                    return index + 1
            index += 1
        raise ValueError("unterminated value")
    start = index
    while index < len(text) and text[index] not in ",}] \t\r\n/":
        index += 1
    if index == start:
        raise ValueError("missing value")
    return index


def _jsonc_members(text):
    index = _jsonc_skip(text, 0)
    if index >= len(text) or text[index] != "{":
        raise ValueError("must contain a JSON object")
    index += 1
    members = []
    while True:
        index = _jsonc_skip(text, index)
        if index >= len(text):
            raise ValueError("unterminated JSON object")
        if text[index] == "}":
            return members, index
        if text[index] == ",":
            index += 1
            continue
        if text[index] != '"':
            raise ValueError("expected a property name")
        key_start = index
        key_end = _jsonc_string_end(text, index)
        key = json.loads(text[key_start:key_end])
        index = _jsonc_skip(text, key_end)
        if index >= len(text) or text[index] != ":":
            raise ValueError(f"expected ':' after {key!r}")
        index = _jsonc_skip(text, index + 1)
        value_start = index
        value_end = _jsonc_value_end(text, index)
        members.append({"key": key, "key_start": key_start, "key_end": key_end,
                        "value_start": value_start, "value_end": value_end})
        index = _jsonc_skip(text, value_end)
        if index < len(text) and text[index] == ",":
            index += 1
            continue
        if index < len(text) and text[index] == "}":
            return members, index
        raise ValueError("expected ',' or '}'")


def _strip_jsonc_comments(text):
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == '"':
            end = _jsonc_string_end(text, index)
            out.append(text[index:end])
            index = end
        elif text.startswith("//", index):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            out.append(" " * (end - index))
            index = end
        elif text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("unterminated comment")
            out.append("".join("\n" if c == "\n" else " " for c in text[index:end + 2]))
            index = end + 2
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _validate_jsonc_object(text, label):
    try:
        parsed = json.loads(_strip_jsonc_comments(text))
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"{label} is not valid JSON; leaving it unchanged ({exc})") from exc
    if not isinstance(parsed, dict):
        raise ValueError(f"{label} must contain a JSON object")
    return parsed


def jsonc_get(text, key, label="settings file"):
    if not text.strip():
        return None
    _validate_jsonc_object(text, label)
    members, _ = _jsonc_members(text)
    for member in members:
        if member["key"] == key:
            raw = text[member["value_start"]:member["value_end"]]
            return json.loads(_strip_jsonc_comments(raw))
    return None


def jsonc_set(text, key, value, label="settings file"):
    encoded = f"{json.dumps(key)}: {json.dumps(value)}"
    if not text.strip():
        return "{\n  " + encoded + "\n}\n"
    _validate_jsonc_object(text, label)
    members, close = _jsonc_members(text)
    for member in members:
        if member["key"] == key:
            return (text[:member["value_start"]] + json.dumps(value)
                    + text[member["value_end"]:])
    before, after = text[:close], text[close:]
    line_start = before.rfind("\n") + 1
    closing_indent = before[line_start:]
    own_line = closing_indent.strip() == ""
    inner_indent = (closing_indent if own_line else "") + "  "
    if not members:
        base = before.rstrip(" \t\r\n")
        return base + "\n" + inner_indent + encoded + "\n" + closing_indent + after
    last = members[-1]
    following = _jsonc_skip(text, last["value_end"])
    has_comma = following < close and text[following] == ","
    prefix_text = (text[:last["value_end"]] + ("" if has_comma else ",")
                   + text[last["value_end"]:])
    shift = 0 if has_comma else 1
    if own_line:
        insert_at = line_start + shift
        return prefix_text[:insert_at] + inner_indent + encoded + "\n" + prefix_text[insert_at:]
    insert_at = close + shift
    return prefix_text[:insert_at] + " " + encoded + prefix_text[insert_at:]


def jsonc_remove(text, key, label="settings file"):
    if not text.strip():
        return text
    _validate_jsonc_object(text, label)
    members, _ = _jsonc_members(text)
    index = next((n for n, member in enumerate(members) if member["key"] == key), None)
    if index is None:
        return text
    member = members[index]
    start, end = member["key_start"], member["value_end"]
    following = _jsonc_skip(text, end)
    if following < len(text) and text[following] == ",":
        end = following + 1
    elif index > 0:
        comma = _jsonc_skip(text, members[index - 1]["value_end"])
        if comma < len(text) and text[comma] == ",":
            text = text[:comma] + text[comma + 1:]
            start -= 1
            end -= 1
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end < 0 else line_end
    if text[end:line_end].strip() == "" and text[line_start:start].strip() == "":
        start = line_start
        end = min(line_end + 1, len(text))
    return text[:start] + text[end:]


def _jsonc_array_bounds(text, member, label):
    if member["value_start"] >= len(text) or text[member["value_start"]] != "[":
        raise ValueError(f"{label}: '{member['key']}' must be a JSON array")
    close = member["value_end"] - 1
    if close <= member["value_start"] or text[close] != "]":
        raise ValueError(f"{label}: '{member['key']}' must be a JSON array")
    return member["value_start"], close


def _jsonc_array_elements(text, open_index, close_index):
    elements = []
    index = _jsonc_skip(text, open_index + 1)
    while index < close_index:
        if text[index] == ",":
            index = _jsonc_skip(text, index + 1)
            continue
        end = _jsonc_value_end(text, index)
        elements.append((index, end))
        index = _jsonc_skip(text, end)
        if index < close_index and text[index] == ",":
            index = _jsonc_skip(text, index + 1)
    return elements


def jsonc_list_get(text, key, label="settings file"):
    if not text.strip():
        return []
    _validate_jsonc_object(text, label)
    members, _ = _jsonc_members(text)
    member = next((item for item in members if item["key"] == key), None)
    if member is None:
        return []
    open_index, close = _jsonc_array_bounds(text, member, label)
    values = json.loads(_strip_jsonc_comments(text[open_index:close + 1]))
    if not isinstance(values, list):
        raise ValueError(f"{label}: '{key}' must be a JSON array")
    return values


def jsonc_list_add(text, key, value, label="settings file"):
    if text.strip():
        _validate_jsonc_object(text, label)
        members, _ = _jsonc_members(text)
    else:
        members = []
    member = next((item for item in members if item["key"] == key), None)
    if member is None:
        return jsonc_set(text, key, [value], label)
    open_index, close = _jsonc_array_bounds(text, member, label)
    values = json.loads(_strip_jsonc_comments(text[open_index:close + 1]))
    if not isinstance(values, list):
        raise ValueError(f"{label}: '{key}' must be a JSON array")
    if value in values:
        return text
    encoded = json.dumps(value)
    elements = _jsonc_array_elements(text, open_index, close)
    before, after = text[:close], text[close:]
    line_start = before.rfind("\n") + 1
    closing_indent = before[line_start:]
    own_line = closing_indent.strip() == ""
    inner_indent = (closing_indent if own_line else "") + "  "
    if not elements:
        base = before.rstrip(" \t\r\n")
        return base + "\n" + inner_indent + encoded + "\n" + closing_indent + after
    _, last_end = elements[-1]
    following = _jsonc_skip(text, last_end)
    has_comma = following < close and text[following] == ","
    prefix_text = text[:last_end] + ("" if has_comma else ",") + text[last_end:]
    shift = 0 if has_comma else 1
    if own_line:
        insert_at = line_start + shift
        return prefix_text[:insert_at] + inner_indent + encoded + "\n" + prefix_text[insert_at:]
    return prefix_text[:close + shift] + " " + encoded + prefix_text[close + shift:]


def jsonc_list_remove(text, key, value, label="settings file"):
    if not text.strip():
        return text
    _validate_jsonc_object(text, label)
    members, _ = _jsonc_members(text)
    member = next((item for item in members if item["key"] == key), None)
    if member is None:
        return text
    open_index, close = _jsonc_array_bounds(text, member, label)
    elements = _jsonc_array_elements(text, open_index, close)
    matches = [(position, start, end) for position, (start, end) in enumerate(elements)
               if json.loads(_strip_jsonc_comments(text[start:end])) == value]
    if not matches:
        return text
    for position, start, end in reversed(matches):
        following = _jsonc_skip(text, end)
        if following < len(text) and text[following] == ",":
            end = following + 1
        elif position > 0:
            comma = _jsonc_skip(text, elements[position - 1][1])
            if comma < len(text) and text[comma] == ",":
                text = text[:comma] + text[comma + 1:]
                start -= 1
                end -= 1
        line_start = text.rfind("\n", 0, start) + 1
        line_end = text.find("\n", end)
        line_end = len(text) if line_end < 0 else line_end
        if text[end:line_end].strip() == "" and text[line_start:start].strip() == "":
            start = line_start
            end = min(line_end + 1, len(text))
        text = text[:start] + text[end:]
    return text


# -------------------------------------------------------------- TOML helpers
# Small token-preserving helpers for a single top-level string key in
# config.toml (Codex developer_instructions): keep other keys, comments,
# and tables intact.
try:
    import tomllib as _tomllib
except ImportError:  # Python 3.9/3.10: the scanner below still works
    _tomllib = None


def _toml_string_end(text, index):
    quote = text[index]
    if text.startswith(quote * 3, index):
        triple = quote * 3
        index += 3
        while index < len(text):
            if quote == '"' and text[index] == "\\":
                index += 2
                continue
            if text.startswith(triple, index):
                return index + 3
            index += 1
        raise ValueError("unterminated multi-line string")
    index += 1
    while index < len(text):
        char = text[index]
        if quote == '"' and char == "\\":
            index += 2
            continue
        if char == quote:
            return index + 1
        if char == "\n":
            raise ValueError("unterminated string")
        index += 1
    raise ValueError("unterminated string")


def _toml_value_end(text, index):
    if text.startswith(('"""', "'''"), index) or text[index] in "\"'":
        return _toml_string_end(text, index)
    if text[index] in "[{":
        depth = 0
        while index < len(text):
            char = text[index]
            if char in "\"'":
                index = _toml_string_end(text, index)
                continue
            if char == "#":
                end = text.find("\n", index)
                index = len(text) if end < 0 else end + 1
                continue
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
                if depth == 0:
                    return index + 1
            index += 1
        raise ValueError("unterminated TOML value")
    end = index
    while end < len(text) and text[end] not in "#\r\n":
        end += 1
    while end > index and text[end - 1] in " \t":
        end -= 1
    if end == index:
        raise ValueError("missing TOML value")
    return end


def _toml_top_level(text):
    """Return (top-level assignments, index of the first table header)."""
    assignments, index, length = [], 0, len(text)
    first_table = length
    while index < length:
        line_start = index
        probe = index
        while probe < length and text[probe] in " \t":
            probe += 1
        if probe >= length:
            break
        if text[probe] in "\r\n":
            end = text.find("\n", probe)
            index = length if end < 0 else end + 1
            continue
        if text[probe] == "#":
            end = text.find("\n", probe)
            index = length if end < 0 else end + 1
            continue
        if text[probe] == "[":
            first_table = line_start
            break
        segments = []
        cursor = probe
        while True:
            if cursor < length and text[cursor] in "\"'":
                end = _toml_string_end(text, cursor)
                raw = text[cursor:end]
                segment = (json.loads(raw) if raw.startswith('"')
                           else raw[1:-1])
                cursor = end
            else:
                end = cursor
                while end < length and (text[end].isalnum() or text[end] in "_-"):
                    end += 1
                segment = text[cursor:end]
                if not segment:
                    raise ValueError("invalid TOML key")
                cursor = end
            segments.append(segment)
            while cursor < length and text[cursor] in " \t":
                cursor += 1
            if cursor < length and text[cursor] == ".":
                cursor += 1
                while cursor < length and text[cursor] in " \t":
                    cursor += 1
                continue
            break
        if cursor >= length or text[cursor] != "=":
            raise ValueError("expected '=' after TOML key")
        cursor += 1
        while cursor < length and text[cursor] in " \t":
            cursor += 1
        value_start = cursor
        value_end = _toml_value_end(text, cursor)
        assignments.append({"key": ".".join(segments), "line_start": line_start,
                            "value_start": value_start, "value_end": value_end})
        newline = text.find("\n", value_end)
        index = length if newline < 0 else newline + 1
    return assignments, first_table


def _toml_validate(text, label):
    if _tomllib is not None:
        try:
            _tomllib.loads(text)
        except Exception as exc:
            raise ValueError(f"{label} is not valid TOML; leaving it unchanged ({exc})") from exc
    else:
        _toml_top_level(text)


def _toml_decode_string(raw):
    if raw.startswith('"""'):
        if _tomllib is not None:
            parsed = _tomllib.loads("v = " + raw)
            if isinstance(parsed.get("v"), str):
                return parsed["v"]
        raise ValueError("cannot decode multi-line basic string")
    if raw.startswith('"'):
        return json.loads(raw)
    if raw.startswith("'''"):
        body = raw[3:-3]
        if body.startswith("\r\n"):
            body = body[2:]
        elif body.startswith("\n"):
            body = body[1:]
        return body
    if raw.startswith("'"):
        return raw[1:-1]
    raise ValueError("developer_instructions must be a TOML string")


def toml_get_string(text, key, label="TOML config"):
    if not text.strip():
        return None
    _toml_validate(text, label)
    assignments, _ = _toml_top_level(text)
    matches = [item for item in assignments if item["key"] == key]
    if not matches:
        return None
    if len(matches) > 1:
        raise ValueError(f"{label}: duplicate key {key!r}")
    raw = text[matches[0]["value_start"]:matches[0]["value_end"]].strip()
    try:
        return _toml_decode_string(raw)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValueError(f"{label}: could not read {key!r} ({exc})") from exc


def toml_set_string(text, key, value, label="TOML config"):
    encoded = json.dumps(value)
    if not text.strip():
        return f"{key} = {encoded}\n"
    _toml_validate(text, label)
    assignments, first_table = _toml_top_level(text)
    matches = [item for item in assignments if item["key"] == key]
    if len(matches) > 1:
        raise ValueError(f"{label}: duplicate key {key!r}")
    if matches:
        item = matches[0]
        return text[:item["value_start"]] + encoded + text[item["value_end"]:]
    line = f"{key} = {encoded}\n"
    if first_table < len(text):
        before = text[:first_table].rstrip("\n")
        after = text[first_table:]
        return (before + "\n" + line + "\n" + after) if before else (line + "\n" + after)
    if text.endswith("\n"):
        return text + line
    return text + "\n" + line


def toml_remove_key(text, key, label="TOML config"):
    if not text.strip():
        return text
    _toml_validate(text, label)
    assignments, _ = _toml_top_level(text)
    matches = [item for item in assignments if item["key"] == key]
    if not matches:
        return text
    if len(matches) > 1:
        raise ValueError(f"{label}: duplicate key {key!r}")
    item = matches[0]
    start, end = item["line_start"], item["value_end"]
    newline = text.find("\n", end)
    end = len(text) if newline < 0 else newline + 1
    return text[:start] + text[end:]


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
            "pickup": self.adapter.pickup,
            "project_file": self.adapter.project_file,
            "mcp_config": (str(_resolve(home, self.adapter.mcp_config))
                           if self.adapter.mcp_config else None),
            "note": self.adapter.note,
        }


def detect(plat=None, home=None, env=None):
    plat = plat or platform_name()
    home = Path(home) if home else home_dir(env)
    env = os.environ if env is None else env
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
        self.config_file = self.cfg / "config.json"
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

    # profile policy ------------------------------------------------------
    def load_config(self):
        if not self.config_file.exists():
            return {"default_profile": None, "overrides": {}}
        try:
            data = json.loads(self.config_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"config.json is not valid JSON ({exc})") from exc
        if not isinstance(data, dict):
            raise ValueError("config.json must contain a JSON object")
        default = data.get("default_profile")
        if default is not None and not isinstance(default, str):
            raise ValueError("default_profile must be a profile slug string")
        overrides = data.get("overrides") or {}
        if not isinstance(overrides, dict) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in overrides.items()):
            raise ValueError("overrides must map harness ids to profile slugs")
        return {"default_profile": default, "overrides": dict(overrides)}

    def save_config(self, config):
        self.cfg.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=self.cfg,
                                         prefix="config-", delete=False) as stream:
            pending = Path(stream.name)
            try:
                stream.write(json.dumps(config, indent=2) + "\n")
                stream.close()
                pending.replace(self.config_file)
            finally:
                pending.unlink(missing_ok=True)

    def set_default_profile(self, slug=None):
        config = self.load_config()
        config["default_profile"] = None if slug is None else self.store.get(slug)["slug"]
        self.save_config(config)
        return config

    def set_override(self, harness_id, slug=None):
        known = {adapter.id for adapter in adapters(self.plat, self.home)}
        if harness_id not in known:
            raise KeyError(f"unknown harness: {harness_id}")
        config = self.load_config()
        if slug is None:
            config["overrides"].pop(harness_id, None)
        else:
            config["overrides"][harness_id] = self.store.get(slug)["slug"]
        self.save_config(config)
        return config

    def policy_profile(self, harness_id, config=None):
        config = config or self.load_config()
        return config["overrides"].get(harness_id) or config["default_profile"]

    def plan_sync(self, select=False):
        config = self.load_config()
        if not config["default_profile"] and not config["overrides"]:
            raise ValueError("No profile policy is configured. Run: styleforge default <slug> "
                             "or styleforge assign <harness> <slug>")
        plans, unmatched = [], []
        for det in self._targets(None):
            slug = self.policy_profile(det.adapter.id, config)
            if not slug:
                unmatched.append(det.adapter.id)
                continue
            _, harness_plans = self.plan_apply(
                slug, [det.adapter.id], select=select and det.adapter.id == "claude")
            plans.extend(harness_plans)
        return config, plans, unmatched

    def sync(self, dry_run=False, select=False):
        config, plans, unmatched = self.plan_sync(select=select)
        result = self.apply_plan("policy-sync", plans, dry_run=dry_run)
        result["policy"] = config
        result["unmatched"] = unmatched
        return result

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

    def plan_apply(self, profile_slug, harness_ids=None, select=False):
        profile = self.store.get(profile_slug)
        plans = []
        recorded = self.load_state().get("applied", {})
        for det in self._targets(harness_ids):
            if det.adapter.id == "codex" and select:
                path = _resolve(self.home, det.adapter.instruction_file)
                existing = path.read_text(encoding="utf-8") if path.exists() else ""
                if extract_block(existing):
                    migration_plan = self._instruction_plan(
                        det, path, existing, remove_block(existing), True)
                    migration_plan["profile"] = migration_plan["_profile"] = profile["slug"]
                    plans.append(migration_plan)
                native_plan = self._codex_native_plan(det, profile, recorded, True)
                native_plan["profile"] = native_plan["_profile"] = profile["slug"]
                plans.append(native_plan)
                continue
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
            plan = self._instruction_plan(det, path, existing, new)
            plan["profile"] = plan["_profile"] = profile["slug"]
            plans.append(plan)
            legacy = self._legacy_path(det.adapter)
            if legacy and legacy.is_file():
                old = legacy.read_text(encoding="utf-8")
                if extract_block(old):
                    migration_plan = self._instruction_plan(
                        det, legacy, old, remove_block(old), True)
                    migration_plan["profile"] = migration_plan["_profile"] = profile["slug"]
                    plans.append(migration_plan)
            if det.adapter.id == "codex":
                cleanup = self._codex_native_plan(det, profile, recorded, False)
                if cleanup is not None:
                    cleanup["profile"] = cleanup["_profile"] = profile["slug"]
                    plans.append(cleanup)
            if det.adapter.id == "claude" and select:
                selector = self._claude_selector_plan(det, recorded)
                selector["profile"] = selector["_profile"] = profile["slug"]
                plans.append(selector)
            if det.adapter.id == "opencode":
                config_plan = self._opencode_instructions_plan(det)
                config_plan["profile"] = config_plan["_profile"] = profile["slug"]
                plans.append(config_plan)
        return profile, plans

    def _opencode_config_path(self):
        for rel in OPENCODE_CONFIG_CANDIDATES:
            path = _resolve(self.home, rel)
            if path.exists():
                return path
        return _resolve(self.home, OPENCODE_CONFIG_CANDIDATES[0])

    def _opencode_instructions_plan(self, det):
        path = self._opencode_config_path()
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        label = f"OpenCode config ({path})"
        present = (OPENCODE_INSTRUCTION_ENTRY in jsonc_list_get(existing, "instructions", label)
                   if existing.strip() else False)
        new = (existing if present else jsonc_list_add(
            existing, "instructions", OPENCODE_INSTRUCTION_ENTRY, label))
        plan = self._instruction_plan(det, path, existing, new)
        plan.update({"name": "OpenCode instructions array", "kind": "opencode-instructions",
                     "_entry": OPENCODE_INSTRUCTION_ENTRY, "_added": not present})
        return plan

    def _codex_config_path(self):
        return _resolve(self.home, ".codex/config.toml")

    def _codex_native_plan(self, det, profile, recorded, enable):
        path = self._codex_config_path()
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        label = f"Codex config ({path})"
        current = (toml_get_string(existing, "developer_instructions", label)
                   if existing.strip() else None)
        saved = recorded.get(det.adapter.id, {}).get("developer_instructions")
        if enable:
            new_value = apply_block(current or "", profile)
            new_text = (existing if current == new_value
                        else toml_set_string(existing, "developer_instructions",
                                             new_value, label))
            plan = self._instruction_plan(det, path, existing, new_text)
            plan.update({"name": "Codex developer instructions",
                         "kind": "codex-developer-instructions",
                         "_previous": current, "_value": new_value, "_enable": True})
            return plan
        if not saved or not existing.strip() or current is None:
            return None
        previous = saved.get("previous")
        if current == saved.get("applied_value"):
            if previous is None:
                new_text = toml_remove_key(existing, "developer_instructions", label)
            else:
                new_text = toml_set_string(existing, "developer_instructions", previous, label)
        elif extract_block(current):
            stripped = remove_block(current)
            if stripped.strip():
                new_text = toml_set_string(existing, "developer_instructions", stripped, label)
            elif previous is None:
                new_text = toml_remove_key(existing, "developer_instructions", label)
            else:
                new_text = toml_set_string(existing, "developer_instructions", previous, label)
        else:
            return None
        if new_text == existing:
            return None
        plan = self._instruction_plan(det, path, existing, new_text)
        plan.update({"name": "Codex developer instructions",
                     "kind": "codex-developer-instructions",
                     "_previous": None, "_value": None, "_enable": False})
        return plan

    def _claude_selector_plan(self, det, recorded):
        path = _resolve(self.home, CLAUDE_SETTINGS)
        existing = path.read_text(encoding="utf-8") if path.exists() else ""
        label = f"Claude Code settings ({path})"
        current = jsonc_get(existing, "outputStyle", label) if existing.strip() else None
        previous = current
        saved = recorded.get(det.adapter.id, {}).get("output_style") or {}
        if current == CLAUDE_STYLE_NAME and "previous" in saved:
            previous = saved["previous"]
        new = (existing if current == CLAUDE_STYLE_NAME
               else jsonc_set(existing, "outputStyle", CLAUDE_STYLE_NAME, label))
        plan = self._instruction_plan(det, path, existing, new)
        plan.update({"name": "Claude Code output-style selector", "kind": "selector",
                     "_previous": previous, "_selected": CLAUDE_STYLE_NAME})
        return plan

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

    def apply(self, profile_slug, harness_ids=None, dry_run=False, select=False):
        profile, plans = self.plan_apply(profile_slug, harness_ids, select=select)
        return self.apply_plan(profile, plans, dry_run)

    @staticmethod
    def _profile_slug(profile):
        if isinstance(profile, dict):
            return profile["slug"]
        return profile or "policy-sync"

    def apply_plan(self, profile, plans, dry_run=False):
        slug = self._profile_slug(profile)
        if dry_run:
            results = [{k: v for k, v in plan.items() if not k.startswith("_")}
                       | {"action": "dry-run"} for plan in plans]
            return {"profile": slug, "dry_run": True, "results": results}
        with self._mutation_lock():
            results = self._apply_plan_locked(slug, plans)
        return {"profile": slug, "dry_run": False, "results": results}

    def _apply_plan_locked(self, profile_slug, plans):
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
            if plan.get("kind") == "selector":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(plan["_new"], encoding="utf-8")
                applied = state["applied"].setdefault(plan["harness"], {})
                applied["output_style"] = {
                    "path": str(path), "previous": plan["_previous"],
                    "selected": plan["_selected"], "backup": backup,
                    "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
                self.save_state(state)
                entry.update(action="selected", backup=backup)
                results.append(entry)
                continue
            if plan.get("kind") == "opencode-instructions":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(plan["_new"], encoding="utf-8")
                applied = state["applied"].setdefault(plan["harness"], {})
                applied["instructions_entry"] = {
                    "path": str(path), "entry": plan["_entry"], "added": plan["_added"],
                    "backup": backup, "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                }
                self.save_state(state)
                entry.update(action="registered", backup=backup)
                results.append(entry)
                continue
            if plan.get("kind") == "codex-developer-instructions":
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(plan["_new"], encoding="utf-8")
                applied = state["applied"].setdefault(plan["harness"], {})
                if plan.get("_enable"):
                    value = plan["_value"]
                    block = extract_block(value) or ""
                    applied["developer_instructions"] = {
                        "path": str(path), "previous": plan["_previous"],
                        "applied_value": value,
                        "block_sha256": hashlib.sha256(block.encode()).hexdigest(),
                        "backup": backup,
                        "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    }
                    action = "configured"
                else:
                    applied.pop("developer_instructions", None)
                    action = "unconfigured"
                self.save_state(state)
                entry.update(action=action, backup=backup)
                results.append(entry)
                continue
            if plan["migration"]:
                path.write_text(plan["_new"], encoding="utf-8")
                entry.update(action="migrated-legacy", backup=backup)
                results.append(entry)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(plan["_new"], encoding="utf-8")
            block = extract_block(plan["_new"]) or ""
            previous_state = state["applied"].get(plan["harness"], {})
            new_state = {
                "profile": plan.get("_profile") or profile_slug, "path": str(path),
                "block_sha256": hashlib.sha256(block.encode()).hexdigest(),
                "applied_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "backup": backup,
            }
            for extra_key in ("output_style", "instructions_entry",
                              "developer_instructions"):
                if extra_key in previous_state:
                    new_state[extra_key] = previous_state[extra_key]
            state["applied"][plan["harness"]] = new_state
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
            codex_config = self._codex_config_path() if det.adapter.id == "codex" else None
            codex_value = None
            if codex_config is not None and codex_config.is_file():
                try:
                    config_text = codex_config.read_text(encoding="utf-8")
                    if config_text.strip():
                        codex_value = toml_get_string(
                            config_text, "developer_instructions", str(codex_config))
                except (OSError, ValueError):
                    codex_value = None
            if isinstance(codex_value, str) and extract_block(codex_value):
                block = extract_block(codex_value)
                slug = block_profile_slug(codex_value)
                path = codex_config
            recorded = state["applied"].get(det.adapter.id, {})
            drift = False
            if block and recorded.get("block_sha256"):
                drift = (hashlib.sha256(block.encode()).hexdigest()
                         != recorded["block_sha256"])
            channel = det.adapter.channel if path != legacy else "Legacy Markdown"
            if codex_config is not None and path == codex_config:
                channel = "Developer instructions"
                drift = False
                recorded_native = recorded.get("developer_instructions", {})
                if block and recorded_native.get("block_sha256"):
                    drift = (hashlib.sha256(block.encode()).hexdigest()
                             != recorded_native["block_sha256"])
            row = {
                "harness": det.adapter.id, "name": det.adapter.name,
                "channel": channel,
                "pickup": det.adapter.pickup,
                "detected": det.detected, "confidence": det.confidence,
                "binary": det.binary or None, "path": str(path),
                "applied_profile": slug, "drift": drift,
                "backup": recorded.get("backup"),
                "applied_at": recorded.get("applied_at"),
            }
            if det.adapter.id == "codex":
                row["developer_instructions"] = {
                    "path": str(codex_config),
                    "present": codex_value is not None,
                    "active": bool(isinstance(codex_value, str)
                                   and extract_block(codex_value)),
                }
            if det.adapter.id == "claude":
                settings_path = _resolve(self.home, CLAUDE_SETTINGS)
                selected = False
                if settings_path.is_file():
                    try:
                        settings_text = settings_path.read_text(encoding="utf-8")
                        selected = (bool(settings_text.strip()) and jsonc_get(
                            settings_text, "outputStyle", str(settings_path)) == CLAUDE_STYLE_NAME)
                    except (OSError, ValueError):
                        selected = False
                row["selector"] = {"path": str(settings_path), "name": CLAUDE_STYLE_NAME,
                                   "selected": selected}
            if det.adapter.id == "opencode":
                config_path = self._opencode_config_path()
                registered = False
                if config_path.is_file():
                    try:
                        config_text = config_path.read_text(encoding="utf-8")
                        registered = (bool(config_text.strip()) and OPENCODE_INSTRUCTION_ENTRY
                                      in jsonc_list_get(config_text, "instructions",
                                                        str(config_path)))
                    except (OSError, ValueError):
                        registered = False
                row["instructions_config"] = {
                    "path": str(config_path), "entry": OPENCODE_INSTRUCTION_ENTRY,
                    "registered": registered,
                }
            rows.append(row)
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
                    results.append({"harness": det.adapter.id, "action": "removed-block",
                                    "path": str(legacy), "backup": backup})
            if not path.exists():
                results.append({"harness": det.adapter.id, "action": "no-file",
                                "path": str(path)})
            else:
                existing = path.read_text(encoding="utf-8")
                if not extract_block(existing):
                    results.append({"harness": det.adapter.id, "action": "no-block",
                                    "path": str(path)})
                else:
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
                    results.append({"harness": det.adapter.id, "action": action,
                                    "path": str(path), "backup": backup})
            if det.adapter.id == "claude":
                self._restore_claude_selector(det, state, results)
            if det.adapter.id == "opencode":
                self._restore_opencode_entry(det, state, results)
            if det.adapter.id == "codex":
                self._restore_codex_instructions(det, state, results)
            state["applied"].pop(det.adapter.id, None)
        self.save_state(state)
        return results

    def _restore_claude_selector(self, det, state, results):
        recorded = (state["applied"].get(det.adapter.id) or {}).get("output_style")
        if not recorded:
            return
        path = Path(recorded.get("path") or _resolve(self.home, CLAUDE_SETTINGS))
        label = f"Claude Code settings ({path})"
        if not path.is_file():
            results.append({"harness": det.adapter.id, "action": "selector-missing",
                            "path": str(path)})
            return
        existing = path.read_text(encoding="utf-8")
        try:
            current = (jsonc_get(existing, "outputStyle", label)
                       if existing.strip() else None)
        except ValueError as exc:
            results.append({"harness": det.adapter.id, "action": "selector-skipped",
                            "path": str(path), "message": str(exc)})
            return
        if current != recorded.get("selected"):
            results.append({"harness": det.adapter.id, "action": "selector-kept",
                            "path": str(path),
                            "message": f"outputStyle is now {current!r}; left unchanged"})
            return
        previous = recorded.get("previous")
        if previous is None:
            new = jsonc_remove(existing, "outputStyle", label)
            action = "selector-removed"
        else:
            new = jsonc_set(existing, "outputStyle", previous, label)
            action = "selector-restored"
        if new == existing:
            results.append({"harness": det.adapter.id, "action": "selector-unchanged",
                            "path": str(path)})
            return
        backup = self._backup(det, path)
        path.write_text(new, encoding="utf-8")
        results.append({"harness": det.adapter.id, "action": action,
                        "path": str(path), "backup": backup})

    def _restore_opencode_entry(self, det, state, results):
        recorded = (state["applied"].get(det.adapter.id) or {}).get("instructions_entry")
        if not recorded:
            return
        path = Path(recorded.get("path") or self._opencode_config_path())
        label = f"OpenCode config ({path})"
        if not path.is_file():
            results.append({"harness": det.adapter.id, "action": "instructions-config-missing",
                            "path": str(path)})
            return
        existing = path.read_text(encoding="utf-8")
        try:
            entries = (jsonc_list_get(existing, "instructions", label)
                       if existing.strip() else [])
        except ValueError as exc:
            results.append({"harness": det.adapter.id, "action": "instructions-config-skipped",
                            "path": str(path), "message": str(exc)})
            return
        if recorded["entry"] not in entries:
            results.append({"harness": det.adapter.id, "action": "instructions-entry-absent",
                            "path": str(path)})
            return
        if not recorded.get("added"):
            results.append({"harness": det.adapter.id, "action": "instructions-entry-kept",
                            "path": str(path)})
            return
        new = jsonc_list_remove(existing, "instructions", recorded["entry"], label)
        if new == existing:
            results.append({"harness": det.adapter.id, "action": "instructions-entry-absent",
                            "path": str(path)})
            return
        backup = self._backup(det, path)
        path.write_text(new, encoding="utf-8")
        results.append({"harness": det.adapter.id, "action": "instructions-removed",
                        "path": str(path), "backup": backup})

    def _restore_codex_instructions(self, det, state, results):
        recorded = (state["applied"].get(det.adapter.id) or {}).get("developer_instructions")
        if not recorded:
            return
        path = Path(recorded.get("path") or self._codex_config_path())
        label = f"Codex config ({path})"
        if not path.is_file():
            results.append({"harness": det.adapter.id,
                            "action": "developer-instructions-missing",
                            "path": str(path)})
            return
        existing = path.read_text(encoding="utf-8")
        try:
            current = (toml_get_string(existing, "developer_instructions", label)
                       if existing.strip() else None)
        except ValueError as exc:
            results.append({"harness": det.adapter.id,
                            "action": "developer-instructions-skipped",
                            "path": str(path), "message": str(exc)})
            return
        if current is None:
            results.append({"harness": det.adapter.id,
                            "action": "developer-instructions-absent",
                            "path": str(path)})
            return
        previous = recorded.get("previous")
        if current == recorded.get("applied_value"):
            if previous is None:
                new = toml_remove_key(existing, "developer_instructions", label)
                action = "developer-instructions-removed"
            else:
                new = toml_set_string(existing, "developer_instructions", previous, label)
                action = "developer-instructions-restored"
        elif extract_block(current):
            stripped = remove_block(current)
            if stripped.strip():
                new = toml_set_string(existing, "developer_instructions", stripped, label)
                action = "developer-instructions-block-removed"
            elif previous is None:
                new = toml_remove_key(existing, "developer_instructions", label)
                action = "developer-instructions-removed"
            else:
                new = toml_set_string(existing, "developer_instructions", previous, label)
                action = "developer-instructions-restored"
        else:
            results.append({"harness": det.adapter.id,
                            "action": "developer-instructions-kept",
                            "path": str(path)})
            return
        if new == existing:
            results.append({"harness": det.adapter.id,
                            "action": "developer-instructions-unchanged",
                            "path": str(path)})
            return
        backup = self._backup(det, path)
        path.write_text(new, encoding="utf-8")
        results.append({"harness": det.adapter.id, "action": action,
                        "path": str(path), "backup": backup})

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

    def audit(self, project=None):
        """One machine-wide view: applied profiles, channels, pickup evidence,
        drift, instruction findings, and doctor checks for every harness."""
        from .scan import scan_instructions
        rows = self.status()
        reports = {report["harness"]: report for report in scan_instructions(self, None, project)}
        doctor = self.doctor()
        config = self.load_config()
        harnesses, drift, provisional, mismatch, finding_count = [], [], [], [], 0
        for row in rows:
            report = reports.get(row["harness"], {"files": [], "findings": []})
            entry = dict(row)
            entry["scan"] = report
            policy_slug = self.policy_profile(row["harness"], config)
            entry["policy_profile"] = policy_slug
            if row["drift"]:
                drift.append(row["harness"])
            if row["detected"] and row["pickup"] == "provisional":
                provisional.append(row["harness"])
            if (policy_slug and (row["detected"] or row["applied_profile"])
                    and row["applied_profile"] != policy_slug):
                mismatch.append(row["harness"])
            finding_count += len(report["findings"])
            harnesses.append(entry)
        return {
            "platform": self.plat, "home": str(self.home), "config_dir": str(self.cfg),
            "policy": config,
            "summary": {
                "harnesses_detected": sum(1 for row in rows if row["detected"]),
                "profiles_applied": sum(1 for row in rows if row["applied_profile"]),
                "drift": drift,
                "provisional_pickup": provisional,
                "policy_mismatch": mismatch,
                "instruction_findings": finding_count,
                "doctor_ok": doctor["ok"],
            },
            "harnesses": harnesses,
            "doctor": doctor,
        }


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
         "description": "Apply a profile to detected harnesses (managed block + backups). dry_run defaults to true; pass dry_run=false to actually write. Set select=true to also select the StyleForge output style globally in Claude Code.",
         "inputSchema": s({"slug": strp,
                           "harnesses": {"type": "array", "items": strp},
                           "dry_run": {"type": "boolean", "default": True},
                           "select": {"type": "boolean", "default": False}},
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
        {"name": "audit",
         "description": "Cross-harness audit: detection, applied profiles, channels, pickup evidence, drift, instruction findings, doctor checks.",
         "inputSchema": s({"project": strp})},
        {"name": "set_policy",
         "description": "Set the global profile policy used by sync: default_profile and per-harness overrides. Omitted keys stay unchanged; an empty default_profile clears it; clear_overrides removes the listed harness overrides.",
         "inputSchema": s({"default_profile": strp,
                           "overrides": {"type": "object"},
                           "clear_overrides": {"type": "array", "items": strp}})},
        {"name": "sync",
         "description": "Apply the configured profile policy to all detected harnesses (per-harness overrides, then default). dry_run defaults to true.",
         "inputSchema": s({"dry_run": {"type": "boolean", "default": True},
                           "select": {"type": "boolean", "default": False}})},
        {"name": "verify",
         "description": "Run checks configured in .styleforge-checks.json and save a snapshot-bound local receipt.",
         "inputSchema": s({"path": strp, "staged": {"type": "boolean"}})},
        {"name": "receipt",
         "description": "Show the latest verification receipt for a repository and whether it is stale.",
         "inputSchema": s({"path": strp})},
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
                            dry_run=args.get("dry_run", True),
                            select=bool(args.get("select", False)))
    if name == "status":
        return engine.status()
    if name == "check":
        from .gates import check_project
        return check_project(args.get("path", "."), args.get("staged", False),
                             args.get("base"), args.get("status", False))
    if name == "scan":
        from .scan import scan_instructions
        return scan_instructions(engine, args.get("harnesses"), args.get("project"))
    if name == "audit":
        return engine.audit(args.get("project"))
    if name == "set_policy":
        if "default_profile" in args:
            engine.set_default_profile(args.get("default_profile") or None)
        for harness_id in args.get("clear_overrides") or []:
            engine.set_override(harness_id, None)
        for harness_id, slug in (args.get("overrides") or {}).items():
            engine.set_override(harness_id, slug)
        return engine.load_config()
    if name == "sync":
        return engine.sync(dry_run=args.get("dry_run", True),
                           select=bool(args.get("select", False)))
    if name == "verify":
        from .receipts import verify as run_verify
        return run_verify(args.get("path", "."), staged=bool(args.get("staged", False)))
    if name == "receipt":
        from .receipts import receipt_status
        return receipt_status(args.get("path", "."))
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
