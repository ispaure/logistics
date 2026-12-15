"""Native widget password retry/close flow with an isolated archive callback."""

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
import base64
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from commonUtils.archives.zip_access import ArchivePasswordError
from commonUtils.runtime.resources.documents import LocalDocuments
from mobile.app.application import LogisticsMobile


class ComicPasswordUITests(unittest.TestCase):
    def test_import_retry_unlock_cancel_and_close_do_not_save_passwords(self):
        fixture = json.loads((Path(__file__).parents[6] / 'mobile_build/native_tests/tests/logisticsmobile/comic_fixture.json').read_text())
        class LocalArchiveClient:
            def request(self, action, **values):
                assert action == 'file_archive'
                if not values.get('member'):
                    with os.fdopen(os.dup(values['fd']), 'rb') as stream, ZipFile(stream) as archive:
                        return [dict(name=i.filename, size=i.file_size, crc=i.CRC, flags=i.flag_bits, directory=i.is_dir()) for i in archive.infolist()]
                if values['password'] != fixture['password']:
                    raise ArchivePasswordError('Wrong ZIP password')
                member = values['member']
                data = b'<ComicInfo />' if member == 'ComicInfo.xml' else base64.b64decode(fixture['page'])
                return dict(data=base64.b64encode(data).decode())
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            LogisticsMobile.storage_root = root
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
            # This test checks unlocked page movement, independently of paired defaults.
            app.preferences.save(comic_layout='single')
            try:
                source = root / 'protected.cbz'
                source.write_bytes(base64.b64decode(fixture['aes']))
                app.show_library()
                app.reader_manager().catalog.library_store.archive_client = LocalArchiveClient()
                record = app.reader_manager().catalog.library_store.import_book(LocalDocuments(), source)
                app.refresh_library()
                app.loop.run_until_complete(app.open_book(record['id']))
                self.assertIsNone(app.reader_manager().active.book_reader)
                self.assertEqual(app.reader_manager().active.book_pending_key, record['id'])
                app.reader_manager().active.book_password.value = 'wrong'
                app.loop.run_until_complete(app.unlock_book())
                self.assertEqual(app.reader_manager().active.book_password.value, '')
                self.assertIn('Try again', app.reader_manager().active.book_status.text)
                self.assertIn(app.reader_manager().active.book_unlock_panel, app.reader_manager().active.library_view.children)
                app.cancel_book_unlock()
                self.assertIsNone(app.reader_manager().active.book_pending_key)
                app.loop.run_until_complete(app.open_book(record['id']))
                app.reader_manager().active.book_password.value = fixture['password']
                app.loop.run_until_complete(app.unlock_book())
                self.assertIsNotNone(app.reader_manager().active.book_reader, app.reader_manager().active.book_status.text)
                self.assertNotIn(app.reader_manager().active.book_unlock_panel, app.reader_manager().active.library_view.children)
                raw_source = app.reader_manager().active.book_reader.document.source
                app.loop.run_until_complete(app.next_book_page())
                self.assertEqual(app.reader_manager().active.book_record['position'], 1)
                owner = app.reader_manager().active
                self.assertNotIn('Lock protected comic', [label for label, _ in owner.reader_actions.actions])
                self.assertFalse(hasattr(owner, 'book_lock'))
                self.assertTrue(app.request_reader_close(owner.session.id))
                app.loop.run_until_complete(owner._exit_task)
                self.assertNotIn(owner.session.id, app.workspace.sessions)
                self.assertIsNone(raw_source.password)
                self.assertEqual(raw_source.cache_bytes, 0)
                self.assertFalse(owner.book_content.children)
                self.assertTrue(app.reader_manager().catalog.library_store.path(record['id'], '.cbz').exists())
            finally:
                app.main_window.close()
                close_loop(app.loop)
