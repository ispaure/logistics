"""A partial folder download that cannot be verified names none of its files."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

NAME = 'Zebra Canary Ledger'
SIZE = 987654321


class FolderRecoveryPrivacyTests(unittest.TestCase):
    def test_an_unverifiable_saved_file_is_not_named(self):
        from features.rclone.remote.mobile import folder_recovery
        with TemporaryDirectory() as folder:
            stage = Path(folder).resolve() / 'stage'; stage.mkdir()
            (stage / f'{NAME}.mkv').write_bytes(b'x')

            def unreadable(path, *arguments, **options):
                raise OSError(5, 'Input/output error', str(path))
            with patch.object(folder_recovery, '_verify_bytes', side_effect=unreadable), \
                    self.assertRaises(ValueError) as raised:
                folder_recovery._verify(stage, [(f'{NAME}.mkv', dict(size=SIZE))],
                                        dict(done=1, bytes=SIZE, digest='', members={}), lambda: None, lambda *values: None)
        error = raised.exception
        for text in (str(error), repr(error), repr(error.__cause__), repr(error.__context__ if error.__suppress_context__ is False else None)):
            self.assertNotIn(NAME, text)
            self.assertNotIn(str(SIZE), text)
        self.assertIsNone(error.__cause__)
        self.assertTrue(error.__suppress_context__)


if __name__ == '__main__':
    unittest.main()
