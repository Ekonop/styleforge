import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from styleforge.core import Engine, mcp_call
from styleforge.receipts import CHECKS_FILE, receipt_status, verify


@unittest.skipUnless(shutil.which("git"), "requires Git")
class Receipts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.git("init", "-q")
        self.git("config", "user.email", "styleforge@example.invalid")
        self.git("config", "user.name", "StyleForge Test")
        self.write(CHECKS_FILE, json.dumps({"checks": [
            {"name": "version", "command": ["git", "--version"]},
        ]}))
        self.write("app.py", "value = 1\n")
        self.git("add", ".")
        self.git("commit", "-qm", "initial")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args],
                              check=True, capture_output=True)

    def write(self, rel, text):
        target = self.root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")

    def write_checks(self, checks):
        self.write(CHECKS_FILE, json.dumps(checks))

    def test_verify_records_passing_receipt_and_binds_snapshot(self):
        receipt = verify(self.root)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["snapshot"]["kind"], "working-tree")
        self.assertEqual(len(receipt["snapshot"]["digest"]), 64)
        check = receipt["checks"][0]
        self.assertEqual((check["name"], check["ok"], check["exit_code"]),
                         ("version", True, 0))
        self.assertIsInstance(check["duration_ms"], int)
        self.assertTrue(Path(receipt["receipt_path"]).is_file())
        status = receipt_status(self.root)
        self.assertTrue(status["present"])
        self.assertFalse(status["stale"])
        self.assertEqual(status["receipt"]["snapshot"], receipt["snapshot"])

    def test_receipt_goes_stale_after_edits_and_new_commit(self):
        verify(self.root)
        self.assertFalse(receipt_status(self.root)["stale"])
        self.write("app.py", "value = 2\n")
        self.assertTrue(receipt_status(self.root)["stale"])
        self.write("new_file.txt", "hello\n")
        verify(self.root)
        self.assertFalse(receipt_status(self.root)["stale"])
        self.write("new_file.txt", "changed\n")
        self.assertTrue(receipt_status(self.root)["stale"])
        self.git("add", ".")
        self.git("commit", "-qm", "second")
        self.assertTrue(receipt_status(self.root)["stale"])

    def test_failing_check_reports_command_and_output_tail(self):
        self.write_checks({"checks": [
            {"name": "missing ref",
             "command": ["git", "show", "definitely-missing-ref"]},
        ]})
        receipt = verify(self.root)
        self.assertFalse(receipt["ok"])
        check = receipt["checks"][0]
        self.assertFalse(check["ok"])
        self.assertNotEqual(check["exit_code"], 0)
        self.assertEqual(check["command"],
                         ["git", "show", "definitely-missing-ref"])
        self.assertIn("definitely-missing-ref", check["output_tail"])

    def test_invalid_checks_config_is_refused(self):
        (self.root / CHECKS_FILE).unlink()
        with self.assertRaisesRegex(ValueError, "is missing"):
            verify(self.root)
        self.write(CHECKS_FILE, "{ broken")
        with self.assertRaisesRegex(ValueError, "invalid JSON"):
            verify(self.root)
        for payload, message in [
            ({"checks": []}, "at least one check"),
            ({"checks": [{"name": "x", "command": []}]}, "non-empty list"),
            ({"checks": [{"name": "x", "command": ["true"]},
                         {"name": "x", "command": ["true"]}]}, "duplicate check name"),
        ]:
            self.write(CHECKS_FILE, json.dumps(payload))
            with self.assertRaisesRegex(ValueError, message):
                verify(self.root)

    def test_staged_mode_binds_index_and_refuses_unstaged_changes(self):
        self.write("app.py", "value = 3\n")
        self.git("add", "app.py")
        receipt = verify(self.root, staged=True)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["snapshot"]["kind"], "staged")
        self.assertFalse(receipt_status(self.root)["stale"])
        self.write("app.py", "value = 4\n")
        self.assertTrue(receipt_status(self.root)["stale"])
        with self.assertRaisesRegex(ValueError, "unstaged changes"):
            verify(self.root, staged=True)

    @unittest.skipUnless(os.name == "posix" and shutil.which("sleep"), "requires sleep")
    def test_timeout_is_recorded(self):
        self.write_checks({"checks": [
            {"name": "slow", "command": ["sleep", "2"], "timeout": 0.05},
        ]})
        receipt = verify(self.root)
        self.assertFalse(receipt["ok"])
        self.assertTrue(receipt["checks"][0].get("timed_out"))
        self.assertIn("Timed out", receipt["checks"][0]["output_tail"])

    def test_cli_verify_and_receipt_json_and_exit_codes(self):
        from styleforge.cli import main

        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        env = {"STYLEFORGE_HOME": str(home),
               "STYLEFORGE_CONFIG_DIR": str(home / "store")}
        with mock.patch.dict(os.environ, env, clear=False):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["verify", "--path", str(self.root), "--json"])
            self.assertEqual(code, 0)
            self.assertTrue(json.loads(out.getvalue())["ok"])

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["receipt", "--path", str(self.root), "--json"])
            self.assertEqual(code, 0)
            self.assertFalse(json.loads(out.getvalue())["stale"])

            self.write("app.py", "value = 9\n")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["receipt", "--path", str(self.root)])
            self.assertEqual(code, 1)
            self.assertIn("STALE", out.getvalue())

            self.write_checks({"checks": [
                {"name": "fail", "command": ["git", "show", "missing-x"]},
            ]})
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["verify", "--path", str(self.root)])
            self.assertEqual(code, 1)
            self.assertIn("exit code", out.getvalue())
            self.assertIn("missing-x", out.getvalue())

    def test_mcp_verify_and_receipt_tools(self):
        home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        engine = Engine(plat="linux", home=home, env={
            "STYLEFORGE_CONFIG_DIR": str(home / "store")})
        receipt = mcp_call(engine, "verify", {"path": str(self.root)})
        self.assertTrue(receipt["ok"])
        status = mcp_call(engine, "receipt", {"path": str(self.root)})
        self.assertTrue(status["present"])
        self.assertFalse(status["stale"])
