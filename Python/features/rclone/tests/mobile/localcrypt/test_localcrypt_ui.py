"""Official Toga dummy backend: encrypted copies never enter persistent editors."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack
from commonUtils.testing.event_loop import close_loop
from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from mobile.app.application import LogisticsMobile
from mobile_build.tests.support.localcrypt import seed_offline_copy


class LocalCryptUITests(unittest.TestCase):
    def cancel_close_dialog(self, app):
        pending = list(app._document_close_tasks.values())
        self.assertEqual(len(pending), 1)
        app.main_window._impl.dialog_responses.setdefault('QuestionDialog', []).append('cancel')
        app.loop.run_until_complete(pending[0])
        self.assertFalse(app._document_close_tasks)

    def test_ini_opens_edits_and_saves_without_plaintext_history(self):
        class Client:
            generation = 0
            data = b'[Settings]\r\nvalue=private-ini-sentinel\r\n'
            def request(self, action, **values):
                if action == 'crypt_describe':
                    return 'settings.ini'
                if action == 'crypt_decode':
                    return dict(name='settings.ini', data=base64.b64encode(self.data).decode())
                if action == 'crypt_encode':
                    self.data = base64.b64decode(values['data'])
                    os.write(values['fd'], b'new opaque ini ciphertext')
                    return True
                raise AssertionError(action)
            def crypt_remotes(self): return []
            def cancel(self): pass
        with TemporaryDirectory() as directory, ExitStack() as fixture_cleanup:
            root = Path(directory).resolve()
            LogisticsMobile.storage_root = root
            fixture_cleanup.callback(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics', 'io.github.ispaure.logisticsmobile')
            fixture_cleanup.callback(close_loop, app.loop)
            fixture_cleanup.callback(app.main_window.close)
            app.cloud_client = Client()
            app.show_cloud(present=False)
            key = seed_offline_copy(app.crypt_copies)
            self.assertTrue(app.loop.run_until_complete(app.open_crypt(copies=app.crypt_copies, key=key)), app.cloud_status.value)
            owner = app.private_sessions.active
            self.assertIn('value=private-ini-sentinel', owner.crypt_text.value)
            owner.crypt_text.value = '[Settings]\nvalue=edited-private-ini-sentinel\n'
            app.loop.run_until_complete(owner.save_crypt())
            self.assertFalse(owner.private_dirty(), owner.crypt_title.text)
            self.assertEqual(app.cloud_client.data, b'[Settings]\r\nvalue=edited-private-ini-sentinel\r\n')
            # Another native client/scene replacing credentials must also retire
            # already displayed plaintext, not merely reject future range reads.
            app.cloud_client.generation += 1
            app.screen_privacy.retire_stale()
            self.assertEqual(owner.crypt_text.value, '')
            self.assertIsNone(owner.crypt_reader)
            self.assertFalse(app.private_sessions.controllers)
            app.close_crypt()
            for path in root.rglob('*'):
                if path.is_file():
                    self.assertNotIn(b'private-ini-sentinel', path.read_bytes())

    def test_existing_offline_copy_read_close_and_forget_without_plaintext_documents(self):
        class Client:
            generation = 0

            def request(self, action, **values):
                if action == 'crypt_path':
                    return dict(identity='b' * 64, path=values.get('path', ''))
                if action == 'crypt_describe':
                    return 'note.md'
                if action == 'crypt_encode':
                    self.data = base64.b64decode(values['data'])
                    os.write(values['fd'], b'updated opaque ciphertext')
                    return True
                if action == 'crypt_decode':
                    return dict(name='note.md', data=base64.b64encode(getattr(self, 'data', b'# private reader sentinel')).decode())
                raise AssertionError(action)
            def crypt_remotes(self):
                return ['Secret']
            def clear(self):
                pass
            def cancel(self):
                pass
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            LogisticsMobile.storage_root = root
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
            try:
                app.cloud_client = Client()
                app.show_cloud()
                app.loop.run_until_complete(app._load_crypt_remote_names())
                app.cloud_remote.items = ['Secret']
                app.cloud_open_remote = 'Secret'
                app.cloud_rows = {'note.md': dict(path='note.md', directory=False)}
                app.cloud_entries.items = ['note.md']
                key = seed_offline_copy(app.crypt_copies)
                app.loop.run_until_complete(app.refresh_crypt())
                app.crypt_selector.value = next(label for label, value in app.crypt_labels.items() if value == key)
                self.assertEqual(len(app.crypt_labels), 1)
                app.loop.run_until_complete(app.open_crypt())
                owner = app.provider_sessions().active
                self.assertIsNotNone(owner, app.cloud_status.value)
                self.assertIsNotNone(owner.crypt_reader)
                self.assertEqual(owner.crypt_text.value, '# private reader sentinel')
                owner.crypt_text.value = '# edited private reader sentinel'
                app.close_crypt()
                self.cancel_close_dialog(app)
                self.assertIsNotNone(owner.crypt_reader)
                self.assertFalse(app.exit_app(app))
                app.loop.run_until_complete(app.clear_cloud())
                self.assertIsNotNone(owner.crypt_reader)
                self.assertEqual(owner.crypt_text.value, '# edited private reader sentinel')
                app.loop.run_until_complete(app.save_crypt())
                self.assertIn('Saved locally', owner.crypt_title.text)
                self.assertFalse(app.private_dirty())
                app.close_crypt()
                self.assertIsNone(app.provider_sessions().active)
                self.assertIsNone(owner.crypt_reader)
                self.assertEqual(owner.crypt_text.value, '')
                app.loop.run_until_complete(app.open_crypt())
                owner = app.provider_sessions().active
                app.show_cloud()
                app.loop.run_until_complete(app.clear_cloud())
                self.assertIsNone(app.provider_sessions().active)
                self.assertEqual(owner.crypt_text.value, '')
                for file in root.rglob('*'):
                    if file.is_file():
                        self.assertNotIn(b'private reader sentinel', file.read_bytes())
                self.assertEqual(len(list((root / 'LocalCrypt').glob('*/data'))), 1)
            finally:
                app.main_window.close()
                close_loop(app.loop)

    def test_metadata_form_retains_failed_edits_and_clears_on_close(self):
        from io import BytesIO
        from zipfile import ZipFile
        from unittest.mock import patch
        from services.documents.readers import PrivateReader
        png = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
        def reader(title):
            data = BytesIO()
            with ZipFile(data, 'w') as archive:
                archive.writestr('page.png', png)
                archive.writestr('ComicInfo.xml', f'<ComicInfo><Title>{title}</Title></ComicInfo>')
            result = PrivateReader('comic.cbz', data.getvalue())
            result.key = 'a' * 32
            return result
        class Client:
            generation = 0

            def cancel(self): pass
        with TemporaryDirectory() as directory:
            LogisticsMobile.storage_root = Path(directory).resolve()
            self.addCleanup(setattr, LogisticsMobile, 'storage_root', None)
            app = LogisticsMobile('Logistics Mobile', 'io.github.ispaure.logisticsmobile')
            try:
                app.cloud_client = Client()
                app.show_cloud()
                app.crypt_labels = {'comic': 'a' * 32}
                app.crypt_selector.items = ['comic']
                with patch.object(app.crypt_copies, 'capture_access', return_value=lambda: None), patch.object(app.crypt_copies, 'open', return_value=reader('Before')):
                    app.loop.run_until_complete(app.open_crypt())
                owner = app.provider_sessions().active
                app.loop.run_until_complete(owner.operation_idle.wait())
                app.edit_crypt_metadata()
                owner.crypt_metadata_fields['Title'].value = 'After'
                app.close_crypt()
                self.cancel_close_dialog(app)
                self.assertIsNotNone(owner.crypt_reader)
                app.edit_crypt_metadata()
                with patch.object(app.crypt_copies, 'save_metadata', side_effect=ValueError('conflict')):
                    app.loop.run_until_complete(app.save_crypt_metadata())
                self.assertEqual(owner.crypt_metadata_fields['Title'].value, 'After')
                self.assertIn('edits retained', owner.crypt_metadata_status.text)
                with patch.object(app.crypt_copies, 'save_metadata', return_value=reader('After')):
                    app.loop.run_until_complete(app.save_crypt_metadata())
                self.assertFalse(app.private_dirty())
                app.close_crypt()
                self.assertEqual(owner.crypt_metadata_initial, {})
                self.assertEqual(owner.crypt_metadata_fields, {})
                self.assertIsNone(owner.crypt_metadata_view.content)
            finally:
                app.main_window.close()
                close_loop(app.loop)
