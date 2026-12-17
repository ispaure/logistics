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
        from features.notes_library.canvas.mobile import editor as host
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


    def test_board_edits_refresh_save_without_adding_a_notice(self):
        from features.notes_library.canvas.mobile import editor as host
        canvas = object.__new__(host.LibraryCanvas)
        updates = []
        canvas.browser = SimpleNamespace(embedded=canvas, notice=SimpleNamespace(text=''),
                                         session=SimpleNamespace(dirty=False),
                                         refresh_save=lambda: updates.append((canvas.dirty, canvas.quiet)))
        canvas.active = lambda: True
        canvas.mark(True, True)
        self.assertTrue(canvas.autosave_on_leave)
        self.assertEqual(canvas.browser.notice.text, '')
        canvas.mark(True, False)
        self.assertFalse(canvas.autosave_on_leave)
        self.assertTrue(canvas.browser.session.dirty)
        self.assertEqual(canvas.browser.notice.text, '')
        canvas.mark(False, True)
        self.assertFalse(canvas.autosave_on_leave)
        self.assertFalse(canvas.browser.session.dirty)
        self.assertEqual(updates, [(True, True), (True, False), (False, False)])


if __name__ == '__main__':
    unittest.main()


class PencilOnlyTests(unittest.TestCase):
    def test_boards_ask_again_for_the_system_pen_only_choice(self):
        from features.notes_library.canvas.mobile import editor as host
        # Outside iPadOS there is no such setting: fingers may draw once Draw is chosen.
        self.assertFalse(host.pencil_only_drawing(SimpleNamespace(_impl=None)))
        calls = []

        async def run():
            canvas = object.__new__(host.LibraryCanvas)
            canvas.serial = asyncio.Lock()
            canvas.web = None
            canvas.browser = SimpleNamespace(embedded=canvas, notice=SimpleNamespace(text=''))
            canvas.active = lambda: True

            async def call(name, *args):
                if name == 'drain':
                    return '[{"op": "pencilOnly"}]'
                calls.append((name, args))
            canvas.call = call
            with patch.object(host, 'pencil_only_drawing', return_value=True):
                await canvas.drain()

        asyncio.run(run())
        self.assertEqual(calls, [('setPencilOnly', (True,))])



class PencilActionTests(unittest.TestCase):
    def test_double_tap_and_squeeze_run_the_system_choice_once(self):
        from features.notebooks.ink.mobile.pencil import actions as pencil_actions
        # Off iOS nothing is attached.
        self.assertIsNone(pencil_actions.attach(SimpleNamespace(_impl=None), 'window.board?.pencilAction'))
        scripts, removed = [], []
        native = SimpleNamespace(evaluateJavaScript=lambda script, completionHandler: scripts.append(script),
                                 removeInteraction=removed.append)
        owner = object.__new__(pencil_actions.PencilActions)
        owner.native, owner.closed, owner.last_tap = native, False, -1.0
        owner.function = 'window.board?.pencilAction'
        owner.interaction, owner.delegate = SimpleNamespace(delegate='d'), SimpleNamespace(owner='o')
        choices = {'preferredTapAction': 'switchEraser', 'preferredSqueezeAction': 'showColorPalette'}
        with patch.object(pencil_actions, 'preferred_action', side_effect=choices.get):
            # A system calling both tap methods for one double-tap acts once.
            owner.tapped()
            owner.tapped()
            owner.squeezed()
            owner.close()
            owner.tapped()
        self.assertEqual(scripts, ['window.board?.pencilAction?.("switchEraser")',
                                   'window.board?.pencilAction?.("showColorPalette")'])
        self.assertEqual(len(removed), 1)
        self.assertIsNone(owner.interaction.delegate)
        # "Ignore" and system shortcuts map to nothing on the board.
        self.assertEqual(sorted(pencil_actions.ACTIONS.values()),
                         ['showColorPalette', 'showContextualPalette', 'showInkAttributes', 'switchEraser',
                          'switchPrevious'])


class RailInsetTests(unittest.TestCase):
    def test_tool_row_centres_beside_the_rail_once_the_page_loads(self):
        """Layout reports the rail before the page loads; the board applies it at start."""
        from features.notes_library.canvas.mobile import editor as host
        calls = []

        async def run():
            canvas = object.__new__(host.LibraryCanvas)
            canvas.closed = canvas.ready = False
            canvas.edges = None

            async def call(name, *args):
                calls.append((name, args))
            canvas.call = call
            canvas.browser = SimpleNamespace(host=SimpleNamespace(loop=asyncio.get_running_loop()))
            # Before the board's page loads, nothing reaches the placeholder page.
            canvas.edge_insets((0, 86, 0, 21, 0, 0, False))
            await asyncio.sleep(0)
            self.assertEqual(calls, [])
            self.assertEqual(canvas.edges, (0, 86, 21, False))
            # Once ready, a changed rail reaches the page at once.
            canvas.ready = True
            canvas.edge_insets((0, 90, 0, 21, 0, 0, True))
            await asyncio.sleep(0)
            self.assertEqual(calls, [('setControlInsets', (0, 90, 21, True))])

        asyncio.run(run())

    def test_start_sends_the_rail_before_the_tool_row_fits(self):
        from features.notes_library.canvas.mobile import editor as host

        async def run():
            canvas = object.__new__(host.LibraryCanvas)
            canvas.serial = asyncio.Lock()
            canvas.closed = canvas.ready = False
            canvas.edges = canvas.focus_member = None
            canvas.rail_opaque = False
            canvas.snapshot, canvas.web = object(), SimpleNamespace(_impl=None)
            canvas.path, canvas.token = 'Board.canvas', 'token'
            canvas.source = SimpleNamespace(projection=lambda: 'board')
            canvas.browser = SimpleNamespace(library=SimpleNamespace(writable=True),
                host=SimpleNamespace(presentation=SimpleNamespace(document_control_insets=lambda web: (7, 86, 21))),
                notice=SimpleNamespace(text=''))
            canvas.active = lambda: True
            canvas.paper_appearances = lambda: {}
            canvas.pen_points = lambda: []
            canvas.attach_pencil = lambda: None
            canvas.attached = lambda: None

            async def call(name, *args):
                self.assertEqual(name, 'start')
                self.assertEqual(args[-1]['controlInsets'], (7, 86, 21, False))
                return True

            canvas.call = call
            with patch.object(host, 'editor_options', return_value={'pens': []}):
                await canvas.start_board()
            self.assertTrue(canvas.ready)

        asyncio.run(run())
