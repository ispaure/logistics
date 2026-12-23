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
