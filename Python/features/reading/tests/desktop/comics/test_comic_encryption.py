"""Content-preserving encryption and one fallback password across a selection."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import patch
import zipfile
from commonUtils.archives.zip_access import open_archive, is_encrypted
from features.reading.comics.archive.encryption import plan_encryption, execute_encryption, encrypt_comic


class EncryptionFixture:
    def setUp(self):
        if isinstance(self, QtTestCase):
            self.temp = self.temporary_directory()
        else:
            self.temp = TemporaryDirectory()
            self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def comic(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(path, 'w') as archive:
            archive.comment = b'archive comment'
            archive.writestr('wrapper/empty/', b'')
            archive.writestr('wrapper/page 1.png', b'unchanged image bytes')
            archive.writestr('ComicInfo.xml', b'<ComicInfo/>')
        return path

    def contents(self, path, password=None):
        with open_archive(path, password=password) as archive:
            return archive.comment, [(i.filename, archive.read(i)) for i in archive.infolist()]

class ComicEncryptionTests(EncryptionFixture, unittest.TestCase):
    def test_preserves_entries_and_content_and_skips_encrypted(self):
        path = self.comic('Comic.cbz')
        before = self.contents(path)
        self.assertTrue(encrypt_comic(path, 'secret'))
        self.assertTrue(is_encrypted(path))
        self.assertEqual(self.contents(path, 'secret'), before)
        encrypted = path.read_bytes()
        self.assertFalse(encrypt_comic(path, 'different'))
        self.assertEqual(path.read_bytes(), encrypted)

    def test_recursive_selection_deduplicates_and_shares_missing_password(self):
        first = self.comic('one.cbz')
        second = self.comic('nested/two.CBZ')
        configured = self.comic('configured/three.cbz')
        (configured.parent / 'remoteConfig.ini').write_text('[LogisticsZIP]\narchive_password=local\n')
        plan = plan_encryption([self.root, first])
        self.assertEqual(set(plan.missing), {first, second})
        result = execute_encryption(plan, 'shared')
        self.assertEqual(len(result['encrypted']), 3)
        self.assertFalse(result['failed'])
        for path, password in [(first, 'shared'), (second, 'shared'), (configured, 'local')]:
            self.contents(path, password)

    def test_failed_verification_preserves_original(self):
        path = self.comic('Comic.cbz')
        before = path.read_bytes()
        with patch('features.reading.comics.archive.encryption.stream_signature', side_effect=ValueError('verification failed')):
            with self.assertRaises(ValueError):
                encrypt_comic(path, 'secret')
        self.assertEqual(path.read_bytes(), before)

    def test_empty_archive_is_not_replaced_by_unencrypted_output(self):
        path = self.root / 'empty.cbz'
        with zipfile.ZipFile(path, 'w'):
            pass
        before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'empty'):
            encrypt_comic(path, 'secret')
        self.assertEqual(path.read_bytes(), before)

    def test_missing_password_preserves_original(self):
        path = self.comic('Comic.cbz')
        before = path.read_bytes()
        result = execute_encryption(plan_encryption([path]))
        self.assertIn(path, result['failed'])
        self.assertEqual(path.read_bytes(), before)

    def test_cancellation_finishes_current_and_leaves_remaining_unchanged(self):
        from threading import Event
        first, second = self.comic('one.cbz'), self.comic('two.cbz')
        before = second.read_bytes()
        plan = plan_encryption([first, second])
        cancel = Event()
        updates = []
        def encrypt(path, password):
            cancel.set()  # User cancellation arriving during the first archive.
            return encrypt_comic(path, password)
        with patch('features.reading.comics.archive.encryption.encrypt_comic', side_effect=encrypt):
            result = execute_encryption(plan, 'shared', cancelled=cancel.is_set,
                                        progress=lambda *args: updates.append(args))
        self.assertTrue(result['cancelled'])
        self.assertEqual(result['encrypted'], [first])
        self.assertEqual(result['remaining'], [second])
        self.assertEqual(second.read_bytes(), before)
        self.contents(first, 'shared')
        self.assertEqual(updates[-1], (1, 2, None))

    def test_cancel_before_start_touches_no_comics(self):
        path = self.comic('one.cbz')
        original = path.read_bytes()
        result = execute_encryption(plan_encryption([path]), 'shared', cancelled=lambda: True)
        self.assertTrue(result['cancelled'])
        self.assertEqual(result['remaining'], [path])
        self.assertEqual(path.read_bytes(), original)

    def test_progress_counts_failures_as_processed(self):
        path = self.comic('one.cbz')
        updates = []
        result = execute_encryption(plan_encryption([path]), progress=lambda *args: updates.append(args))
        self.assertIn(path, result['failed'])
        self.assertEqual(updates[-1], (1, 1, None))
        self.assertFalse(result['cancelled'])


class EncryptionDialogTests(EncryptionFixture, QtTestCase):
    def setUp(self):
        super().setUp()
        from commonUtils.ui import pyside as qt
        self.app = qt.QApplication.instance() or qt.QApplication([])


    def test_comic_dialog_refuses_missing_configured_password(self):
        from features.reading.comics.archive.desktop.encryption import EncryptComicsDialog
        path = self.comic('one.cbz')
        original = path.read_bytes()
        dialog = EncryptComicsDialog([path])
        self.addCleanup(dialog.deleteLater)
        dialog.plan = plan_encryption([path])
        with patch.object(dialog, '_run') as run:
            dialog._start()
            run.assert_not_called()
        self.assertIn('Cannot continue', dialog.message.text())
        self.assertEqual(path.read_bytes(), original)

    def test_comic_dialog_assesses_on_open(self):
        from features.reading.comics.archive.desktop.encryption import EncryptComicsDialog
        path = self.comic('one.cbz')
        with patch.object(EncryptComicsDialog, '_run') as run:
            dialog = EncryptComicsDialog([path])
            self.addCleanup(dialog.deleteLater)
            dialog.show()
            self.app.processEvents()
            run.assert_called_once()
            self.assertIn(path, run.call_args.args[0](lambda *update: None, lambda: False).missing)
        dialog.close()


    def test_background_dialog_cancel_waits_for_current_comic(self):
        from threading import Event
        from features.reading.comics.archive.desktop.encryption import EncryptComicsDialog
        first, second = self.comic('one.cbz'), self.comic('two.cbz')
        (self.root / 'remoteConfig.ini').write_text('[LogisticsZIP]\narchive_password=shared\n')
        original = second.read_bytes()
        entered, release = Event(), Event()
        dialog = EncryptComicsDialog([first, second])
        dialog.plan = plan_encryption([first, second])
        self.addCleanup(dialog.deleteLater)
        def encrypt(path, password):
            entered.set()
            if not release.wait(5):
                raise RuntimeError('Test did not release encryption')
            return encrypt_comic(path, password)
        with patch('features.reading.comics.archive.encryption.encrypt_comic', side_effect=encrypt):
            dialog._start()
            try:
                self.wait_until(entered.is_set, message='Encryption worker did not start')
                self.app.processEvents()
                self.assertTrue(dialog.cancel_button.isEnabled())
                dialog.cancel_button.click()
                self.assertTrue(dialog.busy)
                self.assertFalse(dialog.cancel_button.isEnabled())
            finally:
                release.set()
                self.wait_until(lambda: not dialog.busy, message='Encryption did not finish')
        self.assertFalse(dialog.progress.isVisible())
        self.assertIn('Cancelled.', dialog.message.text())
        self.assertIn('not processed: 1', dialog.message.text())
        self.assertEqual(second.read_bytes(), original)
        self.contents(first, 'shared')
