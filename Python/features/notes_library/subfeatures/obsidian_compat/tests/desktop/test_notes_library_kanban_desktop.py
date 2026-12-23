"""Drive the real Qt Kanban board: drawing, card dialogs, mouse dragging and links."""

from pathlib import Path
import json
import os
from unittest.mock import Mock

from commonUtils.persistence.text import decode_bytes
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from PySide6.QtTest import QTest
from features.notes_library.core.library import NotesLibrary
from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.desktop.editor import KanbanBoardEditor
from services.documents.storage import DocumentResource

TEST_STAGE = TestStage.REGRESSION

BOARD = """---
kanban-plugin: board
---

## Todo

- [ ] First [[Spec|the spec]]
    - detail one
- [ ] Second

## Done

**Complete**
- [x] Shipped

%% kanban:settings
```
{"kanban-plugin":"board"}
```
%%
"""


class DesktopKanbanTests(QtTestCase):
    def test_add_drag_check_and_open_links(self):
        with self.temporary_directory() as folder:
            root = Path(folder)
            board = root / "Board.md"
            board.write_text(BOARD)

            def saved():
                # Windows briefly refuses reads while the editor replaces the file.
                for _ in range(100):
                    try:
                        return board.read_text()
                    except PermissionError:
                        QTest.qWait(20)
                return board.read_text()
            owner = qt.QWidget()
            owner.library = NotesLibrary(LocalFiles(root))
            owner.open_note = Mock()
            layout = qt.QVBoxLayout(owner)
            editor = KanbanBoardEditor(owner)
            layout.addWidget(editor)
            owner.resize(900, 560)
            owner.show()
            resource = DocumentResource(owner.library.provider, board.name, max_bytes=1 << 20)
            editor.load(resource, decode_bytes(resource.read(), path=board), writable=True)
            page = editor.page

            def js(expression):
                result = []
                page.runJavaScript(expression, 0, result.append)
                self.wait_until(lambda: bool(result), timeout=8)
                return result[0]

            def eventually(expression):
                self.wait_until(lambda: bool(js(expression)), timeout=12, message=expression)

            def idle():
                self.wait_until(lambda: not editor.busy and not js("document.body.classList.contains('busy')"),
                                timeout=12)

            try:
                eventually("document.querySelectorAll('.lane').length === 2")
                self.assertTrue(page.profile().isOffTheRecord())
                self.assertEqual(js("document.querySelectorAll('.lane')[0].querySelectorAll('.card').length"), 2)
                self.assertFalse(js("!!document.querySelector('header summary')"))
                js("document.querySelector('#editSource').click()")
                eventually("document.querySelector('dialog').open && document.querySelector('#dialogTitle').textContent === 'Board Markdown'")
                js("document.querySelector('#cancel').click()")
                js("document.querySelector('#refresh').click()")
                idle()
                owner.resize(360, 560)
                eventually("innerWidth < 400 && document.querySelector('#addLane').getBoundingClientRect().width > 0")
                js("document.querySelector('#addLane').click()")
                eventually("document.querySelector('dialog').open && document.querySelector('#dialogTitle').textContent === 'Add list'")
                js("document.querySelector('#cancel').click()")
                owner.resize(900, 560)
                # Add a card through the dialog; the draft marks the editor dirty until saved.
                js("document.querySelector('.lane .add').click()")
                eventually("document.querySelector('dialog').open")
                js("const t=document.querySelector('dialog textarea'); t.value='Third\\n- note';"
                   "t.dispatchEvent(new Event('input',{bubbles:true}))")
                self.wait_until(lambda: editor.dirty)
                self.assertTrue(editor.save())
                eventually("!document.querySelector('dialog').open")
                idle()
                self.assertIn("- [ ] Second\n- [ ] Third\n    - note\n\n## Done", saved())

                # A real mouse drag moves "First" into the complete list, which checks it.
                rects = json.loads(js(
                    "(()=>{const c=document.querySelector('.lane .card .title').getBoundingClientRect();"
                    "const d=document.querySelectorAll('.lane')[1].querySelector('.card').getBoundingClientRect();"
                    "return JSON.stringify([c.left+20,c.top+c.height/2,d.left+40,d.bottom+12])})()"))
                widget = editor.web.focusProxy() or editor.web
                start = qt.QPoint(int(rects[0]), int(rects[1]))
                end = qt.QPoint(int(rects[2]), int(rects[3]))
                QTest.mousePress(widget, qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier, start)
                for step in range(1, 13):
                    point = start + (end - start) * step / 12
                    move = qt.QMouseEvent(qt.QEvent.Type.MouseMove, qt.QPointF(point), qt.QPointF(widget.mapToGlobal(point)),
                                          qt.Qt.MouseButton.NoButton, qt.Qt.MouseButton.LeftButton,
                                          qt.Qt.KeyboardModifier.NoModifier)
                    qt.QApplication.sendEvent(widget, move)
                    QTest.qWait(25)
                eventually("!!(document.querySelector('.ghost') && document.querySelector('.placeholder'))")
                if output := os.environ.get("LOGISTICS_KANBAN_SCREENSHOT"):
                    self.wait_until(lambda: editor.web.grab().save(output), timeout=5)
                QTest.mouseRelease(widget, qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier, end)
                eventually("!document.querySelector('.ghost')")
                self.wait_until(lambda: "- [x] First" in saved(), timeout=12)
                idle()
                text = saved()
                self.assertIn("**Complete**\n- [x] Shipped\n- [x] First [[Spec|the spec]]\n    - detail one\n", text)
                self.assertIn("## Todo\n\n- [ ] Second\n- [ ] Third", text)

                # Checkboxes save at once; links go to the library resolver.
                js("window.secondCard = () => [...document.querySelectorAll('#board > .lane .cards .card')]"
                   ".find(card => card.querySelector('.title')?.textContent === 'Second'); 1")
                eventually("secondCard()?.dataset.lane === '0' && !!secondCard().querySelector('input:enabled')")
                js("secondCard().querySelector('input').click()")
                self.wait_until(lambda: "- [x] Second" in saved(), timeout=12)
                idle()
                js("document.querySelectorAll('.lane')[1].querySelector('a[data-target]').click()")
                self.wait_until(lambda: owner.open_note.called)
                owner.open_note.assert_called_with("Spec", resolve_link=True)
                owner.open_note.reset_mock()
                idle()

                # Touch: an early move is a pan; a press and hold lifts the card and drags it.
                js("""window.touchAt=(type,node,x,y)=>{const t=new Touch({identifier:7,target:node,clientX:x,clientY:y});
                    node.dispatchEvent(new TouchEvent(type,{touches:type==='touchend'?[]:[t],changedTouches:[t],
                    bubbles:true,cancelable:true}));};
                    window.cardAt=()=>{const c=secondCard(),r=c.getBoundingClientRect();
                    return [c,r.left+30,r.top+r.height/2];};
                    {const [c,x,y]=cardAt(); touchAt('touchstart',c,x,y); touchAt('touchmove',c,x+40,y);} 1""")
                QTest.qWait(600)
                self.assertFalse(js("!!document.querySelector('.ghost')"))
                js("{const [c,x,y]=cardAt(); touchAt('touchend',c,x+40,y); touchAt('touchstart',c,x,y);} 1")
                eventually("!!document.querySelector('.ghost')")
                js("""{const cards = document.querySelectorAll('#board > .lane')[1].querySelector('.cards');
                    const last = [...cards.querySelectorAll(':scope > .card')].at(-1);
                    last.scrollIntoView({block:'nearest',inline:'nearest'});
                    const r = last.getBoundingClientRect();
                    window.touchDrop = [r.left + r.width / 2, r.bottom - 1];
                    touchAt('touchmove',secondCard(),...touchDrop);} 1""")
                eventually("document.querySelectorAll('#board > .lane')[1]"
                           ".querySelector('.cards > .placeholder:last-child') !== null")
                js("touchAt('touchend',secondCard(),...touchDrop); 1")
                self.wait_until(lambda: "- [x] Second\n\n%%" in saved(), timeout=12,
                                message=lambda: saved())
                idle()

                def move_to(point):
                    qt.QApplication.sendEvent(widget, qt.QMouseEvent(
                        qt.QEvent.Type.MouseMove, qt.QPointF(point), qt.QPointF(widget.mapToGlobal(point)),
                        qt.Qt.MouseButton.NoButton, qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier))

                lifted = "!!(document.querySelector('.ghost') && document.querySelector('.placeholder'))"

                def drag(start, end, placed=lifted):
                    start, end = qt.QPoint(*map(int, start)), qt.QPoint(*map(int, end))
                    QTest.mousePress(widget, qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier, start)
                    for step in range(1, 13):
                        move_to(start + (end - start) * step / 12)
                        QTest.qWait(25)
                    # A slow page may handle the press after these moves: keep
                    # nudging at the target until the drag has started and its
                    # slot is where it will drop, as a person's hand would, and
                    # release only then.
                    nudge = [0]

                    def started():
                        nudge[0] += 1
                        move_to(end + qt.QPoint(nudge[0] % 2, 0))
                        return bool(js(f"({lifted}) && ({placed})"))
                    self.wait_until(started, timeout=12, message="The drag did not reach its drop slot")
                    QTest.mouseRelease(widget, qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier, end)
                    eventually("!document.querySelector('.ghost')")

                # A card drags by its link title without opening the link.
                rects = json.loads(js(
                    "(()=>{const a=document.querySelectorAll('.lane')[1].querySelector('.card a').getBoundingClientRect();"
                    "const t=document.querySelector('.lane .add').getBoundingClientRect();"
                    "return JSON.stringify([a.left+8,a.top+a.height/2,t.left+40,t.top-6])})()"))
                drag(rects[:2], rects[2:], placed=(
                    "document.querySelector('.lane').contains(document.querySelector('.placeholder'))"))
                self.wait_until(lambda: "\n- [ ] First [[Spec" in saved(), timeout=12,
                                message=lambda: saved())
                idle()
                self.assertFalse(owner.open_note.called)
                # Ctrl/⌘+Z undoes it.
                # Undo becomes available when the saved board comes back; a slow
                # runner can still be on the previous model right after saving.
                # A board reload landing just then can turn the key away; press
                # again only once that command has finished and nothing changed,
                # so it never undoes twice.
                def undone():
                    if "- [x] First [[Spec" in saved():
                        return True
                    idle()
                    if "- [x] First [[Spec" in saved():
                        return True
                    js("document.getElementById('undo').hidden || document.dispatchEvent(new KeyboardEvent("
                       "'keydown',{key:'z',ctrlKey:true,bubbles:true}))")
                    QTest.qWait(200)
                    return False
                eventually("!document.getElementById('undo').hidden")
                self.wait_until(undone, timeout=20, message=lambda: saved())
                idle()
                # A list drags by its header.
                rects = json.loads(js(
                    "(()=>{const l=document.querySelectorAll('.lane-head h2');const a=l[1].getBoundingClientRect(),"
                    "b=l[0].getBoundingClientRect();return JSON.stringify([a.left+10,a.top+a.height/2,b.left+5,b.top+a.height/2])})()"))
                drag(rects[:2], rects[2:], placed=(
                    "document.querySelector('.placeholder.lane-slot').nextElementSibling === "
                    "document.querySelector('#board > .lane:not(.hidden):not(.archive)')"))
                self.wait_until(lambda: saved().index("## Done") < saved().index("## Todo"),
                                timeout=20, message=lambda: "lanes not saved in the dropped order: %r / page %r" % (
                                    saved(), js("[...document.querySelectorAll('#board > .lane h2')]"
                                                ".map(h => h.textContent).join(' | ')")))
                idle()
                # Alt+Right moves the focused card out of the complete list (unchecking it) and keeps focus.
                js("const c=document.querySelector('.lane .card'); c.focus();"
                   "c.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',altKey:true,bubbles:true}))")
                self.wait_until(lambda: "## Todo\n\n- [ ] Shipped" in saved(), timeout=12,
                                message=lambda: saved())
                idle()
                eventually("document.activeElement.classList.contains('card') && document.activeElement.textContent.includes('Shipped')")
            finally:
                editor.clear()
                self.wait_until(lambda: not editor.busy)
                owner.close()
                owner.library.close()
                self.assertTrue(resource.closed)
