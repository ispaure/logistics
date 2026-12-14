"""Kanban boards in the native Notes WebView: drawing, byte safety, drag, add and links."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import json
import os
from pathlib import Path
import traceback
from uuid import uuid4

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from features.notes_library.mobile.library_sessions import open_library_session
from .notes_library_probe import NotesLibraryProbe
from .fixtures import capture_window

TEST_STAGE = TestStage.REGRESSION

BOARD = """---
kanban-plugin: board
---

## Backlog

- [ ] Port the menus
\tKeep controller layout
- [ ] Read [[Spec]] first #docs
- [ ] Audio @{2026-12-20}

## Doing

- [ ] Shaders

## Done

**Complete**
- [x] Build pipeline

***

## Archive

- [x] Old idea

%% kanban:settings
```
{"kanban-plugin":"board","list-collapse":[false,false,false]}
```
%%
"""

# Drive the page's own mouse/pen drag path with real WebKit pointer events.
# START lifts a card and holds it at the right edge so the board auto-scrolls
# as it would under a finger; DROP releases it near the end of a list.
DRAG_START = """(() => {
  const card = document.querySelector('.card[data-lane="%d"][data-card="%d"]');
  if (!card) return false;
  card.scrollIntoView({block: 'center', inline: 'center'});
  const from = card.getBoundingClientRect();
  const fire = window.kanbanProbeFire = (type, x, y) => (type === 'pointerdown' ? document.elementFromPoint(x, y) : document)
    .dispatchEvent(new PointerEvent(type, {bubbles: true, cancelable: true, pointerId: 7, pointerType: 'mouse', button: 0,
      buttons: type === 'pointerup' ? 0 : 1, clientX: x, clientY: y}));
  const x0 = from.left + from.width / 2, y0 = from.top + Math.min(20, from.height / 2);
  fire('pointerdown', x0, y0);
  for (let i = 1; i <= 12; i++) fire('pointermove', x0 + i, y0 + i);
  if (!document.body.classList.contains('dragging')) return false;
  fire('pointermove', innerWidth - 6, y0 + 12);
  return true;
})()"""
DRAG_DROP = """(() => {
  const list = document.querySelector('.lane[data-lane="%d"] .cards').getBoundingClientRect();
  const x = Math.max(8, Math.min(innerWidth - 60, list.left + list.width / 2)), y = Math.min(innerHeight - 8, list.bottom - 6);
  for (let i = 0; i < 4; i++) window.kanbanProbeFire('pointermove', x, y - 3 + i);
  window.kanbanProbeFire('pointerup', x, y);
  return true;
})()"""
LANE_VISIBLE = ('(() => { const r = document.querySelector(\'.lane[data-lane="%d"]\').getBoundingClientRect();'
                ' return r.left >= -2 && r.left < innerWidth * .5; })()')


class KanbanProbe(NotesLibraryProbe):
    async def wait_file(self, path, predicate):
        for _ in range(150):
            if predicate(path.read_text()):
                return
            await asyncio.sleep(.1)
        raise AssertionError('Board file did not reach the expected state:\n' + path.read_text())

    async def touch_phase(self, web, board, report):
        """Opt-in: wait while an operator or driver holds and drags "Shaders" into Done.

        Launch with SIMCTL_CHILD_LOGISTICS_KANBAN_TOUCH=1. The probe records the
        touch events WebKit delivered and whether the card lifted before moving."""
        await web.evaluate_javascript("""(() => {
          const log = window.kanbanTouchLog = [];
          for (const type of ['touchstart', 'touchend', 'touchcancel'])
            document.addEventListener(type, () => log.push(type), {passive: true, capture: true});
          new MutationObserver(() => {
            if (document.querySelector('.card.lifting')) log.includes('lifting') || log.push('lifting');
            if (document.body.classList.contains('dragging')) log.includes('dragging') || log.push('dragging');
          }).observe(document.body, {subtree: true, attributes: true, attributeFilter: ['class']});
          return true;
        })()""")
        folder = Path(self.paths.cache) / 'viewer-layout'
        (folder / 'touch-ready').write_text('Hold "Shaders" in Doing and drag it into Done.')
        for _ in range(3000):
            if '- [x] Shaders' in board.read_text():
                break
            await asyncio.sleep(.1)
        log = json.loads(await web.evaluate_javascript('JSON.stringify(window.kanbanTouchLog)'))
        report['touch_log'] = log
        text = board.read_text()
        assert '- [x] Shaders' in text and text.index('## Done') < text.index('Shaders'), text
        assert 'touchstart' in log and 'lifting' in log and 'dragging' in log, log
        report['touch_hold_drag'] = True
        await self.wait_js(web, '!document.body.classList.contains("busy")')
        await self.screenshot('kanban-after-touch')

    async def screenshot(self, name):
        """Ask the host for a simulator screenshot; in-app captures omit WKWebView content."""
        folder = Path(self.paths.cache) / 'viewer-layout'
        done = folder / 'screen-capture-done'
        done.unlink(missing_ok=True)
        (folder / 'screen-capture-request').write_text(name)
        for _ in range(60):
            if done.exists():
                done.unlink()
                return True
            await asyncio.sleep(.1)
        # Hosts without the handler (Android) keep the in-app capture.
        (folder / 'screen-capture-request').unlink(missing_ok=True)
        await capture_window(self, folder / (name + '.png'))
        return False

    async def probe(self):
        report = dict(success=False)
        evidence = Path(self.paths.cache) / 'viewer-layout'
        evidence.mkdir(exist_ok=True)
        owner = None
        try:
            root = Path(self.paths.cache) / ('kanban-' + uuid4().hex)
            (root / '.obsidian').mkdir(parents=True)
            board = root / 'Board.md'
            board.write_text(BOARD)
            (root / 'Spec.md').write_text('# Spec\n\nLinked from the board.\n')
            owner = await open_library_session(self, LocalFiles(root), '', 'files')
            assert await owner.open_note('Board.md'), owner.notice.text
            editor = owner.embedded
            assert editor.kind == 'kanban', editor.kind
            web = editor.view
            await self.wait_js(web, 'document.querySelectorAll(".lane:not(.archive) .card").length === 5')
            assert board.read_text() == BOARD
            report['drawn_without_rewriting'] = True
            layout = json.loads(await web.evaluate_javascript(
                'JSON.stringify({width: innerWidth, lane: document.querySelector(".lane").getBoundingClientRect().width,'
                ' snap: getComputedStyle(document.getElementById("board")).scrollSnapType,'
                ' links: document.querySelectorAll(".card a").length, tags: document.querySelectorAll(".card .tag").length,'
                ' details: document.querySelector(".card[data-lane=\\"0\\"][data-card=\\"0\\"]").innerText})'))
            report['layout'] = layout
            if layout['width'] <= 620:
                assert .7 * layout['width'] < layout['lane'] < layout['width'], layout
                assert 'x' in layout['snap'], layout
            assert layout['links'] >= 1 and 'Keep controller layout' in layout['details'], layout
            report['phone_layout'] = True
            await asyncio.sleep(.5)
            report['host_screenshot'] = await self.screenshot('kanban-board')

            # Real WebKit pointer drag: lift Backlog card 0, hold at the edge until
            # the board scrolls to Done, then drop. The complete list checks it.
            assert await web.evaluate_javascript(DRAG_START % (0, 0)), 'Drag did not start'
            await self.wait_js(web, LANE_VISIBLE % 2)
            await self.screenshot('kanban-dragging')
            assert await web.evaluate_javascript(DRAG_DROP % 2)
            await self.wait_file(board, lambda text: '- [x] Port the menus\n\tKeep controller layout' in text
                                 and text.index('## Done') < text.index('Port the menus'))
            await self.wait_js(web, 'document.querySelectorAll(".lane[data-lane=\\"2\\"] .card").length === 2')
            assert board.read_text().endswith('```\n{"kanban-plugin":"board","list-collapse":[false,false,false]}\n```\n%%\n')
            assert '- [x] Old idea' in board.read_text()
            report['drag_into_complete_list'] = True
            await self.screenshot('kanban-after-drag')

            # Undo restores the exact original bytes.
            await web.evaluate_javascript('document.getElementById("undo").click()')
            await self.wait_file(board, lambda text: text == BOARD)
            report['undo_restores_bytes'] = True

            # Add a card through the dialog, as a tap on the list's add button does.
            await self.wait_js(web, '!document.body.classList.contains("busy")')
            assert await web.evaluate_javascript(
                '(() => { const b = document.querySelector(\'.lane[data-lane="1"] button.add\'); if (!b) return false; b.click(); return true; })()')
            await self.wait_js(web, 'document.getElementById("editor").open')
            await asyncio.sleep(.8)
            await self.screenshot('kanban-add-dialog')
            fit = json.loads(await web.evaluate_javascript(
                '(() => { const v = window.visualViewport, a = document.getElementById("apply").getBoundingClientRect(),'
                ' c = document.querySelector("#fields input[type=checkbox]").getBoundingClientRect();'
                ' return JSON.stringify({apply: a.bottom, visible: v ? v.offsetTop + v.height : innerHeight,'
                ' checkbox: c.width, width: innerWidth}); })()'))
            report['dialog_fit'] = fit
            assert fit['apply'] <= fit['visible'] + 1, fit
            assert fit['checkbox'] < fit['width'] / 4, fit
            report['dialog_buttons_visible'] = True
            assert await web.evaluate_javascript(
                '(() => { const t = document.querySelector("#fields textarea"); if (!t) return false;'
                ' t.value = "Added on device"; t.dispatchEvent(new Event("input", {bubbles: true}));'
                ' document.getElementById("apply").click(); return true; })()')
            await self.wait_file(board, lambda text: '- [ ] Shaders\n- [ ] Added on device\n' in text)
            report['add_card_dialog'] = True

            if os.environ.get('LOGISTICS_KANBAN_TOUCH'):
                await self.touch_phase(web, board, report)

            # A wiki link on a card opens its note through the host.
            opened = []
            original = owner.open_note

            async def record(path, *args, **kwargs):
                opened.append((path, kwargs.get('resolve_link')))
                return await original(path, *args, **kwargs)

            owner.open_note = record
            await self.wait_js(web, '!document.body.classList.contains("busy")')
            assert await web.evaluate_javascript('(() => { const a = [...document.querySelectorAll(".card a")]'
                                                 '.find(a => a.textContent === "Spec"); if (!a) return false; a.click(); return true; })()')
            for _ in range(100):
                if opened and owner.embedded is not editor:
                    break
                await asyncio.sleep(.1)
            assert opened and opened[0] == ('Spec', True), opened
            report['wiki_link_opens_note'] = True
            report['success'] = True
        except Exception:
            report['error'] = traceback.format_exc()
            if owner is not None:
                report['notice'] = owner.notice.text
                try:
                    if owner.embedded is not None and getattr(owner.embedded, 'kind', '') == 'kanban':
                        report['document'] = await owner.embedded.view.evaluate_javascript('document.body.innerText')
                    await self.screenshot('kanban-error')
                except Exception:
                    report['diagnostic_error'] = traceback.format_exc()
        finally:
            if owner is not None:
                owner.dispose()
            (Path(self.paths.cache) / 'kanban-result.json').write_text(json.dumps(report, indent=2))


def main():
    return KanbanProbe('Logistics Kanban QA', 'io.github.ispaure.logisticsnotebookqa')
