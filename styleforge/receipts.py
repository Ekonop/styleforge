"""Snapshot-bound verification receipts for repository checks.

A repository opts in with a committed `.styleforge-checks.json`:

    {"checks": [{"name": "tests", "command": ["python3", "-m", "unittest"],
                 "timeout": 600}]}

`verify` runs each command once in the repository root, records the command,
duration, exit status, failure output tail, and a digest of the inspected Git
snapshot in a local receipt under the Git directory. `receipt` reports the
latest receipt and detects when edits or a new commit made it stale.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

from .gates import project_root

CHECKS_FILE = ".styleforge-checks.json"
RECEIPTS_DIR = "styleforge-receipts"
DEFAULT_TIMEOUT = 600
OUTPUT_TAIL = 4000


def _git_bytes(root, *args):
    try:
        result = subprocess.run(
            ["git", "--no-pager", "--literal-pathspecs", "-C", os.fspath(root), *args],
            capture_output=True, check=False,
        )
    except OSError as exc:
        raise ValueError(f"Could not run Git ({exc.strerror})") from exc
    return result.returncode, result.stdout


def checks_path(root):
    return Path(root) / CHECKS_FILE


def load_checks(root):
    path = checks_path(root)
    if not path.is_file():
        raise ValueError(f"{CHECKS_FILE} is missing from {root}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{CHECKS_FILE} contains invalid JSON on line {exc.lineno}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
        raise ValueError(f"{CHECKS_FILE} must contain an object with a checks array")
    checks, names = [], set()
    for index, item in enumerate(data["checks"], 1):
        if not isinstance(item, dict):
            raise ValueError(f"{CHECKS_FILE}: check {index} must be an object")
        name, command = item.get("name"), item.get("command")
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"{CHECKS_FILE}: check {index} needs a non-empty name")
        if name in names:
            raise ValueError(f"{CHECKS_FILE}: duplicate check name {name!r}")
        names.add(name)
        if (not isinstance(command, list) or not command
                or not all(isinstance(part, str) and part for part in command)):
            raise ValueError(f"{CHECKS_FILE}: check {name!r} needs command as a "
                             "non-empty list of strings")
        timeout = item.get("timeout", DEFAULT_TIMEOUT)
        if (not isinstance(timeout, (int, float)) or isinstance(timeout, bool)
                or timeout <= 0):
            raise ValueError(f"{CHECKS_FILE}: check {name!r} timeout must be a "
                             "positive number")
        checks.append({"name": name, "command": command, "timeout": timeout})
    if not checks:
        raise ValueError(f"{CHECKS_FILE} must configure at least one check")
    return checks


def compute_snapshot(root, staged=False):
    """Digest the inspected Git snapshot so receipts can be tied to it."""
    root = Path(root)
    code, head_out = _git_bytes(root, "rev-parse", "--verify", "HEAD")
    head = head_out.decode("ascii", "replace").strip() if code == 0 else ""
    if staged:
        code, unstaged = _git_bytes(root, "diff", "--name-only", "-z")
        if code != 0:
            raise ValueError("Could not inspect the Git index")
        if unstaged:
            raise ValueError("Working tree has unstaged changes; stage or stash them "
                             "before using --staged receipts")
        code, index = _git_bytes(root, "ls-files", "--stage", "-z")
        code2, cached = _git_bytes(root, "diff", "--cached", "--binary")
        if code != 0 or code2 not in (0, 1):
            raise ValueError("Could not inspect the Git index")
        digest = hashlib.sha256(
            b"staged\0" + head.encode() + b"\0" + index + b"\0" + cached).hexdigest()
        return {"kind": "staged", "head": head or None, "digest": digest}
    code, status = _git_bytes(root, "status", "--porcelain=v1", "-z",
                              "--untracked-files=all")
    code_a, staged_diff = _git_bytes(root, "diff", "--cached", "--binary")
    code_b, unstaged_diff = _git_bytes(root, "diff", "--binary")
    code_c, untracked_raw = _git_bytes(root, "ls-files", "--others",
                                       "--exclude-standard", "-z")
    if code != 0 or code_c != 0 or code_a not in (0, 1) or code_b not in (0, 1):
        raise ValueError("Could not inspect the working tree")
    entries = []
    for raw_name in filter(None, untracked_raw.split(b"\0")):
        rel = os.fsdecode(raw_name)
        path = root / rel
        try:
            if path.is_symlink():
                payload = b"link:" + os.readlink(path).encode("utf-8", "surrogateescape")
            elif path.is_file():
                payload = path.read_bytes()
            else:
                continue
        except OSError:
            continue
        entries.append(rel.encode("utf-8", "surrogateescape") + b"\0"
                       + hashlib.sha256(payload).hexdigest().encode())
    entries.sort()
    digest = hashlib.sha256(
        b"worktree\0" + head.encode() + b"\0" + status + b"\0" + staged_diff + b"\0"
        + unstaged_diff + b"\0" + b"\n".join(entries)).hexdigest()
    return {"kind": "working-tree", "head": head or None, "digest": digest}


def run_check(check, root):
    started = time.monotonic()
    try:
        completed = subprocess.run(
            check["command"], cwd=str(root), capture_output=True, text=True,
            timeout=check["timeout"], check=False,
        )
        duration_ms = int((time.monotonic() - started) * 1000)
        ok = completed.returncode == 0
        result = {"name": check["name"], "command": check["command"], "ok": ok,
                  "exit_code": completed.returncode, "duration_ms": duration_ms}
        if not ok:
            output = (completed.stdout or "") + (completed.stderr or "")
            result["output_tail"] = output[-OUTPUT_TAIL:].strip()
        return result
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        output = ""
        for part in (exc.stdout, exc.stderr):
            if part:
                output += part.decode("utf-8", "replace") if isinstance(part, bytes) else part
        tail = (output[-OUTPUT_TAIL:].strip()
                + f"\nTimed out after {check['timeout']}s").strip()
        return {"name": check["name"], "command": check["command"], "ok": False,
                "exit_code": None, "duration_ms": duration_ms, "timed_out": True,
                "output_tail": tail}
    except OSError as exc:
        duration_ms = int((time.monotonic() - started) * 1000)
        return {"name": check["name"], "command": check["command"], "ok": False,
                "exit_code": None, "duration_ms": duration_ms,
                "output_tail": f"Could not run command: {exc}"}


def receipt_dir(root):
    root = Path(root)
    code, out = _git_bytes(root, "rev-parse", "--git-path", RECEIPTS_DIR)
    if code != 0:
        raise ValueError("Could not locate the Git directory")
    rel = os.fsdecode(out).strip()
    return root / rel


def save_receipt(root, receipt):
    directory = receipt_dir(root)
    directory.mkdir(parents=True, exist_ok=True)
    text = json.dumps(receipt, indent=2) + "\n"
    latest = directory / "latest.json"
    latest.write_text(text, encoding="utf-8")
    stamp = receipt["started_at"].replace(":", "").replace("-", "")
    (directory / f"receipt-{stamp}.json").write_text(text, encoding="utf-8")
    return latest


def verify(directory=".", staged=False):
    root = project_root(directory)
    checks = load_checks(root)
    snapshot = compute_snapshot(root, staged=staged)
    started_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    started = time.monotonic()
    results = [run_check(check, root) for check in checks]
    receipt = {
        "version": 1,
        "started_at": started_at,
        "duration_ms": int((time.monotonic() - started) * 1000),
        "ok": all(item["ok"] for item in results),
        "snapshot": snapshot,
        "checks": results,
    }
    path = save_receipt(root, receipt)
    return receipt | {"receipt_path": str(path)}


def receipt_status(directory="."):
    root = project_root(directory)
    path = receipt_dir(root) / "latest.json"
    if not path.is_file():
        return {"present": False, "stale": None, "receipt": None, "path": str(path)}
    try:
        receipt = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Receipt is not valid JSON ({exc})") from exc
    snapshot = receipt.get("snapshot") or {}
    try:
        current = compute_snapshot(root, staged=snapshot.get("kind") == "staged")
        stale = current["digest"] != snapshot.get("digest")
    except ValueError as exc:
        current = {"error": str(exc)}
        stale = True
    return {"present": True, "stale": stale, "receipt": receipt,
            "current_snapshot": current, "path": str(path)}
