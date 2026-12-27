import tempfile
import unittest
from pathlib import Path

from styleforge.core import (OPENCODE_INSTRUCTION_ENTRY, Engine, block_profile_slug,
                             block_text, jsonc_get, jsonc_list_add, jsonc_list_get,
                             jsonc_set)
from styleforge.desktop import request


class OpenCodeNative(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.engine = Engine(plat="linux", home=self.home, env={
            "STYLEFORGE_CONFIG_DIR": str(self.home / "store"),
            "XDG_DATA_HOME": str(self.home / "data"),
        })
        self.cfg_dir = self.home / ".config" / "opencode"
        self.cfg_dir.mkdir(parents=True)
        self.config_path = self.cfg_dir / "opencode.jsonc"
        self.instruction_path = self.cfg_dir / "instructions" / "styleforge.md"

    def test_apply_registers_instruction_file_and_preserves_config(self):
        self.config_path.write_text(
            '{\n'
            '  // keep this comment\n'
            '  "$schema": "https://opencode.ai/config.json",\n'
            '  "instructions": [\n'
            '    "CONTRIBUTING.md"\n'
            '  ],\n'
            '  "theme": "dark"\n'
            '}\n', encoding="utf-8")
        result = self.engine.apply("product-builder", ["opencode"])
        actions = {row.get("kind", "instruction"): row["action"]
                   for row in result["results"]}
        self.assertEqual(actions, {"instruction": "applied",
                                   "opencode-instructions": "registered"})
        self.assertEqual(block_profile_slug(
            self.instruction_path.read_text(encoding="utf-8")), "product-builder")
        config_text = self.config_path.read_text(encoding="utf-8")
        self.assertIn("// keep this comment", config_text)
        self.assertEqual(jsonc_list_get(config_text, "instructions"),
                         ["CONTRIBUTING.md", OPENCODE_INSTRUCTION_ENTRY])
        self.assertEqual(jsonc_get(config_text, "theme"), "dark")
        row = next(row for row in self.engine.status() if row["harness"] == "opencode")
        self.assertEqual(row["channel"], "Instructions array")
        self.assertTrue(row["instructions_config"]["registered"])

        again = self.engine.apply("product-builder", ["opencode"])
        self.assertEqual({row["action"] for row in again["results"]}, {"unchanged"})

    def test_migrates_v2_agents_md_block(self):
        profile = self.engine.store.get("product-builder")
        legacy = self.cfg_dir / "AGENTS.md"
        original = "User rule.\n" + block_text(profile)
        legacy.write_text(original, encoding="utf-8")
        results = self.engine.apply("product-builder", ["opencode"])["results"]
        self.assertEqual([row["action"] for row in results],
                         ["applied", "migrated-legacy", "registered"])
        self.assertEqual(legacy.read_text(encoding="utf-8"), "User rule.\n")
        self.assertEqual(Path(results[1]["backup"]).read_text(encoding="utf-8"), original)
        self.assertIn("styleforge:begin",
                      self.instruction_path.read_text(encoding="utf-8"))

    def test_preview_shows_config_diff_and_refuses_stale_token(self):
        self.config_path.write_text('{\n  "theme": "dark"\n}\n', encoding="utf-8")
        args = {"profile": "product-builder", "harnesses": ["opencode"]}
        preview = request(self.engine, {"action": "preview", **args})
        config_plan = next(row for row in preview["results"]
                           if row.get("kind") == "opencode-instructions")
        self.assertTrue(config_plan["changed"])
        self.assertIn(OPENCODE_INSTRUCTION_ENTRY, config_plan["diff"])
        self.assertTrue(preview["warnings"] == [] or isinstance(preview["warnings"], list))

        self.config_path.write_text('{\n  "theme": "light"\n}\n', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "changed after preview"):
            request(self.engine, {"action": "apply", "token": preview["token"], **args})

        preview = request(self.engine, {"action": "preview", **args})
        applied = request(self.engine, {"action": "apply", "token": preview["token"], **args})
        self.assertIn("registered", {row["action"] for row in applied["results"]})

    def test_undo_removes_only_managed_entry_and_preserves_later_edits(self):
        self.config_path.write_text(
            '{\n  // user comment\n  "instructions": [\n    "CONTRIBUTING.md"\n  ]\n}\n',
            encoding="utf-8")
        self.engine.apply("product-builder", ["opencode"])
        edited = self.config_path.read_text(encoding="utf-8")
        edited = jsonc_list_add(edited, "instructions", "docs/rules.md")
        edited = jsonc_set(edited, "model", "custom")
        self.config_path.write_text(edited, encoding="utf-8")

        results = self.engine.remove(["opencode"])
        actions = [row["action"] for row in results]
        self.assertIn("removed-file", actions)
        self.assertIn("instructions-removed", actions)
        self.assertFalse(self.instruction_path.exists())
        final = self.config_path.read_text(encoding="utf-8")
        self.assertIn("// user comment", final)
        self.assertEqual(jsonc_list_get(final, "instructions"),
                         ["CONTRIBUTING.md", "docs/rules.md"])
        self.assertEqual(jsonc_get(final, "model"), "custom")

    def test_preexisting_managed_entry_is_kept_on_undo(self):
        self.config_path.write_text(
            '{\n  "instructions": ["' + OPENCODE_INSTRUCTION_ENTRY + '"]\n}\n',
            encoding="utf-8")
        applied = self.engine.apply("product-builder", ["opencode"])
        actions = {row.get("kind", "instruction"): row["action"]
                   for row in applied["results"]}
        self.assertEqual(actions["opencode-instructions"], "unchanged")
        removed = self.engine.remove(["opencode"])
        self.assertNotIn("instructions-removed", [row["action"] for row in removed])
        self.assertFalse(self.instruction_path.exists())
        self.assertEqual(jsonc_list_get(self.config_path.read_text(encoding="utf-8"),
                                       "instructions"), [OPENCODE_INSTRUCTION_ENTRY])

    def test_invalid_config_refused_before_writes(self):
        self.config_path.write_text("{ broken", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            self.engine.apply("product-builder", ["opencode"])
        self.assertEqual(self.config_path.read_text(encoding="utf-8"), "{ broken")
        self.assertFalse(self.instruction_path.exists())

    def test_json_config_fallback(self):
        json_path = self.cfg_dir / "opencode.json"
        json_path.write_text('{\n  "theme": "dark"\n}\n', encoding="utf-8")
        self.engine.apply("product-builder", ["opencode"])
        config_text = json_path.read_text(encoding="utf-8")
        self.assertEqual(jsonc_list_get(config_text, "instructions"),
                         [OPENCODE_INSTRUCTION_ENTRY])
        self.assertFalse(self.config_path.exists())

    def test_inline_instructions_array_add_and_remove(self):
        text = '{"instructions": ["a.md"], "theme": "dark"}'
        added = jsonc_list_add(text, "instructions", "b.md")
        self.assertEqual(jsonc_list_get(added, "instructions"), ["a.md", "b.md"])
        self.assertEqual(jsonc_get(added, "theme"), "dark")
