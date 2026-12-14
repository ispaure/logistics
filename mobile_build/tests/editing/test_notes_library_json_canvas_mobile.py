"""Canvas admission, privacy and revision conflicts in the mobile Notes lifecycle."""

import asyncio
import json
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from mobile_build.tests.support import notes as fixtures
from features.notes_library.mobile.library_sessions import open_library_session

TEST_STAGE = TestStage.REGRESSION


class MobileCanvasTests(TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    def test_a_placeholder_load_cannot_drop_the_subsequent_canvas_load(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, "Vault")
            path = owner.library.create("Board", extension="canvas")
            self.assertTrue(await owner.open_note(path))
            editor = owner.embedded
            started, release, complete = asyncio.Event(), asyncio.Event(), asyncio.Event()
            calls = []

            async def dom(method, *args):
                calls.append(method)
                if len(calls) == 1:
                    started.set()
                    await release.wait()
                    return None
                complete.set()
                return True

            with patch.object(editor, "call", side_effect=dom):
                editor.loaded(url="about:blank")
                editor.loaded()
                await asyncio.wait_for(started.wait(), 2)
                editor.loaded(url=editor.base)
                release.set()
                await asyncio.wait_for(complete.wait(), 2)
                self.assertTrue(editor.ready)
                self.assertEqual(calls, ["start", "start"])
                self.assertNotEqual(owner.notice.text, "Canvas could not load.")
            owner.dispose()

        self.run_async(exercise())

    def test_normal_dispatch_cancel_leave_conflict_and_lock_retire_the_draft(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, "Vault")
            path = owner.library.create("Board", extension="canvas")
            self.assertTrue(await owner.open_note(path))
            editor = owner.embedded
            self.assertEqual(editor.kind, "canvas")
            self.assertFalse(owner.sidebar.opening_swipes_enabled())
            self.assertTrue(editor.owns_document_swipes)
            projection = dict(
                nodes=[
                    dict(
                        id="note",
                        type="text",
                        text="Draft",
                        x=-30,
                        y=15,
                        width=200,
                        height=90,
                    )
                ],
                edges=[],
            )
            version = 1
            saved = 0

            async def dom(name, *args):
                nonlocal saved
                if name == "state":
                    return json.dumps({"dirty": version != saved})
                if name == "snapshot":
                    return json.dumps(dict(version=version, data=projection))
                if name == "didSave":
                    saved = args[0]

            editor.ready = True
            with patch.object(editor, "call", side_effect=dom):
                self.assertFalse(
                    await owner.prepare_leave(
                        confirm=lambda: asyncio.sleep(0, result="cancel")
                    )
                )
                self.assertTrue(await editor.save())
                self.assertFalse(editor.dirty)
                self.assertEqual(
                    json.loads((self.root / path).read_bytes())["nodes"][0]["id"],
                    "note",
                )
                version += 1
                (self.root / path).write_text('{"external":true}')
                self.assertFalse(await owner.prepare_leave(save=True))
                self.assertIs(owner.embedded, editor)
                self.assertTrue(editor.dirty)
                self.assertEqual(
                    json.loads((self.root / path).read_text()), {"external": True}
                )
                owner.dispose()
                self.assertFalse(editor.ready)
                self.assertIsNone(editor.source)
                self.assertTrue(editor.resource.closed)

        self.run_async(exercise())

    def test_revocation_during_save_never_replaces_disk_or_publishes_to_retired_view(
        self,
    ):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, "Vault")
            path = owner.library.create("Board", extension="canvas")
            self.assertTrue(await owner.open_note(path))
            editor = owner.embedded
            original = (self.root / path).read_bytes()
            editor.ready = True
            started, release = Event(), Event()
            write = editor.resource.save

            def delayed(data, **kw):
                started.set()
                if not release.wait(4):
                    raise AssertionError("Worker did not retire")
                return write(data, **kw)

            async def dom(name, *args):
                self.assertEqual(name, "snapshot")
                return '{"version":1,"data":{"nodes":[],"edges":[]}}'

            with (
                patch.object(editor.resource, "save", side_effect=delayed),
                patch.object(editor, "call", side_effect=dom),
            ):
                task = asyncio.create_task(editor.save())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 3))
                    owner.dispose()
                    self.assertFalse(editor.resource.closed)
                finally:
                    release.set()
                self.assertFalse(await task)
                self.assertTrue(editor.resource.closed)
            self.assertEqual((self.root / path).read_bytes(), original)

        self.run_async(exercise())
