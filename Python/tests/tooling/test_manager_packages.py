"""Shared Release archive forwards every explicitly configured signing profile."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from logistics_build import manager_packages
from mobile_build.deployment import testflight_deploy, testflight_tools


class ArchiveSigningTests(unittest.TestCase):
    def test_all_manual_profiles_reach_archive_but_not_preview(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / 'build/testflight/123'
            workspace.mkdir(parents=True)
            (workspace / 'release.json').write_text('{}')
            arguments = ['--profile', 'main', '--inbox-profile', 'inbox',
                         '--widget-profile', 'widgets', '--widget-actions-profile', 'actions']
            with patch.object(testflight_deploy, 'ROOT', root), \
                    patch.object(testflight_deploy, 'reserve_build', return_value='123'), \
                    patch.object(testflight_tools, 'archive_fingerprint', return_value='a'*64), \
                    patch.object(manager_packages.subprocess, 'run') as run:
                manager_packages.archive(root/'state.json', arguments)
            preview, archive = [call.args[0] for call in run.call_args_list]
            self.assertNotIn('--profile', preview)
            self.assertEqual(archive[-len(arguments):], arguments)
            self.assertEqual(json.loads((root/'state.json').read_text())['build_number'], '123')

    def test_team_reaches_both_the_preview_and_the_archive(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / 'build/testflight/123'
            workspace.mkdir(parents=True)
            (workspace / 'release.json').write_text('{}')
            with patch.object(testflight_deploy, 'ROOT', root), \
                    patch.object(testflight_deploy, 'reserve_build', return_value='123'), \
                    patch.object(testflight_tools, 'archive_fingerprint', return_value='a'*64), \
                    patch.object(manager_packages.subprocess, 'run') as run:
                manager_packages.archive(root/'state.json', ['--team', 'ABCDEFGHIJ'])
            for command in [call.args[0] for call in run.call_args_list]:
                self.assertEqual(command[command.index('--team')+1], 'ABCDEFGHIJ')


class DistributionVerificationTests(unittest.TestCase):
    """The App Store export is checked per bundle with the Manager's signing helper."""

    SIGNING = dict(team='ABCDEFGHIJ', bundle_id='io.github.ispaure.logisticsmobile', problems=[],
                   app_groups=['group.io.github.ispaure.logisticsmobile'])

    def check(self, report, signing=SIGNING):
        import os
        from build_manager.buildkit import signing as apple
        from logistics_build.manager_devices import APPLE_SIGNING
        with TemporaryDirectory() as directory:
            workspace = Path(directory); (workspace / 'export').mkdir()
            ipa = workspace / 'export/Logistics.ipa'; ipa.write_bytes(b'ipa')
            environment = {} if signing is None else {APPLE_SIGNING: json.dumps(signing)}
            with patch.dict(os.environ, environment), patch.object(apple, 'verify', return_value=report) as verify:
                if signing is None:
                    os.environ.pop(APPLE_SIGNING, None)
                result = manager_packages.verify_distribution(workspace)
                saved = (workspace / 'signing-verified.json')
                return result, verify, ipa, (json.loads(saved.read_text()) if saved.exists() else None)

    def test_a_clean_export_is_recorded(self):
        clean = dict(bundles=[dict(bundle_id='io.github.ispaure.logisticsmobile', problems=[])], missing_targets=[], problems=[])
        result, verify, ipa, saved = self.check(clean)
        self.assertEqual(result, clean)
        self.assertEqual(verify.call_args.args[0], ipa)
        self.assertEqual(verify.call_args.args[1]['app_groups'], self.SIGNING['app_groups'])
        self.assertEqual(verify.call_args.kwargs, dict(distribution=True))
        self.assertEqual(saved['ipa'], str(ipa))

    def test_a_bundle_problem_or_missing_target_stops_the_export(self):
        for report, message in ((dict(bundles=[], missing_targets=[], problems=['x.inbox: The signed app lacks group.']), 'lacks'),
                                (dict(bundles=[], missing_targets=['x.widgets'], problems=[]), 'Missing signed target x.widgets')):
            with self.assertRaisesRegex(ValueError, message):
                self.check(report)

    def test_outside_the_manager_only_logistics_checks_run(self):
        result, verify, _, saved = self.check(None, signing=None)
        self.assertIsNone(result); verify.assert_not_called(); self.assertIsNone(saved)
