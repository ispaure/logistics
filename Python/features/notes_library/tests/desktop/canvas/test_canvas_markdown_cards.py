"""Markdown cards on a canvas edit in the shared live Markdown view."""

import json

from PySide6.QtWebEngineCore import QWebEnginePage

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.canvas.surface import canvas_html

TEST_STAGE = TestStage.REGRESSION

TEXT = "# Title\nSome **bold** and `code`\n- item"
CARDS = [dict(id="t", type="text", text=TEXT, x=0, y=0, width=300, height=200),
         dict(id="h", type="heading", text="Plain heading", x=400, y=0, width=300, height=80),
         dict(id="n", type="file", file="notes/a.md", source="board", x=0, y=300, width=300, height=200)]


class MarkdownCardTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        # A page without a view: nothing is shown on screen.
        self.page = QWebEnginePage()
        self.addCleanup(self.page.deleteLater)
        loaded = []
        self.page.loadFinished.connect(loaded.append)
        self.page.setHtml(canvas_html(":root{--window:#ffffff;--text:#111111;--surface:#f4f4f4;"
                                      "--control_border:#999999;--border:#dddddd;--accent:#2a6fd6}"))
        self.wait_until(lambda: bool(loaded), timeout=10, message="Canvas page loads")
        self.js("board.send = function (request) { this.requests.push(request); }; 1")
        self.js("document.querySelector('canvas').style.cssText = 'width:800px;height:600px';"
                f"board.start({json.dumps(dict(nodes=CARDS, edges=[]))}, true, 'test', false, {{}});"
                "board.notes.set('notes/a.md', '## Note\\n```py\\nx = 1\\n```\\nafter');"
                "board.camera = {x: 0, y: 0, z: 1}; 1")

    def js(self, expression):
        result = []
        self.page.runJavaScript(expression, 0, result.append)
        self.wait_until(lambda: bool(result), timeout=5, message="Canvas JS completes")
        return result[0]

    def edit(self, key):
        self.js(f"editInPlace(board.model.nodes.get('{key}')); 1")
        return self.js("inPlace.box.firstElementChild.className")

    def caret(self, first, last=None):
        """Place the selection at source offsets and report the markers shown."""
        last = first if last is None else last
        return json.loads(self.js(f"""(() => {{
            const root = inPlace.box.firstElementChild, at = offset => {{
                for (const line of root.children) {{
                    const walker = document.createTreeWalker(line, NodeFilter.SHOW_TEXT);
                    while (walker.nextNode()) {{
                        if (offset <= walker.currentNode.length) return [walker.currentNode, offset];
                        offset -= walker.currentNode.length;
                    }}
                    if (offset === 0) return [line, 0];
                    offset--;
                }}
            }};
            const range = document.createRange(); range.setStart(...at({first})); range.setEnd(...at({last}));
            getSelection().removeAllRanges(); getSelection().addRange(range);
            document.dispatchEvent(new Event('selectionchange'));
            return JSON.stringify([...root.querySelectorAll('.on')].map(e => e.textContent));
        }})()"""))

    def value(self):
        return self.js("inPlace.input.value")

    def test_text_card_is_styled_and_shows_markers_where_the_caret_is(self):
        self.assertEqual(self.edit("t"), "live-input")
        self.assertEqual(self.value(), TEXT)
        self.assertEqual(self.js("inPlace.box.querySelector('[data-heading]').dataset.heading"), "1")
        self.assertEqual(self.js("inPlace.box.querySelector('.live-bold').textContent"), "bold")
        self.assertEqual(self.js("inPlace.box.querySelector('.live-code').textContent"), "code")
        # Focused at the end: only the list item's marker shows.
        self.assertEqual(self.caret(len(TEXT)), ["-"])
        self.assertEqual(self.caret(3), ["# "])
        bold = TEXT.index("bold")
        self.assertEqual(self.caret(bold), ["**", "**"])
        code = TEXT.index("code")
        self.assertEqual(self.caret(code, code + 2), ["`", "`"])
        # Hidden markers take no room; shown ones keep the text's size.
        self.assertEqual(self.js("getComputedStyle(inPlace.box.querySelector('.live-marker:not(.on)')).fontSize"), "0px")

    def test_typing_styles_live_and_saves_plain_source(self):
        self.edit("t")
        self.caret(len(TEXT))
        self.js("document.execCommand('insertText', false, ' *new*'); 1")
        self.assertEqual(self.value(), TEXT + " *new*")
        self.assertEqual(self.js("inPlace.box.querySelector('.live-italic').textContent"), "new")
        # Enter adds a line of source; the caret follows it.
        self.js("document.execCommand('insertParagraph'); document.execCommand('insertText', false, '## Next'); 1")
        self.assertEqual(self.value(), TEXT + " *new*\n## Next")
        self.assertEqual(self.js("inPlace.box.querySelector('.ln:last-child').dataset.heading"), "2")
        # A marker typed over a selection wraps it.
        start = len(TEXT + " *new*\n## ")
        self.caret(start, start + 4)
        # (Keyboards send beforeinput; execCommand does not.)
        self.js("inPlace.box.firstElementChild.dispatchEvent(new InputEvent('beforeinput', "
                "{inputType: 'insertText', data: '_', bubbles: true, cancelable: true})); 1")
        self.assertEqual(self.value(), TEXT + " *new*\n## _Next_")
        # The editor keeps its own undo history.
        undo = ("inPlace.box.firstElementChild.dispatchEvent(new KeyboardEvent('keydown', "
                "{key: 'z', ctrlKey: true, bubbles: true, cancelable: true})); 1")
        self.js(undo)
        self.assertEqual(self.value(), TEXT + " *new*\n## Next")
        self.js("closeInPlace(); 1")
        self.assertEqual(self.js("board.model.nodes.get('t').text"), TEXT + " *new*\n## Next")

    def test_notes_show_code_blocks_and_headings_stay_plain(self):
        self.assertEqual(self.edit("n"), "live-input")
        self.assertEqual(self.js("inPlace.box.querySelectorAll('.live-pre').length"), 3)
        self.assertEqual(self.caret(0), ["## "])
        # The fences show while the caret is anywhere in the block.
        inside = len("## Note\n```py\nx")
        self.assertEqual(self.caret(inside), ["```py", "```"])
        self.js("closeInPlace(); 1")
        # Heading cards keep their one-line text box.
        self.assertEqual(self.edit("h"), "")
        self.assertEqual(self.js("inPlace.box.firstElementChild.tagName"), "TEXTAREA")

    def test_typing_reuses_untouched_lines_and_updates_the_caret_offsets(self):
        self.edit("t")
        self.caret(3)
        self.js("window.priorLines = [...inPlace.input.element.children];"
                "document.execCommand('insertText', false, 'new'); 1")
        self.assertEqual(self.value(), TEXT[:3] + "new" + TEXT[3:])
        self.assertIs(self.js("priorLines.every((line, i) => line === inPlace.input.element.children[i])"), True)
        self.assertEqual(self.caret(TEXT.index("bold") + 3), ["**", "**"])
        self.js("document.execCommand('insertText', false, 'strong '); 1")
        self.assertEqual(self.js("document.querySelector('.live-bold').textContent"), "strong bold")

    def test_long_frontmatter_values_scroll_on_one_line_without_styling_yaml(self):
        note = "---\nvalue: " + "'**a** " * 120 + "'\nother: true\n...\n# Body"
        self.js(f"board.notes.set('notes/a.md', {json.dumps(note)}); 1")
        self.edit("n")
        self.assertIs(self.js("""(() => {
            const [open, value, other] = inPlace.input.element.children;
            return value.scrollWidth > value.clientWidth && value.offsetHeight < 2 * other.offsetHeight
                && open.classList.contains('live-yaml') && !value.querySelector('.live-bold');
        })()"""), True)
        self.assertEqual(self.value(), note)
        self.caret(note.index('value:') + len('value:'))
        self.js("document.execCommand('insertText', false, ' extra'); 1")
        self.assertEqual(self.value(), note.replace('value:', 'value: extra'))

    def test_menu_commands_and_typing_share_one_undo_history(self):
        self.edit("t")
        self.caret(len(TEXT))
        # Keystrokes in quick succession are one undo step.
        self.js("for (const c of ' more') document.execCommand('insertText', false, c); 1")
        self.assertEqual(self.value(), TEXT + " more")
        # The window's Edit menu reaches the editor, not the board.
        self.js("board.command('undo'); 1")
        self.assertEqual(self.value(), TEXT)
        self.js("board.command('redo'); 1")
        self.assertEqual(self.value(), TEXT + " more")
        self.js("board.command('selectAll'); board.command('delete'); 1")
        self.assertEqual(self.value(), "")
        self.assertEqual(self.js("board.model.nodes.size"), 3)

    def test_unchanged_card_with_other_line_breaks_is_not_saved(self):
        self.js("board.model.nodes.get('t').text = 'one\\r\\ntwo'; 1")
        self.edit("t")
        self.assertEqual(self.value(), "one\ntwo")
        self.js("closeInPlace(); 1")
        self.assertEqual(self.js("board.model.nodes.get('t').text"), "one\r\ntwo")

    def test_dragged_text_moves_within_the_editor(self):
        self.edit("t")
        start = TEXT.index("bold")
        self.caret(start, start + 4)
        # A page without a view has no viewport to hit-test: drop at the end of the first line.
        moved = self.js("""(() => {
            const root = inPlace.box.firstElementChild, line = root.firstElementChild;
            document.caretRangeFromPoint = () => {
                const range = document.createRange(); range.selectNodeContents(line); range.collapse(false); return range;
            };
            root.dispatchEvent(new DragEvent('dragstart', {bubbles: true}));
            const data = new DataTransfer(); data.setData('text/plain', 'bold');
            root.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: data}));
            return inPlace.input.value;
        })()""")
        self.assertEqual(moved, "# Titlebold\nSome **** and `code`\n- item")
        self.js("board.command('undo'); 1")
        self.assertEqual(self.value(), TEXT)

    def test_a_long_note_opens_scrolled_to_the_caret(self):
        long = "\\n".join(f"line {i}" for i in range(200))
        self.js(f"board.notes.set('notes/a.md', '{long}'); 1")
        self.edit("n")
        self.assertGreater(self.js("inPlace.box.firstElementChild.scrollTop"), 0)
