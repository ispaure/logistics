"""Widget contracts using Toga's official dummy backend, not device evidence."""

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
from mobile_build.native_tests.tests.logisticsmobile.fixtures import make_books
from features.lm.mobile.chat_fixture import fixture_server


def seed_download(store, name, data):
    """Represent a completed private copy created by an older app version."""
    from uuid import uuid4
    folder = store.root / uuid4().hex
    folder.mkdir()
    target = folder / name
    target.write_bytes(data)
    (folder / '.complete').write_text(name)
    return target


class MobileUITests(unittest.TestCase):
    def test_create_edit_recover_switch_import_save_and_conflict_copy(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            LogisticsMobile.storage_root = root
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
            self.assertEqual(app.native_host.state.destination, 'home')
            self.assertFalse(app._home_status_row.children)
            self.assertIsNone(app._home_status_row.parent)
            creator, = app.home_sections._home_primary_buttons
            self.assertEqual(creator.accessible_name, 'New document')
            self.assertEqual(creator.control_icon, 'compose')
            app.show_settings()
            app.settings_navigation.sections['App']
            app.settings_navigation.sections['Appearance']
            app.text_font_size_choice.value = '20'
            app.settings_navigation.sections['App'].restart_choice.value = 'Start at Home'
            app.save_preferences()
            self.assertEqual(app.preferences.values['text_font_size'], '20')
            self.assertEqual(app.preferences.values['document_restart'], 'home')
            app.show_documents(destination='documents')
            first = app.current.id
            self.assertEqual(app.native_host.state.destination, 'documents')
            app.name.value = 'Notes.md'
            app.editor.value = '# Recovered\n'
            app.native_host.root._impl._set_value('current_tab_index', app.native_host.destinations.index('settings'))
            app.native_host.root.on_select()
            self.assertIs(app.body, app.routes.body('settings'))
            app.native_host.root._impl._set_value('current_tab_index', app.native_host.destinations.index('documents'))
            app.native_host.root.on_select()
            self.assertIs(app.body.children[0], app.document_view)
            self.assertEqual(app.editor.value, '# Recovered\n')
            recovered = app.store.open(first)
            self.assertEqual(recovered.name, 'Notes.md')
            self.assertTrue(recovered.modified)
            app.new_document()
            app.selector.value = 'Notes.md'
            self.assertEqual(app.current.id, first)
            self.assertEqual(app.editor.value, '# Recovered\n')
            app.save_document()
            self.assertFalse(app.store.open(first).modified)
            source = root / 'external.txt'
            source.write_bytes(b'external\r\n')
            with patch('mobile.documents.pickers.system_pickers.pick_document', new=AsyncMock(return_value=(LocalDocuments(), source))):
                app.loop.run_until_complete(app.import_document())
            self.assertTrue(app.import_button.enabled)
            self.assertEqual(app.editor.value, 'external\n')
            app.editor.value = 'edited\n'
            app.save_document()
            self.assertEqual(source.read_bytes(), b'external\r\n')
            conflicted = app.current.id
            app.current.snapshot.path.write_bytes(b'changed outside the app')
            app.editor.value = 'keep these edits'
            app.save_document()
            self.assertIn('changed', app.status.text)
            app.save_copy()
            self.assertNotEqual(app.current.id, conflicted)
            self.assertEqual(app.current.text, 'keep these edits')
            app.show_preview()
            preview = app.preview
            self.assertIs(app.body.children[0].children[-1], app.preview)
            app.show_documents(destination='documents')
            app.show_preview()
            self.assertIs(app.preview, preview)
            app.show_documents(destination='documents')
            with patch('mobile.documents.pickers.system_pickers.export_document', new=AsyncMock(return_value=True)) as export:
                app.loop.run_until_complete(app.export_document())
                self.assertEqual(export.await_args.args[2], b'keep these edits')
            self.assertTrue(app.export_button.enabled)
            self.assertIn('exported', app.status.text)
            app.show_library()
            fixtures = root / 'fixtures'
            fixtures.mkdir()
            epub, comic = make_books(fixtures)
            record = app.reader_manager().catalog.library_store.import_book(LocalDocuments(), epub)
            app.refresh_library()
            app.loop.run_until_complete(app.open_book(record['id']))
            self.assertIsNotNone(app.reader_manager().active.book_reader, app.reader_manager().active.book_status.text)
            self.assertFalse(app.reader_manager().active.previous_page.enabled)
            self.assertTrue(app.reader_manager().active.next_page.enabled)
            reader_view = app.reader_manager().active.book_content.children[0]
            app.loop.run_until_complete(app.next_book_page())
            self.assertIs(app.reader_manager().active.book_content.children[0], reader_view)
            self.assertEqual(app.reader_manager().active.book_record['position'], 1)
            self.assertFalse(app.reader_manager().active.next_page.enabled)
            app.loop.run_until_complete(app.toggle_bookmark())
            self.assertEqual(app.reader_manager().active.book_record['epub_bookmarks'], [
                dict(path=app.reader_manager().active.book_reader.spine[1], offset=0)])
            record = app.reader_manager().catalog.library_store.import_book(LocalDocuments(), comic)
            app.refresh_library()
            app.loop.run_until_complete(app.open_book(record['id']))
            self.assertEqual(app.reader_manager().active.book_reader.pages, ['page2.png', 'page10.png'])
            from mobile.system.external_display import comic_canvas
            self.assertIsNotNone(comic_canvas(app.reader_manager().active.book_content).image)
            with fixture_server() as (url, started, release, requests):
                app.show_chat()
                app.chat_url.value = url
                app.chat_key.value = 'synthetic-ui-key'
                app.loop.run_until_complete(app.refresh_chat_models())
                self.assertEqual(app.chat_model.value, 'fixture-model')
                app.chat_prompt.value = 'Hello fixture'
                app.loop.run_until_complete(app.send_chat())
                self.assertEqual(app.chat_current['messages'][-1]['status'], 'complete', app.chat_status.value)
                self.assertEqual(app.chat_current['messages'][-1]['content'], 'Native fixture reply')
                self.assertNotIn('synthetic-ui-key', app.chat_store.path(app.chat_current['id']).read_text())
                app.show_chat_configuration()
                app.show_chat()
            class FixtureCloud:
                package_name = ''
                generation = 1
                forgotten = False
                def connection_identity(self, remote):
                    return remote + '-identity'
                def import_package(self, access, reference, password, *, remember=True):
                    with access.open(reference) as (name, stream):
                        assert stream.read(1024) == b'synthetic package'
                    self.package_name = name
                    self.generation += 1
                    assert password == 'synthetic-ui-password'
                    return ['Fixture']
                def entries(self, remote, path=''):
                    assert remote == 'Fixture'
                    return [dict(path='fixture.txt', size=22, directory=False)]
                def clear(self):
                    self.forgotten = True
                def cancel(self):
                    pass
            credentials = fixtures / 'credentials.zip'
            credentials.write_bytes(b'synthetic package')
            app.cloud_client = FixtureCloud()
            app.show_cloud()
            with patch('mobile.documents.pickers.system_pickers.pick_document', new=AsyncMock(return_value=(LocalDocuments(), credentials))):
                app.loop.run_until_complete(app.choose_cloud_package())
                self.assertTrue(app.cloud_import.enabled)
                app.cloud_password.value = 'synthetic-ui-password'
                app.loop.run_until_complete(app.import_cloud_package())
            self.assertEqual(app.cloud_password.value, '')
            app.loop.run_until_complete(app.browse_cloud())
            app.cloud_entries.value = next(iter(app.cloud_rows))
            app.refresh_downloads(seed_download(app.downloads, 'fixture.txt', b'Private cloud fixture\n'))
            self.assertEqual(len(app.downloads.items()), 1)
            app.loop.run_until_complete(app.open_download())
            self.assertEqual(app.private_sessions.active.crypt_text.value, 'Private cloud fixture\n')
            app.show_cloud()
            app.loop.run_until_complete(app.clear_cloud())
            self.assertTrue(app.cloud_client.forgotten)
            self.assertEqual(len(app.downloads.items()), 1)
            app.main_window.close()
            close_loop(app.loop)


if __name__ == '__main__':
    unittest.main()
