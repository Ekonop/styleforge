"""StyleForge CLI — detect harnesses, manage profiles, apply styles."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import Engine, VERSION, mcp_snippet, render_profile, serve_mcp, slugify
from .gates import CI_STEP, check_project, install_hook, reviewer_brief
from .receipts import receipt_status, verify
from .scan import scan_instructions


def _configure_output():
    """Keep Unicode output from failing on legacy Windows console code pages."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError):
            pass


def _print_json(obj):
    print(json.dumps(obj, indent=2))


def _ask(prompt, default=""):
    suffix = f" [{default}]" if default else ""
    try:
        val = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        val = ""
    return val or default


def cmd_detect(eng, args):
    rows = [d.to_dict(eng.home) for d in eng.detections()]
    if args.json:
        _print_json(rows)
        return 0
    print(f"Platform: {eng.plat}   Home: {eng.home}\n")
    for r in rows:
        mark = "●" if r["detected"] else "○"
        print(f"{mark} {r['name']:<24} {r['confidence']:<14} {r['instruction_file']}")
        if r["binary"]:
            print(f"    binary: {r['binary']}")
    n = sum(r["detected"] for r in rows)
    print(f"\n{n} harness(es) detected. Next: styleforge profiles, then "
          f"styleforge apply product-builder --dry-run")
    return 0


def cmd_profiles(eng, args):
    profiles = eng.store.list()
    if args.json:
        _print_json(profiles)
        return 0
    for p in profiles:
        print(f"{p['slug']:<20} {p['name']}")
        print(f"{'':<20} {p['description']}")
    return 0


def cmd_show(eng, args):
    p = eng.store.get(args.slug)
    print(json.dumps(p, indent=2) if args.json else render_profile(p))
    return 0


def cmd_create(eng, args):
    if args.interactive or not args.name:
        print("Create a StyleForge profile (Enter accepts the default)\n")
        name = _ask("Profile name", args.name or "My Style")
        profile = {
            "name": name,
            "description": _ask("One-line description"),
            "character": _ask("Character (who the agent is)",
                              "A senior product engineer who ships real software."),
            "tone": _ask("Tone", "Direct and plain."),
            "verbosity": _ask("Verbosity", "Concise; detail for evidence/blockers."),
            "autonomy": _ask("Autonomy", "High within the brief; confirm before irreversible/public steps."),
            "output_format": _ask("Output format", "Outcome, evidence, unverified items."),
            "stub_policy": _ask("Stub policy",
                                "Never present a stub/demo/mock as done; label it or gate it."),
        }
        for field, label in [("work_rules", "Work rule"),
                             ("definition_of_done", "Definition-of-done item"),
                             ("verification", "Verification step"),
                             ("reporting", "Reporting rule")]:
            items = []
            while True:
                item = _ask(f"{label} {len(items)+1} (blank to finish)")
                if not item:
                    break
                items.append(item)
            profile[field] = items
    else:
        profile = {"name": args.name, "description": args.description or "",
                   "character": args.character or "", "tone": args.tone or "",
                   "verbosity": args.verbosity or "",
                   "autonomy": args.autonomy or "",
                   "output_format": args.output_format or "",
                   "stub_policy": args.stub_policy or "",
                   "work_rules": args.rule or [],
                   "definition_of_done": args.done or [],
                   "verification": args.verify or [],
                   "reporting": args.report or []}
    saved = eng.store.save(profile)
    print(f"Saved profile {saved['slug']} to {eng.store.dir / (saved['slug'] + '.json')}")
    print(f"Apply it: styleforge apply {saved['slug']} --dry-run")
    return 0


def _print_advisories(eng, plans):
    """Show existing instruction-health findings for the harnesses in a plan."""
    harness_ids = list(dict.fromkeys(p["harness"] for p in plans))
    if not harness_ids:
        return
    reports = scan_instructions(eng, harness_ids, None)
    lines = []
    for report in reports:
        for finding in report["findings"]:
            refs = ", ".join(f"{loc['path']}:{loc['line']}" for loc in finding["locations"])
            lines.append(f"  [{finding['rule']}] {report['name']}: {finding['message']} ({refs})")
    if lines:
        print("\nAdvisory findings in existing instructions (not blocking):")
        print("\n".join(lines))


def cmd_apply(eng, args):
    harnesses = args.harness.split(",") if args.harness else None
    select = bool(getattr(args, "select", False))
    if args.dry_run:
        profile, plans = eng.plan_apply(args.slug, harnesses, select=select)
        for plan in plans:
            print(f"\n=== {plan['name']}  {plan['path']}  "
                  f"({'change' if plan['changed'] else 'unchanged'}) ===")
            if plan["diff"]:
                print(plan["diff"])
        _print_advisories(eng, plans)
        print("\nDry run only — nothing written. Re-run without --dry-run to apply "
              "(backups are taken first).")
        return 0
    if not args.yes and sys.stdin.isatty():
        profile, plans = eng.plan_apply(args.slug, harnesses, select=select)
        targets = [p for p in plans if p["changed"]]
        print(f"Apply '{profile['name']}' to {len(targets)} harness file(s)? "
              "StyleForge backs up existing files before modifying them.")
        for p in targets:
            print(f"  {p['name']}: {p['path']}")
        _print_advisories(eng, plans)
        if _ask("Proceed? (y/N)").lower() not in ("y", "yes"):
            print("Aborted, nothing written.")
            return 1
        result = eng.apply_plan(profile, plans)
    else:
        result = eng.apply(args.slug, harnesses, select=select)
    for r in result["results"]:
        print(f"{r['action']:<10} {r['name']:<24} {r['path']}"
              + (f"\n           backup: {r['backup']}" if r.get("backup") else ""))
    claude_row = next((r for r in result["results"]
                       if r["harness"] == "claude" and not r.get("kind")), None)
    if claude_row and not select:
        print("\nClaude Code: output style installed. Select it globally with "
              "--select, or run /output-style StyleForge inside Claude Code.")
    print("\nVerify: styleforge status   Undo: styleforge remove --all")
    return 0


def cmd_status(eng, args):
    rows = eng.status()
    if args.json:
        _print_json(rows)
        return 0
    for r in rows:
        if not r["detected"] and not r["applied_profile"]:
            continue
        state = r["applied_profile"] or "—"
        drift = "  ⚠ DRIFT (block edited manually)" if r["drift"] else ""
        print(f"{r['name']:<24} profile={state:<20} {r['confidence']}{drift}")
        print(f"{'':<24} {r['path']}")
    return 0


def cmd_audit(eng, args):
    report = eng.audit(args.project)
    if args.json:
        _print_json(report)
        return 0
    summary = report["summary"]
    print(f"StyleForge {VERSION} audit — {summary['harnesses_detected']} detected, "
          f"{summary['profiles_applied']} with a profile")
    for row in report["harnesses"]:
        if not row["detected"] and not row["applied_profile"]:
            continue
        state = row["applied_profile"] or "—"
        flags = []
        if row["drift"]:
            flags.append("DRIFT")
        if row.get("selector"):
            flags.append("selector: " + ("selected" if row["selector"]["selected"] else "not selected"))
        if row["pickup"] == "provisional":
            flags.append("provisional pickup")
        if row.get("applied_profile") and row.get("applied_profile") != "product-builder":
            flags.append(f"profile={state}")
        print(f"  {row['name']:<24} {row['channel']:<20} {' · '.join(flags)}".rstrip())
        print(f"    {row['path']}  [{row['pickup']}]")
        for finding in row.get("scan", {}).get("findings", []):
            refs = ", ".join(f"{loc['path']}:{loc['line']}" for loc in finding["locations"])
            print(f"    [{finding['rule']}] {finding['message']} ({refs})")
    if summary["drift"]:
        print(f"\nDrift: {', '.join(summary['drift'])}")
    print(f"\nInstruction findings: {summary['instruction_findings']} · "
          f"doctor: {'ok' if summary['doctor_ok'] else 'issues'}")
    for check in report["doctor"]["checks"]:
        if not check["ok"]:
            print(f"  ✗ {check['check']}: {check['detail']}")
    return 0


def cmd_remove(eng, args):
    harnesses = None if args.all else (args.harness.split(",") if args.harness else None)
    if not args.all and not args.harness:
        print("Specify --all or --harness id[,id]. See styleforge detect.")
        return 2
    for r in eng.remove(harnesses):
        print(f"{r['action']:<14} {r['harness']:<16} {r['path']}")
    return 0


def cmd_setup(eng, args):
    print("StyleForge setup — give every agent harness on this machine the "
          "same character and definition of done.\n")
    cmd_detect(eng, argparse.Namespace(json=False))
    print()
    profiles = eng.store.list()
    for i, p in enumerate(profiles, 1):
        print(f"  {i}. {p['name']} — {p['description']}")
    choice = _ask("\nPick a profile number", "1")
    try:
        slug = profiles[int(choice) - 1]["slug"]
    except Exception:
        slug = slugify(choice)
    print(f"\nPreview of applying '{slug}':")
    cmd_apply(eng, argparse.Namespace(slug=slug, harness=None, dry_run=True, yes=False))
    if _ask("Apply for real? Backups are taken first (y/N)").lower() in ("y", "yes"):
        return cmd_apply(eng, argparse.Namespace(slug=slug, harness=None,
                                                 dry_run=False, yes=True))
    print("Nothing applied. When ready: styleforge apply " + slug)
    return 0


def cmd_default(eng, args):
    if args.clear:
        config = eng.set_default_profile(None)
    elif args.slug:
        config = eng.set_default_profile(args.slug)
    else:
        config = eng.load_config()
    if args.json:
        _print_json(config)
    else:
        print(f"default profile: {config['default_profile'] or '(not set)'}")
        if config["overrides"]:
            print("overrides: " + ", ".join(
                f"{harness}={slug}" for harness, slug in sorted(config["overrides"].items())))
    return 0


def cmd_assign(eng, args):
    if args.clear:
        config = eng.set_override(args.harness, None)
    elif args.slug:
        config = eng.set_override(args.harness, args.slug)
    else:
        config = eng.load_config()
    if args.json:
        _print_json(config)
    else:
        print(f"default profile: {config['default_profile'] or '(not set)'}")
        for harness, slug in sorted(config["overrides"].items()):
            print(f"{harness}: {slug}")
    return 0


def cmd_sync(eng, args):
    select = bool(getattr(args, "select", False))
    if args.dry_run:
        config, plans, unmatched = eng.plan_sync(select=select)
        for plan in plans:
            print(f"\n=== {plan['name']}  {plan['path']}  "
                  f"({'change' if plan['changed'] else 'unchanged'}) ===")
            if plan["diff"]:
                print(plan["diff"])
        _print_advisories(eng, plans)
        if unmatched:
            print("\nNo policy profile for: " + ", ".join(unmatched))
        print("\nDry run only — nothing written. Re-run without --dry-run to sync.")
        return 0
    if not args.yes and sys.stdin.isatty():
        config, plans, unmatched = eng.plan_sync(select=select)
        targets = [p for p in plans if p["changed"]]
        print(f"Sync the profile policy to {len(targets)} file(s)? "
              "StyleForge backs up existing files before modifying them.")
        for p in targets:
            print(f"  {p['name']} ({p.get('profile', '?')}): {p['path']}")
        _print_advisories(eng, plans)
        if _ask("Proceed? (y/N)").lower() not in ("y", "yes"):
            print("Aborted, nothing written.")
            return 1
        result = eng.apply_plan("policy-sync", plans)
        if unmatched:
            result["unmatched"] = unmatched
    else:
        result = eng.sync(select=select)
    for r in result["results"]:
        print(f"{r['action']:<10} {r['name']:<24} {r['path']}"
              + (f"\n           backup: {r['backup']}" if r.get("backup") else ""))
    if result.get("unmatched"):
        print("\nNo policy profile for: " + ", ".join(result["unmatched"]))
    print("\nVerify: styleforge audit   Undo: styleforge remove --all")
    return 0


def cmd_doctor(eng, args):
    report = eng.doctor()
    if args.json:
        _print_json(report)
    else:
        print(f"StyleForge {VERSION} on {report['platform']}  config: {report['config_dir']}")
        for c in report["checks"]:
            print(f"{'✓' if c['ok'] else '✗'} {c['check']:<20} {c['detail']}")
    return 0 if report["ok"] else 1


def cmd_check(_eng, args):
    try:
        report = check_project(args.path, args.staged, args.base, args.status)
    except (OSError, ValueError) as exc:
        if args.json:
            _print_json({"ok": False, "error": str(exc)})
            return 2
        raise
    if args.json:
        _print_json(report)
    else:
        for item in report["findings"]:
            print(f"{item['path']}:{item['line']} [{item['rule']}] {item['message']}")
        print(f"{report['changed_paths']} changed path(s), {len(report['findings'])} finding(s)")
    return 0 if report["ok"] else 1


def cmd_verify(_eng, args):
    try:
        receipt = verify(args.path, staged=args.staged)
    except (OSError, ValueError) as exc:
        if args.json:
            _print_json({"ok": False, "error": str(exc)})
            return 2
        raise
    if args.json:
        _print_json(receipt)
    else:
        for check in receipt["checks"]:
            mark = "✓" if check["ok"] else "✗"
            print(f"{mark} {check['name']} ({check['duration_ms']} ms) "
                  f"{' '.join(check['command'])}")
            if not check["ok"]:
                if check.get("exit_code") is not None:
                    print(f"  exit code {check['exit_code']}")
                for line in (check.get("output_tail") or "").splitlines():
                    print(f"  | {line}")
        snapshot = receipt["snapshot"]
        head = snapshot["head"][:12] if snapshot["head"] else "none"
        print(f"\nSnapshot: {snapshot['kind']} {snapshot['digest'][:12]} (HEAD {head})")
        print(f"Receipt saved: {receipt['receipt_path']}")
        print("Overall: " + ("PASS" if receipt["ok"] else "FAIL"))
    return 0 if receipt["ok"] else 1


def cmd_receipt(_eng, args):
    try:
        status = receipt_status(args.path)
    except (OSError, ValueError) as exc:
        if args.json:
            _print_json({"present": False, "error": str(exc)})
            return 2
        raise
    if args.json:
        _print_json(status)
    else:
        if not status["present"]:
            print(f"No receipt found ({status['path']}). Run: styleforge verify")
            return 1
        receipt = status["receipt"]
        freshness = "STALE — changes occurred since this receipt" if status["stale"] else "fresh"
        print(f"Receipt: {'PASS' if receipt.get('ok') else 'FAIL'} · {freshness} · "
              f"{receipt.get('started_at', 'unknown time')}")
        snapshot = receipt.get("snapshot") or {}
        head = snapshot["head"][:12] if snapshot.get("head") else "none"
        print(f"Snapshot: {snapshot.get('kind', 'unknown')} "
              f"{str(snapshot.get('digest', ''))[:12]} (HEAD {head})")
        for check in receipt.get("checks", []):
            mark = "✓" if check["ok"] else "✗"
            print(f"  {mark} {check['name']} ({check['duration_ms']} ms) "
                  f"{' '.join(check.get('command', []))}")
            if not check["ok"]:
                if check.get("exit_code") is not None:
                    print(f"    exit code {check['exit_code']}")
                for line in (check.get("output_tail") or "").splitlines():
                    print(f"    | {line}")
    if not status["present"]:
        return 1
    return 0 if (status["receipt"].get("ok") and not status["stale"]) else 1


def check_arguments(parser):
    parser.add_argument("--path", default=".", help="path inside the Git repository")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--staged", action="store_true", help="inspect the Git index")
    source.add_argument("--base", help="inspect committed changes between this revision and HEAD")
    parser.add_argument("--status", action="store_true", help="also check STATUS.md")


def cmd_scan(eng, args):
    reports = scan_instructions(eng, args.harness.split(",") if args.harness else None,
                                args.project)
    if args.json:
        _print_json(reports)
        return 0
    for row in reports:
        print(f"{row['name']} ({row['channel']}): {len(row['findings'])} finding(s)")
        for file in row["files"]:
            print(f"  {file['path']} ({file['lines']} lines)")
        for finding in row["findings"]:
            refs = ", ".join(f"{loc['path']}:{loc['line']}" for loc in finding["locations"])
            print(f"  [{finding['rule']}] {finding['message']} ({refs})")
    return 0


def main(argv=None):
    _configure_output()
    ap = argparse.ArgumentParser(
        prog="styleforge",
        description="Character/output-style profiles for every AI agent harness "
                    "on this machine. Detect, pick a profile, apply it everywhere.")
    ap.add_argument("--version", action="version", version=f"styleforge {VERSION}")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("detect", help="detect installed agent harnesses")
    p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_detect)
    p = sub.add_parser("profiles", help="list profiles")
    p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_profiles)
    p = sub.add_parser("show", help="show one profile")
    p.add_argument("slug"); p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_show)
    p = sub.add_parser("create", help="create a profile (interactive by default)")
    p.add_argument("name", nargs="?")
    p.add_argument("--interactive", action="store_true")
    for flag in ("description", "character", "tone", "verbosity", "autonomy",
                 "output-format", "stub-policy"):
        p.add_argument(f"--{flag}")
    p.add_argument("--rule", action="append"); p.add_argument("--done", action="append")
    p.add_argument("--verify", action="append"); p.add_argument("--report", action="append")
    p.set_defaults(fn=cmd_create)
    p = sub.add_parser("apply", help="apply a profile to detected harnesses")
    p.add_argument("slug"); p.add_argument("--harness", help="comma-separated ids")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--select", action="store_true",
                   help="also select the StyleForge output style globally in Claude Code")
    p.set_defaults(fn=cmd_apply)
    p = sub.add_parser("status", help="applied profile per harness + drift")
    p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_status)
    p = sub.add_parser("remove", help="remove StyleForge managed blocks")
    p.add_argument("--harness"); p.add_argument("--all", action="store_true")
    p.set_defaults(fn=cmd_remove)
    p = sub.add_parser("default", help="show or set the default profile used by sync")
    p.add_argument("slug", nargs="?")
    p.add_argument("--clear", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_default)
    p = sub.add_parser("assign", help="set or clear a per-harness profile override used by sync")
    p.add_argument("harness"); p.add_argument("slug", nargs="?")
    p.add_argument("--clear", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_assign)
    p = sub.add_parser("sync", help="apply the configured profile policy to all detected harnesses")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true")
    p.add_argument("--select", action="store_true",
                   help="also select the StyleForge output style globally in Claude Code")
    p.set_defaults(fn=cmd_sync)
    p = sub.add_parser("setup", help="guided first-run setup")
    p.set_defaults(fn=cmd_setup)
    p = sub.add_parser("init-project", help="scaffold STATUS.md + AGENTS.md in a repo")
    p.add_argument("path", nargs="?", default=".")
    p.add_argument("--force", action="store_true")
    p.set_defaults(fn=lambda eng, a: (_print_json(eng.init_project(Path(a.path), a.force)), 0)[1])
    p = sub.add_parser("export", help="export a profile to a JSON file")
    p.add_argument("slug"); p.add_argument("file")
    p.set_defaults(fn=lambda eng, a: (Path(a.file).write_text(
        json.dumps(eng.store.get(a.slug), indent=2) + "\n"), print(f"Exported {a.slug} -> {a.file}"), 0)[2])
    p = sub.add_parser("import", help="import a profile JSON file")
    p.add_argument("file")
    p.set_defaults(fn=lambda eng, a: (print("Imported " + eng.store.save(
        json.loads(Path(a.file).read_text()))["slug"]), 0)[1])
    p = sub.add_parser("doctor", help="health check")
    p.add_argument("--json", action="store_true"); p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("check", help="scan added Git lines for unfinished implementation markers")
    check_arguments(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("verify", help="run configured repository checks and save a snapshot-bound receipt")
    p.add_argument("--path", default=".", help="path inside the Git repository")
    p.add_argument("--staged", action="store_true", help="bind the receipt to the Git index")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("receipt", help="show the latest verification receipt and staleness")
    p.add_argument("--path", default=".", help="path inside the Git repository")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_receipt)
    p = sub.add_parser("scan", help="inspect instruction budgets and candidate conflicts")
    p.add_argument("--project", help="also scan instruction files in this project")
    p.add_argument("--harness", help="comma-separated ids")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_scan)
    p = sub.add_parser("audit", help="machine-wide audit across all detected harnesses")
    p.add_argument("--project", help="also scan instruction files in this project")
    p.add_argument("--json", action="store_true")
    p.set_defaults(fn=cmd_audit)
    p = sub.add_parser("install-hook", help="install a pre-commit gate if that slot is free")
    p.add_argument("--path", default=".")
    p.set_defaults(fn=lambda _, a: (_print_json(install_hook(a.path)), 0)[1])
    p = sub.add_parser("ci-snippet", help="print a GitHub Actions gate step")
    p.set_defaults(fn=lambda _, a: (print(CI_STEP, end=""), 0)[1])
    p = sub.add_parser("reviewer-brief", help="print a review brief based on current findings")
    check_arguments(p)
    p.set_defaults(fn=lambda _, a: (print(reviewer_brief(
        check_project(a.path, a.staged, a.base, a.status))), 0)[1])
    p = sub.add_parser("mcp", help="run the built-in MCP server (stdio)")
    p.set_defaults(fn=lambda eng, a: (serve_mcp(eng), 0)[1])
    p = sub.add_parser("mcp-config", help="print MCP config snippet for a harness")
    p.add_argument("harness", nargs="?", default="claude")
    p.set_defaults(fn=lambda eng, a: (print(mcp_snippet(a.harness)), 0)[1])
    p = sub.add_parser("gui", help="open the desktop GUI (PyQt6)")
    p.set_defaults(fn=lambda eng, a: __import__("styleforge.gui", fromlist=["main"]).main())

    args = ap.parse_args(argv)
    eng = Engine()
    if not getattr(args, "fn", None):
        ap.print_help()
        print("\nNew here? Run: styleforge setup")
        return 0
    try:
        return args.fn(eng, args)
    except (KeyError, ValueError, OSError) as e:
        print(f"styleforge: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
