"""Selection compression retains normal options without another file picker."""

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
from features.reading.comics.desktop.dialogs import CompressCbzDialog
from features.reading.comics.archive.compression_stats import CompressionStats


class CompressionDialogTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.temp = self.temporary_directory()
        self.root = Path(self.temp.name)

    def wait(self, dialog):
        self.wait_until(lambda: not dialog.busy)

    def test_selected_targets_replace_picker_and_pass_normal_options(self):
        targets = (self.root / 'first.cbz', self.root / 'folder')
        dialog = CompressCbzDialog(targets=targets)
        self.assertIsNone(dialog.target_dir)
        self.assertFalse(dialog.findChildren(qt.QLineEdit))
        self.assertTrue(dialog.recursive.isChecked())
        self.assertTrue(dialog.preserve_originals.isChecked())
        self.assertFalse(dialog.always_keep.isChecked())
        dialog.recursive.setChecked(False)
        with patch.object(dialog, '_confirm', return_value=True), patch(
                'features.reading.comics.archive.cbz.compress_selected_cbz', return_value=CompressionStats()) as compress:
            dialog._execute()
            self.wait(dialog)
        self.assertEqual(compress.call_args.args, (targets,))
        options = compress.call_args.kwargs
        self.assertFalse(options['recursive'])
        self.assertFalse(options['always_keep_compressed'])
        self.assertTrue(options['preserve_animated_and_multipage_originals'])
        self.assertTrue(callable(options['progress']))
        self.assertTrue(callable(options['cancelled']))
        self.assertEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)

    def test_validation_and_partial_failure_keep_dialog_open(self):
        dialog = CompressCbzDialog(targets=[self.root])
        dialog.always_keep.setChecked(True)
        with patch('features.reading.comics.desktop.dialogs.ui.display_msg_box_ok') as message, patch(
                'features.reading.comics.archive.cbz.compress_selected_cbz') as compress:
            dialog._execute()
            message.assert_called_once()
            compress.assert_not_called()
        dialog.always_keep.setChecked(False)
        stats = CompressionStats()
        stats.error_during_compression = 1
        with patch.object(dialog, '_confirm', return_value=True), patch(
                'features.reading.comics.desktop.dialogs.ui.display_msg_box_ok') as message, patch(
                'features.reading.comics.archive.cbz.compress_selected_cbz', return_value=stats):
            dialog._execute()
            self.wait(dialog)
            self.assertIn('1 failed', dialog.task.message.text())
        self.assertEqual(dialog.result(), qt.QDialog.DialogCode.Rejected)

    def test_regular_dialog_keeps_folder_picker(self):
        dialog = CompressCbzDialog(initial_path=self.root)
        self.assertIsNone(dialog.targets)
        self.assertEqual(dialog.target_dir.text(), str(self.root))
