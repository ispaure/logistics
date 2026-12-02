"""The graph uses the active Notes route and retires its protected renderer."""

import asyncio
import unittest
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from mobile.obsidian import open_vault
from mobile_build.tests.support import notes as fixtures

TEST_STAGE = TestStage.REGRESSION


class MobileGraphTests(unittest.TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    def test_drawer_action_native_back_and_provider_disposal(self):
        async def exercise():
            owner = await open_vault(self.app, self.provider, "Vault", "files")
            try:
                await owner.open_note("Vault/Home.md")
                for retire in (False, True):
                    owner.sidebar.show_sidebar()
                    owner.graph_button.on_press()
                    pane = owner.graph
                    self.assertIsNotNone(pane)
                    self.assertTrue(pane.current())
                    self.assertTrue(pane.view.page_swipes_at_edges)
                    for direction in (1, -1):
                        self.assertFalse(owner.sidebar.open_swipe(direction))
                        self.assertIsNone(owner.sidebar.side)
                    feed = pane.feed
                    self.assertIs(owner.file_action_view, pane.view)
                    gate = asyncio.Event()

                    async def delayed(script):
                        await gate.wait()
                        return feed.token

                    with patch.object(pane.web, "evaluate_javascript", new=delayed):
                        await asyncio.sleep(0)
                        if retire:
                            owner.dispose()
                        else:
                            self.assertTrue(self.app.routes.back())
                        gate.set()
                        await asyncio.sleep(0)
                    self.assertIsNone(owner.graph)
                    self.assertIsNone(pane.feed)
                    self.assertFalse(pane.view.children)
                    self.assertFalse(feed.openable("Vault/Home.md"))
                    await asyncio.to_thread(feed.thread.join, 3)
                    self.assertFalse(feed.thread.is_alive())
                    if not retire:
                        self.assertTrue(owner.valid())
                        self.assertEqual(owner.path, "Vault/Home.md")
            finally:
                owner.dispose()

        self.run_async(exercise())

    def test_switching_providers_discards_delayed_graph_actions(self):
        other_root = self.root / "Second provider"
        other_root.mkdir()
        (other_root / "Second.md").write_text("# Second vault")

        async def exercise():
            original = await open_vault(self.app, self.provider, "Vault", "files")
            self.addCleanup(original.dispose)
            await original.open_note("Vault/Home.md")
            original.graph_button.on_press()
            previous = original.graph
            old_feed = previous.feed
            entered, release = asyncio.Event(), asyncio.Event()

            async def delayed(script):
                if script == "window.notesGraph?.token":
                    return old_feed.token
                entered.set()
                try:
                    await release.wait()
                except asyncio.CancelledError:
                    # Model a native evaluator that still delivers its pending callback.
                    pass
                return '[{"kind":"open","path":"Vault/Projects/Plan.MD"}]'

            with patch.object(previous.web, "evaluate_javascript", new=delayed):
                await asyncio.wait_for(entered.wait(), 2)
                second = await open_vault(self.app, LocalFiles(other_root), "", "files")
                self.addCleanup(second.dispose)
                self.assertTrue(await second.open_note("Second.md"))
                release.set()
                await asyncio.wait_for(asyncio.shield(previous.task), 2)
            self.assertIsNone(previous.feed)
            self.assertFalse(previous.view.children)
            self.assertFalse(old_feed.openable("Vault/Home.md"))
            second.sidebar.show_sidebar()
            second.graph_button.on_press()
            self.assertTrue(second.graph.current())
            self.assertNotEqual(second.graph.feed.token, old_feed.token)
            self.assertFalse(second.graph.feed.openable("Vault/Projects/Plan.MD"))
            self.assertEqual(second.path, "Second.md")

        self.run_async(exercise())
