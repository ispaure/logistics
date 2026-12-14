"""Native folder work coalesces style changes and bounds scheduling overhead."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from collections import Counter
import unittest
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from mobile.ui.appearance import surfaces
from features.notes_library.mobile.sessions import open_library_session
from mobile_build.tests.support import notes as fixtures

TEST_STAGE = TestStage.REGRESSION


class FolderRenderingTests(unittest.TestCase):
    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    async def library(self, count=40):
        folder = self.vault / 'Many'
        folder.mkdir()
        for index in range(count):
            (folder / f'Note {index}.md').write_text('# Fixture')
        return await open_library_session(self.app, self.provider, 'Vault', 'documents')

    def test_reveal_extends_the_widget_page_and_reuses_mounted_rows(self):
        async def exercise():
            owner = await self.library(count=80)
            await owner.toggle_folder('Vault/Many')
            mounted = list(owner.rows.children[:-1])
            more = owner.rows.children[-1]
            expected = ['Vault/Many', *sorted(f'Vault/Many/Note {i}.md' for i in range(80))]
            self.assertEqual(len(mounted), 50)
            self.assertEqual(more.text, 'Show more notes')

            owner.selected_path = expected[-1]
            owner.render_tree(reveal=owner.selected_path)

            self.assertEqual(owner.shown, len(expected))
            self.assertEqual(owner.rows.children[:len(mounted)], mounted)
            self.assertIs(owner.rows.children[-1], more)
            paths = [button.tree_path for row in owner.rows.children[:-1]
                     for button in row.children if hasattr(button, 'tree_path')]
            self.assertEqual(paths, expected)
            self.assertTrue(owner.rows.children[-2]._notes_selected)
            owner.dispose()
        self.run_async(exercise())

    def test_new_folder_controls_paint_only_their_final_surface_style(self):
        async def exercise():
            owner = await self.library()
            painter = surfaces._surface_painter
            paint = painter.paint
            painted = []
            def record(impl, style):
                if painter.pending.get() is None:
                    painted.append(impl)
                return paint(impl, style)
            with patch.object(painter, 'paint', side_effect=record):
                await owner.toggle_folder('Vault/Many')
            self.assertGreater(len(painted), 40)
            self.assertEqual(max(Counter(painted).values()), 1)
            owner.dispose()
        self.run_async(exercise())

    def test_cached_native_rows_do_not_require_one_timer_per_row(self):
        async def exercise():
            owner = await self.library()
            await owner.toggle_folder('Vault/Many')
            rows = list(owner.rows.children)
            pauses = []
            sleep = asyncio.sleep
            async def pause(delay):
                pauses.append(delay)
                self.assertEqual(owner.rows.children, rows)
                await sleep(0)
            with patch('commonUtils.ui.native.text_size.native_backend', return_value='toga_android.widgets.box'), \
                 patch('features.notes_library.panels.mobile.tree_browsing.monotonic', return_value=0), \
                 patch('features.notes_library.panels.mobile.tree_browsing.asyncio.sleep', side_effect=pause):
                owner.render_tree()
                await owner.tree_task
            self.assertGreater(len(pauses), 0)
            self.assertLessEqual(len(pauses), (len(rows) + 7) // 8)
            self.assertEqual(owner.rows.children, rows)
            owner.dispose()
        self.run_async(exercise())
