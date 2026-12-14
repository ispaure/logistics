"""Notebook codec notices reach the diagnostics logger with the notebook name."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import logging
import unittest
from unittest.mock import patch

from features.notebooks.ink import _vendor
from features.notebooks.ink._vendor import ink_log


class InkLogTests(unittest.TestCase):
    def setUp(self):
        _vendor._noted.clear()
        self.reader = logging.getLogger(_vendor.__name__ + '.rmscene.tagged_block_reader')

    def test_newer_format_notice_names_the_notebook_once(self):
        with patch('commonUtils.runtime.diagnostics.log') as log:
            for _ in range(3):
                with ink_log('Notebook "Briefs"'):
                    self.reader.warning('Some data has not been read. The data may have been written using a newer format.')
                    self.reader.info('In block only read 12 bytes')
        log.assert_called_once()
        severity, title, message = log.call_args.args
        self.assertEqual((severity.name, title), ('INFO', 'Notebooks'))
        self.assertIn('Notebook "Briefs"', message)
        self.assertIn('unchanged when saving', message)

    def test_other_codec_warnings_keep_their_level_and_the_notebook(self):
        with patch('commonUtils.runtime.diagnostics.log') as log, ink_log('Notebook "Sketch"'):
            self.reader.error('Bad block')
        severity, title, message = log.call_args.args
        self.assertEqual((severity.name, message), ('ERROR', 'Notebook "Sketch": Bad block'))


if __name__ == '__main__':
    unittest.main()
