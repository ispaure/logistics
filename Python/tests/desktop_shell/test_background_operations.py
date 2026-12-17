"""Exercise the three background workflows through their desktop controls on both Qt backends."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.EXTENDED


class BackgroundOperationTests(unittest.TestCase):
    def test_platform_controls(self):
        root = Path(__file__).resolve().parents[3]
        native = {'darwin': 'cocoa', 'linux': 'xcb', 'win32': 'windows'}[sys.platform]
        pdf = 'features.reading.tests.desktop.pdf.test_pdf_reader.PDFReaderTests.'
        search = 'features.ide.tests.desktop.test_ide_find_files.FindFilesTests.'
        transfer = 'features.rclone.tests.desktop.transfers.'
        cases = [
            pdf + 'test_cancel_measured_provider_open_retires_before_releasing_choice',
            pdf + 'test_desktop_private_choice_uses_provider_stream',
            search + 'test_search_worker_start_failure_is_visible_and_retryable',
            search + 'test_finished_worker_settles_and_late_cancelled_result_is_ignored',
            transfer + 'test_rclone_progress.RcloneProgressTests.test_invalid_phase_counts_stay_indeterminate',
            transfer + 'test_rclone_progress.RcloneProgressTests.test_managed_download_reports_verification_before_publication',
            transfer + 'test_workspace_actions.FolderActionTests.test_integrated_transfer_notices_use_safe_copy_and_keep_concurrent_results',
            transfer + 'test_download_recovery.RecoveryTests.test_second_interruption_discards_only_uncommitted_tail',
            transfer + 'test_download_recovery.RecoveryTests.test_restart_approval_binds_progress_and_serializes_full_copy',
            transfer + 'test_transfer_service.TransferServiceTests.test_failed_preflight_or_cancellation_consumes_approval',
        ]
        for backend in (native, 'offscreen'):
            with self.subTest(backend=backend), TemporaryDirectory() as profile:
                prefix = []
                if backend == 'xcb' and not os.environ.get('DISPLAY'):
                    if shutil.which('xvfb-run') is None:
                        self.skipTest('XCB needs DISPLAY or xvfb-run')
                    prefix = ['xvfb-run', '-a', '--server-args=-screen 0 1440x1000x24']
                env = dict(os.environ, QT_QPA_PLATFORM=backend, HOME=profile, USERPROFILE=profile,
                           APPDATA=profile, LOCALAPPDATA=profile, XDG_CONFIG_HOME=profile,
                           XDG_CACHE_HOME=profile, PYTHONPATH=os.pathsep.join((str(root / 'Python'), str(root))))
                print('Background operation checks with Qt', backend, flush=True)
                subprocess.run([*prefix, sys.executable, '-m', 'unittest', '-v', *cases],
                               cwd=root, env=env, check=True, timeout=100)
