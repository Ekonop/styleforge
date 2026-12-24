"""Advisory checks for existing Markdown instructions."""
import re
from pathlib import Path

from .core import _resolve

LINE_BUDGET = 200
DIRECTIVE = re.compile(r"^(never|always|do not)\s+(.+)$", re.IGNORECASE)


def scan_instructions(engine, harness_ids=None, project=None):
    reports = []
    for detection in engine._targets(harness_ids):
        adapter = detection.adapter
        global_path = _resolve(engine.home, adapter.instruction_file)
        paths = [(global_path, "global")]
        if adapter.legacy_instruction_file:
            paths.append((_resolve(engine.home, adapter.legacy_instruction_file), "legacy"))
        if global_path.name == "AGENTS.md" and adapter.id == "codex":
            paths.append((global_path.with_name("AGENTS.override.md"), "global override"))
        if project is not None:
            local_path = Path(project).resolve() / adapter.project_file
            if local_path != global_path:
                paths.append((local_path, "project"))
            if adapter.id == "codex":
                override = local_path.with_name("AGENTS.override.md")
                if override != global_path:
                    paths.append((override, "project override"))
        files, findings, seen, directives, overrides = [], [], {}, {}, {}
        for path, scope in paths:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            lines = text.splitlines()
            files.append({"path": str(path), "scope": scope, "lines": len(lines)})
            location = {"path": str(path), "line": 0}
            if "override" in scope:
                overrides[path.with_name("AGENTS.md")] = location
            if len(lines) > LINE_BUDGET:
                findings.append({"rule": "line-budget", "locations": [location],
                                 "message": f"{len(lines)} lines exceeds the {LINE_BUDGET}-line review budget"})
            for number, line in enumerate(lines, 1):
                cleaned = " ".join(line.strip().lstrip("-* ").lower().rstrip(".").split())
                if len(cleaned) < 12 or cleaned.startswith(("#", "<!--")):
                    continue
                citation = {"path": str(path), "line": number}
                if cleaned in seen:
                    findings.append({"rule": "duplicate", "locations": [seen[cleaned], citation],
                                     "message": "Repeated instruction text"})
                seen.setdefault(cleaned, citation)
                match = DIRECTIVE.match(cleaned)
                if match:
                    positive = match[1] == "always"
                    opposite = directives.get((not positive, match[2]))
                    if opposite:
                        findings.append({"rule": "candidate-conflict", "locations": [opposite, citation],
                                         "message": "Opposing directives with the same wording"})
                    directives.setdefault((positive, match[2]), citation)
        for path, location in overrides.items():
            if path.is_file():
                findings.append({"rule": "override", "locations": [
                    location, {"path": str(path), "line": 0}],
                    "message": "Codex prefers the override file in this directory"})
        reports.append({"harness": adapter.id, "name": adapter.name,
                        "channel": adapter.channel, "files": files, "findings": findings})
    return reports
