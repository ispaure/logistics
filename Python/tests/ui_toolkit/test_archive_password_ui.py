"""Create Archive uses saved ZIP passwords, preserves sources and rejects conflicts."""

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
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import patch
from commonUtils.ui import pyside as qt
from commonUtils.archives.zip_access import is_encrypted, open_archive
from services.documents.zip_passwords import clear_passwords
from commonUtils.archives import create
from features.archives.desktop.create import NewArchiveDialog

PROMPT = 'features.archives.desktop.create.confirmed_password'


class ArchivePasswordUITests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.temp = self.temporary_directory()
        self.root = Path(self.temp.name)
        clear_passwords()
        self.addCleanup(clear_passwords)

    def dialog(self, sources):
        dialog = NewArchiveDialog(sources)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_saved_password_protects_by_default_without_prompt_and_keeps_source(self):
        (self.root / 'remoteConfig.ini').write_text('[LogisticsZIP]\narchive_password = test-only\n')
        source = self.root / 'source.txt'
        source.write_text('original')
        dialog = self.dialog([source])
        self.assertTrue(dialog.encrypt.isChecked())
        self.assertFalse(dialog.password_note.isHidden())
        self.assertEqual(Path(dialog.output.text()), self.root / 'source.zip')
        with patch(PROMPT) as prompt:
            dialog._accept()
        prompt.assert_not_called()
        self.assertEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
        options = dialog.options()
        self.assertEqual(options['password'], 'test-only')
        output = create(**options)
        self.assertEqual(source.read_text(), 'original')
        self.assertTrue(is_encrypted(output))
        with open_archive(output, password='test-only') as archive:
            self.assertEqual(archive.read('source.txt'), b'original')

    def test_folder_suggestion_keeps_root_and_plain_sources_start_unprotected(self):
        folder = self.root / 'Books'
        folder.mkdir()
        (folder / 'Comic.cbz').write_bytes(b'pages')
        dialog = self.dialog([folder])
        self.assertEqual(Path(dialog.output.text()), self.root / 'Books.zip')
        self.assertFalse(dialog.encrypt.isChecked())
        self.assertTrue(dialog.password_note.isHidden())
        dialog.encrypt.setChecked(True)
        self.assertTrue(dialog.password_note.isHidden())
        with patch(PROMPT, return_value='shared') as prompt:
            dialog._accept()
        prompt.assert_called_once()
        output = create(**dialog.options())
        with open_archive(output, password='shared') as archive:
            self.assertIn('Books/Comic.cbz', archive.namelist())

    def test_mixed_saved_passwords_are_refused_without_prompt(self):
        sources = []
        for name in ('one', 'two'):
            folder = self.root / name
            folder.mkdir()
            (folder / 'remoteConfig.ini').write_text(f'[LogisticsZIP]\narchive_password = test-{name}\n')
            source = folder / f'{name}.txt'
            source.write_text(name)
            sources.append(source)
        dialog = self.dialog(sources)
        with patch(PROMPT) as prompt:
            dialog._accept()
        prompt.assert_not_called()
        self.assertNotEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
        self.assertIn('different saved ZIP passwords', dialog.message.text())
        self.assertFalse(Path(dialog.output.text()).exists())

    def test_typed_password_must_match_a_partly_saved_selection(self):
        saved = self.root / 'saved'
        saved.mkdir()
        (saved / 'remoteConfig.ini').write_text('[LogisticsZIP]\narchive_password = kept\n')
        (saved / 'a.txt').write_text('a')
        plain = self.root / 'plain.txt'
        plain.write_text('b')
        dialog = self.dialog([saved / 'a.txt', plain])
        self.assertTrue(dialog.encrypt.isChecked())
        with patch(PROMPT, return_value='other'):
            dialog._accept()
        self.assertIn('differs from the saved ZIP password', dialog.message.text())
        self.assertNotEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
        with patch(PROMPT, return_value='kept'):
            dialog._accept()
        self.assertEqual(dialog.options()['password'], 'kept')

    def test_cancelled_password_prompt_keeps_the_dialog_open(self):
        source = self.root / 'source.txt'
        source.write_bytes(b'Original source')
        dialog = self.dialog([source])
        dialog.encrypt.setChecked(True)
        with patch(PROMPT, return_value=None) as prompt:
            dialog._accept()
        prompt.assert_called_once()
        self.assertNotEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
        self.assertIsNone(dialog.password)
        self.assertFalse(Path(dialog.output.text()).exists())
        self.assertEqual(source.read_bytes(), b'Original source')

    def test_password_prompt_requires_nonempty_matching_confirmation(self):
        from features.archives.desktop.password_prompt import confirmed_password
        def interact(dialog):
            fields = dialog.findChildren(qt.QLineEdit)
            buttons = dialog.findChild(qt.QDialogButtonBox)
            buttons.accepted.emit()
            self.assertNotEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
            self.assertTrue(any(label.text() == 'Enter a nonempty password.'
                                for label in dialog.findChildren(qt.QLabel)))
            fields[0].setText('one')
            fields[1].setText('two')
            buttons.accepted.emit()
            self.assertNotEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
            fields[1].setText('one')
            buttons.accepted.emit()
            self.assertEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
            return dialog.result()
        with patch.object(qt.QDialog, 'exec', interact):
            self.assertEqual(confirmed_password(None, 'Shared batch password'), 'one')
