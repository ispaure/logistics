"""Drive the real Qt Bases table, its command bridge and reader lifecycle."""

from pathlib import Path
import json
import os
from unittest.mock import Mock

from commonUtils.formats.markdown import parse_properties, split_frontmatter
from commonUtils.persistence.text import decode_bytes
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.core.library import NotesLibrary
from features.notes_library.subfeatures.obsidian_compat.bases.desktop.editor import BaseTableEditor
from services.documents.storage import DocumentResource

TEST_STAGE = TestStage.REGRESSION


class DesktopBaseTests(QtTestCase):
    def test_keyboard_edit_sort_and_conflict_retire_the_private_page(self):
        with self.temporary_directory() as folder:
            root = Path(folder)
            base = root / "Inventory.base"
            base.write_text("views:\n  - name: Inventory\n    type: table\n    order: [file.name, units]\n")
            notes = ("Beryl", "Quartz")
            for name, units in zip(notes, [2, 12]):
                (root / (name + ".md")).write_text(f"---\nunits: {units}\n---\nBody\n")
            owner = qt.QWidget()
            owner.library = NotesLibrary(LocalFiles(root))
            owner.open_note = Mock()
            index = Mock()
            index.changes.return_value = 0, set()

            def rows(*args, **kwargs):
                return [
                    dict(
                        owner.library.entry(p.name),
                        path=p.name,
                        properties=parse_properties(split_frontmatter(p.read_text())),
                    )
                    for p in root.glob("*.md")
                ]

            index.files.side_effect = rows
            owner.library.connection_index = index
            layout = qt.QVBoxLayout(owner)
            editor = BaseTableEditor(owner)
            layout.addWidget(editor)
            owner.setWindowTitle("Notes Library · Inventory")
            owner.resize(800, 450)
            owner.show()
            resource = DocumentResource(owner.library.provider, base.name, max_bytes=512 * 1024)
            editor.load(resource, decode_bytes(resource.read(), path=base), writable=True)
            page = editor.page

            def js(expression):
                result = []
                page.runJavaScript(expression, 0, result.append)
                self.wait_until(lambda: bool(result), timeout=8)
                return result[0]

            def eventually(expression):
                self.wait_until(lambda: bool(js(expression)), timeout=12, message=expression)

            try:
                eventually("document.querySelectorAll('tbody tr').length === 2")
                self.assertTrue(page.profile().isOffTheRecord())
                js("document.querySelectorAll('thead button')[1].click()")
                eventually("document.querySelectorAll('th')[1].getAttribute('aria-sort')==='ascending'")
                js("document.querySelectorAll('thead button')[1].click()")
                eventually("document.querySelector('tbody button').textContent==='Quartz'")
                js("document.querySelector('#sort').focus(); document.querySelector('#sort').click()")
                self.assertEqual(js("document.activeElement.id"), "title")
                self.assertEqual(js("document.querySelector('#fields select').value"), "DESC")
                js("document.querySelector('#cancel').click()")
                self.assertEqual(js("document.activeElement.id"), "sort")
                if output := os.environ.get("LOGISTICS_BASES_SCREENSHOT"):
                    corner = json.loads(
                        js(
                            "(()=>{const r=document.querySelectorAll('tbody tr')[1].cells[0].getBoundingClientRect();return JSON.stringify([r.left,r.top,r.width,r.height])})()"
                        )
                    )

                    def painted():
                        pixmap = editor.web.grab()
                        image = pixmap.toImage()
                        dpr = pixmap.devicePixelRatio()
                        left, top, width, height = corner
                        colors = {
                            image.pixel(int(x * dpr), int(y * dpr))
                            for x in range(int(left + 5), int(left + min(110, width - 5)))
                            for y in range(int(top + 4), int(top + height - 4))
                        }
                        return len(colors) > 8 and pixmap.save(output)

                    self.wait_until(painted, timeout=5, message="The Chromium table did not reach the screen.")
                js(
                    "const b=document.querySelector('tbody button'); b.focus(); b.dispatchEvent(new KeyboardEvent("
                    "'keydown',{key:'ArrowRight',bubbles:true})); document.activeElement.click()"
                )
                eventually("document.querySelector('dialog').open")
                js(
                    "const input=document.querySelector('dialog textarea'); input.value='27';"
                    "input.dispatchEvent(new Event('input',{bubbles:true}));"
                )
                self.wait_until(lambda: editor.dirty)
                self.assertTrue(editor.save())
                eventually("!document.querySelector('dialog').open")
                self.assertIn("units: 27", (root / "Quartz.md").read_text())
                js("document.querySelector('tbody button').click()")
                self.wait_until(lambda: owner.open_note.called)
                owner.open_note.assert_called_with("Quartz.md")
                js("document.querySelectorAll('tbody tr')[0].querySelectorAll('button')[1].click()")
                eventually("document.querySelector('dialog').open")
                (root / "Quartz.md").write_text("External")
                js(
                    "document.querySelector('dialog textarea').value='42';"
                    "document.querySelector('dialog textarea').dispatchEvent(new Event('input',{bubbles:true}));"
                    "document.getElementById('apply').click()"
                )
                eventually("document.getElementById('error').textContent.includes('changed')")
                self.assertTrue(editor.dirty)
                self.assertEqual((root / "Quartz.md").read_text(), "External")
            finally:
                editor.clear()
                self.wait_until(lambda: not editor.busy)
                owner.close()
                owner.library.close()
                self.assertTrue(resource.closed)
