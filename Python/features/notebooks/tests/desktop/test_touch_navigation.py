"""Production canvas gesture arbitration without a GUI backend."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from pathlib import Path
import shutil
import subprocess
import unittest

from commonUtils.testing.stages import TestStage
from services.web_assets import smooth_zoom_script, view_controls_script

TEST_STAGE = TestStage.REGRESSION


class TouchNavigationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node is required for the V8 touch navigation driver')
    def test_production_touch_navigation(self):
        driver = Path(__file__).with_name('touch_navigation_logic.js')
        # The driver loads the page's shared smooth-zoom script from stdin, ahead of zoom.js.
        result = subprocess.run(['node', str(driver)], input=smooth_zoom_script(), capture_output=True, text=True,
                                timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)['success'])

    @unittest.skipUnless(shutil.which('node'), 'Node is required for the V8 zoom visibility driver')
    def test_production_mobile_zoom_visibility(self):
        driver = Path(__file__).with_name('zoom_visibility_logic.js')
        # Load the same viewport scripts the page uses, ahead of zoom.js.
        result = subprocess.run(['node', str(driver)], input=smooth_zoom_script() + '\n' + view_controls_script(),
                                capture_output=True, text=True,
                                timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(json.loads(result.stdout)['success'])
