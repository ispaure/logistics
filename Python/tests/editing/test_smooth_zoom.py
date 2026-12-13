"""The shared smooth zoom: one curve for the web editors and the PDF viewer."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import unittest

from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from services import smooth_zoom
from services.web_assets import smooth_zoom_script

TEST_STAGE = TestStage.REGRESSION


class CurveTests(unittest.TestCase):
    def test_a_wheel_notch_is_a_small_step_and_a_flick_is_bounded(self):
        aim = lambda pixels, **kw: smooth_zoom.target_after_wheel(1.0, pixels, minimum=.1, maximum=10, **kw)
        self.assertAlmostEqual(aim(-100), smooth_zoom.NOTCH)
        self.assertAlmostEqual(aim(100), 1 / smooth_zoom.NOTCH)
        self.assertAlmostEqual(aim(-10_000), smooth_zoom.NOTCH ** smooth_zoom.MAX_NOTCHES)
        self.assertEqual(smooth_zoom.target_after_wheel(9.9, -10_000, minimum=.1, maximum=10), 10)
        self.assertLess(aim(-10, pinch=True), 1.2)

    def test_easing_settles_quickly_without_jumping(self):
        # A fast three-notch flick lands in about DURATION_MS.
        flick = smooth_zoom.NOTCH ** 3
        zoom, elapsed = 1.0, 0
        first = smooth_zoom.eased(zoom, flick, 16)
        self.assertGreater(first, 1.0)
        self.assertLess(first, 1.15)
        while zoom != flick:
            zoom = smooth_zoom.eased(zoom, flick, 16)
            elapsed += 16
            self.assertLess(elapsed, 1000)
        self.assertLessEqual(elapsed, smooth_zoom.DURATION_MS * 1.5)

    def test_every_web_editor_page_carries_the_shared_curve(self):
        from features.notes_library.canvas.surface import _canvas_template
        from features.notes_library.graph import template

        script = smooth_zoom_script()
        self.assertIn(json.dumps(smooth_zoom.web_constants()), script)
        self.assertNotIn("SMOOTH_ZOOM_CONSTANTS", script)
        for page in (_canvas_template(), template()):
            self.assertIn("function createSmoothZoom", page)
            self.assertEqual(page.count("function createSmoothZoom"), 1)


class ScriptTests(QtTestCase):
    def setUp(self):
        from PySide6.QtWebEngineWidgets import QWebEngineView

        self.web = QWebEngineView()
        self.web.resize(400, 300)
        self.web.show()
        loaded = []
        self.web.loadFinished.connect(loaded.append)
        self.web.setHtml("<!DOCTYPE html><html><body><script>" + smooth_zoom_script() + """
            let zoom = 1, anchors = [];
            const smooth = createSmoothZoom({get: () => zoom, set: (z, at) => { zoom = z; anchors.push(at) },
                                             min: .5, max: 4});
            </script></body></html>""")
        self.wait_until(lambda: bool(loaded), timeout=15)
        self.addCleanup(self.web.close)

    def evaluate(self, script):
        values = []
        self.web.page().runJavaScript(script, values.append)
        self.wait_until(lambda: bool(values))
        return values[0]

    def test_a_notch_eases_to_its_level_and_keeps_the_anchor(self):
        first = self.evaluate("smooth.wheel({deltaY: -100, deltaMode: 0, ctrlKey: false}, 'here'); zoom")
        self.assertGreater(first, 1)
        self.assertLess(first, 1.1)
        self.wait_until(lambda: not self.evaluate("smooth.animating"), timeout=2)
        self.assertAlmostEqual(self.evaluate("zoom"), smooth_zoom.NOTCH)
        self.assertEqual(self.evaluate("JSON.stringify([...new Set(anchors)])"), '["here"]')

    def test_notches_add_up_and_a_direct_zoom_cancels_the_easing(self):
        self.evaluate("for (let i = 0; i < 3; i++) smooth.wheel({deltaY: -100, deltaMode: 0}); 0")
        self.wait_until(lambda: not self.evaluate("smooth.animating"), timeout=2)
        self.assertAlmostEqual(self.evaluate("zoom"), smooth_zoom.NOTCH ** 3)
        self.evaluate("smooth.zoomIn(); smooth.now(2); 0")
        self.assertFalse(self.evaluate("smooth.animating"))
        self.assertEqual(self.evaluate("zoom"), 2)
        # A trackpad pinch (small Ctrl+wheel steps) follows at once.
        self.assertLess(self.evaluate("smooth.wheel({deltaY: 10, deltaMode: 0, ctrlKey: true}); zoom"), 2)
        self.assertFalse(self.evaluate("smooth.animating"))
        self.evaluate("smooth.to(100); 0")
        self.wait_until(lambda: not self.evaluate("smooth.animating"), timeout=2)
        self.assertEqual(self.evaluate("zoom"), 4)


if __name__ == "__main__":
    unittest.main()
