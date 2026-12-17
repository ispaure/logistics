"""Vault detection, rooted Markdown browsing and revoked private reads."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from toga_dummy.utils import EventLog

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.selection import ResourceSelection
from mobile_build.tests.support import notes as fixtures
from mobile.files.browser.file_browser import FileBrowser
from features.notes_library.core.discovery import marked_library_root
from features.notes_library.mobile.sessions import open_library_session
from mobile.app.composition.notes import hosted_notes_library_browser


class NotesLibraryHostTests(unittest.TestCase):
    def test_document_menu_combines_editor_options_with_the_open_files_actions(self):
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        self.assertTrue(self.run_async(owner.open_note('Vault/Home.md')))
        self.assertTrue(self.run_async(owner.open_editor()))
        owner.selected_path = 'Vault/attachment.txt'
        owner.refresh_reader_actions()
        actions = dict(owner.reader_actions.actions)
        labels = list(actions)
        self.assertLess(labels.index('Edit YAML…'), labels.index('Rename…'))
        self.assertLess(labels.index('Rename…'), labels.index('Library Settings…'))
        with patch.object(owner, 'manage_entry') as rename:
            actions['Rename…']()
        rename.assert_called_once_with(move=True, path='Vault/Home.md', return_side=None)

    def test_markdown_actions_end_breadcrumbs_or_move_to_the_duo_rail(self):
        async def exercise():
            from dataclasses import replace
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await owner.open_note('Vault/Home.md'))
            self.assertIs(owner.secondary.children[-1], owner.document_actions_button)
            read = [owner.edit, owner.contents_button, owner.find_button, owner.speech.button]
            self.assertEqual(list(owner.document_row.children), read)
            owner.host = replace(owner.host, apple=True)
            owner.view._native_reader_room = (280, True)
            self.assertEqual(owner.native_note_buttons(), [owner.document_actions_button])
            owner.refresh_chrome()
            header = owner.secondary.parent
            self.assertIs(header.children[header.children.index(owner.secondary) + 1], owner.document_tools_bar)
            self.assertEqual(list(owner.document_row.children), read)
            self.assertIsNone(owner.document_actions_button.parent)
            self.assertIs(owner.breadcrumb_scroll.parent, owner.secondary)
            self.assertTrue(await owner.open_editor())
            self.assertEqual(list(owner.document_row.children), read[:-1])
            self.assertEqual(owner.find_button.accessible_name, 'Find and replace')
            owner._save_shown = True
            self.assertIn(owner.save_button, owner.native_note_buttons())
            self.assertIsNone(owner.save_button.parent)
        self.run_async(exercise())

    def test_recent_note_reuses_loaded_library_at_selected_section(self):
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await owner.open_note('Vault/Projects/Plan.MD'))
            recent = next(session for session, _ in self.app.recent_items()
                          if session.title == 'Plan.MD')
            self.assertEqual(recent.history_opener['kind'], 'notes')
            self.assertTrue(await owner.open_note('Vault/Home.md'))
            await self.app.recent_opener(recent)()
            self.assertIs(self.app.notes_library_browser, owner)
            self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
        self.run_async(exercise())

    def test_native_rejection_preserves_document_and_editor_before_popup(self):
        from unittest.mock import AsyncMock
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await owner.open_note('Vault/Home.md'))
            for editing in (False, True):
                if editing:
                    self.assertTrue(await owner.open_editor())
                state = (owner.path, owner.selected_path, owner.base, list(owner.history),
                         owner.history_index, owner.title.text, owner.embedded, list(owner.article.children))
                def retained():
                    self.assertEqual((owner.path, owner.selected_path, owner.base, list(owner.history),
                        owner.history_index, owner.title.text, owner.embedded, list(owner.article.children)), state)
                async def popup(dialog):
                    retained()
                    self.assertFalse(owner.page_loading.active)
                with patch.object(owner.web, 'set_content', side_effect=ValueError('Native HTML limit')), \
                        patch.object(self.app.main_window, 'dialog', new=AsyncMock(side_effect=popup)) as dialog:
                    self.assertFalse(await owner.open_note('Vault/Projects/Plan.MD'))
                    dialog.assert_awaited_once()
                retained()
                self.assertEqual(set(owner.library._media), {'Vault/Home.md'})
        self.run_async(exercise())

    def test_private_limit_is_checked_after_link_decoration(self):
        from dataclasses import replace
        from services.documents.storage import DocumentPolicy
        from unittest.mock import AsyncMock
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await owner.open_note('Vault/Home.md'))
            owner.access.policy = DocumentPolicy(False, True)
            raw = '<html><body>' + '<a href="x">x</a>' * 10 + '</body></html>'
            owner.host = replace(owner.host, preview=lambda *args, **kwargs: raw)
            # Rendering fits, but expanding relative links past this bound does not.
            with patch('features.notes_library.document.mobile.documents.MAX_PREVIEW_HTML', len(raw.encode('utf-8'))), \
                    patch.object(owner.web, 'set_content') as publish, \
                    patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                self.assertFalse(await owner.open_note('Vault/Projects/Plan.MD'))
                publish.assert_not_called()
                dialog.assert_awaited_once()
            self.assertEqual(owner.path, 'Vault/Home.md')
        self.run_async(exercise())

    def test_embedded_pdf_open_failure_uses_popup_and_retains_note(self):
        from features.notes_library.files.mobile.preview import LibraryFilePreview
        from mobile_build.tests.support.pdf import PDF, native_pdf
        from unittest.mock import AsyncMock

        (self.vault / 'attachment.pdf').write_bytes(PDF)

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await owner.open_note('Vault/Home.md'))
            with patch('services.documents.pdf.document.PDFDocument.open', native_pdf), \
                    patch('services.documents.pdf.document.PDFDocument.page', side_effect=ValueError('Preview limit')), \
                    patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                self.assertFalse(await owner.open_embedded('Vault/attachment.pdf', LibraryFilePreview.open))
                dialog.assert_awaited_once()
                message = EventLog.performed_actions(dialog.call_args.args[0], 'create ErrorDialog')[0]['message']
                self.assertEqual(message, 'Preview limit')
            self.assertEqual(owner.notice.text, '')
            self.assertEqual(owner.path, 'Vault/Home.md')
            self.assertIn(owner.web, owner.article.children)
            self.assertFalse(owner.page_loading.active)
        self.run_async(exercise())

    def test_embedded_pdf_jump_publishes_failed_page_inline(self):
        from features.notes_library.files.mobile.preview import LibraryFilePreview
        from mobile_build.tests.support.pdf import PDF, native_pdf
        from unittest.mock import AsyncMock

        (self.vault / 'attachment.pdf').write_bytes(PDF)

        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            with patch('services.documents.pdf.document.PDFDocument.open', native_pdf):
                self.assertTrue(await owner.open_embedded('Vault/attachment.pdf', LibraryFilePreview.open))
            surface = owner.embedded
            scroll = surface.pdf
            self.assertEqual((surface.page_bar.label.text, int(surface.page_bar.number.value)), ('of 3', 1))
            # The page field sits on line 3, under the breadcrumbs.
            self.assertIs(surface.pager.parent, owner.document_row)
            self.assertIs(owner.document_tools_bar.parent, owner.secondary.parent)
            self.assertFalse(surface.previous.enabled)
            scroll.location = {'zoom': 1.25}
            with patch('services.documents.pdf.document.PDFDocument.page', side_effect=ValueError('Cannot render')) as render, \
                    patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                await surface.turn(1)
                render.assert_not_called()
                self.assertEqual(scroll.pending, (1, {'zoom': 1.25}))
                state = dict(page=1, offset=0, zoom=1.25, x=.5, wanted=[0, 1], missing=[1],
                             action=None, revision=scroll.revision)
                with patch.object(scroll, 'js', new=AsyncMock(side_effect=[True, True, state, True])) as script:
                    await scroll.update()
                render.assert_called_once_with(1)
                self.assertIn('window.pdf.put(...[1, "", [],', script.await_args.args[0])
                dialog.assert_not_awaited()
            self.assertEqual((surface.page_bar.label.text, int(surface.page_bar.number.value)), ('of 3', 2))
            self.assertTrue(scroll.zoom_shown)
            self.assertTrue(surface.previous.enabled)
            self.assertTrue(surface.following.enabled)
            self.assertEqual(owner.notice.text, '')
        self.run_async(exercise())

    def test_private_note_render_can_expand_beyond_source_limit(self):
        from PIL import Image
        from features.notes_library.core.documents import MAX_PREVIEW_HTML
        class PrivateFiles(LocalFiles):
            private = True
        self.app.cloud_client = SimpleNamespace(generation=1, cancel=lambda: None)
        # A tiny note expands beyond the former 16 MiB raw-image, 24 MiB
        # rendered-content and 32 MiB final-page limits.
        Image.new('RGB', (1024, 768), 'blue').save(self.vault / 'photo.png', compress_level=0)
        (self.vault / 'Expanded.md').write_text('# Photo\n\n' + '![[photo.png]]\n\n' * 12)
        async def exercise():
            owner = await open_library_session(self.app, PrivateFiles(self.root), 'Vault', 'files')
            self.assertFalse(owner.access.policy.persistent)
            self.assertEqual(owner.web.max_html_bytes, MAX_PREVIEW_HTML)
            with patch.object(self.app.main_window, 'dialog') as dialog, \
                    patch.object(owner.web, 'set_content', wraps=owner.web.set_content) as publish:
                self.assertTrue(await owner.open_note('Vault/Expanded.md'))
                dialog.assert_not_called()
            self.assertGreater(len(publish.call_args.args[1].encode('utf-8')), 32 * 1024 * 1024)
            self.assertEqual(publish.call_args.args[1].count('<img '), 12)
            self.assertIn('loading="lazy" decoding="async"', publish.call_args.args[1])
            self.assertIn('<img src="data:image/png;base64,', publish.call_args.args[1])
            self.assertEqual(owner.path, 'Vault/Expanded.md')
            self.assertEqual(owner.notice.text, '')
        self.run_async(exercise())

    def test_note_source_above_two_mib_reaches_renderer_and_enforces_new_bound(self):
        from features.notes_library.core.documents import MAX_NOTE
        from unittest.mock import AsyncMock
        text = '# Big note\n\n' + 'plain text ' * 200000 + '\n\n# End sentinel'
        self.assertGreater(len(text.encode('utf-8')), 2 * 1024 * 1024)
        (self.vault / 'Large.md').write_text(text)
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            with patch.object(owner.web, 'set_content', wraps=owner.web.set_content) as publish:
                self.assertTrue(await owner.open_note('Vault/Large.md'))
                self.assertIn('End sentinel', publish.call_args.args[1])
            self.assertEqual(owner.path, 'Vault/Large.md')
            with patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                self.assertTrue(await owner.open_editor())
                dialog.assert_awaited_once()  # Formatted mode keeps its 1 MiB bound.
            editor = owner.embedded
            self.assertIn(editor.source, editor.view.children)
            editor.source.value = text + '\nSaved large source\n'
            self.assertTrue(await editor.save())
            self.assertEqual((self.vault / 'Large.md').read_text(), text + '\nSaved large source\n')
            with patch.object(owner.library, 'entry', return_value={'directory': False, 'size': MAX_NOTE + 4097}), \
                    patch.object(owner.provider, 'open') as read:
                with self.assertRaisesRegex(ValueError, '16 MiB source limit'):
                    owner.library.read('Vault/Large.md')
                read.assert_not_called()
        self.run_async(exercise())

    def test_private_preview_limit_uses_popup_and_retains_published_page(self):
        from services.documents.storage import DocumentPolicy
        from unittest.mock import AsyncMock
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            self.assertTrue(await owner.open_note('Vault/Home.md'))
            owner.access.policy = DocumentPolicy(False, True)
            history, base = list(owner.history), owner.base
            def check(html, max_bytes):
                # Exercise the real rejection without allocating 128 MiB.
                from mobile.documents.notes_document_access import NotesDocumentAccess
                NotesDocumentAccess.validate_preview(owner.access, html, 1)
            async def show(dialog):
                self.assertFalse(owner.page_loading.active)
                self.assertIn(owner.web, owner.article.children)
            with patch.object(owner.access, 'validate_preview', side_effect=check), \
                    patch.object(owner.web, 'set_content') as publish, \
                    patch.object(self.app.main_window, 'dialog', new=AsyncMock(side_effect=show)) as dialog:
                self.assertFalse(await owner.open_note('Vault/Projects/Plan.MD'))
                dialog.assert_awaited_once()
                message = EventLog.performed_actions(dialog.call_args.args[0], 'create ErrorDialog')[0]['message']
                self.assertIn('in-memory preview limit', message)
                publish.assert_not_called()
            self.assertEqual(owner.path, 'Vault/Home.md')
            self.assertEqual(owner.history, history)
            self.assertEqual(owner.base, base)
            self.assertEqual(owner.notice.text, '')
            self.assertEqual(set(owner.library._media), {'Vault/Home.md'})
        self.run_async(exercise())

    def test_failed_cancelled_and_superseded_note_attempts_retire_only_abandoned_media(self):
        from dataclasses import replace
        async def exercise():
            owner = await open_library_session(self.app, self.provider, 'Vault', 'files')
            await owner.open_note('Vault/Home.md')
            current = owner.library._media['Vault/Home.md']
            original_host = owner.host
            for cancel in (False, True):
                attempts = []
                def preview(text, **kwargs):
                    attempts.append(owner.library._media['Vault/Projects/Plan.MD'])
                    if not cancel:
                        raise ValueError('Rejected preview')
                    self.app.loop.call_soon_threadsafe(owner.page_loading.cancel)
                    return '<html><body>Cancelled preview</body></html>'
                owner.host = replace(original_host, preview=preview)
                self.assertFalse(await owner.open_note('Vault/Projects/Plan.MD'))
                self.assertTrue(attempts[0].closed)
                self.assertFalse(current.closed)
                self.assertEqual(set(owner.library._media), {'Vault/Home.md'})
            entered, released, attempts = Event(), Event(), []
            def preview(text, **kwargs):
                attempts.append(owner.library._media['Vault/Projects/Plan.MD'])
                entered.set()
                if not released.wait(5):
                    raise RuntimeError('Delayed preview timed out')
                return '<html><body>Superseded preview</body></html>'
            owner.host = replace(original_host, preview=preview)
            task = asyncio.create_task(owner.open_note('Vault/Projects/Plan.MD'))
            try:
                for _ in range(100):
                    if entered.is_set():
                        break
                    await asyncio.sleep(.01)
                self.assertTrue(entered.is_set())
                owner.host = original_host
                self.assertTrue(await owner.open_note('Vault/Home.md'))
                released.set()
                self.assertFalse(await task)
                self.assertTrue(attempts[0].closed)
                self.assertFalse(owner.library._media['Vault/Home.md'].closed)
            finally:
                released.set()
                await task
                owner.host = original_host
        self.run_async(exercise())

    setUp = fixtures.set_up_vault
    run_async = fixtures.run_async

    def test_detection_requires_local_directory_marker_and_current_root(self):
        rows = self.provider.list('Vault')
        self.assertEqual(marked_library_root(self.provider, 'Vault', rows), 'Vault')
        self.assertEqual(marked_library_root(ResourceSelection(self.provider), 'Vault', rows), 'Vault')
        self.assertIsNone(marked_library_root(SimpleNamespace(), 'Vault', rows))
        self.assertIsNone(marked_library_root(self.provider, '', self.provider.list('')))
        self.assertIsNone(marked_library_root(self.provider, 'Vault', [dict(path='Vault/.obsidian', directory=False)]))
        self.assertEqual(marked_library_root(LocalFiles(self.vault), '', LocalFiles(self.vault).list('')), '')

    def test_library_owns_screen_and_nested_editor_returns_to_library(self):
        from mobile.reading.reader_lifecycle import document_route, session_route
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        route = 'notes-library:' + owner.session.id
        self.assertTrue(document_route(route))
        self.assertFalse(session_route(route))
        self.assertTrue(self.app._document_tabs_hidden)
        self.assertFalse(hasattr(owner.view, '_workspace_frame'))
        self.assertTrue(self.run_async(owner.open_note('Vault/Home.md')))
        self.assertTrue(self.run_async(owner.open_editor()))
        self.assertIsNotNone(owner.embedded)
        self.assertEqual(self.app.visible_reader(), owner.session.id)
        self.assertEqual(self.app.routes.screens['files'][-1][0], route)
        owner.close()
        self.run_async(owner._close_task)
        self.assertEqual(self.app.native_host.state.destination, 'files')
        self.assertFalse(self.app.routes.screens['files'])
        self.assertFalse(self.app._document_tabs_hidden)

    def test_close_during_transfer_and_pending_note_read_keeps_transfer_running(self):
        from unittest.mock import Mock
        app = self.app
        app.show_cloud(present=False)
        app.show_workspaces()
        owner = self.run_async(open_library_session(app, self.provider, 'Vault', 'files'))
        key = owner.session.id
        entered, released = Event(), Event()
        original = self.provider.open
        def delayed(path):
            entered.set()
            if not released.wait(5):
                raise RuntimeError('Note read fixture timed out')
            return original(path)
        async def exercise():
            restore = getattr(app, 'cloud_restore_task', None)
            if restore is not None:
                await restore
            app.cloud_client = SimpleNamespace(generation=1, cancel=Mock(), package_records=[])
            app.transfer_busy = True
            app.set_cloud_busy(True)
            generation = app.cloud_client.generation
            with patch.object(self.provider, 'open', side_effect=delayed), \
                    patch.object(app.cloud_client, 'cancel', new=Mock()) as cancel, \
                    patch.object(owner.web, 'set_content') as publish:
                task = asyncio.create_task(owner.open_note('Vault/Home.md'))
                try:
                    for _ in range(100):
                        if entered.is_set():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(entered.is_set())
                    self.assertTrue(owner.close_button.enabled)
                    owner.close_button.on_press()
                    self.assertNotIn(key, app.workspace.sessions)
                    self.assertFalse(app.routes.screens['files'])
                    self.assertEqual(app.native_host.state.destination, 'files')
                    self.assertFalse(app._document_tabs_hidden)
                    self.assertTrue(app.transfer_busy)
                    self.assertTrue(app.cloud_busy)
                    self.assertEqual(app.cloud_client.generation, generation)
                    cancel.assert_not_called()
                    publish.reset_mock()  # Disposing clears the page; late reads must not replace it.
                finally:
                    released.set()
                    await task
                    app.transfer_busy = False
                    app.set_cloud_busy(False)
                publish.assert_not_called()
        self.run_async(exercise())

    def test_file_browser_has_no_vault_action(self):
        browser = FileBrowser()
        try:
            browser.set_entries(ResourceSelection(self.provider), 'Vault', self.provider.list('Vault'))
            self.assertFalse(hasattr(browser, 'vault_button'))
        finally:
            self.run_async(browser.close())

    def test_slow_note_and_history_reads_show_loading_and_clear_on_failure(self):
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        async def exercise():
            await owner.open_note('Vault/Home.md')
            await owner.open_note('Vault/Projects/Plan.MD')
            entered, released = Event(), Event()
            original = owner.library.read
            def slow(path, **kwargs):
                entered.set()
                if not released.wait(5):
                    raise RuntimeError('Slow read timed out')
                return original(path, **kwargs)
            with patch.object(owner.library, 'read', side_effect=slow):
                task = asyncio.create_task(owner.navigate_history(-1))
                try:
                    for _ in range(100):
                        if entered.is_set():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(entered.is_set())
                    self.assertTrue(owner.page_loading.active)
                    self.assertIs(owner.page_loading.panel.parent, owner.article)
                    self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
                finally:
                    released.set()
                    await task
            self.assertFalse(owner.page_loading.active)
            self.assertEqual(owner.path, 'Vault/Home.md')
            from unittest.mock import AsyncMock
            with patch.object(owner.library, 'read', side_effect=OSError('Offline')), \
                    patch.object(self.app.main_window, 'dialog', new=AsyncMock()) as dialog:
                self.assertFalse(await owner.open_note('Vault/Projects/Plan.MD'))
                self.assertEqual(EventLog.performed_actions(dialog.call_args.args[0], 'create ErrorDialog')[0]['message'], 'Offline')
            self.assertFalse(owner.page_loading.active)
            self.assertEqual(owner.notice.text, '')
        self.run_async(exercise())

    def test_nested_markdown_preview_and_adaptive_tree_keep_provider_identity(self):
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        def paths():
            return [next(child.tree_path for child in row.children if hasattr(child, 'tree_path')) for row in owner.rows.children]
        self.assertEqual(paths(), ['Vault/Projects', 'Vault/attachment.txt', 'Vault/Home.md'])
        self.assertEqual([row.children[1].browser_entry_kind for row in owner.rows.children], ['folder', 'file', 'file'])
        self.run_async(owner.toggle_folder('Vault/Projects'))
        self.assertEqual(paths(), ['Vault/Projects', 'Vault/Projects/Plan.MD', 'Vault/attachment.txt', 'Vault/Home.md'])
        self.assertEqual(owner.rows.children[1].children[0].style.width, 12)
        self.assertTrue(self.run_async(owner.open_note('Vault/Projects/Plan.MD')))
        self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')
        selected = next(row for row in owner.rows.children if any(getattr(child, 'tree_path', None) == owner.path for child in row.children))
        self.assertEqual(selected._impl._surface_roles[0], 'notes_selection')
        owner.reflow(390)
        self.assertIs(owner.toolbar.parent, owner.view)
        self.assertEqual(list(owner.sidebar.view.children), [owner.article])
        owner.menu.on_press()
        self.assertEqual(list(owner.sidebar.view.children), [owner.article])
        self.assertEqual(owner.sidebar.side, 'files')
        owner.reflow(900)
        self.assertEqual(list(owner.sidebar.view.children), [owner.tree, owner.article])
        self.assertIsNone(owner.sidebar.overlay)
        self.assertFalse(owner.sidebar.sidebar_open)
        self.assertIs(owner.toolbar.parent, owner.article)
        self.assertIn(owner.toolbar, owner.article.children)
        self.assertTrue(all(button.parent is owner.secondary for button in (owner.back_button, owner.forward_button)))
        self.assertIs(owner.secondary.children[-1], owner.document_actions_button)
        self.assertIsNone(owner.up_button.parent)
        self.assertIs(owner.speech.button.parent, owner.document_row)
        from unittest.mock import patch
        with patch.object(owner.speech, 'show') as show:
            owner.speech.button.on_press()
        show.assert_called_once()
        owner.reflow(390)
        self.assertEqual(list(owner.sidebar.view.children), [owner.article])
        self.assertIs(owner.toolbar.parent, owner.view)
        owner.reflow(900)
        self.assertTrue(self.run_async(owner.open_editor()))
        self.assertIs(owner.embedded.library, owner)
        self.assertEqual(owner.embedded.path, 'Vault/Projects/Plan.MD')
        self.assertIs(owner.embedded.resource.provider, self.provider)
        with patch.object(self.app, 'folder_path_visible', side_effect=lambda path, **kw: 'Projects' not in path):
            self.app.refresh_folder_visibility()
            self.assertEqual(paths(), ['Vault/attachment.txt', 'Vault/Home.md'])

    def test_links_stay_within_vault_and_text_opens_in_library(self):
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        self.run_async(owner.open_note('Vault/Home.md'))

        async def follow():
            loop = asyncio.get_running_loop()
            schedule, tasks = loop.create_task, []
            def track(coro):
                task = schedule(coro)
                tasks.append(task)
                return task
            with patch.object(loop, 'create_task', side_effect=track):
                owner.follow_link(owner.web, owner.base + '?target=Projects%2FPlan.MD')
            self.assertEqual(len(tasks), 1)
            await asyncio.wait_for(tasks[0], timeout=5)

        self.run_async(follow())
        self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')

        for target in ('../../outside.md', '/tmp/outside.md', '../.obsidian/private.md', 'https://example.com/note.md'):
            self.assertFalse(owner.follow_link(owner.web, target))
        self.assertTrue(self.run_async(owner.open_note('Vault/attachment.txt')))
        self.assertEqual(owner.path, 'Vault/attachment.txt')
        self.assertTrue(self.run_async(owner.open_note('Vault/Projects/Plan.MD')))
        self.assertFalse(self.run_async(owner.open_note('Vault/.obsidian/private.md')))
        self.assertFalse(self.run_async(owner.open_note('outside.md')))
        self.assertEqual(owner.path, 'Vault/Projects/Plan.MD')

    def test_folder_landing_note_opens_directly_and_remains_a_manageable_child(self):
        landing = self.vault / 'Projects/Projects.md'
        landing.write_text('# Projects\n')
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        def folder_row():
            return next(row for row in owner.rows.children
                        if any(getattr(child, 'tree_path', None) == 'Vault/Projects' for child in row.children))
        self.assertEqual(folder_row().children[1].browser_entry_kind, 'folder_document')
        self.run_async(next(child for child in folder_row().children if hasattr(child, 'tree_path')).on_press())
        self.assertEqual(owner.path, 'Vault/Projects/Projects.md')
        self.run_async(folder_row().children[2].on_press())
        self.assertIn('Vault/Projects/Projects.md', [child.tree_path for row in owner.rows.children for child in row.children if hasattr(child, 'tree_path')])
        self.assertEqual(owner.selected_path, 'Vault/Projects')
        child = next(child for row in owner.rows.children for child in row.children
                     if getattr(child, 'tree_path', None) == 'Vault/Projects/Projects.md')
        self.run_async(child.on_press())
        self.assertEqual(owner.selected_path, 'Vault/Projects/Projects.md')
        owner.library.move('Vault/Projects/Projects.md', 'Vault/Projects/Overview.md')
        self.run_async(owner.load_folder('Vault'))
        self.run_async(owner.load_folder('Vault/Projects'))
        self.assertEqual(folder_row().children[1].browser_entry_kind, 'folder')
        self.assertIn('Vault/Projects/Overview.md', [child.tree_path for row in owner.rows.children for child in row.children if hasattr(child, 'tree_path')])

    def test_oversized_and_linked_notes_do_not_replace_the_current_preview(self):
        from features.notes_library.core.documents import MAX_NOTE
        owner = self.run_async(open_library_session(self.app, self.provider, 'Vault', 'files'))
        self.assertTrue(self.run_async(owner.open_note('Vault/Home.md')))
        (self.vault / 'Huge.md').write_bytes(b'x' * (MAX_NOTE + 1))
        (self.vault / 'Link.md').symlink_to(self.vault / 'Home.md')
        for path in ('Vault/Huge.md', 'Vault/Link.md'):
            self.assertFalse(self.run_async(owner.open_note(path)))
            self.assertEqual(owner.path, 'Vault/Home.md')

    def test_private_read_cannot_publish_after_credentials_are_revoked(self):
        class PrivateFiles(LocalFiles):
            private = True
        provider = PrivateFiles(self.root)
        client = self.app.cloud_client = SimpleNamespace(generation=1, cancel=lambda: None)
        def capture(path):
            generation = client.generation
            def check():
                if client.generation != generation:
                    raise ValueError('Source access revoked')
            return check
        provider.capture_access = capture
        owner = hosted_notes_library_browser(self.app, provider, 'Vault', 'files')
        self.app.notes_library_browser = owner
        entered, released = Event(), Event()
        original = provider.open
        def delayed(path):
            entered.set()
            if not released.wait(5):
                raise RuntimeError('Private read fixture timed out')
            return original(path)
        async def exercise():
            with patch.object(provider, 'open', side_effect=delayed), patch.object(owner.web, 'set_content') as publish:
                task = asyncio.create_task(owner.open_note('Vault/Home.md'))
                try:
                    for _ in range(100):
                        if entered.is_set():
                            break
                        await asyncio.sleep(.01)
                    self.assertTrue(entered.is_set())
                    client.generation += 1
                    released.set()
                    self.assertFalse(await task)
                    publish.assert_not_called()
                finally:
                    released.set()
                    await task
        self.run_async(exercise())
        with patch('commonUtils.filesystem.index.store.directory_index_path',
                   side_effect=AssertionError('Private Notes must not resolve a desktop cache')):
            owner.dispose()
        self.assertEqual(owner.rows.children, [])
        self.assertIsNone(owner.path)
        self.assertEqual(owner.title.text, 'Notes Library closed')

    def test_credential_catalog_cleanup_clears_private_vault_preview(self):
        self.app.show_cloud(present=False)
        class PrivateFiles(LocalFiles):
            private = True
        owner = self.run_async(open_library_session(self.app, PrivateFiles(self.root), 'Vault', 'files'))
        self.assertTrue(self.run_async(owner.open_note('Vault/Home.md')))
        self.app.clear_private_catalog()
        self.assertFalse(owner.valid())
        self.assertIsNone(owner.path)
        self.assertEqual(owner.rows.children, [])
