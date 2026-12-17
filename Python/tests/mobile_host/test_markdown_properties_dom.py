"""Mobile formatted-editor Properties panel in a real browser document."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
import os
os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', '--disable-gpu')
import unittest
from urllib.parse import parse_qs, urlsplit

from commonUtils.formats.markdown.property_editing import PropertyTypes
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.ui.native.markdown_properties import properties_html
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWebEngineWidgets import QWebEngineView
from tests.mobile_host.test_mobile_markdown_editing_dom import editor_runtime

NOTE = ('---\ntags:\n  - flight-simulator\n  - setup\nparent: "[[Aviation]]"\nInstalled: false\n'
        'release_date: 2022-08-19\n---\nBody paragraph.\n')
BRIDGE = 'logistics-editor://test/'


class BridgePage(QWebEnginePage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.requests = []

    def acceptNavigationRequest(self, url, kind, main_frame):
        if url.scheme() == 'logistics-editor':
            self.requests.append(parse_qs(urlsplit(url.toString()).query))
            return False
        return True


class MarkdownPropertiesDOMTests(QtTestCase):
    def load(self, text):
        runtime = editor_runtime()
        blocks = runtime['editor_blocks'](text, properties=properties_html(text, PropertyTypes(), editable=True))
        self.blocks = blocks
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.view = QWebEngineView()
        self.addCleanup(self.view.deleteLater)
        self.view.resize(480, 700)
        self.page = BridgePage(self.view)
        self.view.setPage(self.page)
        self.view.show()
        self.loaded = False
        self.page.loadFinished.connect(lambda ok: setattr(self, 'loaded', ok))
        self.page.setHtml(runtime['editor_html'](text, BRIDGE, blocks=blocks))
        self.wait_until(lambda: self.loaded, timeout=10)
        # QtWebEngine does not report custom-scheme navigations; record the
        # bridge calls themselves (native parsing is covered separately).
        self.evaluate('window.sent=[];window.markdownPropertyEdits=e=>sent.push(e);'
                      'window.markdownPropertyOpen=t=>sent.push({open:t});')

    def evaluate(self, script):
        result = []
        self.page.runJavaScript('(() => {' + script + '})()', lambda value: result.append(value))
        self.wait_until(lambda: bool(result), timeout=5)
        return result[0]

    def edits(self):
        return json.loads(self.evaluate('return JSON.stringify(sent.shift() ?? null)'))

    def test_panel_owns_frontmatter_block_and_sends_typed_edits(self):
        self.load(NOTE)
        self.assertTrue(self.blocks[0]['properties'])
        self.assertEqual(self.blocks[0]['source'], NOTE[:NOTE.index('Body')])
        rows = json.loads(self.evaluate(
            'return JSON.stringify([...document.querySelectorAll(".md-prop")].map(r => [r.dataset.name, r.dataset.kind]))'))
        self.assertEqual(rows, [['tags', 'tags'], ['parent', 'text'], ['Installed', 'checkbox'],
                                ['release_date', 'date']])
        self.evaluate('document.querySelector("[data-action=remove-item]").click()')
        self.assertEqual(self.edits(), [{'op': 'set', 'name': 'tags', 'kind': 'tags',
                                         'value': ['setup']}])
        self.evaluate('const box=document.querySelector(".md-prop-check");box.click();')
        self.assertEqual(self.edits(), [{'op': 'set', 'name': 'Installed', 'kind': 'checkbox', 'value': True}])
        self.evaluate('const add=document.querySelector(".md-prop-add");add.value="hub, main-page";'
                      'add.dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}));')
        self.assertEqual(self.edits()[0]['value'], ['flight-simulator', 'setup', 'hub', 'main-page'])
        self.evaluate('document.querySelector("[data-property-link]").click()')
        self.assertEqual(self.edits(), {'open': 'Aviation.md'})

    def test_dialog_renames_and_retypes_in_one_request(self):
        self.load(NOTE)
        self.evaluate('document.querySelectorAll("[data-action=menu]")[1].click()')
        self.assertTrue(self.evaluate('return document.getElementById("md-prop-dialog").open'))
        self.evaluate('document.getElementById("md-prop-name").value="up";'
                      'document.getElementById("md-prop-type").value="multitext";'
                      'document.getElementById("md-prop-save").click();')
        self.assertEqual(self.edits(), [{'op': 'rename', 'name': 'parent', 'to': 'up'},
                                        {'op': 'type', 'name': 'up', 'kind': 'multitext'}])
        self.evaluate('document.querySelector("[data-action=add]").click();'
                      'document.getElementById("md-prop-name").value="due";'
                      'document.getElementById("md-prop-type").value="date";'
                      'document.getElementById("md-prop-save").click();')
        self.assertEqual(self.edits(), [{'op': 'add', 'name': 'due', 'kind': 'date'}])

    def test_panel_input_never_enters_body_patches(self):
        self.load('Body only.\n')
        self.assertEqual(self.blocks[0], dict(source='', editable=False, html=self.blocks[0]['html'], properties=True))
        self.assertIn('Add property', self.blocks[0]['html'])
        self.evaluate("""const section=root.querySelector('section[contenteditable=true]');section.focus();
            const range=document.createRange();range.selectNodeContents(section);range.collapse(false);
            getSelection().removeAllRanges();getSelection().addRange(range);
            document.execCommand('insertText', false, ' more');""")
        changes = json.loads(self.evaluate('return JSON.stringify(window.markdownSnapshot())'))['changes']
        self.assertTrue(changes)
        self.assertNotIn(0, [index for index, _ in changes])
        self.evaluate('markdownProperties("<details class=\\"md-properties\\"><summary>Properties</summary>'
                      '<div class=\\"md-prop-rows\\"></div></details>", "Bad edit")')
        self.assertEqual(self.evaluate('return document.querySelector(".md-prop-error").textContent'), 'Bad edit')

    def test_a_large_yaml_value_keeps_the_next_row_visible(self):
        yaml = ''.join(f'  key{i}: value\n' for i in range(40))
        self.load('---\nconfig:\n' + yaml + 'other: true\n---\nBody\n')
        self.view.resize(330, 540)
        self.assertTrue(self.evaluate('''
            const value = document.querySelector('.md-prop-yaml');
            const next = document.querySelector('.md-prop[data-name="other"]');
            return value.scrollHeight > value.clientHeight && next.getBoundingClientRect().bottom < 300;
        '''))


if __name__ == '__main__':
    unittest.main()
