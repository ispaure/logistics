"""PDF scroll publication keeps viewport observation and page jumps independent."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from json import dumps, loads
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage
from features.reading.pdf.reader.mobile.continuous import PDFScroll
from features.reading.pdf.reader.mobile.scroll_script import SHELL

TEST_STAGE = TestStage.REGRESSION
NODE = os.environ.get('LOGISTICS_NODE') or shutil.which('node')


class PDFScrollShellTests(unittest.TestCase):
    @unittest.skipUnless(NODE, 'Node is required to run the PDF scroll script')
    def test_seek_resize_pinch_links_and_suspension(self):
        script = SHELL.split('<script nonce="pdf-view">', 1)[1].split('</script>', 1)[0]
        script = script.replace('PAGE_RATIOS', dumps([.6] * 8), 1)
        script = script.replace('PAPER_APPEARANCE', dumps('system'), 1)
        driver = Path(__file__).with_name('pdf_scroll_shell.cjs')
        result = subprocess.run([NODE, str(driver)], input=script, text=True, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)


class PDFScrollTests(unittest.IsolatedAsyncioTestCase):
    def surface(self, *, native=False):
        events = []
        view = SimpleNamespace(set_content=lambda *args: None, _impl=object(),
                               evaluate_javascript=AsyncMock())
        scroll = PDFScroll(view, object(), [.5, 2] * 5000, loop=asyncio.get_running_loop(),
                           active=lambda: True, on_position=lambda *args: events.append(args))
        scroll.native = native
        if native:
            self.addAsyncCleanup(self.stop, scroll)
        return scroll, events

    async def stop(self, scroll):
        scroll.closed = True
        if scroll.task is not None:
            scroll.task.cancel()
            await scroll.task

    def state(self, scroll, **changes):
        return dict(dict(page=scroll.index, offset=0, zoom=1, x=.5, wanted=[scroll.index],
                         missing=[], revision=scroll.revision), **changes)

    async def test_settled_reader_reduces_bridge_calls_and_publishes_only_once(self):
        scroll, events = self.surface(native=True)

        async def evaluate(expression):
            return dumps(self.state(scroll)) if '.state(' in expression else 'true'

        bridge = scroll.view.evaluate_javascript
        bridge.side_effect = evaluate
        scroll.jump(0, (b'pixels', []))
        await asyncio.sleep(.55)
        count = bridge.await_count
        await asyncio.sleep(1)
        self.assertGreaterEqual(bridge.await_count - count, 2)
        self.assertLessEqual(bridge.await_count - count, 5)
        self.assertEqual(events, [(0, {'zoom': 1, 'offset': 0, 'center': [.5]})])

    async def test_host_commands_interrupt_an_idle_wait(self):
        scroll, events = self.surface(native=True)
        commands = asyncio.Queue()

        async def sample(expression):
            for name in ('seek', 'magnifier'):
                marker = f'.{name}(...'
                if marker in expression:
                    args = loads(expression.split(marker, 1)[1].split(')', 1)[0])
                    commands.put_nowait((name, args))
                    return True
            location = scroll.location or {'zoom': 1, 'offset': 0, 'center': [.5]}
            return self.state(scroll, zoom=location['zoom'], offset=location['offset'], x=location['center'][0])

        scroll.js = AsyncMock(side_effect=sample)
        scroll.view.evaluate_javascript = lambda expression: None
        with patch.multiple('features.reading.pdf.reader.mobile.continuous', ACTIVE_INTERVAL=5, IDLE_INTERVAL=5):
            scroll.jump(0, (b'first', []))
            self.assertEqual(await asyncio.wait_for(commands.get(), 1), ('seek', [0, 0, .5, 1, 1]))
            scroll.set_zoom(3)
            self.assertEqual(await asyncio.wait_for(commands.get(), 1), ('seek', [0, 0, .5, 3, 2]))
            scroll.set_magnifier(True, 200)
            self.assertEqual(await asyncio.wait_for(commands.get(), 1), ('magnifier', [True, 200]))
            scroll.suspend()
            scroll.jump(3, (b'next', []), {'zoom': 2, 'offset': .4, 'center': [.6]})
            self.assertEqual(await asyncio.wait_for(commands.get(), 1), ('seek', [3, .4, .6, 2, 4]))
        self.assertEqual([index for index, _ in events], [0, 0, 3])
        self.assertEqual(events[-1][1], {'zoom': 2, 'offset': .4, 'center': [.6]})

    async def test_paper_appearance_starts_in_the_page_and_follows_saved_choices(self):
        pages = []
        view = SimpleNamespace(set_content=lambda *args: pages.append(args), _impl=object(),
                               evaluate_javascript=AsyncMock())
        scroll = PDFScroll(view, object(), [.5], loop=asyncio.get_running_loop(), active=lambda: True,
                           on_position=lambda *args: None, paper='dark')
        self.assertIn('let paperAppearance = "dark";', ''.join(str(part) for part in pages[-1]))
        self.assertNotIn('PAPER_APPEARANCE', ''.join(str(part) for part in pages[-1]))
        scroll.jump(0, (b'pixels', []))
        sent = []

        async def sample(expression):
            if '.paper(' in expression:
                sent.append(loads(expression.split('.paper(', 1)[1].split(')', 1)[0]))
                return True
            return True if '.seek(' in expression else self.state(scroll)

        scroll.js = AsyncMock(side_effect=sample)
        await scroll.update()
        self.assertEqual(sent, [])
        from services.documents.paper_appearance import notify
        notify('notebook', 'light')
        notify('pdf', 'light')
        await scroll.update()
        self.assertEqual(sent, ['light'])
        await scroll.update()
        self.assertEqual(sent, ['light'])

    async def test_actions_can_run_without_duplicate_positions(self):
        scroll, events = self.surface()
        actions = [{'tap': True}, {'target': 2, 'from': 0}, {'magnification': 200}]
        handled = []
        scroll.on_action = handled.append
        scroll.jump(0, (b'pixels', []))
        state = self.state(scroll)
        scroll.js = AsyncMock(side_effect=[True, state, dict(state, actions=actions), state])
        await scroll.update()
        self.assertTrue(await scroll.update())
        self.assertFalse(await scroll.update())
        self.assertEqual(handled, actions)
        self.assertEqual(len(events), 1)

    async def test_unavailable_shell_retries_and_busy_position_is_redelivered(self):
        scroll, events = self.surface()
        scroll.on_position = lambda *args: events.append(args) or len(events) > 1
        scroll.jump(0, (b'pixels', []))
        state = self.state(scroll, offset=.35)
        scroll.js = AsyncMock(side_effect=[None, False, True, state, state, state])
        for _ in range(5):
            await scroll.update()
        self.assertEqual(sum('seek(' in call.args[0] for call in scroll.js.call_args_list), 3)
        self.assertIsNone(scroll.pending)
        self.assertEqual(events, [(0, {'zoom': 1, 'offset': .35, 'center': [.5]})] * 2)

    async def test_scroll_samples_trim_pixels_without_seeking(self):
        scroll, events = self.surface()
        scroll.jump(400, (b'pixels', []))
        first = dict(page=400, offset=.85, zoom=1.25, x=.5, wanted=[400, 401, 402, 399],
                     missing=[401], revision=scroll.revision)
        reverse = dict(first, page=399, wanted=[399, 400, 398], missing=[])
        scroll.js = AsyncMock(side_effect=[True, first, True, reverse])
        with patch('features.reading.pdf.reader.mobile.continuous.render_page', return_value=(b'next', [])) as render:
            await scroll.update()
            await scroll.update()
        render.assert_called_once_with(scroll.document, 401, links=False)
        self.assertEqual([index for index, _ in events], [400, 399])
        self.assertEqual(events[0][1], {'zoom': 1.25, 'offset': .85, 'center': [.5]})
        self.assertEqual(list(scroll.pages), [400])
        self.assertEqual(sum('seek(' in call.args[0] for call in scroll.js.call_args_list), 1)

    async def test_jump_rejects_pixels_from_old_viewport(self):
        scroll, _ = self.surface()
        scroll.jump(2, (b'initial', []))
        state = dict(page=2, offset=0, zoom=1, x=.5, wanted=[2, 3], missing=[3],
                     revision=scroll.revision)
        scroll.js = AsyncMock(side_effect=[True, state])
        started = asyncio.Event()
        release = asyncio.Event()

        async def decode(*args, **kwargs):
            started.set()
            await release.wait()
            return b'stale', []

        with patch('features.reading.pdf.reader.mobile.continuous.asyncio.to_thread', side_effect=decode):
            update = asyncio.create_task(scroll.update())
            await asyncio.wait_for(started.wait(), 1)
            scroll.jump(9999, (b'last', []))
            release.set()
            await update
        self.assertEqual(scroll.pages, {9999: (b'last', [])})
        self.assertEqual(scroll.js.await_count, 2)
