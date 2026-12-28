"""Run mobile core fixtures in a fresh interpreter that rejects desktop imports."""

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
import os
from pathlib import Path
import subprocess
import sys
import unittest


class MobilePortabilityTests(unittest.TestCase):
    def test_headless_mobile_core_and_document_fixtures(self):
        root = Path(__file__).resolve().parents[3]
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(
            str(root / folder) for folder in ('Python', 'Python/tests', 'Python/tests/mobile_runtime')))
        try:
            completed = subprocess.run([sys.executable, '-X', 'faulthandler', '-m',
                                        'mobile_runtime_smoke', '--target', 'host'],
                                       cwd=root, env=env, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as error:
            self.fail(f'Mobile harness timed out. stdout={error.stdout!r}; stderr={error.stderr!r}')
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        line = next(line for line in completed.stdout.splitlines() if line.startswith('LOGISTICS_MOBILE_RESULT='))
        report = json.loads(line.split('=', 1)[1])
        self.assertEqual(report['environment'], 'desktop-harness')
        self.assertEqual(report['tests_run'], len(report['expected_tests']))
        self.assertTrue(report['success'])
        self.assertEqual(report['skipped'], 0)


    def test_local_mobile_source_mode_never_relaxes_clean_default_or_runtime_identity(self):
        from mobile_runtime_smoke import verify_source
        source={'dirty':True,'source_sha256':'c'*64}
        with self.assertRaisesRegex(RuntimeError,'clean staged'):verify_source(source,'android')
        verify_source(source,'android','c'*64)
        with self.assertRaisesRegex(RuntimeError,'fingerprint differs'):verify_source(source,'android','d'*64)
        with self.assertRaises(ValueError):verify_source(source,'host','c'*64)
        verify_source(dict(source,dirty=False),'android')
