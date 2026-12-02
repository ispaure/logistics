"""The graph uses the active Notes route and retires its protected renderer."""

import asyncio
import unittest
from unittest.mock import patch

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
