import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from styleforge.core import Engine, mcp_call
from styleforge.desktop import request
from styleforge.gates import ALLOWLIST, check_project, install_hook
from styleforge.scan import scan_instructions

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("git"), "requires Git")
class GitGate(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")
        self.git("config", "user.email", "styleforge@example.invalid")
        self.git("config", "user.name", "StyleForge Test")

    def git(self, *args, **options):
        return subprocess.run(
            ["git", "-C", str(self.root), *args], check=True, capture_output=True, **options,
        )

    def write(self, path, contents):
        (self.root / path).write_text(contents, encoding="utf-8")

    def test_worktree_and_stage_use_distinct_inputs(self):
        path = "test [local].py"
        self.write(path, "existing = 1\n# TODO: implement this\n")  # styleforge: allow check fixture
        self.git("add", path)
        self.write(path, "existing = 1\nresult = 2\n")
        worktree = check_project(self.root)
        self.assertTrue(worktree["ok"])
        staged = check_project(self.root, staged=True, status=True)
        self.assertEqual([(f["path"], f["line"], f["rule"]) for f in staged["findings"]],
                         [(path, 2, "todo"), ("STATUS.md", 0, "status")])

    def test_base_reads_committed_allowlist_and_report_omits_source(self):
        self.write("app.py", "x = 3\n")
        self.git("add", ".")
        self.git("commit", "-qm", "baseline")
        self.write("app.py", "x = 3\n# TODO: private-text-fixture\n")  # styleforge: allow check fixture
        self.git("add", ".")
        self.git("commit", "-qm", "add marker")
        self.write(ALLOWLIST, json.dumps([{
            "path": "app.py", "rule": "todo", "reason": "This exemption is not committed",
        }]))
        report = check_project(self.root, base="HEAD^")
        self.assertEqual(len(report["findings"]), 1)
        self.assertNotIn("private-text-fixture", json.dumps(report))

    def test_staged_exemptions_and_invalid_allowlist(self):
        self.write("app.py", "# TODO: deliberate example\n")  # styleforge: allow check fixture
        self.write(ALLOWLIST, json.dumps([{
            "path": "app.py", "rule": "todo", "reason": "Intentional example",
        }]))
        self.git("add", ".")
        self.assertTrue(check_project(self.root, staged=True)["ok"])
        self.write(ALLOWLIST, "[")
        self.assertTrue(check_project(self.root, staged=True)["ok"])
        self.git("add", ALLOWLIST)
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            check_project(self.root, staged=True)

    @unittest.skipUnless(os.name == "posix", "Git hook execution requires POSIX")
    def test_hook_blocks_actual_commit_and_preserves_existing_hooks(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        command = bin_dir / "styleforge"
        command.write_text(f'#!/bin/sh\nexec "{sys.executable}" -m styleforge "$@"\n',
                           encoding="utf-8")
        command.chmod(0o755)
        env = dict(os.environ, PATH=f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
                   PYTHONPATH=str(ROOT), STYLEFORGE_CONFIG_DIR=str(self.root / "config"))
        self.git("config", "core.hooksPath", "custom-hooks")
        hook_path = self.root / "custom-hooks" / "pre-commit"
        hook_path.parent.mkdir()
        hook_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Existing pre-commit hook preserved"):
            install_hook(self.root)
        self.assertEqual(hook_path.read_text(), "#!/bin/sh\nexit 0\n")
        hook_path.unlink()
        self.assertEqual(install_hook(self.root)["action"], "installed")
        self.assertEqual(install_hook(self.root)["action"], "unchanged")
        shutil.copyfile(ROOT / "STATUS.md", self.root / "STATUS.md")
        self.write("app.py", "# TODO: intentional gate fixture\n")  # styleforge: allow check fixture
        self.git("add", "app.py", "STATUS.md")
        with self.assertRaises(subprocess.CalledProcessError) as failure:
            self.git("commit", "-qm", "must block", env=env)
        self.assertIn(b"[todo]", failure.exception.stdout + failure.exception.stderr)
        self.write("app.py", "result = 2\n")
        self.git("add", "app.py")
        self.git("commit", "-qm", "gate accepts the repaired file", env=env)


class DesktopEngine(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.engine = Engine(plat="linux", home=self.home, env={
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        })
        self.rules = self.home / ".codex" / "AGENTS.md"
        self.rules.parent.mkdir()
        self.rules.write_text("Always run Python tests.\n", encoding="utf-8")

    def test_preview_apply_and_stale_approval(self):
        args = {"profile": "product-builder", "harnesses": ["codex"]}
        preview = request(self.engine, {"action": "preview", **args})
        self.assertNotIn("Always run Python tests", preview["results"][0]["diff"])
        self.rules.write_text("Always run all tests.\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            request(self.engine, {"action": "apply", "token": preview["token"], **args})
        self.assertEqual(self.rules.read_text(), "Always run all tests.\n")
        preview = request(self.engine, {"action": "preview", **args})
        changes = request(self.engine, {"action": "apply", "token": preview["token"], **args})
        backup = Path(changes["results"][0]["backup"])
        self.assertEqual(backup.read_text(), "Always run all tests.\n")
        self.assertTrue(self.rules.read_text().startswith("<!-- styleforge:begin"))
        self.assertFalse(request(self.engine, {"action": "preview", **args})["results"][0]["changed"])
        self.engine.remove(["codex"])
        self.assertEqual(self.rules.read_text(), backup.read_text())

    def test_scan_duplicate_and_conflict_with_line_refs(self):
        project = self.home / "project"
        project.mkdir()
        (project / "AGENTS.md").write_text(
            "Always run Python tests.\nNever run Python tests.\n", encoding="utf-8",
        )
        reports = scan_instructions(self.engine, ["codex"], project)
        self.assertEqual([f["rule"] for f in reports[0]["findings"]],
                         ["duplicate", "candidate-conflict"])
        self.assertEqual(reports, mcp_call(self.engine, "scan", {
            "harnesses": ["codex"], "project": str(project),
        }))

    def test_profile_creation_protects_existing_name(self):
        request(self.engine, {"action": "workspace"})
        profile = {"action": "save_profile", "profile": {"name": "Product Builder"}}
        with self.assertRaisesRegex(ValueError, "already exists"):
            request(self.engine, profile)

    def test_continue_upgrades_v1_and_restores_content(self):
        path = self.home / ".continue" / "rules" / "styleforge.md"
        path.parent.mkdir(parents=True)
        path.write_text("Custom rule here.\n", encoding="utf-8")
        first = self.engine.apply("product-builder", ["continue"])
        self.assertIn("alwaysApply: true", path.read_text())
        self.assertEqual(self.engine.apply("product-builder", ["continue"])["results"][0]["action"],
                         "unchanged")
        self.assertEqual(Path(first["results"][0]["backup"]).read_text(), "Custom rule here.\n")
        self.engine.remove(["continue"])
        self.assertIn("Custom rule here.", path.read_text())
        self.assertNotIn("alwaysApply", path.read_text())

    def test_windsurf_budget_prevents_write(self):
        path = self.home / ".codeium" / "windsurf" / "memories" / "global_rules.md"
        path.parent.mkdir(parents=True)
        path.write_text("a" * 5900, encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "6,000-character"):
            self.engine.apply("product-builder", ["windsurf"])
        self.assertEqual(path.read_text(), "a" * 5900)

    def test_pi_migrates_the_managed_block_with_two_backups(self):
        from styleforge.core import block_text

        profile = self.engine.store.get("product-builder")
        path = self.home / ".pi" / "agent" / "AGENTS.md"
        path.parent.mkdir(parents=True)
        original = "User rule.\n" + block_text(profile)
        path.write_text(original, encoding="utf-8")
        old_status = next(row for row in self.engine.status() if row["harness"] == "pi")
        self.assertEqual(old_status["channel"], "Legacy Markdown")
        results = self.engine.apply("product-builder", ["pi"])["results"]
        self.assertEqual([row["action"] for row in results], ["applied", "migrated-legacy"])
        self.assertEqual(path.read_text(), "User rule.\n")
        self.assertEqual(Path(results[1]["backup"]).read_text(), original)
        self.assertIn("styleforge:begin", path.with_name("APPEND_SYSTEM.md").read_text())
