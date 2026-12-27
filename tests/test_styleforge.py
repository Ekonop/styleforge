import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from styleforge.core import (Engine, ProfileStore, adapters, apply_block,
                             config_dir, detect, extract_block, mcp_call,
                             remove_block, validate_profile)


class FakeHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / ".codex").mkdir()
        (self.home / ".codex" / "AGENTS.md").write_text("# My codex rules\nKeep me.\n")
        (self.home / ".config" / "opencode").mkdir(parents=True)
        (self.home / ".cursor").mkdir()
        self.env = {"PATH": "/nonexistent", "STYLEFORGE_HOME": str(self.home)}
        self.eng = Engine(plat="linux", home=self.home, env=self.env)

    def tearDown(self):
        self.tmp.cleanup()


class TestProfiles(unittest.TestCase):
    def test_prebuilt_eight(self):
        with tempfile.TemporaryDirectory() as td:
            store = ProfileStore(Path(td))
            slugs = [p["slug"] for p in store.list()]
            self.assertEqual(len(slugs), 8)
            self.assertIn("product-builder", slugs)

    def test_validate_rejects_bad(self):
        with self.assertRaises(ValueError):
            validate_profile({"name": "x", "work_rules": [1]})
        with self.assertRaises(ValueError):
            validate_profile({"description": "no name"})

    def test_create_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            store = ProfileStore(Path(td))
            p = store.save({"name": "My Style!", "character": "Calm."})
            self.assertEqual(p["slug"], "my-style")
            self.assertEqual(store.get("my-style")["character"], "Calm.")


class TestManagedBlock(FakeHome):
    def test_apply_preserves_existing_and_idempotent(self):
        r1 = self.eng.apply("product-builder", ["codex"])
        text = (self.home / ".codex" / "AGENTS.md").read_text()
        self.assertIn("Keep me.", text)
        self.assertIn("styleforge:begin", text)
        self.assertEqual(r1["results"][0]["action"], "applied")
        r2 = self.eng.apply("product-builder", ["codex"])
        self.assertEqual(r2["results"][0]["action"], "unchanged")
        self.assertEqual(text, (self.home / ".codex" / "AGENTS.md").read_text())

    def test_backup_created(self):
        r = self.eng.apply("product-builder", ["codex"])
        backup = Path(r["results"][0]["backup"])
        self.assertTrue(backup.exists())
        self.assertIn("Keep me.", backup.read_text())

    def test_switch_profile_replaces_block(self):
        self.eng.apply("product-builder", ["codex"])
        self.eng.apply("concise-executor", ["codex"])
        text = (self.home / ".codex" / "AGENTS.md").read_text()
        self.assertEqual(text.count("styleforge:begin"), 1)
        self.assertIn("concise-executor", text)

    def test_remove_restores(self):
        self.eng.apply("product-builder", ["codex"])
        self.eng.remove(["codex"])
        text = (self.home / ".codex" / "AGENTS.md").read_text()
        self.assertNotIn("styleforge:begin", text)
        self.assertIn("Keep me.", text)

    def test_remove_created_file(self):
        self.eng.apply("product-builder", ["cursor"])
        f = self.home / ".cursor" / "rules" / "styleforge.mdc"
        self.assertTrue(f.exists())
        self.assertTrue(f.read_text().startswith("---"))
        self.eng.remove(["cursor"])
        self.assertFalse(f.exists())

    def test_drift_detection(self):
        self.eng.apply("product-builder", ["codex"])
        f = self.home / ".codex" / "AGENTS.md"
        f.write_text(f.read_text().replace("Product Builder", "Hacked Builder"))
        row = next(r for r in self.eng.status() if r["harness"] == "codex")
        self.assertTrue(row["drift"])

    def test_dry_run_writes_nothing(self):
        before = (self.home / ".codex" / "AGENTS.md").read_text()
        self.eng.apply("product-builder", ["codex"], dry_run=True)
        self.assertEqual(before, (self.home / ".codex" / "AGENTS.md").read_text())


class TestDetection(FakeHome):
    def test_config_only_detection(self):
        dets = {d.adapter.id: d for d in self.eng.detections()}
        self.assertTrue(dets["codex"].detected)
        self.assertEqual(dets["codex"].confidence, "config-only")
        self.assertFalse(dets["aider"].detected)

    def test_all_adapters_have_paths(self):
        for plat in ("linux", "darwin", "windows"):
            for ad in adapters(plat, Path("/home/test")):
                self.assertTrue(ad.instruction_file, (plat, ad.id))
                self.assertTrue(ad.project_file, (plat, ad.id))


class TestPlatformPaths(unittest.TestCase):
    def test_config_dirs_per_os(self):
        home = Path("/home/test")
        self.assertEqual(config_dir("linux", home, {}),
                         home / ".config" / "styleforge")
        self.assertEqual(config_dir("darwin", home, {}),
                         home / "Library" / "Application Support" / "StyleForge")
        self.assertEqual(config_dir("windows", home, {"APPDATA": "C:/Users/t/AppData/Roaming"}),
                         Path("C:/Users/t/AppData/Roaming") / "StyleForge")

    def test_explicit_empty_env_ignores_process_xdg(self):
        from unittest import mock

        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "/tmp/other-xdg"}, clear=False):
            self.assertEqual(config_dir("linux", Path("/home/test"), {}),
                             Path("/home/test/.config/styleforge"))

    def test_windows_binary_names(self):
        codex = next(a for a in adapters("windows", Path("/h")) if a.id == "codex")
        self.assertIn("codex.exe", codex.binary_names("windows"))
        self.assertIn("codex.cmd", codex.binary_names("windows"))


class TestMCP(FakeHome):
    def test_mcp_call_tools(self):
        profiles = mcp_call(self.eng, "list_profiles", {})
        self.assertEqual(len(profiles), 8)
        created = mcp_call(self.eng, "create_profile",
                           {"name": "Agent Made", "character": "Bold."})
        self.assertEqual(created["slug"], "agent-made")
        plan = mcp_call(self.eng, "apply_profile", {"slug": "agent-made"})
        self.assertTrue(plan["dry_run"])  # safe default
        status = mcp_call(self.eng, "status", {})
        self.assertTrue(any(r["harness"] == "codex" for r in status))

    def test_mcp_stdio_handshake(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, STYLEFORGE_HOME=str(self.home),
                   STYLEFORGE_CONFIG_DIR=str(self.home / ".config" / "styleforge"),
                   PYTHONPATH=str(root))
        msgs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "list_profiles", "arguments": {}}},
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "styleforge", "mcp"],
            input="\n".join(json.dumps(m) for m in msgs),
            capture_output=True, text=True, env=env, timeout=30)
        lines = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
        self.assertEqual(lines[0]["result"]["serverInfo"]["name"], "styleforge")
        tools = [t["name"] for t in lines[1]["result"]["tools"]]
        self.assertIn("create_profile", tools)
        self.assertIn("apply_profile", tools)
        payload = json.loads(lines[2]["result"]["content"][0]["text"])
        self.assertEqual(len(payload), 8)


class TestInitProject(FakeHome):
    def test_scaffold_no_overwrite(self):
        proj = self.home / "proj"
        r = self.eng.init_project(proj)
        self.assertEqual(len(r["created"]), 2)
        r2 = self.eng.init_project(proj)
        self.assertEqual(len(r2["skipped_existing"]), 2)


if __name__ == "__main__":
    unittest.main()
