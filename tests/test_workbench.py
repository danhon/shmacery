import json
import random
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import tracery
from tracery.modifiers import base_english

from tracery_workbench.compiler import GenerationError, load_config, load_grammar
from tracery_workbench.engine import Workbench
from tracery_workbench.server import ASSETS, compare_drafts, projects


def walk(node):
    yield node
    for child in node["children"]:
        yield from walk(child)


class WorkbenchTests(unittest.TestCase):
    def comparison_projects(self, directory, *, different_opening=False, mild_reply="44°F"):
        root = Path(directory)
        grammar = {"origin": "#exchange#\n#reading#",
                   "exchange": ["#clock#", "#clock#", "#farewell#"],
                   "clock": ["Is that the time?", "I'm late!"], "farewell": "Goodbye!", "reading": "28°F"}
        (root / "grammar.json").write_text(json.dumps(grammar))
        overlay = {"reading": mild_reply}
        if different_opening:
            overlay["clock"] = "Another minute already?"
        (root / "mild.json").write_text(json.dumps(overlay))
        shared = {"grammar_json": "grammar.json", "threaded": True, "comparison_group": "weather",
                  "focus_rule": "exchange"}
        config = root / "projects.json"
        config.write_text(json.dumps({"cold": shared, "mild": {**shared, "corpora": ["mild.json"]},
                                      "solo": {"grammar_json": "grammar.json"}}))
        return projects(config)

    def test_focused_comparison_matches_each_draft_and_keeps_auto_weighting(self):
        with TemporaryDirectory() as directory:
            benches = self.comparison_projects(directory)
        cold = benches["cold"]
        self.assertEqual(list(cold.formats), ["clock", "farewell"])
        self.assertEqual(cold.rules_for("auto")["exchange"], ["#clock#", "#clock#", "#farewell#"])
        for seed in (0, 16, 25):
            result = compare_drafts(benches, "mild", seed, "clock", False)
            self.assertEqual([row["project"] for row in result["drafts"]], ["cold", "mild"])
            for row in result["drafts"]:
                draft = benches[row["project"]].draft(seed, "clock")
                self.assertEqual(draft["format"], "clock")
                self.assertEqual(draft["parts"], [result["shared_opening"], *row["parts"]])
            self.assertEqual([row["parts"] for row in result["drafts"]], [["28°F"], ["44°F"]])
        with self.assertRaisesRegex(GenerationError, "comparison group"):
            compare_drafts(benches, "solo", 16, "auto", False)

    def test_comparison_preserves_differing_openings(self):
        with TemporaryDirectory() as directory:
            benches = self.comparison_projects(directory, different_opening=True)
        result = compare_drafts(benches, "cold", 21, "clock", False)
        self.assertIsNone(result["shared_opening"])
        for row in result["drafts"]:
            self.assertEqual(row["parts"], benches[row["project"]].draft(21, "clock")["parts"])

    def test_shared_opening_with_an_optional_empty_reply(self):
        with TemporaryDirectory() as directory:
            benches = self.comparison_projects(directory, mild_reply="")
        result = compare_drafts(benches, "cold", 21, "farewell", False)
        self.assertEqual(result["shared_opening"], "Goodbye!")
        self.assertEqual([row["parts"] for row in result["drafts"]], [["28°F"], []])

    def test_invalid_focus_rule_reports_project_and_rule(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "grammar.json").write_text('{"origin": ["I leave."]}')
            config = root / "projects.json"
            config.write_text('{"one": {"grammar_json": "grammar.json", "focus_rule": "origin"}}')
            with self.assertRaisesRegex(GenerationError, "origin.*one"):
                projects(config)

    def test_focus_classification_uses_the_selected_branch_even_if_a_family_appears_earlier(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            grammar = {"origin": "#clock check# #exchange#",
                       "exchange": ["#farewell#", "#clock check#"], "clock check": "Tick.", "farewell": "Bye."}
            (root / "grammar.json").write_text(json.dumps(grammar))
            config = root / "projects.json"
            config.write_text('{"one": {"grammar_json": "grammar.json", "focus_rule": "exchange"}}')
            bench = projects(config)["one"]
        self.assertEqual(bench.draft(1, "farewell")["format"], "farewell")
        self.assertEqual(bench.draft(1, "clock check")["text"], "Tick. Tick.")
        counts = {row["format"]: row["draws"] for row in bench.report(12, 50)["rows"]}
        self.assertGreater(counts["farewell"], 0)
        self.assertGreater(counts["clock check"], 0)

    def test_inline_json5_builds_lint_source_and_seeded_trace(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "example.json5"
            path.write_text(
                """{ origin: '#animal.a# at #place#', /* : { } */ 'animal': ['owl', 'fox'],
                     place: '#missing#', unused: ['this is [plain]'] }""",
                encoding="utf-8",
            )
            workbench = Workbench(load_grammar(path))
            draft = workbench.draft(8)
            self.assertEqual(draft, workbench.draft(8))
            self.assertIn("((missing))", draft["text"])
            self.assertEqual(draft["text"], draft["tree"]["output"])
            self.assertEqual(draft["parts"], [draft["text"]])
            self.assertEqual(workbench.source["place"]["file"], "example.json5")
            self.assertEqual(workbench.source["animal"]["choices"], ["owl", "fox"])
            self.assertTrue(any(item["rule"] == "place" and "missing" in item["detail"]
                                for item in workbench.lint()))

    def test_seeded_thread_matches_tracery_and_traces_shared_values(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "thread.json5"
            path.write_text(r"""{origin: '[visitor:#animal#]#first#\n#second#',
                first: '#visitor.capitalize# arrived.', second: 'We greeted the #visitor#.',
                animal: ['owl', 'fox']}""", encoding="utf-8")
            compiled = load_grammar(path, threaded=True)
        seed = 7
        state = random.getstate()
        draft = Workbench(compiled).draft(seed)
        self.assertEqual(random.getstate(), state)
        try:
            random.seed(seed)
            grammar = tracery.Grammar(compiled.rules)
            grammar.add_modifiers(base_english)
            expected = grammar.flatten("#origin#")
        finally:
            random.setstate(state)
        self.assertEqual(draft["parts"], expected.splitlines())
        self.assertEqual(draft["longest_part"], max(map(len, draft["parts"])))
        nodes = list(walk(draft["tree"]))
        binding, = [node for node in nodes if node["name"] == "visitor" and node["kind"] == "binding"]
        reads = [node for node in nodes if node["name"] == "visitor" and node["kind"] == "rule"]
        self.assertEqual(binding["children"][0]["name"], "animal")
        self.assertEqual([node["output"] for node in reads], [binding["output"].capitalize(), binding["output"]])

    def test_compiler_uses_last_corpus_and_shows_its_provenance(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "projects.json5").write_text(
                "{ example: {grammar_json:'base.json5', corpora:['first.json5', 'last.json5']} }",
                encoding="utf-8",
            )
            (root / "base.json5").write_text("{ origin: '#thing#', thing:['base'] }", encoding="utf-8")
            (root / "first.json5").write_text("{ thing: ['first corpus'] }", encoding="utf-8")
            (root / "last.json5").write_text("{ thing: ['second corpus'] }", encoding="utf-8")
            workbench = Workbench(load_config(root / "projects.json5", "example"))
            self.assertEqual(workbench.draft(8)["text"], "second corpus")
            self.assertEqual(workbench.source["thing"]["file"], "last.json5")
            self.assertEqual(workbench.source["origin"]["file"], "base.json5")

    def test_bundled_demo_loads_and_reports_reproducible_draws(self):
        demo = projects(ASSETS / "demo" / "projects.json5")["night-market"]
        self.assertEqual(demo.source["stall"]["file"], "places.json5")
        self.assertFalse(any(item["kind"] == "error" for item in demo.lint()))
        report = demo.report(42026, 24)
        self.assertEqual(report, demo.report(42026, 24))
        self.assertEqual(sum(row["draws"] for row in report["rows"]), 24)
        self.assertEqual(sum(row["fits"] for row in report["rows"]), report["fits"])
