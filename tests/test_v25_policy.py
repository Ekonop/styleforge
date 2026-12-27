import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from styleforge.core import Engine, block_profile_slug, extract_block, mcp_call


class PolicySync(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.engine = Engine(plat="linux", home=self.home, env={
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        })
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "AGENTS.md").write_text("Keep me.\n", encoding="utf-8")
        (self.home / ".config" / "opencode").mkdir(parents=True)
        (self.home / ".claude").mkdir()
        self.env = {
            "STYLEFORGE_HOME": str(self.home),
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        }

    def test_policy_config_roundtrip_and_validation(self):
        self.assertEqual(self.engine.load_config(),
                         {"default_profile": None, "overrides": {}})
        self.engine.set_default_profile("product-builder")
        self.engine.set_override("claude", "concise-executor")
        config = self.engine.load_config()
        self.assertEqual(config, {"default_profile": "product-builder",
                                  "overrides": {"claude": "concise-executor"}})
        with self.assertRaises(KeyError):
            self.engine.set_default_profile("does-not-exist")
        with self.assertRaises(KeyError):
            self.engine.set_override("not-a-harness", "product-builder")
        self.engine.set_override("claude", None)
        self.assertNotIn("claude", self.engine.load_config()["overrides"])
        (self.home / "store" / "config.json").write_text("{ broken", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            self.engine.load_config()

    def test_sync_applies_per_harness_policy_and_is_idempotent(self):
        self.engine.set_default_profile("product-builder")
        self.engine.set_override("claude", "concise-executor")

        dry = self.engine.sync(dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertFalse((self.home / ".claude" / "output-styles" / "styleforge.md").exists())
        self.assertNotIn("styleforge:begin",
                         (self.home / ".codex" / "AGENTS.md").read_text(encoding="utf-8"))

        result = self.engine.sync()
        self.assertEqual(result["profile"], "policy-sync")
        codex_text = (self.home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(block_profile_slug(codex_text), "product-builder")
        self.assertIn("Keep me.", codex_text)
        claude_text = (self.home / ".claude" / "output-styles" / "styleforge.md").read_text(
            encoding="utf-8")
        self.assertEqual(block_profile_slug(claude_text), "concise-executor")
        opencode_text = (self.home / ".config" / "opencode" / "instructions" /
                         "styleforge.md").read_text(encoding="utf-8")
        self.assertEqual(block_profile_slug(opencode_text), "product-builder")

        again = self.engine.sync()
        self.assertEqual({row["action"] for row in again["results"]}, {"unchanged"})

    def test_sync_without_policy_raises(self):
        with self.assertRaisesRegex(ValueError, "No profile policy"):
            self.engine.sync()

    def test_sync_reports_unmatched_detected_harnesses(self):
        self.engine.set_override("codex", "product-builder")
        result = self.engine.sync()
        self.assertIn("claude", result["unmatched"])
        self.assertIn("opencode", result["unmatched"])

    def test_audit_reports_policy_mismatch(self):
        self.engine.set_default_profile("product-builder")
        self.engine.apply("concise-executor", ["codex"])
        report = self.engine.audit()
        self.assertEqual(report["policy"]["default_profile"], "product-builder")
        self.assertIn("codex", report["summary"]["policy_mismatch"])
        by_id = {row["harness"]: row for row in report["harnesses"]}
        self.assertEqual(by_id["codex"]["policy_profile"], "product-builder")
        self.engine.apply("product-builder", ["codex"])
        self.assertNotIn("codex", self.engine.audit()["summary"]["policy_mismatch"])

    def test_mcp_set_policy_and_sync_tools(self):
        config = mcp_call(self.engine, "set_policy", {
            "default_profile": "product-builder",
            "overrides": {"claude": "concise-executor"},
        })
        self.assertEqual(config["overrides"], {"claude": "concise-executor"})
        plan = mcp_call(self.engine, "sync", {})
        self.assertTrue(plan["dry_run"])
        applied = mcp_call(self.engine, "sync", {"dry_run": False})
        self.assertFalse(applied["dry_run"])
        self.assertEqual(block_profile_slug(
            (self.home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")),
            "product-builder")
        # A mix of instruction plans and the selector plan remains one result list.
        self.assertTrue(all("action" in row for row in applied["results"]))

    def test_cli_default_assign_sync(self):
        from styleforge.cli import main

        with mock.patch.dict(os.environ, self.env, clear=False):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["default", "product-builder"]), 0)
                self.assertEqual(main(["assign", "claude", "concise-executor"]), 0)
            self.assertIn("default profile: product-builder", out.getvalue())
            self.assertIn("claude: concise-executor", out.getvalue())

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["sync", "--yes"]), 0)
            self.assertEqual(block_profile_slug(
                (self.home / ".codex" / "AGENTS.md").read_text(encoding="utf-8")),
                "product-builder")
            self.assertEqual(block_profile_slug(
                (self.home / ".claude" / "output-styles" / "styleforge.md").read_text(
                    encoding="utf-8")), "concise-executor")

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["default", "--json"]), 0)
                config = json.loads(out.getvalue())
            self.assertEqual(config["default_profile"], "product-builder")
