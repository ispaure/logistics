"""Failure safety of the normal native PDF acceptance driver, without a device."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION


def driver():
    root = Path(__file__).resolve().parents[4]
    path = root / 'mobile_build/native_tests/tests/logisticsmobile/native_pdf_edge_checks.py'
    spec = importlib.util.spec_from_file_location('native_pdf_edge_guard_fixture', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def cleanup_fixture(fail):
    calls, proof = [], {}
    app = SimpleNamespace(editor_view=SimpleNamespace(session=SimpleNamespace(id='pdf')))
    canvas = SimpleNamespace(return_timer=object() if fail else None,
        scroll=SimpleNamespace(on_action=object() if fail else None, pending=None))
    def clear():
        calls.append('clear')
        if fail:
            raise ValueError('clear failed')
        progress = getattr(owner, '_provider_progress', None)
        assert getattr(progress, 'worker', None) is None
        return True
    def close(key):
        calls.append('close')
        return not fail
    def restore():
        calls.append('restore')
        app.editor_view.session.id = 'original'
    def show():
        calls.append('show')
        if fail:
            raise ValueError('show failed')
    app.close_session = close
    app.session_opener = lambda key: restore
    app.show_documents = show
    owner = SimpleNamespace(session=SimpleNamespace(id='pdf'), clear_private_reader=clear, cloud_busy=False)
    path = SimpleNamespace(unlink=lambda **kwargs: calls.append('unlink'))
    return app, owner, canvas, path, proof, calls


class NativePDFCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def test_primary_error_identity_survives_all_cleanup_failures(self):
        app, owner, canvas, path, proof, calls = cleanup_fixture(True)
        primary = AssertionError('PRIMARY native failure')
        with self.assertRaises(AssertionError) as caught:
            try:
                raise primary
            except BaseException as error:
                await driver().cleanup_pdf_fixture(app, owner, canvas, path, 'original', proof, error)
                raise
        self.assertIs(caught.exception, primary)
        self.assertIn('PDF cleanup', primary.__notes__[0])
        self.assertEqual(calls, ['clear', 'close', 'unlink', 'restore', 'show'])
        self.assertTrue(proof['original_session_restored'])
        self.assertEqual(len(proof['cleanup_errors']), 4)

    async def test_cleanup_only_failure_raises_after_all_actions(self):
        app, owner, canvas, path, proof, calls = cleanup_fixture(True)
        with self.assertRaisesRegex(AssertionError, 'PDF cleanup'):
            await driver().cleanup_pdf_fixture(app, owner, canvas, path, 'original', proof, None)
        self.assertEqual(calls, ['clear', 'close', 'unlink', 'restore', 'show'])
        self.assertTrue(proof['original_session_restored'])

    async def test_cleanup_waits_for_debounced_reading_progress(self):
        app, owner, canvas, path, proof, calls = cleanup_fixture(False)
        progress = owner._provider_progress = SimpleNamespace(worker=None)
        async def write_progress():
            await asyncio.sleep(.30)
            progress.worker = asyncio.current_task()
            try:
                await asyncio.sleep(.10)
                calls.append('progress saved')
            finally:
                progress.worker = None
        progress.task = asyncio.create_task(write_progress())
        self.addAsyncCleanup(asyncio.gather, progress.task)
        await driver().cleanup_pdf_fixture(app, owner, canvas, path, 'original', proof, None)
        self.assertEqual(calls, ['progress saved', 'clear', 'close', 'unlink', 'restore', 'show'])
        self.assertTrue(proof['callbacks_retired'])

    async def test_success_records_callback_retirement_and_session_restoration(self):
        app, owner, canvas, path, proof, calls = cleanup_fixture(False)
        await driver().cleanup_pdf_fixture(app, owner, canvas, path, 'original', proof, None)
        self.assertTrue(proof['callbacks_retired'])
        self.assertTrue(proof['original_session_restored'])
        self.assertEqual(proof['cleanup_errors'], [])


class NativePDFQueuedNavigationTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_finger_tap_dispatches_both_events_before_yielding(self):
        from mobile_build.native_tests.tests.logisticsmobile import notebook_link_probe
        timeline = []
        def obtain(down, timestamp, action, _count, _properties, coordinates, *_options):
            return SimpleNamespace(action=action, down=down, timestamp=timestamp, point=coordinates[0],
                                   recycle=lambda: None)
        motion = SimpleNamespace(ACTION_DOWN=0, ACTION_UP=1, PointerProperties=SimpleNamespace,
                                 PointerCoords=SimpleNamespace, obtain=obtain)
        def dispatch(event):
            timeline.append((event.action, event.down, event.timestamp, event.point.x, event.point.y))
        async def pause(_duration):
            timeline.append('yield')
        with patch.dict(sys.modules, {
            'java': SimpleNamespace(jarray=lambda _type: lambda count: [None] * count),
            'android.os': SimpleNamespace(SystemClock=SimpleNamespace(uptimeMillis=lambda: 1000)),
            'android.view': SimpleNamespace(MotionEvent=motion, InputDevice=SimpleNamespace(SOURCE_TOUCHSCREEN=1)),
        }), patch.object(notebook_link_probe, 'asyncio', SimpleNamespace(sleep=pause)):
            await notebook_link_probe.Probe.android_gesture(None, SimpleNamespace(dispatchTouchEvent=dispatch), [12, 34])
        self.assertEqual(timeline, [(0, 940, 940, 12, 34), (1, 940, 1000, 12, 34), 'yield'])

    async def test_zoomed_link_requires_the_current_hittable_target(self):
        state = dict(page=0, zoom=2, revision=7, point=[100, 160], center_link=True)
        bridge = AsyncMock(side_effect=[dict(state, revision=6), dict(state, center_link=False), state])
        canvas = SimpleNamespace(scroll=SimpleNamespace(js=bridge, revision=7))
        metrics = SimpleNamespace(density=2)
        native = SimpleNamespace(getResources=lambda: SimpleNamespace(getDisplayMetrics=lambda: metrics))
        proof = {}
        point = await driver().zoomed_center_link_point(canvas, native, proof)
        self.assertEqual(point, [200, 320])
        self.assertEqual(bridge.await_count, 3)
        self.assertEqual(proof['zoomed_center_target'], state)

    async def test_queued_jump_outliving_old_delay_is_drained_before_rejection(self):
        owner = SimpleNamespace(cloud_busy=False,
            crypt_reader=SimpleNamespace(pdf_navigation=SimpleNamespace(
                viewport=(400, 600), indices=(0,))))
        class Canvas:
            scroll = SimpleNamespace(pending=None)

            async def jump_link(self):
                await asyncio.sleep(.12)
                owner.cloud_busy = True
                await asyncio.sleep(.08)
                owner.crypt_reader.pdf_navigation.indices = (2,)
                owner.cloud_busy = False
        canvas = Canvas()
        task = asyncio.create_task(canvas.jump_link())
        self.addAsyncCleanup(self.retire_task, task)
        await asyncio.sleep(.08)
        self.assertEqual(owner.crypt_reader.pdf_navigation.indices, (0,))
        self.assertFalse(task.done())
        await driver().wait_pdf_idle(owner, canvas)
        self.assertTrue(task.done())
        self.assertEqual(owner.crypt_reader.pdf_navigation.indices, (2,))
        # A delayed wrong navigation must now fail the native rejection check.
        with self.assertRaises(AssertionError):
            self.assertEqual(owner.crypt_reader.pdf_navigation.indices[0], 0)

    async def retire_task(self, task):
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)
