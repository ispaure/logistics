"""Desktop service adapters retain captured access across launch hooks."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from commonUtils.runtime.operations import OperationCancelled
from features.rclone.credentials import application_session as session
from features.rclone.composition.desktop_service import service
from features.rclone.transfers.desktop_planning import DesktopTransferRequest
from features.rclone.transfers.transfer_options import TransferOptions


class DesktopTransferTests(unittest.TestCase):
    def test_desktop_incomplete_approval_skips_integrity_but_normal_approval_keeps_it(self):
        from types import SimpleNamespace
        from features.rclone.transfers import workflow, push_policy, sync
        for incomplete in (True, False):
            with self.subTest(incomplete=incomplete), TemporaryDirectory() as root:
                config = Path(root) / 'account.session'
                session.remember(config, {'Files': {'type': 'local'}})
                self.addCleanup(session.forget, config)
                item = SimpleNamespace(data=Path(root))
                def confirm(prepared):
                    self.assertTrue(prepared.review.scan.retired.wait(2))
                    self.assertTrue(prepared.review.approve(incomplete=incomplete))
                    self.assertTrue(prepared.review.scan.retired.wait(2))
                    self.assertTrue(prepared.review.approved)
                    return prepared
                with patch('features.rclone.localcrypt.mapping.for_path', return_value=item), patch(
                        'features.rclone.transfers.desktop_planning._compare', return_value='revision'), patch(
                        'features.rclone.transfers.desktop.review.confirm_review', side_effect=confirm), patch.object(
                        push_policy, 'validate_localcrypt_push') as validate, patch.object(
                        sync, '_run_sync', return_value=True) as launch:
                    self.assertTrue(workflow.reviewed_sync(root, 'Files:', operation='Push',
                        config_path=config, executable_path='/rclone', crypt_item=item, wait_for_output=True))
                    self.assertEqual(validate.call_count, 0 if incomplete else 1)
                    launch.assert_called_once()
                    self.assertFalse(launch.call_args.kwargs['copy_links'])

    def test_skipped_integrity_still_rejects_linked_entries(self):
        from types import SimpleNamespace
        from features.rclone.transfers import sync, push_policy
        with TemporaryDirectory() as root:
            (Path(root) / 'linked').symlink_to('missing')
            with patch('features.rclone.localcrypt.mapping.for_path', return_value=SimpleNamespace(data=Path(root))), patch.object(
                    push_policy, 'validate_localcrypt_push') as validate, patch.object(sync, '_run_sync') as launch:
                with self.assertRaisesRegex(ValueError, 'linked entry'):
                    sync.rclone_sync(root, 'Files:', config_path=Path(root) / 'config',
                                     executable_path='/rclone', skip_localcrypt_integrity=True)
                validate.assert_not_called()
                launch.assert_not_called()

    def approve(self, prepared):
        self.assertTrue(prepared.review.scan.retired.wait(2))
        self.assertTrue(prepared.review.approve())
        self.assertTrue(prepared.review.scan.retired.wait(2))
        self.assertTrue(prepared.review.approved)

    def test_saved_config_lock_revokes_review_and_does_not_revive_after_reopen(self):
        with TemporaryDirectory() as root:
            config = Path(root) / 'account.conf'
            config.write_text('[Files]\ntype = local\n')
            transfer = DesktopTransferRequest(root, 'Files:', 'Push', config, Path('/rclone'))
            with patch('features.rclone.transfers.desktop_planning.scanner', return_value=lambda emit, cancelled: 'revision'), patch(
                    'features.rclone.transfers.sync.rclone_sync') as execute:
                prepared = service.transfers.review(transfer)
                self.approve(prepared)
                service.credentials.lock(config)
                self.assertTrue(config.is_file())
                service.credentials.capture(config).check()
                with self.assertRaises(ValueError):
                    service.transfers.execute(prepared)
                execute.assert_not_called()

    def test_programmatic_transfer_uses_captured_access_and_preflight_without_scanning(self):
        with TemporaryDirectory() as root:
            config = Path(root) / 'account.conf'
            config.write_text('[Files]\ntype = local\n')
            transfer = DesktopTransferRequest(root, 'Files:', 'Push', config, Path('/rclone'),
                before_start=lambda: service.credentials.lock(config))
            with patch('features.rclone.transfers.desktop_planning.scanner') as scan, patch(
                    'features.rclone.transfers.sync.rclone_sync') as execute:
                with self.assertRaises(OperationCancelled):
                    service.transfers.run(transfer)
                execute.assert_not_called()
                scan.assert_not_called()

    def test_saved_config_lock_cancels_running_programmatic_transfer(self):
        with TemporaryDirectory() as root:
            config = Path(root) / 'account.conf'
            config.write_text('[Files]\ntype = local\n')
            transfer = DesktopTransferRequest(root, 'Files:', 'Push', config, Path('/rclone'))
            def execute(*args, **kwargs):
                self.assertFalse(kwargs['cancelled']())
                service.credentials.lock(config)
                self.assertTrue(kwargs['cancelled']())
                return False
            with patch('features.rclone.transfers.sync.rclone_sync', side_effect=execute):
                self.assertFalse(service.transfers.run(transfer))

    def test_replacement_in_launch_hook_cannot_start_an_engine_with_new_access(self):
        with TemporaryDirectory() as root:
            config = Path(root) / 'account.session'
            values = {'Files': {'type': 'local'}}
            session.remember(config, values)
            self.addCleanup(session.forget, config)
            transfer = DesktopTransferRequest(root, 'Files:', 'Push', config, Path('/rclone'),
                before_start=lambda: session.remember(config, values))
            with patch('features.rclone.localcrypt.mapping.for_path', return_value=None), patch(
                    'features.rclone.transfers.desktop_planning.scanner', return_value=lambda emit, cancelled: 'revision'), patch(
                    'features.rclone.transfers.sync.rclone_sync') as execute:
                prepared = service.transfers.review(transfer)
                self.approve(prepared)
                with self.assertRaises(OperationCancelled):
                    service.transfers.execute(prepared)
                execute.assert_not_called()
                with self.assertRaisesRegex(ValueError, 'already used'):
                    service.transfers.execute(prepared)

    def test_launch_flags_and_options_are_snapshots(self):
        with TemporaryDirectory() as root:
            config = Path(root) / 'account.session'
            session.remember(config, {'Files': {'type': 'local'}})
            self.addCleanup(session.forget, config)
            launch = dict(wait_for_output=True)
            options = TransferOptions(bw_limit=3, excludes=('*.tmp',))
            transfer = DesktopTransferRequest(root, 'Files:', 'Push', config, Path('/rclone'), options, launch=launch)
            launch['wait_for_output'] = False
            with patch('features.rclone.localcrypt.mapping.for_path', return_value=None), patch(
                    'features.rclone.transfers.desktop_planning.scanner', return_value=lambda emit, cancelled: 'revision'), patch(
                    'features.rclone.transfers.sync.rclone_sync', return_value=True) as execute:
                prepared = service.transfers.review(transfer)
                self.approve(prepared)
                self.assertTrue(service.transfers.execute(prepared))
                self.assertEqual(execute.call_args.kwargs['bw_limit'], 3)
                self.assertEqual(execute.call_args.kwargs['excludes'], ('*.tmp',))
                self.assertTrue(execute.call_args.kwargs['wait_for_output'])

    def test_saved_config_snapshots_retire_with_scans_and_the_launched_process(self):
        with TemporaryDirectory() as root:
            config = Path(root) / 'account.conf'
            original = '[Files]\ntype = local\n'
            config.write_text(original)
            transfer = DesktopTransferRequest(root, 'Files:', 'Push', config, Path('/rclone'))
            comparisons, executions, completions = [], [], []
            def scanner(binary, source, destination, context, options, **kwargs):
                comparisons.append(context)
                self.assertEqual(session.credentials(context), {'Files': {'type': 'local'}})
                return lambda emit, cancelled: 'revision'
            def execute(*args, **kwargs):
                context = kwargs['config_path']
                executions.append(context)
                self.assertEqual(session.credentials(context), {'Files': {'type': 'local'}})
                window = Mock(busy=True)
                window.runner.completed.connect.side_effect = completions.append
                kwargs['on_launch'](window)
                return True
            with patch('features.rclone.localcrypt.mapping.for_path', return_value=None), patch(
                    'features.rclone.transfers.desktop_planning.scanner', side_effect=scanner), patch(
                    'features.rclone.transfers.sync.rclone_sync', side_effect=execute):
                prepared = service.transfers.review(transfer)
                self.approve(prepared)
                self.assertEqual(len(comparisons), 2)
                for context in comparisons:
                    self.assertIsNone(session.credentials(context))
                self.assertTrue(service.transfers.execute(prepared))
                context = executions[0]
                self.addCleanup(session.forget, context)
                self.assertIsNotNone(session.credentials(context))
                completions[0]()
                self.assertIsNone(session.credentials(context))
                self.assertEqual(config.read_text(), original)
