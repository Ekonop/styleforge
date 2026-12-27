import tempfile
import unittest
from pathlib import Path

from styleforge.core import (Engine, block_text, toml_get_string, toml_remove_key,
                             toml_set_string)
from styleforge.desktop import request


class CodexNative(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.engine = Engine(plat="linux", home=self.home, env={
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        })
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        self.agents = self.codex / "AGENTS.md"
        self.config = self.codex / "config.toml"

    def test_select_writes_developer_instructions_and_migrates_agents_block(self):
        profile = self.engine.store.get("product-builder")
        self.agents.write_text("Keep me.\n" + block_text(profile), encoding="utf-8")
        self.config.write_text(
            '# user comment\nmodel = "gpt-6.2-sol"\n\n[mcp_servers.demo]\ncommand = "x"\n',
            encoding="utf-8")
        result = self.engine.apply("product-builder", ["codex"], select=True)
        self.assertEqual([row["action"] for row in result["results"]],
                         ["migrated-legacy", "configured"])
        self.assertEqual(self.agents.read_text(encoding="utf-8"), "Keep me.\n")
        config_text = self.config.read_text(encoding="utf-8")
        self.assertIn("# user comment", config_text)
        self.assertIn('model = "gpt-6.2-sol"', config_text)
        self.assertIn("[mcp_servers.demo]", config_text)
        value = toml_get_string(config_text, "developer_instructions")
        self.assertIn("styleforge:begin", value)
        self.assertIn("product-builder", value)
        row = next(row for row in self.engine.status() if row["harness"] == "codex")
        self.assertEqual(row["channel"], "Developer instructions")
        self.assertEqual(row["applied_profile"], "product-builder")
        self.assertFalse(row["drift"])
        self.assertTrue(row["developer_instructions"]["active"])

        again = self.engine.apply("product-builder", ["codex"], select=True)
        self.assertEqual([row["action"] for row in again["results"]], ["unchanged"])

        removed = self.engine.remove(["codex"])
        self.assertIn("developer-instructions-removed", [row["action"] for row in removed])
        final = self.config.read_text(encoding="utf-8")
        self.assertIsNone(toml_get_string(final, "developer_instructions"))
        self.assertIn('model = "gpt-6.2-sol"', final)
        self.assertIn("[mcp_servers.demo]", final)
        self.assertIn("# user comment", final)
        row = next(row for row in self.engine.status() if row["harness"] == "codex")
        self.assertIsNone(row["applied_profile"])

    def test_existing_developer_instructions_preserved_and_restored(self):
        self.config.write_text(
            'model = "gpt"\ndeveloper_instructions = "User dev rule."\n', encoding="utf-8")
        result = self.engine.apply("product-builder", ["codex"], select=True)
        self.assertEqual([row["action"] for row in result["results"]], ["configured"])
        value = toml_get_string(self.config.read_text(encoding="utf-8"),
                                "developer_instructions")
        self.assertIn("User dev rule.", value)
        self.assertIn("styleforge:begin", value)
        self.engine.remove(["codex"])
        self.assertEqual(toml_get_string(self.config.read_text(encoding="utf-8"),
                                         "developer_instructions"), "User dev rule.")

    def test_preview_is_tokenized_and_refuses_stale_config(self):
        self.config.write_text('model = "gpt"\n', encoding="utf-8")
        args = {"profile": "product-builder", "harnesses": ["codex"], "select": True}
        preview = request(self.engine, {"action": "preview", **args})
        codex_plan = next(row for row in preview["results"]
                          if row.get("kind") == "codex-developer-instructions")
        self.assertIn("developer_instructions", codex_plan["diff"])
        self.config.write_text('model = "gpt-7"\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            request(self.engine, {"action": "apply", "token": preview["token"], **args})
        preview = request(self.engine, {"action": "preview", **args})
        applied = request(self.engine, {"action": "apply", "token": preview["token"], **args})
        self.assertIn("configured", {row["action"] for row in applied["results"]})

    def test_undo_preserves_later_edits_to_developer_instructions(self):
        self.config.write_text('developer_instructions = "User dev rule."\n',
                               encoding="utf-8")
        self.engine.apply("product-builder", ["codex"], select=True)
        text = self.config.read_text(encoding="utf-8")
        value = toml_get_string(text, "developer_instructions") + "\nExtra rule."
        self.config.write_text(toml_set_string(text, "developer_instructions", value),
                               encoding="utf-8")
        results = self.engine.remove(["codex"])
        self.assertIn("developer-instructions-block-removed",
                      [row["action"] for row in results])
        final = toml_get_string(self.config.read_text(encoding="utf-8"),
                                "developer_instructions")
        self.assertNotIn("styleforge:begin", final)
        self.assertIn("User dev rule.", final)
        self.assertIn("Extra rule.", final)

    def test_invalid_toml_refused_without_writes(self):
        self.config.write_text("not valid = [", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not valid TOML"):
            self.engine.apply("product-builder", ["codex"], select=True)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "not valid = [")
        self.assertFalse(self.agents.exists())

    def test_apply_without_select_removes_native_block_and_uses_markdown(self):
        self.config.write_text('model = "gpt"\n', encoding="utf-8")
        self.engine.apply("product-builder", ["codex"], select=True)
        result = self.engine.apply("product-builder", ["codex"])
        actions = [row["action"] for row in result["results"]]
        self.assertIn("applied", actions)
        self.assertIn("unconfigured", actions)
        self.assertIsNone(toml_get_string(self.config.read_text(encoding="utf-8"),
                                          "developer_instructions"))
        self.assertIn("styleforge:begin", self.agents.read_text(encoding="utf-8"))

    def test_toml_helpers_preserve_tables_and_insert_before_first_table(self):
        text = '# note\nmodel = "gpt"\n\n[table]\nkey = 1\n'
        updated = toml_set_string(text, "developer_instructions", "hello\nworld")
        self.assertIn("# note", updated)
        self.assertIn("[table]", updated)
        self.assertEqual(toml_get_string(updated, "developer_instructions"),
                         "hello\nworld")
        self.assertEqual(toml_get_string(updated, "model"), "gpt")
        restored = toml_remove_key(updated, "developer_instructions")
        self.assertEqual(restored, '# note\nmodel = "gpt"\n\n[table]\nkey = 1\n')
