"""Base query compatibility, preservation and revision-bound writes."""

from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from commonUtils.formats.markdown import parse_properties, split_frontmatter
from commonUtils.persistence.text import decode_bytes
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.subfeatures.obsidian_compat.bases.config import change, configuration, dump_yaml, load_yaml
from features.notes_library.subfeatures.obsidian_compat.bases.expression import Evaluation, ExpressionError, compile_expression
from features.notes_library.subfeatures.obsidian_compat.bases.query import BaseSession, NEW_BASE, Projection, base_card
from features.notes_library.core.library import NotesLibrary
from services.documents.storage import DocumentResource

TEST_STAGE = TestStage.REGRESSION

SOURCE = """# Preserve the comment
plugin-options: {color: teal, switch: yes}
filters:
  and:
    - file.ext == "md"
    - not:
        - state == "Hidden"
        - state == "Retired"
formulas:
  amount: 'if(units, units * 2, 0)'
properties:
  note.state: {displayName: Stage}
views:
  - type: table
    name: Work
    vendor: {track: stable}
    filters:
      and:
        - file.inFolder("Work")
        - file.path.startsWith(this.file.folder + "/")
        - 'aliases.containsAny("Quartz", link("Quartz"))'
    order: [file.name, state, formula.amount]
    sort:
      - {property: state, direction: ASC, vendor: stable}
      - {property: units, direction: DESC}
    columnSize: {note.state: 210}
  - type: cards
    name: All
    order: [file.name]
  - type: map
    name: Places
    longitudeProperty: untouched
"""


class BaseTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        (self.root / "Work").mkdir()
        (self.root / "Work/Inventory.base").write_bytes(b"\xef\xbb\xbf" + SOURCE.replace("\n", "\r\n").encode())
        for name, units, state in [
            ("C", 12, "Active"),
            ("B", 2, "Active"),
            ("A", 1, "Waiting"),
            ("D", 5, "Hidden"),
        ]:
            text = (
                "---\nstate: "
                + state
                + " # keep\nunits: "
                + str(units)
                + '\naliases:\n  - "[[Quartz]]"\nextra:\n  nested: yes\n---\nBody\n'
            )
            (self.root / ("Work/" + name + ".md")).write_bytes(text.replace("\n", "\r\n").encode())
        self.lib = NotesLibrary(LocalFiles(self.root))
        self.addCleanup(self.lib.close)
        self.catalog = Mock()
        self.catalog.changes.return_value = 0, set()
        self.catalog.files.side_effect = self.files
        self.lib.connection_index = self.catalog
        self.resource = self.enterContext(
            DocumentResource(self.lib.provider, "Work/Inventory.base", max_bytes=512 * 1024)
        )
        self.snap = decode_bytes(self.resource.read(), path=self.root / self.resource.path)
        self.session = BaseSession(self.lib, self.resource, self.snap, visible=lambda p, **kw: True)

    def files(self, library, *, visible, cancelled):
        result = []
        for path in self.root.rglob("*"):
            if not path.is_file():
                continue
            key = path.relative_to(self.root).as_posix()
            if visible(key, directory=False):
                props = parse_properties(split_frontmatter(path.read_text())) if key.endswith(".md") else {}
                result.append(dict(library.entry(key), path=key, properties=props))
        return result

    def test_both_scopes_multisort_bracket_links_formulas_width_and_cache(self):
        m = self.session.model()
        self.assertEqual([r["name"] for r in m["rows"]], ["C.md", "B.md", "A.md"])
        self.assertEqual([(c["label"], c["width"]) for c in m["columns"]][1], ("Stage", 210))
        self.assertEqual(m["rows"][0]["cells"][2], {"text": "24", "edit": False})
        self.assertTrue(m["rows"][0]["cells"][1]["edit"])
        self.assertEqual(self.session.command("view", {"index": 1})["total"], 3)
        self.assertEqual(self.catalog.files.call_count, 1)
        alternate = self.session.command("view", {"index": 2})
        self.assertIn("as a table", alternate["notice"])
        self.assertEqual((self.root / self.resource.path).read_bytes(), self.snap.original)

    def test_configuration_edit_preserves_comments_unknown_fields_and_bytes(self):
        model = self.session.command("sort", {"sort": [{"property": "state", "direction": "DESC"}]})
        self.assertEqual(model["rows"][0]["name"], "A.md")
        self.session.command("columns", {"columns": ["formula.amount", "file.name"]})
        self.session.command("filters", {"view": "and:\n  - units > 1"})
        self.session.command("new_view", {"name": "Queue"})
        self.assertEqual(self.session.index, 3)
        self.session.command("rename_view", {"name": "Waiting"})
        data = (self.root / self.resource.path).read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))
        self.assertIn("# Preserve the comment", self.session.snapshot.text)
        doc = configuration(self.session.snapshot.text)
        self.assertEqual(doc["plugin-options"], {"color": "teal", "switch": "yes"})
        self.assertEqual(doc["views"][0]["sort"][0]["vendor"], "stable")
        self.assertEqual(doc["views"][2]["longitudeProperty"], "untouched")
        self.assertIn("formulas", doc)

    def test_cell_edit_changes_only_one_field_then_rejects_a_stale_row(self):
        self.session.model()
        path = self.root / "Work/C.md"
        before = path.read_bytes()
        edited = self.session.command(
            "property", {"row": 0, "column": "state", "value": "Done", "valueType": "text"}
        )
        self.assertEqual(path.read_bytes(), before.replace(b"state: Active", b'state: Done'))
        self.catalog.invalidate.assert_called_with("Work/C.md")
        row = next(r for r in edited["rows"] if r["name"] == "C.md")
        path.write_text("External edit")
        with self.assertRaisesRegex(ValueError, "changed"):
            self.session.command("property", dict(row=row["id"], column="state", value="A", valueType="text"))
        self.assertEqual(path.read_text(), "External edit")

    def test_filter_form_preserves_an_existing_group_and_scopes_a_typed_condition(self):
        model = self.session.command(
            "filters",
            {
                "condition": {
                    "scope": "view",
                    "property": "units",
                    "operator": ">",
                    "value": "2",
                    "numeric": True,
                }
            },
        )
        self.assertEqual([r["name"] for r in model["rows"]], ["C.md"])
        self.assertEqual(self.session.command("view", {"index": 1})["total"], 3)
        model = self.session.command(
            "filters",
            {"condition": {"scope": "global", "property": "state", "operator": "==", "value": "Waiting"}},
        )
        self.assertEqual(model["total"], 1)
        self.assertEqual(self.session.command("view", {"index": 0})["total"], 0)

    def test_source_save_conflict_and_read_only_calculated_property(self):
        self.session.model()
        with self.assertRaisesRegex(ValueError, "Markdown note properties"):
            self.session.command("property", dict(row=0, column="formula.amount", value="99"))
        path = self.root / self.resource.path
        path.write_bytes(NEW_BASE)
        with self.assertRaises((OSError, ValueError)):
            self.session.command("source", dict(source=SOURCE))
        self.assertEqual(path.read_bytes(), NEW_BASE)
        self.assertEqual(self.session.command("refresh", {})["views"], ["Table"])

    def test_visible_parent_is_rechecked_before_acting_on_a_cached_row(self):
        self.session.model()
        self.session.visible = lambda path, **kwargs: path != "Work"
        before = (self.root / "Work/C.md").read_bytes()
        with self.assertRaisesRegex(ValueError, "no longer visible"):
            self.session.command("property", {"row": 0, "column": "state", "value": "Closed"})
        self.assertEqual((self.root / "Work/C.md").read_bytes(), before)

    def test_canvas_embedding_context_named_view_and_visibility(self):
        args = dict(visible=lambda p, **kw: not p.endswith("C.md"), cancelled=lambda: False)
        card = base_card(
            self.lib, self.resource.path, context_path="Work/Board.canvas", view_name="Work", **args
        )
        self.assertEqual((card["total"], len(card["columns"])), (2, 3))
        elsewhere = base_card(self.lib, self.resource.path, context_path="Other/Board.canvas", **args)
        self.assertEqual(elsewhere["total"], 0)
        self.assertTrue(
            base_card(self.lib, self.resource.path, context_path="Work/B.canvas", view_name="Unknown", **args)[
                "diagnostic"
            ]
        )

    def test_shared_dispatch_and_canvas_read_the_real_index_and_note_revisions(self):
        from features.notes_library.canvas.surface import preview_card
        from features.notes_library.links.connection_index import ConnectionIndex
        from features.notes_library.core.preparation import prepare_document

        self.lib.connection_index = ConnectionIndex()
        board = self.lib.create("Board", parent="Work", extension="canvas")
        prepared = prepare_document(self.lib, self.resource.path)
        self.addCleanup(prepared.close)
        self.assertEqual(prepared.kind, "base")
        visible = lambda path, **kwargs: True
        session = BaseSession(self.lib, prepared.resource, prepared.snapshot, visible=visible)
        model = session.model()
        self.assertEqual([r["name"] for r in model["rows"]], ["C.md", "B.md", "A.md"])
        session.command("property", {"row": 0, "column": "state", "valueType": "text", "value": "Hidden"})
        card = preview_card(self.lib, board, "Work/Inventory.base", "#Work", visible=visible, cancelled=lambda: False)
        self.assertIn("2 files", card["text"])
        self.assertIn("Waiting", card["text"])
        self.assertNotIn("Hidden", card["text"])

    def test_configuration_saves_restat_the_base_and_reuse_detached_note_metadata(self):
        from features.notes_library.links.connection_index import ConnectionIndex

        index = self.lib.connection_index = ConnectionIndex()
        with patch.object(index, "files", wraps=index.files) as inventory:
            self.session.model()
            source = 'views:\n  - type: table\n    filters: file.ext == "base"\n    order: [file.size]\n'
            model = self.session.command("source", {"source": source})
            expected_size = len((self.root / self.resource.path).read_bytes())
            self.assertEqual(model["rows"][0]["cells"][0]["text"], str(expected_size))
            self.assertEqual(inventory.call_count, 1)
            index.invalidate("Work/A.md")
            self.session.model()
            self.assertEqual(inventory.call_count, 2)

    def test_dates_compare_by_instant_and_invalid_formula_names_have_a_diagnostic(self):
        now = datetime.fromisoformat("2026-04-20T16:00:00+00:00")
        row = Evaluation({"due": now, "fields": ["due"]}, {}, {}, {}, now, [100])
        self.assertTrue(row.evaluate(compile_expression('due < date("2026-04-20T13:00:00-04:00")')))
        self.assertTrue(row.evaluate(compile_expression('date(due) == now()')))
        self.assertTrue(row.evaluate(compile_expression('date("2026-04-19") < now()')))
        with self.assertRaisesRegex(ExpressionError, "duration arithmetic"):
            row.evaluate(compile_expression('now() + "1 day"'))
        with self.assertRaisesRegex(ExpressionError, "formula name"):
            row.evaluate(compile_expression('formula[fields]'))

    def test_invalid_display_settings_still_expose_the_source_for_repair(self):
        source = "properties: [wrong]\nviews: [{name: Repairs, type: table}]\n"
        model = self.session.command("source", {"source": source})
        self.assertIn("YAML mapping", model["error"])
        self.assertEqual(model["source"], self.session.snapshot.text)
        self.assertEqual(model["views"], ["Repairs"])
        self.assertFalse(self.session.command("source", {"source": SOURCE})["error"])

    def test_manual_group_order_empty_groups_limit_unknown_and_bounded_filters(self):
        doc = configuration(SOURCE)
        view = doc["views"][0]
        view.update(
            groupBy={"property": "state", "direction": "DESC"}, groupOrder=["Waiting", "Active"], limit=2
        )
        rows = self.files(self.lib, visible=lambda *a, **kw: True, cancelled=lambda: False)
        projection = Projection(doc, view, rows, "", self.resource.path, lambda: False)
        self.assertEqual([r.group for r in projection.rows], ["Waiting", "Active"])
        view["groupOrder"] = []
        self.assertFalse(Projection(doc, view, rows, "", self.resource.path, lambda: False).rows)
        view["filters"] = "unavailablePlugin()"
        self.session.configure(dump_yaml(doc))
        self.assertIn("unsupported", self.session.model()["error"])
        self.assertEqual(self.session.model()["total"], 0)
        with self.assertRaises(ValueError):
            load_yaml("views: " + "[" * 120 + "0" + "]" * 120)
        with self.assertRaises(ValueError):
            load_yaml("x: &other [1, 2]\ny: *other")
        with self.assertRaises(ValueError):
            change(SOURCE, 0, "filters", {"global": "and: [unavailablePlugin()]"})

    def test_expression_limits_and_circular_formulas(self):
        formulas = {k: compile_expression(v) for k, v in {"x": "formula.y", "y": "formula.x"}.items()}
        row = Evaluation({"hyphen-name": "ok"}, {}, {}, formulas, datetime.now(), [100])
        self.assertTrue(row.evaluate(compile_expression('note["hyphen-name"] == "ok" && !missing')))
        self.assertEqual(row.evaluate(compile_expression('if(true, "yes", formula.x)')), "yes")
        with self.assertRaisesRegex(ExpressionError, "Circular"):
            row.formula("x")
        for value in ["(" * 60 + "x" + ")" * 60, "x+" * 300 + "x", 'file.somePlugin("x")']:
            with self.subTest(value=value[:10]), self.assertRaises(ExpressionError):
                compile_expression(value)
        row.budget = [1]
        with self.assertRaisesRegex(ExpressionError, "limit"):
            row.evaluate(compile_expression("1+2"))


if __name__ == "__main__":
    unittest.main()
