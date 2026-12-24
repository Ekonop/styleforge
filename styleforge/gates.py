"""Inspect added lines in real Git changes and validate the project ledger."""
import json
import os
import re
import subprocess
from pathlib import Path

ALLOWLIST = ".styleforge-allowlist.json"
LEDGER_SECTIONS = ("Real (verified working)", "Stubbed / demo / fake",
                   "Broken / unverified", "How to verify")
MARKERS = {
    "todo": re.compile(r"(?://|#|/\*|<!--|^\s*\*)\s*(?:TODO|FIXME|XXX)\b"),
    "stub": re.compile(
        r"\b(?:unimplemented|todo)!|\b(?:NotImplementedError|not implemented|stubbed implementation)\b",  # styleforge: allow marker pattern
        re.IGNORECASE,
    ),
    "fake-data": re.compile(  # styleforge: allow rule identifier
        r"\b(?:fake|mock|dummy|demo)[_-]?(?:data|auth|backend|response)\b",  # styleforge: allow marker pattern
        re.IGNORECASE,
    ),
}
EXEMPTION = re.compile(r"(?:#|//|/\*)\s*styleforge:\s*allow\s+(\S)")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def git(directory, *args):
    try:
        result = subprocess.run(
            ["git", "--no-pager", "--literal-pathspecs", "-C", os.fspath(directory), *args],
            capture_output=True, check=False,
        )
    except OSError as exc:
        raise ValueError(f"Could not run Git ({exc.strerror})") from exc
    if result.returncode:
        raise ValueError(f"Git {' '.join(args[:1])} failed (exit {result.returncode})")
    return result.stdout


def project_root(directory):
    if not Path(directory).is_dir():
        raise ValueError("Repository path must be an existing directory")
    return Path(os.fsdecode(git(directory, "rev-parse", "--show-toplevel")).rstrip("\r\n"))


def repository_file(root, name, snapshot):
    if snapshot is not None:
        if snapshot == ":":
            entry = git(root, "ls-files", "--stage", "-z", "--", name)
            object_name = f":{name}"
        else:
            entry = git(root, "ls-tree", "-z", snapshot, "--", name)
            object_name = f"{snapshot}:{name}"
        if not entry:
            return None
        if not entry.startswith((b"100644 ", b"100755 ")) or entry.count(b"\0") != 1:
            raise ValueError(f"{name} must be a regular, resolved Git entry")
        return git(root, "cat-file", "blob", object_name).decode("utf-8")
    path = root / name
    if path.is_symlink():
        raise ValueError(f"{name} must be a regular file")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"{name} must be a regular file")
    return path.read_text(encoding="utf-8")


def read_allowlist(root, snapshot):
    content = repository_file(root, ALLOWLIST, snapshot)
    if content is None:
        return set()
    try:
        entries = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{ALLOWLIST} contains invalid JSON on line {exc.lineno}") from exc
    if not isinstance(entries, list):
        raise ValueError(f"{ALLOWLIST} must contain a JSON array")  # noqa: TRY004
    allowed = set()
    for entry in entries:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(key), str) and entry[key].strip()
            for key in ("path", "rule", "reason")
        ) or entry["rule"] not in MARKERS:
            raise ValueError(f"{ALLOWLIST} entries require path, known rule, and reason")
        allowed.add((entry["path"], entry["rule"]))
    return allowed


def added_lines(patch):
    line_number = None
    for line in patch.split("\n"):
        if match := HUNK.match(line):
            line_number = int(match[1])
        elif line_number is not None and line.startswith("+"):
            yield line_number, line[1:]
            line_number += 1
        elif line_number is not None and line.startswith(" "):
            line_number += 1


def ledger_findings(content):
    if content is None:
        yield 0, "STATUS.md is missing"
        return
    headings = {}
    current = None
    fenced = False
    for number, line in enumerate(content.splitlines(), 1):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and line.startswith("## "):
            name = line[3:].strip()
            if name in headings:
                yield number, f"Duplicate heading {name}"
            current = headings[name] = (number, [])
        elif current and line.strip():
            current[1].append(line.strip())
    for name in LEDGER_SECTIONS:
        if name not in headings:
            yield 0, f"Missing heading {name}"
        elif not headings[name][1]:
            yield headings[name][0], f"Empty section {name}"
    if LEDGER_SECTIONS[0] in headings:
        number, body = headings[LEDGER_SECTIONS[0]]
        if body and not any(
            re.search(r"`[^`]+`", line) and "<command>" not in line for line in body
        ):
            yield number, "Record a verification command in backticks"


def check_project(directory=".", staged=False, base=None, status=False):
    if staged and base is not None:
        raise ValueError("Choose either staged changes or a base revision")
    root = project_root(directory)
    if base is None and git(root, "ls-files", "--unmerged", "-z"):
        raise ValueError("Resolve unmerged files before running the check")
    diff = ["diff", "--no-ext-diff", "--no-textconv", "--no-color",
            "--no-renames", "--diff-filter=ACMT", "--ignore-submodules=all"]
    snapshot = None
    if staged:
        diff.append("--cached")
        snapshot = ":"
    elif base is not None:
        revision = git(root, "rev-parse", "--verify", "--end-of-options",
                       f"{base}^{{commit}}").decode("ascii").strip()
        snapshot = git(root, "rev-parse", "--verify", "HEAD").decode("ascii").strip()
        diff.extend((revision, snapshot))
    allowed = read_allowlist(root, snapshot)
    findings = []
    paths = git(root, *diff, "--name-only", "-z", "--").split(b"\0")
    for raw_path in filter(None, paths):
        path = os.fsdecode(raw_path)
        if path == ALLOWLIST or Path(path).suffix.lower() in {".md", ".rst", ".lock"}:
            continue
        patch = git(root, *diff, "--patch", "--unified=0", "--", path).decode(
            "utf-8", errors="replace"
        )
        for number, line in added_lines(patch):
            if EXEMPTION.search(line):
                continue
            for rule, pattern in MARKERS.items():
                if (path, rule) not in allowed and pattern.search(line):
                    findings.append({"path": path, "line": number, "rule": rule,
                                     "message": "Review this added line or document an exemption"})
    if status:
        for number, message in ledger_findings(repository_file(root, "STATUS.md", snapshot)):
            findings.append({"path": "STATUS.md", "line": number, "rule": "status",
                             "message": message})
    return {
        "ok": not findings,
        "source": "staged" if staged else "committed" if base is not None else "working-tree",
        "changed_paths": len(paths) - 1,
        "status_checked": status,
        "findings": findings,
    }


HOOK = """#!/bin/sh
exec styleforge check --staged --status
"""

CI_STEP = """- name: StyleForge gate
  run: styleforge check --base "$STYLEFORGE_BASE" --status
"""


def install_hook(directory="."):
    root = project_root(directory)
    hook_dir = Path(os.fsdecode(git(root, "rev-parse", "--git-path", "hooks")).rstrip("\r\n"))
    hook_dir = root / hook_dir
    hook = hook_dir / "pre-commit"
    hook_dir.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(hook, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o755)
    except FileExistsError:
        if (not hook.is_symlink() and hook.is_file()
                and hook.read_bytes() == HOOK.encode() and os.access(hook, os.X_OK)):
            return {"path": str(hook), "action": "unchanged"}
        raise ValueError("Existing pre-commit hook preserved. Add "
                         "'styleforge check --staged --status' to its commands.")
    with os.fdopen(fd, "wb") as stream:
        stream.write(HOOK.encode())
    return {"path": str(hook), "action": "installed"}


def reviewer_brief(report):
    lines = [
        "# Fresh-context review",
        "",
        f"Review the {report['source']} changes across {report['changed_paths']} changed paths.",
        "Trace the core user flow and reproduce a failure or empty state.",
        "Check the commands and outcomes recorded in STATUS.md against the current change.",
        "Report defects with file and line references and list any unverified claims.",
    ]
    for finding in report["findings"]:
        lines.append(f"- {finding['path']}:{finding['line']} ({finding['rule']})")
    return "\n".join(lines)
