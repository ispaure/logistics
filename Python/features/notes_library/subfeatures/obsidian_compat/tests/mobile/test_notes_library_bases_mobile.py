"""Exercise Base editing and retirement through the Notes mobile document host."""

import asyncio
import json
from threading import Event
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage
from features.notes_library.subfeatures.obsidian_compat.bases.config import NEW_BASE
from features.notes_library.mobile.sessions import open_library_session
from mobile_build.tests.support import notes as fixtures

TEST_STAGE = TestStage.REGRESSION


class MobileBaseTests(TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    async def open_editor(self):
        browser = await open_library_session(self.app, self.provider, "Vault")
        path = browser.library.create("Grid", extension="base")
        self.assertTrue(await browser.open_note(path))
        self.assertEqual(browser.embedded.kind, "base")
        names = {row["name"] for row in browser.embedded.model["rows"]}
        self.assertTrue({"Home.md", "Plan.MD", "Grid.base"} <= names)
        self.assertNotIn("private.md", names)
        return browser, path

    def test_blank_native_page_cannot_acknowledge_initial_table(self):
        async def exercise():
            browser, _ = await self.open_editor()
            self.addCleanup(browser.dispose)
            editor = browser.embedded
            editor.startup.cancel()
            await asyncio.gather(editor.startup, return_exceptions=True)
            token = editor.bridge.rstrip("/").rsplit("/", 1)[-1]
            evaluate = AsyncMock(side_effect=[None, token, True])
            with patch.object(editor.view, "evaluate_javascript", evaluate):
                await editor.load(token)
            self.assertTrue(editor.ready)
            self.assertEqual([call.args[0] for call in evaluate.await_args_list[:2]], ["window.Base?.token"] * 2)
            self.assertIn("Base.draw", evaluate.await_args_list[2].args[0])
            self.assertTrue(editor.navigate(editor.view, "app-document://logistics.invalid/bases/"))
            self.assertFalse(editor.navigate(editor.view, "https://example.org/"))

        self.run_async(exercise())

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
