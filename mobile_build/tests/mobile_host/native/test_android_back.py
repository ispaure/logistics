"""Android Back policy with real retained panels on Toga's dummy backend."""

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
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import toga
from mobile.app.application import LogisticsMobile


class AndroidBackTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        LogisticsMobile.storage_root = Path(self.directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)
        self.routes = self.app.routes
        self.app.show_documents(destination='documents')
        self.app.show_cloud(present=False)

    def settle(self):
        async def wait():
            if self.routes.back_task is not None:
                await self.routes.back_task
            await asyncio.sleep(0)
        self.app.loop.run_until_complete(wait())

    def test_documents_search_back_restores_collection_before_returning_home(self):
        for query in ('', 'note'):
            with self.subTest(query=query):
                app = self.app
                app.show_documents_hub()
                app.document_view_buttons['Recent'].on_press()
                app.open_document_search()
                app.document_search.value = query
                self.assertTrue(self.routes.system_back())
                self.assertEqual(app.native_host.state.destination, 'documents')
                self.assertFalse(app.documents_search_open)
                self.assertIsNone(app.document_search.parent)
                self.assertEqual(list(app.document_results.children), [app.document_recent_list])
                self.assertTrue(self.routes.system_back())
                self.assertEqual(app.native_host.state.destination, 'home')

    def test_workspace_notes_browse_back_returns_to_entry_overview(self):
        from commonUtils.runtime.resources.local import LocalFiles
        app = self.app
        local = app.private_root / 'LocalFiles' / 'Notes'
        (local / '.obsidian').mkdir(parents=True)
        (local / 'Child').mkdir()
        (local / 'note.md').write_text('# Notes')
        crypt_label = 'Notes - Encrypted Copy'
        # The provider is a fixture; the LocalCrypt entry/navigation path is real.
        with patch.object(app, 'existing_crypt_locations', return_value={crypt_label: LocalFiles(local)}):
            for width in (390, 840, 1100):
                for kind, label, path in (('local', 'Local files', 'Notes'), ('crypt', crypt_label, '')):
                    for toolbar in (False, True):
                        with self.subTest(width=width, kind=kind, toolbar=toolbar), \
                                patch.object(app.adaptive, 'width', return_value=width), \
                                patch.object(app.main_window, 'dialog', new_callable=AsyncMock, return_value='cancel') as dialog:
                            app.show_workspaces()
                            overview = app.body
                            entry = dict(source='Local' if kind == 'local' else 'LocalCrypt',
                                         kind=kind, value=path if kind == 'local' else label, name='Notes')
                            self.assertTrue(app.loop.run_until_complete(app.open_picker_folder(entry)))
                            dialog.assert_not_awaited()
                            self.assertEqual(app.files_view._folder_entry_location, (label, path))
                            app.loop.run_until_complete(app.browser_file_folder(
                                next(row for row in app.file_rows.values() if row['name'] == 'Child')))
                            self.assertTrue(self.routes.system_back())
                            self.settle()
                            self.assertEqual(app.file_path, path)
                            self.assertIsNot(app.body, overview)
                            if toolbar:
                                app.file_browser.location_bar.parent_button.on_press()
                            else:
                                self.assertTrue(self.routes.system_back())
                            self.settle()
                            self.assertIs(app.body, overview)
                            self.assertFalse(app.routes.screens['files'])

    def test_hub_open_file_back_retraces_folders_and_returns_to_origin(self):
        app = self.app
        (app.private_root / 'LocalFiles' / 'Parent' / 'Child').mkdir(parents=True)
        for destination in ('home', 'documents'):
            with self.subTest(destination=destination):
                app.show_home() if destination == 'home' else app.show_documents_hub()
                origin = app.body
                self.assertTrue(app.loop.run_until_complete(app.open_hub_file()))
                drawer = app.adaptive.browser(destination)
                panel = app.body
                app.loop.run_until_complete(drawer.open_folder({'path': 'Parent'}))
                app.loop.run_until_complete(drawer.open_folder({'path': 'Parent/Child'}))
                drawer.browser.search.value = 'missing'
                self.assertTrue(self.routes.system_back())
                self.assertEqual(drawer.browser.search.value, '')
                self.assertEqual(drawer.folder, 'Parent/Child')
                if drawer.browser.search_open:
                    self.assertTrue(self.routes.system_back())
                    self.assertFalse(drawer.browser.search_open)
                for expected in ('Parent', ''):
                    self.assertTrue(self.routes.system_back())
                    self.settle()
                    self.assertEqual(drawer.folder, expected)
                    self.assertIs(app.body, panel)
                self.assertTrue(self.routes.system_back())
                self.settle()
                self.assertIs(app.body, origin)
                self.assertEqual(app.native_host.state.destination, destination)

    def test_hub_browser_root_arrow_returns_to_origin(self):
        app = self.app
        for destination in ('home', 'documents'):
            with self.subTest(destination=destination):
                app.show_home() if destination == 'home' else app.show_documents_hub()
                origin = app.body
                self.assertTrue(app.loop.run_until_complete(app.open_hub_file()))
                drawer = app.adaptive.browser(destination)
                self.assertTrue(drawer.parent_button.enabled)
                self.assertEqual(drawer.parent_button.control_icon, 'back')
                drawer.parent_button.on_press()
                self.settle()
                self.assertIs(app.body, origin)
                self.assertEqual(app.native_host.state.destination, destination)

    def test_folder_toolbar_root_returns_to_explicit_workspace_origin(self):
        app = self.app
        (app.private_root / 'LocalFiles' / 'navigation').mkdir(parents=True)
        self.assertTrue(app.loop.run_until_complete(app.show_files()))
        app.show_view(toga.Label('Earlier reader'), destination='files', route='earlier-reader')
        app.show_workspaces()
        self.assertTrue(app.loop.run_until_complete(app.show_files(location=('Local files', ''))))
        browser = app.file_browser
        browser.history.clear()
        folder = next(entry for entry in browser.entries if entry.label == 'navigation')
        app.loop.run_until_complete(browser.activate_entry(folder))
        self.assertEqual(app.file_path, 'navigation')
        browser.location_bar.parent_button.on_press()
        self.settle()
        self.assertEqual(app.file_path, '')
        browser.location_bar.parent_button.on_press()
        self.settle()
        self.assertFalse(self.routes.screens['files'])
        self.assertEqual(app.native_host.state.destination, 'files')

    def test_folder_toolbar_back_retraces_search_and_previous_location(self):
        app = self.app
        root = app.private_root / 'LocalFiles'
        (root / 'First').mkdir(parents=True)
        (root / 'Second/Deep').mkdir(parents=True)
        app.loop.run_until_complete(app.show_files(local_root=True))
        app.loop.run_until_complete(app.browser_file_location(('Local files', 'First')))
        app.loop.run_until_complete(app.browser_file_location(('Local files', 'Second/Deep')))
        browser = app.file_browser
        button = browser.location_bar.parent_button
        self.assertEqual(button.control_icon, 'back')
        browser.inline_search = True
        browser.open_search()
        browser.search.value = 'missing'
        for query, opened in (('', True), ('', False)):
            button.on_press()
            self.settle()
            self.assertEqual(browser.search.value, query)
            self.assertEqual(browser.search_open, opened)
            self.assertEqual(app.file_path, 'Second/Deep')
        button.on_press()
        self.settle()
        self.assertEqual(app.file_path, 'First')

    def test_each_tab_root_returns_home_then_defers_to_android(self):
        self.app.show_documents_hub()
        callback = Mock()
        self.routes.back_callback = callback
        for destination in ('files', 'documents', 'chat', 'settings'):
            with self.subTest(destination=destination):
                self.app.select_destination(destination)
                self.app.native_host.activate(destination)
                self.routes.selection_changed()
                self.assertTrue(callback.setEnabled.call_args.args[0])
                self.assertTrue(self.routes.system_back())
                self.assertEqual(self.app.native_host.state.destination, 'home')
                self.assertFalse(callback.setEnabled.call_args.args[0])
                self.assertFalse(self.routes.system_back())
        self.routes.back_callback = None

    def test_workspace_entry_back_returns_to_overview_after_child_history(self):
        app = self.app
        (app.private_root / 'LocalFiles' / 'Projects' / 'Child').mkdir(parents=True)
        app.show_workspaces()
        app.loop.run_until_complete(app.browse_hub_folder('Projects'))
        app.loop.run_until_complete(app.browser_file_folder(
            next(row for row in app.file_rows.values() if row['name'] == 'Child')))
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertEqual(app.file_path, 'Projects')
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertFalse(self.routes.screens['files'])
        self.assertEqual(app.native_host.state.destination, 'files')

    def test_nested_settings_back_and_tab_switch_keep_independent_stacks(self):
        self.app.show_settings()
        with patch.object(self.app.adaptive, 'content_width', return_value=390):
            nav = self.app.settings_navigation
            nav.reflow()
            nav.choose('Appearance')
            self.app.text_font_size_choice.value = '24'
            self.app.show_view(toga.Label('Connections'), route='connections')
            self.app.native_host.activate('files')
            self.assertTrue(self.routes.system_back())
            self.assertEqual(self.app.native_host.state.destination, 'home')
            self.app.native_host.activate('settings')
            self.assertTrue(self.routes.system_back())
            self.assertEqual(self.routes.screens['settings'][-1][0], 'settings-category')
            self.assertEqual(self.app.text_font_size_choice.value, '24')
            self.assertTrue(self.routes.system_back())
            self.assertFalse(self.routes.screens['settings'])
            self.assertTrue(self.routes.system_back())
            self.assertEqual(self.app.native_host.state.destination, 'home')

    def test_action_handoff_returns_to_source_tab_after_tools_and_tab_switches(self):
        app = self.app
        app.show_view(toga.Label('Folder listing'), destination='files', route='browser')
        origin = app.body
        app.show_view(toga.Label('Opened file'), destination='documents', route='opened-file')
        app.show_view(toga.Label('Reader tools'), route='tools')
        app.select_destination('settings')
        app.native_host.activate('settings')
        app.select_destination('documents')
        app.native_host.activate('documents')
        self.routes.selection_changed()
        self.assertTrue(self.routes.system_back())
        self.assertEqual(app.native_host.state.destination, 'documents')
        with patch.object(self.routes, 'guard', return_value=False):
            self.assertTrue(self.routes.system_back())
            self.assertEqual(app.native_host.state.destination, 'documents')
        self.assertTrue(self.routes.system_back())
        self.assertEqual(app.native_host.state.destination, 'files')
        self.assertIs(app.body, origin)

    def test_replacing_destination_root_discards_old_action_origin(self):
        app = self.app
        app.show_view(toga.Label('Origin'), destination='files', root=True)
        app.show_view(toga.Label('Opened file'), destination='documents', route='opened-file')
        self.assertIn(('documents', 'opened-file'), self.routes.origins)
        app.show_documents_hub()
        self.assertNotIn(('documents', 'opened-file'), self.routes.origins)
        self.assertTrue(self.routes.system_back())
        self.assertEqual(app.native_host.state.destination, 'home')

    def test_entering_folder_browser_keeps_folder_hub_as_its_parent(self):
        app = self.app
        app.loop.run_until_complete(app.show_files())
        self.assertTrue(self.routes.back())
        self.assertEqual(app.native_host.state.destination, 'files')
        self.assertFalse(self.routes.screens['files'])

    def test_search_route_returns_to_retained_folder_before_history_and_hub(self):
        app = self.app
        app.loop.run_until_complete(app.show_files())
        root = app.private_root / 'LocalFiles'
        (root / 'First').mkdir()
        (root / 'Second').mkdir()
        for folder in ('First', 'Second'):
            self.assertTrue(app.loop.run_until_complete(app.browser_file_location(('Local files', folder))))
        browser = app.file_browser
        panel = app.body
        browser.open_search()
        browser.search.value = 'missing'
        self.assertIsNot(app.body, panel)
        self.assertTrue(self.routes.system_back())
        self.assertEqual(browser.search.value, '')
        self.assertEqual(app.file_path, 'Second')
        self.assertIs(app.body, panel)
        self.assertNotIn(browser.search_panel, browser.widget.children)
        self.assertFalse(browser.search_open)
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertEqual(app.file_path, 'First')
        self.assertIs(app.body, panel)
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertEqual(app.file_path, '')
        self.assertTrue(self.routes.system_back())
        self.assertFalse(self.routes.screens['files'])

    def test_direct_folder_shortcut_falls_back_to_parent(self):
        app = self.app
        app.loop.run_until_complete(app.show_files())
        (app.private_root / 'LocalFiles' / 'Nested').mkdir()
        app.loop.run_until_complete(app.browser_file_location(('Local files', 'Nested')))
        app.file_browser.history.clear()
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertEqual(app.file_path, '')

    def test_form_cancel_does_not_consume_underlying_folder_history(self):
        app = self.app
        app.loop.run_until_complete(app.show_files())
        app.show_view(toga.Label('Rename'), route='file-actions')
        panel = app.body
        with patch.object(app.file_browser, 'go_back') as previous:
            self.assertTrue(self.routes.back())
            self.assertIsNot(app.body, panel)
            previous.assert_not_called()

    def test_archive_back_retraces_members_then_closes_the_archive(self):
        from zipfile import ZipFile
        from commonUtils.runtime.resources.local import LocalFiles
        from features.archives.mobile.operations import ArchiveItem
        from mobile.app.composition.archives import archive_workspace

        app = self.app
        with ZipFile(app.private_root / 'Nested.zip', 'w') as archive:
            archive.writestr('First/Second/file.txt', 'Archive Back fixture')
        workspace = archive_workspace(app)
        origin = app.body
        self.assertTrue(app.loop.run_until_complete(
            workspace.open(ArchiveItem(LocalFiles(app.private_root), 'Nested.zip'))))
        workspace.enter('First/Second')
        for parent in ('First', ''):
            self.assertTrue(self.routes.system_back())
            self.assertEqual(workspace.folder, parent)
            self.assertTrue(workspace.visible())
        self.assertTrue(self.routes.system_back())
        self.assertIsNone(workspace.view)
        self.assertIs(app.body, origin)

    def test_document_search_and_compact_drawer_preserve_draft(self):
        app = self.app
        app.create_chosen_document('txt')
        owner = app.editor_view
        owner.editor.value = 'Keep my draft'
        owner.toggle_search()
        app.adaptive.menu_open['documents'] = True
        with patch.object(app.adaptive, 'width', return_value=390):
            app.adaptive.wide = False
            self.assertTrue(self.routes.system_back())
            self.assertFalse(app.adaptive.menu_open['documents'])
            self.assertIsNotNone(owner.search.box.parent)
            self.assertTrue(self.routes.system_back())
            self.assertIsNone(owner.search.box.parent)
        self.assertEqual(owner.editor.value, 'Keep my draft')
        responses = app.main_window._impl.dialog_responses
        responses['QuestionDialog'] = ['cancel']
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertEqual(responses['QuestionDialog'], [], 'Expected unsaved-draft prompt was not presented')
        self.assertIn(owner.session.id, app.workspace.sessions)
        self.assertEqual(owner.editor.value, 'Keep my draft')

    def test_back_dismisses_find_in_managed_and_provider_markdown(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.text_editor.documents.text_sessions import LocalTextCopies
        from mobile.app.routes import contains
        app = self.app
        app.create_chosen_document('md')
        app.show_preview()
        owner = app.editor_view
        (app.private_root / 'Example.md').write_text('# Example')
        for kind in ('managed', 'provider'):
            with self.subTest(kind=kind):
                if kind == 'managed':
                    search, page = owner.preview_search, owner.preview
                else:
                    copies = LocalTextCopies(LocalFiles(app.private_root))
                    self.assertTrue(app.loop.run_until_complete(app.open_crypt(copies=copies, key='Example.md')))
                    private = app.private_sessions.active
                    search, page = private.crypt_preview_search, private.crypt_preview
                search.show()
                self.assertTrue(search.visible)
                self.assertTrue(self.routes.system_back())
                self.settle()
                self.assertTrue(contains(self.routes.body(), page))
                self.assertFalse(search.visible)

    def test_back_dismisses_note_find_before_following_history(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.notes_library.mobile.sessions import open_library_session
        app = self.app
        root = app.private_root / 'Notes'
        (root / '.obsidian').mkdir(parents=True)
        for name in ('First', 'Second'):
            (root / (name + '.md')).write_text('# ' + name)

        async def exercise():
            app.show_documents_hub()
            owner = await open_library_session(app, LocalFiles(root), '', destination='documents')
            for path in ('First.md', 'Second.md'):
                self.assertTrue(await owner.open_note(path))
            owner.show_page_search()
            self.assertTrue(owner.page_search.visible)
            children = list(owner.article.children)
            self.assertIs(children[children.index(owner.web) - 1], owner.page_search.box)
            self.assertTrue(self.routes.system_back())
            if self.routes.back_task:
                await self.routes.back_task
            self.assertEqual(owner.path, 'Second.md')
            self.assertFalse(owner.page_search.visible)
            self.assertTrue(await owner.open_editor())
            editor = owner.embedded
            await editor.show_find()
            self.assertIsNotNone(editor.finder.box.parent)
            self.assertTrue(self.routes.system_back())
            if self.routes.back_task:
                await self.routes.back_task
            self.assertIs(owner.embedded, editor)
            self.assertIsNone(editor.finder.box.parent)
            self.assertTrue(self.routes.system_back())
            if self.routes.back_task:
                await self.routes.back_task
            self.assertEqual(owner.path, 'First.md')
        app.loop.run_until_complete(exercise())

    def test_chat_drawer_back_keeps_conversation_and_unsent_text(self):
        app = self.app
        app.show_chat()
        with patch.object(app.adaptive, 'width', return_value=390):
            app.chat_drawer_open = True
            app.chat_prompt.value = 'Unsent question'
            current = app.chat_current
            self.assertTrue(self.routes.system_back())
            self.assertFalse(app.chat_drawer_open)
            self.assertEqual(app.native_host.state.destination, 'chat')
            self.assertEqual(app.chat_current, current)
            self.assertEqual(app.chat_prompt.value, 'Unsent question')

    def test_help_drawer_then_page_history_then_settings(self):
        from mobile.settings.documentation import show_documentation
        root = Path(self.directory.name).resolve() / 'docs'
        root.mkdir()
        first, second = root / 'docs.md', root / 'next.md'
        first.write_text('# First\n\n[Next](next.md)')
        second.write_text('# Next')
        self.app.show_settings()
        owner = show_documentation(self.app, root, first)
        owner.open_page(second)
        owner.show_browse()
        self.assertTrue(self.routes.system_back())
        self.assertFalse(owner.sidebar.sidebar_open)
        self.assertEqual(owner.path, second)
        self.assertTrue(self.routes.system_back())
        self.assertEqual(owner.path, first)
        self.assertTrue(self.routes.system_back())
        self.assertNotIn(owner.view, self.app.body.children)
        self.assertEqual(self.app.native_host.state.destination, 'settings')

    def test_async_back_is_serialized_and_failure_retains_panel(self):
        app = self.app
        app.loop.run_until_complete(app.show_files())
        browser = app.file_browser
        browser.history.visit(('Local files', 'previous'))
        browser.history.visit(('Local files', 'current'))
        async def exercise():
            release = asyncio.Event()
            async def navigate(location):
                await release.wait()
                return False
            browser.on_navigate = Mock(side_effect=navigate)
            panel = app.body
            self.assertTrue(self.routes.system_back())
            self.assertTrue(self.routes.system_back())
            await asyncio.sleep(0)
            browser.on_navigate.assert_called_once()
            release.set()
            await self.routes.back_task
            self.assertEqual(browser.history.current, ('Local files', 'current'))
            self.assertIs(app.body, panel)
            self.assertIsNone(self.routes.back_task)
        app.loop.run_until_complete(exercise())

    def test_checkpoint_failure_blocks_route_pop_and_home_switch(self):
        self.app.show_settings()
        self.app.show_view(toga.Label('Nested'), route='nested')
        with patch.object(self.routes, 'guard', return_value=False):
            panel = self.app.body
            self.assertTrue(self.routes.system_back())
            self.assertIs(self.app.body, panel)
        self.routes.back()
        with patch.object(self.routes, 'guard', return_value=False):
            self.assertTrue(self.routes.system_back())
            self.assertEqual(self.app.native_host.state.destination, 'settings')

    def test_speech_back_hides_controls_without_stopping_playback(self):
        panel = SimpleNamespace(hide=Mock())
        overlay = SimpleNamespace(panel=panel)
        panel.overlay = overlay
        self.app._speech_overlays = [overlay]
        with patch.object(self.app, 'mark_navigation') as navigate:
            self.assertTrue(self.routes.system_back())
            panel.hide.assert_called_once_with()
            navigate.assert_not_called()

    def test_transfer_review_back_cancels_scan_but_transfer_details_do_not_cancel_work(self):
        app = self.app
        review = toga.Box(children=[toga.Label('Comparison')])
        app._transfer_review_view = review
        app._cancel_transfer_review = Mock()
        app.show_view(review, destination='files', route='transfer-review')
        self.assertTrue(self.routes.system_back())
        app._cancel_transfer_review.assert_called_once_with()
        app._cancel_transfer_review.reset_mock()
        app.show_view(toga.Label('Writing'), destination='files', route='transfers')
        self.assertTrue(self.routes.system_back())
        app._cancel_transfer_review.assert_not_called()

    def test_comic_tools_back_returns_to_reader_then_back_closes_to_origin(self):
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        app = self.app
        folder = app.private_root / 'fixtures'
        folder.mkdir()
        _, comic = make_books(folder)
        app.loop.run_until_complete(app.show_files())
        origin = app.body
        app.loop.run_until_complete(app.open_download(path=comic))
        reader = app.private_sessions.active
        self.assertTrue(reader.crypt_immersive)
        panel = app.body
        reader.show_private_tools()
        self.assertTrue(self.routes.system_back())
        self.assertIs(app.body, panel)
        self.assertTrue(self.routes.system_back())
        self.assertEqual(app.native_host.state.destination, 'files')
        self.assertIs(app.body, origin)
        self.assertNotIn(reader.session.id, app.workspace.sessions)

    def test_comic_back_around_a_retained_dirty_file_draft(self):
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        app = self.app
        folder = app.private_root / 'LocalFiles' / 'Back review'
        folder.mkdir(parents=True)
        make_books(folder)
        (folder / 'Notes.md').write_text('# Original note')
        app.loop.run_until_complete(app.show_files(location=('Local files', folder.name)))
        origin = app.body
        browser = app.file_browser
        for filename in ('Fixture.cbz', 'Notes.md', 'Fixture.cbz'):
            entry = next(row for row in browser.entries if row.label == filename)
            app.loop.run_until_complete(browser.activate_entry(entry))
            if filename.endswith('.cbz'):
                owner = app.private_sessions.active
                panel = app.body
                owner.show_private_tools()
                self.assertTrue(self.routes.system_back())
                self.settle()
                self.assertIs(app.body, panel)
                self.assertTrue(self.routes.system_back())
                self.settle()
                if owner._exit_task is not None:
                    app.loop.run_until_complete(owner._exit_task)
                self.assertNotIn(owner.session.id, app.workspace.sessions)
            else:
                owner = app.private_sessions.active
                owner.crypt_text.value = '# Retained dirty draft'
                with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='cancel')) as dialog:
                    self.assertTrue(self.routes.system_back())
                    self.settle()
                dialog.assert_awaited_once()
                self.assertEqual(self.routes.screens['files'][-1][0], 'private:' + owner.session.id)
                app.loop.run_until_complete(app.show_files())
                self.assertIn(owner.session.id, app.workspace.sessions)
                self.assertEqual(owner.crypt_text.value, '# Retained dirty draft')
            self.assertIs(app.body, origin)

    def test_pdf_back_closes_search_then_closes_fullscreen_reader_to_origin(self):
        from mobile_build.tests.support.pdf import native_pdf, PDF
        app = self.app
        path = app.private_root / 'fixture.pdf'
        path.write_bytes(PDF)
        app.loop.run_until_complete(app.show_files())
        origin = app.body
        with patch('services.documents.pdf.document.PDFDocument.open', native_pdf):
            app.loop.run_until_complete(app.open_download(path=path))
            reader = app.private_sessions.active
            self.assertIsNone(reader.crypt_tools_view)
            self.assertNotIn('Open / Metadata…', dict(reader.crypt_actions_menu.actions))
            # Exercise Back with visible controls, then re-enter fullscreen.
            self.assertTrue(reader.reading_frame.immersive)
            reader.toggle_private_reading_mode()
            reader.pdf_tools.toggle()
            panel = app.body
            self.assertTrue(self.routes.system_back())
            self.assertNotIn(reader.pdf_tools.panel, reader.pdf_tools.widget.children)
            self.assertIs(app.body, panel)
            reader.toggle_private_reading_mode()
            self.assertTrue(reader.crypt_immersive)
            self.assertTrue(self.routes.system_back())
            self.assertEqual(app.native_host.state.destination, 'files')
            self.assertIs(app.body, origin)
            self.assertNotIn(reader.session.id, app.workspace.sessions)

    def test_epub_back_closes_compact_chapters_before_leaving_reader(self):
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        app = self.app
        folder = app.private_root / 'fixtures'
        folder.mkdir()
        epub, _ = make_books(folder)
        from mobile_build.tests.support.readers import open_legacy_import
        app.loop.run_until_complete(open_legacy_import(app, epub))
        reader = app.readers.active
        reader.chapter_sidebar.show_sidebar()
        panel = app.body
        self.assertTrue(self.routes.system_back())
        self.assertFalse(reader.chapter_sidebar.sidebar_open)
        self.assertIs(app.body, panel)
        self.assertTrue(self.routes.system_back())
        self.assertNotIn(reader.library_view, app.body.children)

    def test_provider_epub_native_text_fallback_back_closes_chapter_tools(self):
        from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
        from services.documents.readers import PrivateReader
        app = self.app
        folder = app.private_root / 'fixtures'
        folder.mkdir()
        epub, _ = make_books(folder)
        private = PrivateReader('Private.epub', epub.read_bytes())
        private.key = 'a' * 32
        with patch.object(app.crypt_copies, 'open', return_value=private), patch(
                'features.reading.epub.reader.mobile.provider_reader.private_webview_supported', return_value=False):
            app.loop.run_until_complete(app.open_crypt(copies=app.crypt_copies, key=private.key))
        reader = app.private_sessions.active
        tools = reader.provider_epub_view.tools
        tools.toggle()
        panel = app.body
        self.assertTrue(self.routes.system_back())
        self.assertNotIn(tools.panel, tools.widget.children)
        self.assertIs(app.body, panel)
        self.assertTrue(self.routes.system_back())
        self.assertNotIn(reader.crypt_view, app.body.children)

    def test_notes_library_back_closes_browse_then_retraces_links(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.notes_library.mobile.sessions import open_library_session
        app = self.app
        vault = app.private_root / 'Vault'
        vault.mkdir()
        (vault / 'First.md').write_text('# First')
        (vault / 'Second.md').write_text('# Second')
        owner = app.loop.run_until_complete(open_library_session(app, LocalFiles(app.private_root), 'Vault'))
        self.addCleanup(owner.dispose)
        async def exercise():
            await owner.open_note('Vault/First.md')
            await owner.open_note('Vault/Second.md')
        app.loop.run_until_complete(exercise())
        owner.sidebar.show_sidebar()
        self.assertTrue(self.routes.system_back())
        self.assertFalse(owner.sidebar.sidebar_open)
        self.assertEqual(owner.path, 'Vault/Second.md')
        self.assertTrue(self.routes.system_back())
        self.settle()
        self.assertEqual(owner.path, 'Vault/First.md')

    def test_android_listener_dispatches_policy_and_restores_callback_after_tab_change(self):
        from mobile.app.routes import MobileRoutes
        host = self.app.native_host
        callback = Mock()
        bridge = SimpleNamespace(install=Mock(return_value=callback), Listener=object)
        volume_bridge = Mock(Listener=object)
        java = SimpleNamespace(dynamic_proxy=lambda base: object, jclass=lambda name: volume_bridge)
        host.adapter = SimpleNamespace(impl=SimpleNamespace(_native_activity=object()))
        self.addCleanup(setattr, host, 'adapter', None)
        with patch.dict('sys.modules', {'java': java,
                'io.github.ispaure.commonutils': SimpleNamespace(NavigationBack=bridge)}):
            with patch.object(self.routes, 'on_render', None), patch.object(self.routes, 'changed'):
                self.routes.install()
            self.addCleanup(self.routes.uninstall)
            volume_bridge.assert_called_once_with(host.adapter.impl._native_activity, self.routes.volume_pages.listener)
            self.assertFalse(self.routes.volume_pages.listener.onVolumeKey(1))
            with patch.object(MobileRoutes, 'system_back', return_value=True) as back:
                self.assertTrue(self.routes.listener.onBackRequested())
                back.assert_called_once_with()
            self.routes.sync_back('settings')
            callback.setEnabled.assert_called_with(True)
            self.routes.sync_back('home')
            callback.setEnabled.assert_called_with(False)

    def test_remote_browser_retraces_remote_locations_before_popping_route(self):
        from unittest.mock import AsyncMock
        from mobile.files.browser.file_browser import FileBrowser
        app = self.app
        navigate = AsyncMock(return_value=True)
        browser = FileBrowser(navigate=navigate, preview=False)
        self.addCleanup(lambda: app.loop.run_until_complete(browser.close()))
        app.remote_browser = browser
        app.show_view(browser.widget, destination='files', route='remote-browser')
        browser.history.visit(('Remote', 'First'))
        browser.history.visit(('Remote', 'Second'))
        panel = app.body
        self.assertTrue(self.routes.system_back())
        self.settle()
        navigate.assert_awaited_once_with(('Remote', 'First'))
        self.assertIs(app.body, panel)

    def test_wide_document_sidebar_remains_a_companion_when_leaving_detail(self):
        app = self.app
        app.create_chosen_document('txt')
        app.adaptive.menu_open['documents'] = True
        with patch.object(app.adaptive, 'width', return_value=900):
            app.adaptive.render()
            self.assertTrue(app.adaptive.wide)
            self.assertTrue(self.routes.system_back())
            self.assertFalse(self.routes.screens['documents'])
            self.assertTrue(app.adaptive.menu_open['documents'])
