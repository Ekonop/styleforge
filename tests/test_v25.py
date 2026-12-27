import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from styleforge.core import Engine, block_text, jsonc_get
from styleforge.desktop import request

CLAUDE_SETTINGS = '{\n  // user comment\n  "theme": "dark",\n  "outputStyle": "Explanatory",\n  "model": "x"\n}\n'


class ClaudeNative(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.engine = Engine(plat="linux", home=self.home, env={
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        })
        self.claude_dir = self.home / ".claude"
        self.claude_dir.mkdir(parents=True)
        self.style_path = self.claude_dir / "output-styles" / "styleforge.md"
        self.settings_path = self.claude_dir / "settings.json"

    def test_apply_installs_output_style_without_touching_settings(self):
        self.settings_path.write_text('{\n  "theme": "dark"\n}\n', encoding="utf-8")
        result = self.engine.apply("product-builder", ["claude"])
        self.assertEqual([row["action"] for row in result["results"]], ["applied"])
        text = self.style_path.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\nname: StyleForge\n"))
        self.assertIn("keep-coding-instructions: true", text)
        self.assertIn("styleforge:begin", text)
        self.assertNotIn("outputStyle", self.settings_path.read_text(encoding="utf-8"))
        row = next(row for row in self.engine.status() if row["harness"] == "claude")
        self.assertEqual(row["channel"], "Output style")
        self.assertFalse(row["selector"]["selected"])

    def test_migrates_v2_claude_markdown_block(self):
        profile = self.engine.store.get("product-builder")
        legacy = self.claude_dir / "CLAUDE.md"
        original = "User rule.\n" + block_text(profile)
        legacy.write_text(original, encoding="utf-8")
        results = self.engine.apply("product-builder", ["claude"])["results"]
        self.assertEqual([row["action"] for row in results], ["applied", "migrated-legacy"])
        self.assertEqual(legacy.read_text(encoding="utf-8"), "User rule.\n")
        self.assertIn("styleforge:begin", self.style_path.read_text(encoding="utf-8"))
        self.assertEqual(Path(results[1]["backup"]).read_text(encoding="utf-8"), original)

    def test_selector_is_opt_in_with_preview_stale_check_and_undo(self):
        self.settings_path.write_text(CLAUDE_SETTINGS, encoding="utf-8")
        args = {"profile": "product-builder", "harnesses": ["claude"], "select": True}
        preview = request(self.engine, {"action": "preview", **args})
        selector = preview["results"][1]
        self.assertEqual(selector["kind"], "selector")
        self.assertTrue(selector["changed"])
        self.assertIn("StyleForge", selector["diff"])
        self.assertIn("Explanatory", selector["diff"])

        self.settings_path.write_text(
            CLAUDE_SETTINGS.replace('"dark"', '"light"'), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            request(self.engine, {"action": "apply", "token": preview["token"], **args})

        preview = request(self.engine, {"action": "preview", **args})
        result = request(self.engine, {"action": "apply", "token": preview["token"], **args})
        actions = {row.get("kind", "instruction"): row["action"] for row in result["results"]}
        self.assertEqual(actions, {"instruction": "applied", "selector": "selected"})
        settings_after = self.settings_path.read_text(encoding="utf-8")
        self.assertIn("// user comment", settings_after)
        self.assertEqual(jsonc_get(settings_after, "outputStyle"), "StyleForge")
        self.assertEqual(jsonc_get(settings_after, "theme"), "light")
        row = next(row for row in self.engine.status() if row["harness"] == "claude")
        self.assertTrue(row["selector"]["selected"])

        repeat = request(self.engine, {"action": "preview", **args})
        self.assertFalse(repeat["results"][1]["changed"])

        self.settings_path.write_text(
            settings_after.replace('"light"', '"solarized"'), encoding="utf-8")
        removed = self.engine.remove(["claude"])
        settings_final = self.settings_path.read_text(encoding="utf-8")
        self.assertEqual(jsonc_get(settings_final, "outputStyle"), "Explanatory")
        self.assertEqual(jsonc_get(settings_final, "theme"), "solarized")
        self.assertIn("// user comment", settings_final)
        self.assertFalse(self.style_path.exists())
        self.assertIn("selector-restored", [row["action"] for row in removed])

    def test_undo_removes_added_selector_and_keeps_later_settings(self):
        self.settings_path.write_text('{\n  "theme": "dark"\n}\n', encoding="utf-8")
        self.engine.apply("product-builder", ["claude"], select=True)
        edited = self.settings_path.read_text(encoding="utf-8").replace('"dark"', '"light"')
        self.settings_path.write_text(edited, encoding="utf-8")
        results = self.engine.remove(["claude"])
        final = self.settings_path.read_text(encoding="utf-8")
        self.assertIsNone(jsonc_get(final, "outputStyle"))
        self.assertEqual(jsonc_get(final, "theme"), "light")
        self.assertIn("selector-removed", [row["action"] for row in results])
        self.assertFalse(self.style_path.exists())

    def test_undo_keeps_selector_if_user_changed_it(self):
        self.settings_path.write_text('{\n  "outputStyle": "Explanatory"\n}\n', encoding="utf-8")
        self.engine.apply("product-builder", ["claude"], select=True)
        changed = self.settings_path.read_text(encoding="utf-8").replace("StyleForge", "Concise")
        self.settings_path.write_text(changed, encoding="utf-8")
        results = self.engine.remove(["claude"])
        self.assertEqual(jsonc_get(self.settings_path.read_text(encoding="utf-8"), "outputStyle"),
                         "Concise")
        self.assertIn("selector-kept", [row["action"] for row in results])
        self.assertFalse(self.style_path.exists())

    def test_invalid_settings_are_refused_without_writes(self):
        self.settings_path.write_text("{ not json", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            self.engine.apply("product-builder", ["claude"], select=True)
        self.assertEqual(self.settings_path.read_text(encoding="utf-8"), "{ not json")
        self.assertFalse(self.style_path.exists())

    def test_selector_only_reapplies_keep_first_previous_value(self):
        self.settings_path.write_text('{\n  "outputStyle": "Explanatory"\n}\n', encoding="utf-8")
        self.engine.apply("product-builder", ["claude"], select=True)
        apply_again = self.engine.apply("concise-executor", ["claude"], select=True)
        self.assertIn("unchanged", [row["action"] for row in apply_again["results"]
                                    if row.get("kind") == "selector"])
        self.engine.remove(["claude"])
        self.assertEqual(jsonc_get(self.settings_path.read_text(encoding="utf-8"), "outputStyle"),
                         "Explanatory")


class CliSelect(unittest.TestCase):
    def test_cli_apply_select_flag(self):
        from styleforge.cli import main

        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / ".claude").mkdir()
            env = {"STYLEFORGE_HOME": str(home),
                   "STYLEFORGE_CONFIG_DIR": str(home / "store"),
                   "XDG_DATA_HOME": str(home / "data")}
            with mock.patch.dict(os.environ, env, clear=False):
                with contextlib.redirect_stdout(io.StringIO()):
                    code = main(["apply", "product-builder", "--harness", "claude",
                                 "--select", "--yes"])
            self.assertEqual(code, 0)
            style = home / ".claude" / "output-styles" / "styleforge.md"
            self.assertTrue(style.exists())
            settings = (home / ".claude" / "settings.json").read_text(encoding="utf-8")
            self.assertEqual(json.loads(settings)["outputStyle"], "StyleForge")
