"""A crashed next device cannot retain the previous device's success artifacts."""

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
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from mobile_build.validation.native_suite import runner as native_runner


class NativeReportIsolationTests(unittest.TestCase):
    def test_failed_next_device_removes_prior_reports_but_preserves_other_owners(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            logs = root / 'logs'
            logs.mkdir()
            stale = ['ios-native-ui' + suffix for suffix in (
                '.json', '-local.json', '-stdout.json', '-cached.json',
                '-error.txt', '-fault.log', '-timings.json')]
            stale.append('ios-report-transport.json')
            for name in (*stale, 'android-native-ui.json', 'unrelated.txt'):
                (logs / name).write_text('previous device')
            previous = Path.cwd()
            try:
                os.chdir(root)
                with patch.object(native_runner.subprocess, 'Popen', return_value=Mock(wait=Mock(return_value=200))), patch.object(
                        native_runner, 'read_logged_report', side_effect=ValueError('No current report')), patch.object(
                        native_runner, 'read_simulator_report', return_value=None):
                    with self.assertRaisesRegex(RuntimeError, r'failed \(200\)'):
                        native_runner.run('ios', 'new-owned-device')
            finally:
                os.chdir(previous)
            self.assertTrue(all(not (logs / name).exists() for name in stale))
            self.assertEqual((logs / 'android-native-ui.json').read_text(), 'previous device')
            self.assertEqual((logs / 'unrelated.txt').read_text(), 'previous device')
