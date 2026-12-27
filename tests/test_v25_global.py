import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from styleforge.core import Engine, mcp_call
from styleforge.desktop import request


class GlobalAudit(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.engine = Engine(plat="linux", home=self.home, env={
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        })
        self.env = {
            "STYLEFORGE_HOME": str(self.home),
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        }

    def test_freehand_adapter_detects_applies_and_reports_pickup(self):
        (self.home / ".freehand").mkdir()
        self.engine.apply("product-builder", ["freehand"])
        target = self.home / ".freehand" / "AGENTS.md"
        self.assertIn("styleforge:begin", target.read_text(encoding="utf-8"))
        row = next(row for row in self.engine.status() if row["harness"] == "freehand")
        self.assertTrue(row["detected"])
        self.assertEqual(row["channel"], "Markdown")
        self.assertEqual(row["pickup"], "documented")
        self.assertEqual(row["applied_profile"], "product-builder")

    def test_audit_combines_status_scan_pickup_and_doctor_across_harnesses(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "AGENTS.md").write_text(
            "Always run Python tests.\nNever run Python tests.\n", encoding="utf-8")
        opencode = self.home / ".config" / "opencode"
        opencode.mkdir(parents=True)
        (opencode / "AGENTS.md").write_text("rule line\n" * 205, encoding="utf-8")
        (self.home / ".cursor").mkdir()
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude" / "settings.json").write_text(
            '{\n  "outputStyle": "StyleForge"\n}\n', encoding="utf-8")
        self.engine.apply("product-builder", ["codex"])

        report = self.engine.audit()
        summary = report["summary"]
        self.assertGreaterEqual(summary["harnesses_detected"], 4)
        self.assertEqual(summary["profiles_applied"], 1)
        self.assertEqual(summary["drift"], [])
        self.assertIn("cursor", summary["provisional_pickup"])
        self.assertNotIn("codex", summary["provisional_pickup"])
        self.assertGreaterEqual(summary["instruction_findings"], 2)
        self.assertTrue(summary["doctor_ok"])

        by_id = {row["harness"]: row for row in report["harnesses"]}
        self.assertEqual({f["rule"] for f in by_id["codex"]["scan"]["findings"]},
                         {"candidate-conflict"})
        self.assertEqual([f["rule"] for f in by_id["opencode"]["scan"]["findings"]],
                         ["line-budget"])
        self.assertTrue(by_id["claude"]["selector"]["selected"])
        self.assertEqual(mcp_call(self.engine, "audit", {}), report)

    def test_desktop_preview_includes_instruction_warnings(self):
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "AGENTS.md").write_text(
            "Always run Python tests.\nNever run Python tests.\n", encoding="utf-8")
        preview = request(self.engine, {"action": "preview", "profile": "product-builder",
                                        "harnesses": ["codex"], "select": False})
        warnings = {row["harness"]: row for row in preview["warnings"]}
        self.assertIn("candidate-conflict",
                      {finding["rule"] for finding in warnings["codex"]["findings"]})

    def test_cli_audit_and_dry_run_advisories(self):
        from styleforge.cli import main

        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "AGENTS.md").write_text(
            "Always run Python tests.\nNever run Python tests.\n", encoding="utf-8")
        with mock.patch.dict(os.environ, self.env, clear=False):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["audit", "--json"])
            self.assertEqual(code, 0)
            report = json.loads(out.getvalue())
            self.assertGreaterEqual(report["summary"]["harnesses_detected"], 1)

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["apply", "product-builder", "--harness", "codex", "--dry-run"])
            self.assertEqual(code, 0)
            text = out.getvalue()
            self.assertIn("Advisory findings in existing instructions", text)
            self.assertIn("candidate-conflict", text)
