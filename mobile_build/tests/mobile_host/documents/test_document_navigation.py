"""Document entry points preserve the selected tab and retained source panels."""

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
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from mobile.app.application import LogisticsMobile
from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books


class DocumentNavigationTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        LogisticsMobile.storage_root = Path(directory.name)
        self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
        self.app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
        # Progress reads can outlive the view that started them. Keep the host
        # renderer installed until close_loop has drained those background tasks.
        from mobile_build.tests.support.pdf import PDF, native_pdf
        self.enterContext(patch('services.documents.pdf.document.PDFDocument.open', native_pdf))
        self.addCleanup(close_loop, self.app.loop)
        self.addCleanup(self.app.main_window.close)
        self.app.show_cloud(present=False)
        self.folder = self.app.private_root / 'LocalFiles' / 'Fixtures'
        self.folder.mkdir(parents=True)
        epub, comic = make_books(self.folder)
        self.paths = [epub, comic]
        for name in ('note.txt', 'note.md'):
            path = self.folder / name
            path.write_text('Retained text')
            self.paths.append(path)
        path = self.folder / 'document.pdf'
        path.write_bytes(PDF)
        self.paths.append(path)

    def answer_close(self, choice):
        task = next(iter(self.app._document_close_tasks.values()))
        self.app.main_window._impl.dialog_responses.setdefault('QuestionDialog', []).append(choice)
        return task

    def test_local_browse_and_text_open_do_not_wait_for_initial_cloud_restore(self):
        app = self.app
        async def exercise():
            release = asyncio.Event()
            app.cloud_restore_task = asyncio.create_task(release.wait())
            app.set_cloud_busy(True)
            try:
                self.assertTrue(await asyncio.wait_for(app.open_hub_file(), 1))
                browser = app.adaptive.browser('home')
                await browser.open_folder({'path': 'Fixtures'})
                self.assertTrue(await browser.open_file({'path': 'Fixtures/note.txt'}))
                owner = app.private_sessions.active
                self.assertEqual(owner.crypt_text.value, 'Retained text')
                self.assertFalse(app.cloud_restore_task.done())
                self.assertTrue(app.provider_sessions().activate(owner.session.id))
                self.assertTrue(app.provider_sessions().close(owner.session.id))
                await asyncio.wait_for(app.show_local_location(), 1)
                self.assertEqual(app.native_host.state.destination, 'files')
                self.assertFalse(app.cloud_restore_task.done())
            finally:
                release.set()
                await app.cloud_restore_task
                app.set_cloud_busy(False)
        app.loop.run_until_complete(exercise())

    def test_created_document_close_returns_to_origin_without_creation_form(self):
        app = self.app
        for destination in ('home', 'documents', 'files'):
            for kind, choice in [('Plain text (.txt)', 'save'), ('Markdown (.md)', 'discard')]:
                with self.subTest(destination=destination, kind=kind, choice=choice):
                    if destination == 'home':
                        app.show_home()
                    elif destination == 'documents':
                        app.show_documents_hub()
                    else:
                        app.loop.run_until_complete(app.show_files(local_root=True))
                        app.loop.run_until_complete(app.browser_file_location(('Local files', 'Fixtures')))
                    origin = app.body
                    routes = [screen[0] for screen in app.routes.screens[destination]]
                    with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='md' if kind.startswith('Markdown') else 'txt')):
                        app.loop.run_until_complete(app.choose_document_type())
                    picker = app.editor_picker()
                    picker.save_as_name.value = 'Created ' + destination + ' ' + choice
                    picker.creation_type.value = kind
                    app.loop.run_until_complete(picker.choose_creation_location())
                    app.loop.run_until_complete(app.editor_picker().browser_editor_location(('Local', '')))
                    app.loop.run_until_complete(app.editor_picker().confirm_editor_file())
                    owner = app.private_sessions.active
                    self.assertNotIn('new-document', [screen[0] for screen in app.routes.screens[destination]])
                    owner.crypt_text.value = 'Keep the ordinary unsaved-change decision'
                    close = owner.crypt_view._reader_close_button
                    close.on_press()
                    app.loop.run_until_complete(self.answer_close('cancel'))
                    self.assertEqual(app.visible_reader(), owner.session.id)
                    close.on_press()
                    app.loop.run_until_complete(self.answer_close(choice))
                    self.assertEqual(app.native_host.state.destination, destination)
                    self.assertIs(app.body, origin)
                    self.assertEqual([screen[0] for screen in app.routes.screens[destination]], routes)

    def test_failed_creation_keeps_form_and_cancel_returns_to_origin(self):
        app = self.app
        app.show_home()
        origin = app.body
        with patch.object(app.main_window, 'dialog', new=AsyncMock(return_value='txt')):
            app.loop.run_until_complete(app.choose_document_type())
        panel = app.body
        picker = app.editor_picker()
        picker.save_as_name.value = 'Could not create'
        app.loop.run_until_complete(picker.choose_creation_location())
        picker = app.editor_picker()
        app.loop.run_until_complete(picker.browser_editor_location(('Local', '')))
        with patch('services.documents.storage.save_resource_and_reopen', side_effect=OSError('No space')):
            app.loop.run_until_complete(picker.confirm_editor_file())
        self.assertIn('No space', picker.save_as_status.value)
        picker.cancel_text_destination()
        self.assertIsNot(app.body, panel)
        self.assertIs(app.body, origin)

    def test_tab_selection_uses_the_incoming_destinations_document_state(self):
        app = self.app
        app.show_documents_hub()
        app.create_chosen_document('txt')
        host = app.native_host
        def tap(destination):
            host.root._impl._set_value('current_tab_index', host.destinations.index(destination))
            host.root.on_select()
        tap('home')
        self.assertFalse(app._document_tabs_hidden)
        tap('documents')
        self.assertTrue(app._document_tabs_hidden)
        tap('home')
        self.assertFalse(app._document_tabs_hidden)

    def test_all_formats_keep_home_or_workspace_and_back_restores_same_panel(self):
        async def exercise():
            for destination in ('home', 'files', 'documents'):
                for path in self.paths:
                    with self.subTest(destination=destination, kind=path.suffix):
                        if destination == 'home':
                            self.app.show_home()
                        elif destination == 'documents':
                            self.app.show_documents_hub()
                        else:
                            await self.app.show_files()
                            await self.app.browser_file_location(('Local files', 'Fixtures'))
                            self.app.file_browser.search.value = path.stem
                        panel = self.app.body
                        children = list(panel.children)
                        routes = list(self.app.routes.screens[destination])
                        query = self.app.file_browser.search.value if destination == 'files' else None
                        self.assertTrue(await self.app.open_download(path=path))
                        self.assertTrue(self.app._document_tabs_hidden)
                        self.assertEqual(self.app.native_host.state.destination, destination)
                        self.assertFalse(self.app.routes.origins)
                        session = self.app.workspace.active
                        # Preview/tools are detail steps within the same tab.
                        while len(self.app.routes.screens[destination]) > len(routes):
                            self.assertTrue(self.app.routes.back())
                        self.assertIs(self.app.body, panel)
                        self.assertEqual(list(panel.children), children)
                        self.assertEqual(self.app.routes.screens[destination], routes)
                        self.assertNotIn(session, self.app.workspace.sessions)
                        self.assertFalse(self.app._document_tabs_hidden)
                        if destination == 'files':
                            self.assertEqual(self.app.file_path, 'Fixtures')
                            self.assertEqual(self.app.file_browser.search.value, query)
            if hasattr(self.app, 'readers'):
                await self.app.readers.catalog.metadata_task
                await self.app.readers.catalog.library_scan_task
        self.app.loop.run_until_complete(exercise())

    def test_markdown_modes_share_one_route_and_back_returns_to_each_origin(self):
        app = self.app
        for destination in ('home', 'files', 'documents'):
            with self.subTest(destination=destination):
                if destination == 'home':
                    app.show_home()
                elif destination == 'files':
                    app.loop.run_until_complete(app.show_files())
                else:
                    app.show_documents_hub()
                origin = app.body
                depth = len(app.routes.screens[destination])
                document = app.store.create('Modes.md', b'# Original')
                app.open_document(document.id)
                app.show_documents(destination=destination)
                owner = app.editor_view
                panel = app.body
                self.assertIs(panel.children[0], owner.preview_box)
                self.assertEqual(len(app.routes.screens[destination]), depth + 1)
                for _ in range(2):
                    app.show_documents(edit=True)
                    owner.editor.value = '# Unsaved mode changes'
                    app.show_preview()
                    self.assertIs(app.body, panel)
                    self.assertEqual(len(app.routes.screens[destination]), depth + 1)
                self.assertTrue(app.routes.back())
                self.assertIn(owner.session.id, app.workspace.sessions)
                self.assertEqual(owner.document.text, '# Unsaved mode changes')
                app.loop.run_until_complete(self.answer_close('save'))
                self.assertIs(app.body, origin)
                self.assertEqual(owner.document.text, '# Unsaved mode changes')

    def test_switching_tab_and_document_mode_retires_the_previous_presentation(self):
        app = self.app
        document = app.store.create('Modes.md', b'# Keep this draft')
        app.open_document(document.id)
        app.show_documents(destination='documents', edit=True)
        owner = app.editor_view
        owner.editor.value = '# Unsaved changes'
        app.show_home()
        origin = app.body
        app.show_documents(destination='home')
        self.assertIs(app.body.children[0], owner.preview_box)
        self.assertFalse(app.routes.screens['documents'])
        self.assertTrue(app.routes.back())
        self.assertIn(owner.session.id, app.workspace.sessions)
        app.loop.run_until_complete(self.answer_close('save'))
        self.assertIs(app.body, origin)
        self.assertEqual(owner.document.text, '# Unsaved changes')

    def test_reopening_retained_editor_in_another_tab_moves_view_and_keeps_draft(self):
        app = self.app
        app.show_documents_hub()
        app.show_documents(edit=True)
        owner = app.editor_view
        owner.editor.value = 'Unsaved draft stays with this session'
        session = owner.session.id
        app.show_home()
        origin = app.body
        app.session_opener(session)()
        self.assertEqual(app.native_host.state.destination, 'home')
        self.assertIs(app.editor_view, owner)
        self.assertFalse(app.routes.screens['documents'])
        self.assertEqual(list(app.native_host.bodies['documents'].children),
                         [app.routes.roots['documents']])
        self.assertFalse(hasattr(owner.document_view, '_workspace_frame'))
        self.assertEqual(owner.editor.value, 'Unsaved draft stays with this session')
        self.assertTrue(app.routes.back())
        self.assertIsNot(app.body, origin)
        self.assertIn(session, app.workspace.sessions)
        app.loop.run_until_complete(self.answer_close('cancel'))
        app.show_documents_hub()
        app.session_opener(session)()
        self.assertEqual(owner.document_view._workspace_frame.destination, 'documents')
        self.assertEqual(owner.editor.value, 'Unsaved draft stays with this session')

    def test_reopening_ios_documents_detail_from_home_retires_old_parent(self):
        import toga
        app = self.app
        app.show_documents_hub()
        app.show_documents(edit=True)
        owner = app.editor_view
        owner.editor.value = 'Keep the live draft'
        app.show_home()
        app.routes.trim('documents', 0)
        view = owner.document_view
        if view.parent is not None:
            view.parent.remove(view)
        detail = toga.Box(children=[view])
        app.adaptive.detail_routes = [('editor', detail, None)]

        def retire(count):
            del app.adaptive.detail_routes[count:]

        with patch.object(app.adaptive, 'trim_details', side_effect=retire) as trim:
            app.session_opener(owner.session.id)()
        trim.assert_called_once_with(0)
        self.assertFalse(detail.children)
        self.assertFalse(app.adaptive.detail_routes)
        self.assertIn(view, app.body.children)
        self.assertEqual(owner.editor.value, 'Keep the live draft')

    def test_reopening_home_reader_in_ios_split_retires_home_route(self):
        app = self.app
        app.show_home()
        app.show_documents(edit=True)
        owner = app.editor_view
        app.show_documents_hub()
        with (patch.object(app.adaptive, 'split', object()),
              patch('mobile.reading.reader_chrome.sync_comic_chrome'),
              patch.object(app.adaptive, 'present') as present):
            app.session_opener(owner.session.id)()
        present.assert_called_once()
        self.assertFalse(app.routes.screens['home'])
        self.assertIsNone(owner.document_view.parent)
        self.assertEqual(app.native_host.state.destination, 'documents')

    def test_home_open_file_browser_and_provider_text_keep_home(self):
        app = self.app
        app.show_home()
        origin = app.body
        async def exercise():
            self.assertTrue(await app.open_hub_file())
            self.assertEqual(app.native_host.state.destination, 'home')
            browser = app.adaptive.browser('home')
            await browser.open_folder({'path': 'Fixtures'})
            panel = app.body
            self.assertTrue(await browser.open_file({'path': 'Fixtures/note.txt'}))
            owner = app.private_sessions.active
            owner.crypt_text.value = 'Provider draft retained'
            self.assertEqual(app.native_host.state.destination, 'home')
            self.assertTrue(app.routes.back())
            self.assertEqual(browser.folder, 'Fixtures')
            self.assertEqual(owner.crypt_text.value, 'Provider draft retained')
            self.assertIn(owner.session.id, app.workspace.sessions)
            await self.answer_close('discard')
            self.assertIs(app.body, panel)
            self.assertNotIn(owner.session.id, app.workspace.sessions)
            self.assertTrue(app.routes.back())
            self.assertIs(app.body, origin)
        app.loop.run_until_complete(exercise())

    def test_library_catalog_uses_the_tab_that_opens_it(self):
        app = self.app
        app.reader_manager()  # First constructed from Home.
        for destination in ('documents', 'files', 'home'):
            app.native_host.activate(destination)
            origin = app.routes.body()
            app.show_library()
            self.assertEqual(app.native_host.state.destination, destination)
            self.assertTrue(app.routes.back())
            self.assertIs(app.body, origin)
