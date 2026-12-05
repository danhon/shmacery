import random
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import tracery
from tracery.modifiers import base_english

from tracery_workbench.compiler import load_config, load_grammar
from tracery_workbench.engine import Workbench
from tracery_workbench.server import ASSETS, projects


def walk(node):
    yield node
    for child in node["children"]:
        yield from walk(child)


class WorkbenchTests(unittest.TestCase):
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
