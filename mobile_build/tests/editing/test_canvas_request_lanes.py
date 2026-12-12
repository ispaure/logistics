"""Mobile canvas boards answer slow Bases cards apart from pictures."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch


class CanvasLaneTests(unittest.TestCase):
    def test_slow_bases_cards_answer_in_their_own_lane(self):
        from features.notes_library.mobile import library_canvas as host
        release = threading.Event()
        answered = []

        def query(library, path, request, **kwargs):
            if request['name'].endswith('.base'):
                release.wait(10)
            return 'receivePreview', (request['key'], {'text': request['name']})

        async def run():
            canvas = object.__new__(host.LibraryCanvas)
            canvas.serial, canvas.slow_serial, canvas.slow_keys = asyncio.Lock(), asyncio.Lock(), set()
            canvas.closed, canvas.snapshot, canvas.path = False, None, 'Desk.bettercanvas'
            canvas.browser = SimpleNamespace(library=None, embedded=canvas, notice=SimpleNamespace(text=''),
                                             host=SimpleNamespace(folder_visible=lambda *a, **k: True))
            canvas.active = lambda: True
            requests = [dict(op='preview', name='Briefs.base', subpath='', key='slow'),
                        dict(op='preview', name='Briefs.base', subpath='', key='slow'),
                        dict(op='preview', name='Sketch.rmdoc', subpath='', key='page-2', page=1)]

            async def call(name, *args):
                if name == 'drain':
                    return __import__('json').dumps(requests)
                answered.append(args[0])
            canvas.call = call
            with patch.object(host, 'query', side_effect=query):
                await canvas.drain()
                # The page arrived while the Bases card is still running, and
                # the repeated request did not start a second query.
                self.assertEqual(answered, ['page-2'])
                self.assertEqual(canvas.slow_keys, {'slow'})
                release.set()
                for _ in range(200):
                    if 'slow' in answered:
                        break
                    await asyncio.sleep(.01)
            self.assertEqual(answered, ['page-2', 'slow'])
            self.assertEqual(canvas.slow_keys, set())

        asyncio.run(run())


    def test_page_turns_alone_save_on_leave_without_a_notice(self):
        from features.notes_library.mobile import library_canvas as host
        canvas = object.__new__(host.LibraryCanvas)
        canvas.browser = SimpleNamespace(embedded=canvas, notice=SimpleNamespace(text=''), session=None)
        canvas.active = lambda: True
        canvas.mark(True, True)
        self.assertTrue(canvas.autosave_on_leave)
        self.assertEqual(canvas.browser.notice.text, '')
        canvas.mark(True, False)
        self.assertFalse(canvas.autosave_on_leave)
        self.assertEqual(canvas.browser.notice.text, 'Unsaved changes')
        canvas.mark(False, True)
        self.assertFalse(canvas.autosave_on_leave)


if __name__ == '__main__':
    unittest.main()
