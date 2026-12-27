"""JSON boundary shared by the Linux desktop process and integration tests."""
import hashlib
import json
import sys

from .core import Engine
from .gates import check_project
from .scan import scan_instructions


def request(engine, data):
    action = data["action"]
    if action == "workspace":
        return {"harnesses": engine.status(), "profiles": engine.store.list()}
    if action in ("preview", "apply"):
        harnesses = data["harnesses"]
        if not harnesses:
            raise ValueError("Select at least one harness")
        slug = data["profile"]
        select = bool(data.get("select", False))
        profile, plans = engine.plan_apply(slug, harnesses, select=select)
        token = hashlib.sha256(json.dumps(plans, sort_keys=True).encode()).hexdigest()
        if action == "preview":
            public_plans = [{k: v for k, v in plan.items() if not k.startswith("_")}
                            for plan in plans]
            return {"token": token, "results": public_plans,
                    "warnings": scan_instructions(engine, harnesses, None)}
        if data.get("token") != token:
            raise ValueError("The instructions changed after preview. Preview the changes again.")
        return engine.apply_plan(profile, plans)
    if action == "check":
        return check_project(data["path"], staged=data["staged"], status=data["status"])
    if action == "scan":
        return scan_instructions(engine, data["harnesses"], data.get("project"))
    if action == "save_profile":
        profile = data["profile"]
        if not isinstance(profile, dict):
            raise ValueError("Profile must be an object")
        try:
            return engine.store.save(profile, create=not profile.get("slug"))
        except FileExistsError as exc:
            raise ValueError("A profile with that name already exists.") from exc
    raise ValueError("Unknown desktop action")


def main():
    try:
        response = {"data": request(Engine(), json.load(sys.stdin))}
    except (ValueError, KeyError, OSError) as exc:
        response = {"error": str(exc)}
    json.dump(response, sys.stdout)
