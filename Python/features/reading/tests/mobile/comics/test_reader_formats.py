"""Comic and EPUB controls expose only settings usable by that format."""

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
from unittest.mock import AsyncMock, patch

from commonUtils.runtime.resources.documents import LocalDocuments
from mobile.app.application import LogisticsMobile
from services.documents.readers import PrivateReader
from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books


def labels(widget):
    result = [str(getattr(widget, 'text', ''))]
    for child in getattr(widget, 'children', ()):
        result.extend(labels(child))
    content = getattr(widget, 'content', None)
    if content is not None:
        result.extend(labels(content))
    return result


class ReaderFormatTests(unittest.TestCase):
    def test_boundary_swipes_hint_then_open_neighbor_for_comics_and_manga(self):
        from types import SimpleNamespace
        from zipfile import ZipFile
        for rtl in (False, True):
            with self.subTest(rtl=rtl), TemporaryDirectory() as directory:
                root = Path(directory)
                LogisticsMobile.storage_root = root
                app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
                app.preferences.save(comic_layout='double', comic_split_wide='false')
                fixtures = root / 'fixtures'
                fixtures.mkdir()
                _, source = make_books(root)
                with ZipFile(source, 'a') as archive:
                    archive.writestr('ComicInfo.xml', '<ComicInfo><Manga>' +
                        ('YesAndRightToLeft' if rtl else 'No') + '</Manga></ComicInfo>')
                async def exercise():
                    store = app.reader_manager().catalog.library_store
                    records = []
                    for name in ('01.cbz', '02.cbz', '03.cbz'):
                        path = fixtures / name
                        path.write_bytes(source.read_bytes())
                        records.append(store.import_book(LocalDocuments(), path))
                    async def swipe(owner, direction):
                        provider = hasattr(owner, 'crypt_reader')
                        # The provider's opening/layout workers must finish before
                        # sending a gesture; busy readers deliberately ignore it.
                        import asyncio
                        await asyncio.sleep(.02)
                        if provider and owner.cloud_busy:
                            await owner.operation_idle.wait()
                        physical = -direction if rtl else direction
                        (owner.swipe_crypt_page if provider else owner.swipe_book_page)(physical)
                        await owner._comic_swipe_task
                    for provider in (False, True):
                        if provider:
                            rows = [dict(path='Comics/' + name, name=name, directory=False)
                                    for name in ('01.cbz', '02.cbz', '03.cbz')]
                            rows.append(dict(path='Other/99.cbz', name='99.cbz', directory=False))
                            files = SimpleNamespace(root=root / 'provider', private=False, list=lambda folder='': rows)
                            def open_copy(key, **kwargs):
                                reader = PrivateReader(key, source.read_bytes())
                                reader.key = key
                                return reader
                            copies = SimpleNamespace(root=files.root, provider=files, open=open_copy, encrypted=False)
                            app.show_cloud(present=False)
                            await app.open_crypt(copies=copies, key='Comics/02.cbz')
                            def current():
                                return app.private_sessions.active
                            def identity(owner):
                                return owner.crypt_reader.key
                            expected = ['Comics/' + name for name in ('01.cbz', '02.cbz', '03.cbz')]
                        else:
                            await app.open_book(records[1]['id'])
                            def current():
                                return app.provider_sessions().active or app.readers.active
                            names = ('01.cbz', '02.cbz', '03.cbz')
                            stored_names = {record['id']: name for record, name in zip(records, names)}
                            def identity(owner):
                                return (owner.crypt_reader.key if hasattr(owner, 'crypt_reader')
                                        else stored_names[owner.book_record['id']])
                            expected = list(names)
                        middle = current()
                        await swipe(middle, -1)
                        self.assertIs(current(), middle)
                        self.assertIn('Swipe ' + ('left to right' if rtl else 'right to left') + ' to read', app._comic_boundary_feedback.reading_text)
                        await swipe(middle, -1)
                        self.assertEqual(identity(current()), expected[0])
                        await current().next_provider_comic_file()
                        middle = current()
                        self.assertEqual(identity(middle), expected[1])
                        await swipe(middle, 1)
                        self.assertIn('End of comic', app._comic_boundary_feedback.message,
                            (provider, getattr(middle, 'comic_navigation', None).__dict__ if not hasattr(middle, 'crypt_reader')
                             else middle.crypt_reader.comic_navigation.__dict__))
                        self.assertIn('next volume', app._comic_boundary_feedback.volume_text)
                        self.assertEqual(identity(current()), expected[1])
                        await swipe(middle, 1)
                        self.assertEqual(identity(current()), expected[2])
                        last = current()
                        await swipe(last, 1)
                        await swipe(last, 1)
                        self.assertIs(current(), last)
                        self.assertEqual(app._comic_boundary_feedback.volume_text, '')
                try:
                    app.loop.run_until_complete(exercise())
                finally:
                    from features.reading.comics.reader.mobile.boundary_feedback import clear
                    clear(app)
                    app.main_window.close()
                    close_loop(app.loop)
                    LogisticsMobile.storage_root = None

    def test_imported_and_provider_comic_controls_preserve_epub_preferences(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            LogisticsMobile.storage_root = root
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            fixtures = root / 'fixtures'
            fixtures.mkdir()
            epub, comic = make_books(fixtures)

            def check(actions, tools, appearance, is_comic):
                menu = {title for title, _ in actions}
                self.assertNotIn('All documents', menu)
                tools_text = '\n'.join(labels(tools)).lower()
                form = '\n'.join(labels(appearance)).lower()
                if is_comic:
                    self.assertIn('Info', menu)
                    for title in ('Read aloud…', 'Find in chapter…', 'Contents and bookmarks…',
                                  'Previous comic', 'Next comic', 'First comic page', 'Last comic page'):
                        self.assertNotIn(title, menu)
                    self.assertNotIn('bookmark', tools_text)
                    self.assertNotIn('save as', tools_text)
                    self.assertNotIn('discard changes', tools_text)
                    for text in ('font', 'spacing', 'margin', 'theme', 'maximum width'):
                        self.assertNotIn(text, form)
                    self.assertIn('comic page layout', form)
                    self.assertIn('Fit comic page', menu)
                else:
                    self.assertIn('Read aloud…', menu)
                    if tools is not None:
                        self.assertIn('bookmark', tools_text)
                    else:
                        self.assertIn('Chapters and bookmarks', menu)
                    self.assertIn('epub\ntext size', form)
                    self.assertNotIn('comic page layout', form)
                    self.assertNotIn('Fit comic page', menu)
                    self.assertNotIn('Previous comic', menu)

            async def exercise():
                app.show_cloud(present=False)
                for path, kind in ((comic, 'comic'), (epub, 'epub')):
                    record = app.reader_manager().catalog.library_store.import_book(LocalDocuments(), path)
                    await app.open_book(record['id'])
                    owner = app.readers.active
                    owner.show_reader_appearance()
                    appearance = (owner.reader_appearance if kind == 'comic'
                                  else app.routes.body(owner.presentation_destination).children[-1])
                    check(owner.reader_actions.actions, owner.reader_tools_view, appearance, kind == 'comic')
                    if kind == 'epub':
                        self.assertTrue(app.routes.back())
                    if kind == 'comic':
                        comic_menu = [title for title, _ in owner.reader_actions.actions]
                        with patch.object(app.main_window, 'dialog', new=AsyncMock()) as dialog, \
                                patch('mobile.reading.reader_chrome.toga.InfoDialog') as info:
                            await owner.show_comic_info()
                            info.assert_called_once_with('Comic path', str(owner.library_store.path(record['id'], '.cbz')))
                            dialog.assert_awaited_once_with(info.return_value)
                        comic_tools = labels(owner.reader_tools_view)
                        before = dict(app.preferences.values)
                        owner.reader_layout.value = 'single'
                        await owner.apply_reader_appearance()
                        for key in before.keys() - {'comic_layout'}:
                            self.assertEqual(app.preferences.values[key], before[key])
                        self.assertEqual(owner.book_record['position'], 0)
                    self.assertTrue(app.close_session(owner.session.id))
                    # Same UI contracts for Local/LocalCrypt and read-only remote previews.
                    for read_only in (False, True):
                        reader = PrivateReader(path.name, path.read_bytes())
                        reader.key = record['id']
                        reader.read_only = read_only
                        app.show_home()
                        with patch.object(app.crypt_copies, 'open', return_value=reader):
                            self.assertTrue(await app.open_crypt(copies=app.crypt_copies, key=record['id']))
                        provider = app.private_sessions.active
                        provider.show_provider_layout()
                        appearance = (provider.provider_appearance if kind == 'comic'
                                      else app.routes.body(provider.presentation_destination).children[-1])
                        check(provider.crypt_actions_menu.actions, provider.crypt_tools_view, appearance, kind == 'comic')
                        if kind == 'epub':
                            menu = dict(provider.crypt_actions_menu.actions)
                            self.assertNotIn('Open / Metadata…', menu)
                            self.assertIsNone(provider.crypt_tools_view)
                            self.assertEqual('Edit metadata…' in menu, not read_only)
                            self.assertTrue(app.routes.back())
                            await menu['Chapters and bookmarks']()
                            tools = provider.provider_epub_view.tools
                            self.assertIn(tools.panel, tools.widget.children)
                            tools.close()
                        if kind == 'comic':
                            with patch.object(app.main_window, 'dialog', new=AsyncMock()) as dialog, \
                                    patch('mobile.documents.providers.provider_ui.provider_ui.toga.InfoDialog') as info, \
                                    patch.object(provider.manager, 'available', return_value=True):
                                await provider.show_provider_comic_info()
                                info.assert_called_once_with('Comic path', str(app.crypt_copies._data(record['id'])))
                                dialog.assert_awaited_once_with(info.return_value)
                            with patch.object(app.main_window, 'dialog', new=AsyncMock()) as dialog, \
                                    patch.object(provider.manager, 'available', return_value=False):
                                await provider.show_provider_comic_info()
                                dialog.assert_not_awaited()
                            # The synthetic encrypted reader has no saved opening reference.
                            unsupported = {'Show in folder', 'Favourite file'}
                            if read_only:
                                unsupported.add('Edit metadata…')
                            self.assertEqual([title for title, _ in provider.crypt_actions_menu.actions],
                                             [title for title in comic_menu if title not in unsupported])
                            self.assertEqual(labels(provider.crypt_tools_view), comic_tools)
                            before = dict(app.preferences.values)
                            provider.provider_layout.value = 'auto'
                            await provider.apply_provider_layout()
                            for key in before.keys() - {'comic_layout'}:
                                self.assertEqual(app.preferences.values[key], before[key])
                        self.assertNotIn('All documents', dict(provider.crypt_actions_menu.actions))
                        app.show_documents_hub()
                        self.assertEqual(app.native_host.state.destination, 'documents')
                        self.assertFalse(app.routes.screens['documents'])
                        self.assertIn(provider.session.id, app.workspace.sessions)
                        self.assertTrue(app.private_sessions.close(provider.session.id, discard=True))
                await app.readers.catalog.metadata_task
                await app.readers.catalog.library_scan_task
            try:
                app.loop.run_until_complete(exercise())
            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_info_paths_describe_storage_without_serializing_credentials(self):
        from types import SimpleNamespace
        from mobile.reading.reader_controls import provider_comic_path
        reader = SimpleNamespace(key='Comics/Issue 1.cbz', source=SimpleNamespace(path='/private/ciphertext'))
        remote = SimpleNamespace(remote_storage=True, remote='Cloud', password='must-not-appear')
        self.assertEqual(provider_comic_path(remote, reader), 'Cloud:Comics/Issue 1.cbz')
        crypt = SimpleNamespace(provider=SimpleNamespace(private=True, remote='Secret'), password='must-not-appear')
        self.assertEqual(provider_comic_path(crypt, reader), 'Secret - Encrypted Copy/Comics/Issue 1.cbz')
        local = SimpleNamespace(provider=SimpleNamespace(private=False))
        self.assertEqual(provider_comic_path(local, reader), '/private/ciphertext')

    def test_comic_file_buttons_stay_above_page_and_keep_controls_visible(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            LogisticsMobile.storage_root = root
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            fixtures = root / 'fixtures'
            fixtures.mkdir()
            _, source = make_books(root)
            async def exercise():
                store = app.reader_manager().catalog.library_store
                records = []
                for name in ('01.cbz', '02.cbz', '03.cbz'):
                    path = fixtures / name
                    path.write_bytes(source.read_bytes())
                    records.append(store.import_book(LocalDocuments(), path))
                await app.open_book(records[1]['id'])
                owner = app.readers.active
                self.assertFalse(hasattr(owner.library_view, '_workspace_menu_button'))
                self.assertNotIn(owner.reader_header, owner.library_view.children)
                owner.set_reading_mode(False)
                self.assertLess(owner.library_view.children.index(owner.reader_header),
                                owner.library_view.children.index(owner.book_content))
                self.assertEqual(owner.comic_header.previous.control_icon, 'previous_comic')
                self.assertEqual(owner.comic_header.following.accessible_name, 'Next comic file')
                self.assertTrue(owner.comic_header.previous.enabled)
                self.assertTrue(owner.comic_header.following.enabled)
                await owner.comic_header.following.on_press()
                last = app.private_sessions.active
                self.assertEqual(last.crypt_reader.key, '03.cbz')
                self.assertFalse(last.crypt_immersive)
                self.assertFalse(last.comic_header.following.enabled)
                await last.comic_header.previous.on_press()
                await app.private_sessions.active.comic_header.previous.on_press()
                first = app.private_sessions.active
                self.assertEqual(first.crypt_reader.key, '01.cbz')
                self.assertFalse(first.comic_header.previous.enabled)
                first.toggle_private_reading_mode()
                self.assertTrue(first.crypt_immersive)
                from types import SimpleNamespace
                rows = [dict(path=name, name=name, directory=False) for name in ('01.cbz', '02.cbz', '03.cbz')]
                provider = SimpleNamespace(root=root / 'provider', private=False, list=lambda folder='': rows)
                def open_copy(key, **kwargs):
                    reader = PrivateReader(key, source.read_bytes())
                    reader.key = key
                    return reader
                copies = SimpleNamespace(root=provider.root, provider=provider, open=open_copy, encrypted=False)
                app.show_cloud(present=False)
                self.assertTrue(await app.open_crypt(copies=copies, key='02.cbz'))
                private = app.private_sessions.active
                self.assertFalse(hasattr(private.crypt_view, '_workspace_menu_button'))
                private.toggle_private_reading_mode()
                self.assertTrue(private.comic_header.previous.enabled)
                self.assertTrue(private.comic_header.following.enabled)
                await private.comic_header.following.on_press()
                last_private = app.private_sessions.active
                self.assertEqual(last_private.crypt_reader.key, '03.cbz')
                self.assertFalse(last_private.crypt_immersive)
                self.assertFalse(last_private.comic_header.following.enabled)
                self.assertIn(last_private.comic_header.widget, last_private.reading_frame.controls)
                self.assertIn(last_private.page_footer.widget, last_private.reading_frame.controls)
                self.assertIs(last_private.page_footer.status, last_private.crypt_title)
                for key in list(app.private_sessions.controllers):
                    self.assertTrue(app.private_sessions.close(key, discard=True))
                await app.readers.catalog.metadata_task
                await app.readers.catalog.library_scan_task
            try:
                app.loop.run_until_complete(exercise())
            finally:
                app.main_window.close()
                close_loop(app.loop)
