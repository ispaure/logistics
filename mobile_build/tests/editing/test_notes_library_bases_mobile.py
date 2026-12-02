"""Exercise Base editing and retirement through the Notes mobile document host."""

import asyncio
import json
from threading import Event
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage
from features.notes_library.base_config import NEW_BASE
from features.notes_library.mobile.library_base import LibraryBase
from mobile.obsidian import open_vault
from mobile_build.tests.support import notes as fixtures

TEST_STAGE = TestStage.REGRESSION


class MobileBaseTests(TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    async def open_editor(self):
        browser = await open_vault(self.app, self.provider, "Vault")
        path = "Vault/Grid.base"
        (self.root / path).write_bytes(NEW_BASE)
        # Exercise the same admission guard the shared dispatcher calls. Supply the
        # detached catalog contract so the test is also runnable in the Bases checkout.
        index = browser.library.connection_index
        for name, value in [("files", []), ("changes", (0, set())), ("invalidate", None)]:
            self.enterContext(patch.object(index, name, create=True, return_value=value))
        self.assertTrue(await browser.open_embedded(path, LibraryBase.open))
        return browser, path

    def test_save_and_conflict_keep_the_presented_revision_and_draft(self):
        async def exercise():
            browser, path = await self.open_editor()
            self.addCleanup(browser.dispose)
            editor = browser.embedded
            self.assertTrue(editor.owns_document_swipes)
            editor.ready = True
            command = dict(action="rename_view", args={"name": "Inventory"})

            async def evaluate(source):
                if source == "Base.dirty()":
                    return True
                if source == "Base.draft()":
                    return json.dumps(command)
                return None

            with patch.object(editor.view, "evaluate_javascript", side_effect=evaluate):
                self.assertFalse(await browser.prepare_leave(confirm=lambda: asyncio.sleep(0, result="cancel")))
                self.assertTrue(await browser.prepare_leave(save=True))
                self.assertIn("Inventory", (self.root / path).read_text())
                command["args"]["name"] = "Newer"
                (self.root / path).write_bytes(NEW_BASE)
                self.assertFalse(await browser.prepare_leave(save=True))
                self.assertTrue(editor.dirty)
                self.assertIs(browser.embedded, editor)
                self.assertEqual((self.root / path).read_bytes(), NEW_BASE)

        self.run_async(exercise())

    def test_revocation_while_writing_retires_resource_after_worker(self):
        async def exercise():
            browser, path = await self.open_editor()
            editor, started, release = browser.embedded, Event(), Event()
            resource = editor.resource
            save = resource.save

            def delay(data, **kwargs):
                started.set()
                if not release.wait(4):
                    raise AssertionError("Blocked save did not retire")
                return save(data, **kwargs)

            command = json.dumps(dict(action="rename_view", args={"name": "After"}))
            editor.ready = editor.dirty = True
            with (
                patch.object(resource, "save", side_effect=delay),
                patch.object(editor.view, "evaluate_javascript", new=AsyncMock(return_value=command)),
            ):
                task = asyncio.create_task(editor.save())
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 3))
                    browser.dispose()
                    self.assertFalse(resource.closed)
                finally:
                    release.set()
                self.assertFalse(await task)
                self.assertTrue(resource.closed)
                self.assertEqual((self.root / path).read_bytes(), NEW_BASE)

        self.run_async(exercise())
