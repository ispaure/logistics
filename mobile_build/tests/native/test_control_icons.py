"""Compact controls keep navigation, selection and editor ownership intact."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from mobile.app.application import LogisticsMobile
from mobile.ui.control_icons import apply_icon


class ControlIconTests(unittest.TestCase):
    def test_overflow_stays_neutral_when_browser_restyles_commands(self):
        from mobile.ui.control_icons import icon_button
        from mobile.files.browser_location import browser_command
        from mobile.ui.appearance.surfaces import surface
        for name in ('more', 'overflow'):
            button = icon_button(name, 'Actions')
            browser_command(button)
            self.assertEqual(button._impl._surface_roles[1], 'text')
            surface(button, foreground='accent')
            self.assertEqual(button._impl._surface_roles[1], 'text')

    def test_former_text_glyph_controls_use_named_icons(self):
        from mobile.files.search_panels import row_actions_button
        from mobile.documents.navigation_bar_items import menu_button
        from mobile.ui.control_icons import ICONS
        for name, symbol in (('row_actions', 'ellipsis'), ('menu', 'line.3.horizontal'),
                             ('remove', 'minus.circle')):
            self.assertEqual(ICONS[name][0], symbol)
        row = row_actions_button('Actions for Report.pdf')
        self.assertEqual((row.control_icon, row.text), ('row_actions', '⋯'))
        self.assertEqual(row.accessible_name, 'Actions for Report.pdf')
        # Row accessories keep the list's accent colour; generic overflow stays neutral.
        self.assertEqual(row._impl._surface_roles[1], 'accent')
        menu = menu_button(lambda widget: None, label='Browse files')
        self.assertEqual((menu.control_icon, menu.accessible_name), ('menu', 'Browse files'))

    def setUp(self):
        self.directory = TemporaryDirectory()
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')

    def tearDown(self):
        self.app.main_window.close()
        close_loop(self.app.loop)
        LogisticsMobile.storage_root = None
        self.directory.cleanup()

    def test_find_icon_opens_own_search_without_losing_unsaved_text(self):
        self.app.new_document(extension='md')
        owner = self.app.editor_view
        owner.editor.value = 'Keep this unsaved draft'
        find = next(button for row in owner.document_view.children for button in row.children
                    if getattr(button, 'control_icon', '') == 'find')
        find.on_press()
        self.assertIn(owner.search.box, owner.document_view.children)
        self.assertEqual(owner.editor.value, 'Keep this unsaved draft')
        self.assertEqual(find.accessible_name, 'Find and replace')
        self.assertEqual(owner.save_button.control_icon, 'save')

    def test_search_back_dismisses_only_search_and_restores_document_close(self):
        self.app.new_document(extension='txt')
        self.app.show_documents(edit=True)
        owner = self.app.editor_view
        owner.editor.value = 'Keep the draft'
        button = owner.document_view._reader_close_button
        owner.toggle_search()
        self.assertEqual(button.control_icon, 'back')
        self.assertEqual(button.accessible_name, 'Back to document')
        button.on_press()
        self.assertNotIn(owner.search.box, owner.document_view.children)
        self.assertIn(owner.session.id, self.app.workspace.sessions)
        self.assertEqual(owner.editor.value, 'Keep the draft')
        self.assertEqual(button.control_icon, 'close')
        self.assertFalse(getattr(self.app, '_document_close_tasks', {}))
        owner.toggle_search()
        self.assertTrue(self.app.routes.back())
        self.assertNotIn(owner.search.box, owner.document_view.children)
        self.assertIn(owner.session.id, self.app.workspace.sessions)

    def test_restyling_browser_back_preserves_disabled_state_and_history_handler(self):
        self.app.show_cloud(present=False)
        self.app.loop.run_until_complete(self.app.show_files())
        browser = self.app.file_browser
        button = browser.back_button
        handler = button.on_press
        enabled = button.enabled
        apply_icon(button, 'back', 'Go back')
        self.assertIs(button.on_press, handler)
        self.assertEqual(button.enabled, enabled)
        self.assertEqual(button.accessible_name, 'Go back')
        self.assertEqual(browser.previous.accessible_name, 'Previous results')
        self.assertEqual(browser.next.accessible_name, 'Next results')

    def test_repeated_file_skip_taps_do_not_skip_multiple_comics(self):
        import asyncio
        import toga
        from mobile.reading.reader_controls import ComicHeader
        async def exercise():
            started, release = asyncio.Event(), asyncio.Event()
            calls = []
            async def next_comic():
                calls.append('next')
                started.set()
                await release.wait()
            header = ComicHeader(toga.Button('More'), following=next_comic)
            header.sync(False, True)
            pending = header.following.on_press()
            await started.wait()
            try:
                self.assertFalse(header.following.enabled)
                await header.following.on_press()
                self.assertEqual(calls, ['next'])
            finally:
                release.set()
                await pending
            self.assertTrue(header.following.enabled)
            self.assertFalse(header.previous.enabled)
        self.app.loop.run_until_complete(exercise())
