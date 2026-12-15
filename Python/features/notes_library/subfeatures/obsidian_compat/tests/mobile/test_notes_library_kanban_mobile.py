"""Exercise Kanban boards through the Notes mobile document host."""

import asyncio
import json
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from commonUtils.testing.stages import TestStage
from features.notes_library.subfeatures.obsidian_compat.plugins.kanban.board import NEW_KANBAN
from features.notes_library.mobile.sessions import open_library_session
from mobile_build.tests.support import notes as fixtures

TEST_STAGE = TestStage.REGRESSION


class MobileKanbanTests(TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    async def open_board(self):
        browser = await open_library_session(self.app, self.provider, "Vault")
        self.addCleanup(browser.dispose)
        path = browser.library.create("Tasks", extension="kanban")
        self.assertTrue(path.endswith("Tasks.md"))
        self.assertEqual((self.root / path).read_bytes(), NEW_KANBAN)
        self.assertTrue(await browser.open_note(path))
        editor = browser.embedded
        self.assertEqual(editor.kind, "kanban")
        # Horizontal swipes scroll the lists; they never open the Files or Links drawers.
        self.assertTrue(editor.owns_document_swipes)
        self.assertFalse(browser.sidebar.opening_swipes_enabled())
        self.assertEqual([lane["title"] for lane in editor.model["lanes"]], ["To do", "In progress", "Done"])
        return browser, editor, path

    async def run_command(self, editor, action, **args):
        """Send one page command through the bridge as the touch surface does."""
        payload = json.dumps(dict(action=action, args=dict(args, stamp=editor.model["stamp"])))
        drawn = []

        async def evaluate(source):
            if source == "Kanban.payload()":
                return payload
            drawn.append(source)
            return True

        with patch.object(editor.view, "evaluate_javascript", side_effect=evaluate):
            self.assertTrue(await editor.perform())
        self.assertTrue(any("Kanban.draw(" in source for source in drawn), drawn)
        return drawn

    def test_handshake_draws_the_board_and_keeps_navigation_inside(self):
        async def exercise():
            _, editor, _ = await self.open_board()
            editor.startup.cancel()
            await asyncio.gather(editor.startup, return_exceptions=True)
            token = editor.bridge.rstrip("/").rsplit("/", 1)[-1]
            evaluate = AsyncMock(side_effect=[None, token, True])
            with patch.object(editor.view, "evaluate_javascript", evaluate):
                await editor.load(token)
            self.assertTrue(editor.ready)
            calls = [call.args[0] for call in evaluate.await_args_list]
            self.assertEqual(calls[:2], ["window.Kanban?.token"] * 2)
            self.assertIn("Kanban.draw(", calls[2])
            self.assertTrue(editor.navigate(editor.view, "app-document://logistics.invalid/kanban/"))
            self.assertFalse(editor.navigate(editor.view, "https://example.org/"))

        self.run_async(exercise())

    def test_touch_commands_add_move_and_undo_cards_in_the_file(self):
        async def exercise():
            _, editor, path = await self.open_board()
            await self.run_command(editor, "addCard", lane=0, text="Ship the board")
            self.assertIn("- [ ] Ship the board", (self.root / path).read_text())
            # A hold-drag drop into the complete list checks the card.
            await self.run_command(editor, "moveCard", lane=0, card=0, toLane=2, position=0)
            text = (self.root / path).read_text()
            self.assertIn("- [x] Ship the board", text)
            self.assertLess(text.index("## Done"), text.index("Ship the board"))
            self.assertEqual(editor.model["lanes"][2]["cards"][0]["text"], "Ship the board")
            await self.run_command(editor, "undo")
            self.assertIn("- [ ] Ship the board", (self.root / path).read_text())

        self.run_async(exercise())

    def test_stale_board_reloads_with_a_notice_and_keeps_the_outside_edit(self):
        async def exercise():
            _, editor, path = await self.open_board()
            stale = editor.model["stamp"]
            outside = NEW_KANBAN.decode().replace("## To do\n", "## To do\n\n- [ ] Edited elsewhere\n")
            (self.root / path).write_text(outside)
            # The touched list differs from the drawn one, so the command is refused.
            payload = json.dumps(dict(action="addCard", args=dict(lane=0, text="Mine", stamp=stale)))
            calls = []

            async def evaluate(source):
                calls.append(source)
                return payload if source == "Kanban.payload()" else True

            with patch.object(editor.view, "evaluate_javascript", side_effect=evaluate):
                self.assertTrue(await editor.perform())
            self.assertEqual((self.root / path).read_text(), outside)
            self.assertIn("changed in another app", editor.model["notice"])
            self.assertEqual(editor.model["lanes"][0]["cards"][0]["text"], "Edited elsewhere")
            # An untouched list still accepts a command made against the older drawing.
            await self.run_command(editor, "addCard", lane=1, text="Also mine")
            self.assertIn("- [ ] Also mine", (self.root / path).read_text())

        self.run_async(exercise())

    def test_card_link_opens_the_resolved_note(self):
        async def exercise():
            browser, editor, _ = await self.open_board()
            payload = json.dumps(dict(action="open", args=dict(target="Home")))
            with (
                patch.object(editor.view, "evaluate_javascript", new=AsyncMock(return_value=payload)),
                patch.object(browser, "open_note", new=AsyncMock(return_value=True)) as open_note,
            ):
                self.assertTrue(await editor.perform())
            open_note.assert_awaited_once_with("Home", resolve_link=True)

        self.run_async(exercise())
