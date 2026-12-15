"""Notebook host actions retain document identity across native decisions/failures."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from mobile_build.tests.support.notebooks import create_notebook, create_storage_notebook_app, draw_stroke
from features.notebooks.documents.mobile.workspace import install_notebook_controls, show_notebook_in_folder


class NotebookHostStorageTests(unittest.TestCase):
    def setUp(self):
        self.app, self.client, self.provider = create_storage_notebook_app(self)

    def test_paper_appearance_persists_without_editing_the_notebook(self):
        from mobile.files.browser_preview import dark_notebook_thumbnails
        from mobile.app.preferences import Preferences
        panel = create_notebook(self, private=False)
        before = panel.document.resource.read()
        self.assertEqual(panel.state()['paper_appearance'], 'system')
        self.assertFalse(dark_notebook_thumbnails(self.app))
        self.app.loop.run_until_complete(panel.perform(dict(op='paper-appearance', appearance='dark')))
        self.assertEqual(panel.state()['paper_appearance'], 'dark')
        self.assertTrue(dark_notebook_thumbnails(self.app))
        self.assertEqual(Preferences(self.app.private_root).values['notebook_paper_appearance'], 'dark')
        panel.web.evaluate_javascript.assert_awaited_with('window.notebookPaperAppearanceUpdate("dark", "")')
        self.assertFalse(panel.document.dirty)
        self.assertEqual(panel.document.resource.read(), before)

    def test_pdf_paper_choice_redraws_pdf_thumbnails(self):
        from features.reading.pdf.reader.mobile.paper import choose_paper_appearance
        from mobile.files.browser_preview import PaperThumbnails, dark_paper_thumbnails
        self.assertEqual(dark_paper_thumbnails(self.app), PaperThumbnails(notebook=False, pdf=False))
        with patch('services.mobile_prompts.choose', AsyncMock(return_value='dark')), \
                patch('features.notebooks.documents.mobile.workspace.refresh_notebook_previews') as refresh:
            self.assertTrue(self.app.loop.run_until_complete(choose_paper_appearance(self.app)))
        refresh.assert_called_once_with(self.app)
        self.assertEqual(dark_paper_thumbnails(self.app), PaperThumbnails(notebook=False, pdf=True))
        with patch('services.mobile_prompts.choose', AsyncMock(return_value='cancel')):
            self.assertFalse(self.app.loop.run_until_complete(choose_paper_appearance(self.app)))
        self.assertEqual(self.app.preferences.values['pdf_paper_appearance'], 'dark')

    def test_canvas_html_loads_after_host_attachment_on_open_and_reopen(self):
        import toga
        from features.notebooks.documents.mobile.workspace import open_notebook
        attached = []
        original = toga.WebView.set_content
        def load(web, *args, **kwargs):
            if args[0] == 'https://logistics.invalid/notebooks/':
                attached.append(web.window is self.app.main_window)
            return original(web, *args, **kwargs)
        with patch.object(toga.WebView, 'set_content', new=load):
            panel = create_notebook(self, private=False)
            key = panel.key
            self.assertEqual(attached, [True])
            self.assertTrue(self.app.close_session(panel.session.id))
            self.assertTrue(self.app.loop.run_until_complete(open_notebook(self.app, key=key)))
            self.assertEqual(attached, [True, True])

    def test_cancel_keeps_dirty_source_recovery_and_open_session(self):
        panel = create_notebook(self, private=False)
        draw_stroke(panel)
        document = panel.document
        original = document.resource.read()
        with patch.object(self.app.main_window, 'dialog', AsyncMock(return_value='cancel')):
            self.assertFalse(self.app.loop.run_until_complete(panel.delete_document()))
        self.assertEqual(document.resource.read(), original)
        self.assertTrue(document.dirty)
        self.assertFalse(panel.busy)
        self.assertIn(panel.session.id, self.app.workspace.sessions)
        self.assertTrue((document.recovery.root / document.key).exists())

    def test_local_and_private_source_deletion_retires_only_that_session(self):
        for private in (False, True):
            with self.subTest(private=private):
                panel = create_notebook(self, private=private)
                document, session = panel.document, panel.session
                physical = document.resource.provider._physical(document.resource.path)
                recovery = document.recovery
                with patch.object(self.app.main_window, 'dialog', AsyncMock(return_value='delete')):
                    self.assertTrue(self.app.loop.run_until_complete(panel.delete_document()))
                self.assertFalse(physical.exists())
                self.assertTrue(panel.closed)
                self.assertNotIn(session.id, self.app.workspace.sessions)
                if recovery:
                    self.assertFalse((recovery.root / document.key).exists())

    def test_changed_source_and_revoked_credentials_preserve_dirty_draft(self):
        for failure in ('changed', 'revoked'):
            panel = create_notebook(self, private=failure == 'revoked')
            draw_stroke(panel)
            document = panel.document
            physical = document.resource.provider._physical(document.resource.path)
            if failure == 'changed':
                physical.write_bytes(b'external replacement')
            else:
                self.client.generation += 1
            expected = physical.read_bytes()
            with patch.object(self.app.main_window, 'dialog', AsyncMock(return_value='delete')):
                with self.assertRaises((ValueError, OSError)):
                    self.app.loop.run_until_complete(panel.delete_document())
            self.assertEqual(physical.read_bytes(), expected)
            self.assertFalse(document.source_deleted)
            self.assertTrue(document.dirty)
            self.assertFalse(panel.closed)
            self.assertFalse(panel.busy)

    def test_multiple_windows_before_or_during_confirmation_block_deletion(self):
        panel = create_notebook(self, private=False)
        document = panel.document
        hosts = self.app.scene_manager.owners.hosts
        with patch.object(self.app.scene_manager.owners, 'hosts', {**hosts, 'other': object()}), \
                patch.object(self.app.main_window, 'dialog', AsyncMock(return_value='delete')) as dialog:
            with self.assertRaisesRegex(ValueError, 'other app windows'):
                self.app.loop.run_until_complete(panel.delete_document())
            dialog.assert_not_awaited()
        async def opened_window(dialog):
            self.app.scene_manager.owners.hosts = {**hosts, 'other': object()}
            return 'delete'
        try:
            with patch.object(self.app.main_window, 'dialog', side_effect=opened_window):
                with self.assertRaisesRegex(ValueError, 'other app windows'):
                    self.app.loop.run_until_complete(panel.delete_document())
        finally:
            self.app.scene_manager.owners.hosts = hosts
        self.assertTrue(document.resource.check())
        self.assertFalse(panel.busy)

    def test_retired_or_replaced_document_during_confirmation_is_not_deleted(self):
        panel = create_notebook(self, private=False)
        original = panel.document
        replacement = Mock()
        async def retarget(dialog):
            panel.document = replacement
            return 'delete'
        try:
            with patch.object(self.app.main_window, 'dialog', side_effect=retarget):
                self.assertFalse(self.app.loop.run_until_complete(panel.delete_document()))
            replacement.delete.assert_not_called()
            self.assertTrue(original.resource.check())
        finally:
            panel.document = original
        self.assertFalse(panel.busy)

    def test_recovery_failure_retains_draft_and_retry_never_deletes_replacement_file(self):
        panel = create_notebook(self, private=False)
        draw_stroke(panel)
        document = panel.document
        physical = document.resource.provider._physical(document.resource.path)
        with patch.object(self.app.main_window, 'dialog', AsyncMock(return_value='delete')):
            with patch.object(document.recovery, 'delete', side_effect=OSError('disk busy')):
                with self.assertRaisesRegex(OSError, 'file deleted, but recovery cleanup failed'):
                    self.app.loop.run_until_complete(panel.delete_document())
            self.assertTrue(document.source_deleted)
            self.assertFalse(physical.exists())
            self.assertTrue(document.dirty)
            self.assertFalse(panel.closed)
            self.assertIn(panel.session.id, self.app.workspace.sessions)
            physical.write_bytes(b'another writer created a new file')
            self.assertTrue(self.app.loop.run_until_complete(panel.delete_document()))
        self.assertEqual(physical.read_bytes(), b'another writer created a new file')
        self.assertFalse((document.recovery.root / document.key).exists())

    def test_failed_history_cleanup_can_be_retried_after_source_and_recovery_deleted(self):
        panel = create_notebook(self, private=False)
        document = panel.document
        with patch.object(self.app.main_window, 'dialog', AsyncMock(return_value='delete')):
            with patch.object(self.app.recent_documents, 'forget', side_effect=OSError('history busy')):
                with self.assertRaisesRegex(OSError, 'history busy'):
                    self.app.loop.run_until_complete(panel.delete_document())
            self.assertFalse(panel.closed)
            self.assertFalse(panel.busy)
            self.assertTrue(document.source_deleted)
            self.assertTrue(self.app.loop.run_until_complete(panel.delete_document()))
        self.assertTrue(panel.closed)

    def test_show_in_folder_delegates_to_host_and_ignores_retired_views(self):
        panel = create_notebook(self, private=False)
        with patch('mobile.documents.sources.show_in_folder', AsyncMock(return_value=True)) as show:
            self.assertTrue(self.app.loop.run_until_complete(show_notebook_in_folder(panel)))
            show.assert_awaited_once_with(self.app, panel.session, panel)
            panel.closed = True
            self.assertFalse(self.app.loop.run_until_complete(show_notebook_in_folder(panel)))
            self.assertEqual(show.await_count, 1)
            panel.closed = False

    def test_ios_chrome_exposes_native_shortcuts_and_preserves_canvas_queue(self):
        native = type('Native', (), {'__module__': 'toga_iOS.fixture'})()
        class Panel(SimpleNamespace):
            pass  # Match real notebook owners, which support native-tool weakrefs.
        from mobile.app.composition.notebooks import notebook_host
        app = SimpleNamespace(active_host=True)
        app.notebook_host = notebook_host(app)
        panel = Panel(view=SimpleNamespace(_impl=native), closed=False,
            app=app, web=Mock(evaluate_javascript=AsyncMock()))
        controls = []
        def button(icon, label, **kwargs):
            control = Mock(icon=icon, label=label, **kwargs)
            controls.append(control)
            return control
        with patch('mobile.ui.control_icons.icon_button', side_effect=button), \
                patch('mobile.ui.action_menu.FeatureCommands') as menu, patch('toga.Box'):
            install_notebook_controls(panel)
        self.assertIs(panel.view._reader_close_button, controls[0])
        self.assertEqual([b.label for b in panel.view._native_reader_buttons()],
            ['Pages Overview', 'Page template and layers', 'View and input', 'Notebook actions'])
        for control, name in zip(controls[:4], ('library', 'pages', 'layers', 'view')):
            self.app.loop.run_until_complete(control.on_press())
            panel.web.evaluate_javascript.assert_awaited_with('window.notebookNativeAction?.("' + name + '")')
        actions = dict(menu.call_args.args[2])
        self.app.loop.run_until_complete(actions['Save']())
        panel.web.evaluate_javascript.assert_awaited_with('window.notebookNativeAction?.("save")')
        web = panel.web
        before = web.evaluate_javascript.await_count
        panel.closed = True
        self.app.loop.run_until_complete(actions['Delete document…']())
        panel.closed = False
        panel.app.active_host = False
        self.app.loop.run_until_complete(actions['Save']())
        panel.app.active_host = True
        panel.web = None
        self.app.loop.run_until_complete(actions['Save']())
        self.assertEqual(before, web.evaluate_javascript.await_count)
