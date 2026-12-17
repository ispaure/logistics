"""Notebook keyboard shortcuts shared by the desktop and mobile pages."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import unittest

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase

TEST_STAGE = TestStage.REGRESSION
ASSETS = Path(__file__).resolve().parents[4] / 'features' / 'notebooks' / 'ink' / 'assets'


class NotebookKeysPageTests(unittest.TestCase):
    def test_both_presentations_load_the_shared_shortcuts_once(self):
        from features.notebooks.ink.web_canvas import editor_html
        state = {'name': 'Fixture', 'page_id': 'p', 'width': 1404, 'height': 1872}
        keys = (ASSETS / 'keys.js').read_text()
        for presentation in (dict(desktop=True), dict(mobile=True)):
            html = editor_html(state, 'logistics-notebook://fixture/', paper_preview=False, **presentation)
            self.assertEqual(html.count(keys), 1)
        # Desktop keeps only its tool letters; save/undo/redo/zoom live in keys.js.
        desktop = (ASSETS / 'desktop.js').read_text()
        self.assertNotIn("['s', 'z', 'y']", desktop)
        self.assertNotIn("setZoom('page')", desktop)
        sources = json.loads((ASSETS.parents[1] / 'mobile_sources.json').read_text())
        self.assertIn('assets/keys.js', json.dumps(sources))


class NotebookKeysScriptTests(QtTestCase):
    def setUp(self):
        from PySide6.QtWebEngineWidgets import QWebEngineView
        from services.documents.keymap import web_keys

        self.web = QWebEngineView()
        self.web.show()
        loaded = []
        self.web.loadFinished.connect(loaded.append)
        self.web.setHtml("""<!DOCTYPE html><html><body><input id="field">
            <button id="undo"></button><button id="redo" disabled></button><script>
            let active = null;
            const $ = id => document.getElementById(id), sent = [], zooms = [];
            function send(action) { sent.push(action.op) }
            function setZoom(value) { zooms.push(value) }
            const pageZoom = {zoomIn() { zooms.push('in') }, zoomOut() { zooms.push('out') }};
            function key(init, target = document.body) {
                const event = new KeyboardEvent('keydown', {bubbles: true, cancelable: true, ...init});
                target.dispatchEvent(event);
                return event.defaultPrevented;
            }
            </script><script>""" + web_keys('features.notebooks.ink') + (ASSETS / 'keys.js').read_text()
            + "</script></body></html>")
        self.wait_until(lambda: bool(loaded), timeout=15)
        self.addCleanup(self.web.close)

    def evaluate(self, script):
        # Arrays cross the bridge as JSON text.
        values = []
        self.web.page().runJavaScript('JSON.stringify(eval(' + json.dumps(script) + '))', 0, values.append)
        self.wait_until(lambda: bool(values))
        return json.loads(values[0])

    def test_mobile_page_routes_save_through_native_actions_and_history_through_the_queue(self):
        self.evaluate("var native = []; window.notebookNativeAction = name => native.push(name); 0")
        self.assertTrue(self.evaluate("key({key: 's', metaKey: true})"))
        self.assertTrue(self.evaluate("key({key: 'S', ctrlKey: true, shiftKey: true})"))
        self.assertEqual(self.evaluate("native"), ['save', 'save-as'])
        self.evaluate("key({key: 'z', metaKey: true}); key({key: 'z', metaKey: true, shiftKey: true}); 0")
        # Redo is unavailable (its button is disabled), so only undo reaches the queue.
        self.assertEqual(self.evaluate("sent"), ['undo'])
        self.evaluate("$('redo').disabled = false; key({key: 'y', ctrlKey: true}); 0")
        self.assertEqual(self.evaluate("sent"), ['undo', 'redo'])
        # A stroke in progress is never interrupted.
        self.evaluate("active = 1; key({key: 'z', ctrlKey: true}); active = null; 0")
        self.assertEqual(self.evaluate("sent"), ['undo', 'redo'])

    def test_zoom_keys_text_fields_and_plain_letters(self):
        self.evaluate("key({key: '=', metaKey: true}); key({key: '-', ctrlKey: true}); key({key: '0', metaKey: true}); 0")
        self.assertEqual(self.evaluate("zooms"), ['in', 'out', 'page'])
        # Text fields keep their own undo, but Save still works from them.
        self.assertFalse(self.evaluate("key({key: 'z', metaKey: true}, $('field'))"))
        self.assertTrue(self.evaluate("key({key: 's', metaKey: true}, $('field'))"))
        self.assertFalse(self.evaluate("key({key: 'z'}) || key({key: 'z', metaKey: true, altKey: true})"))
        self.assertEqual(self.evaluate("sent"), ['save'])

    def test_desktop_page_routes_every_command_through_notebook_command(self):
        self.evaluate("var commands = []; window.notebookCommand = action => commands.push(action.op); 0")
        self.evaluate("key({key: 's', ctrlKey: true}); key({key: 'z', ctrlKey: true}); "
                      "key({key: 'Z', ctrlKey: true, shiftKey: true}); 0")
        self.assertEqual(self.evaluate("commands"), ['save', 'undo', 'redo'])
        self.assertEqual(self.evaluate("sent"), [])


if __name__ == "__main__":
    unittest.main()
