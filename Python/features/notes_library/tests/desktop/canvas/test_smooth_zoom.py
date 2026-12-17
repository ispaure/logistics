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
        # The first frame moves part of the way: an animation, not a jump.
        self.assertLess(first, flick ** .5)
        while zoom != flick:
            zoom = smooth_zoom.eased(zoom, flick, 16)
            elapsed += 16
            self.assertLess(elapsed, 1000)
        self.assertLessEqual(elapsed, smooth_zoom.DURATION_MS * 1.5)

    def test_a_mouse_wheel_eases_by_notches_and_a_trackpad_follows(self):
        aim = lambda **kw: smooth_zoom.qt_wheel_target(1.0, 1.0, minimum=.1, maximum=10, **kw)
        # A macOS mouse reports pixels as well, but no scroll phase: it still steps and eases.
        self.assertEqual(aim(angle=120, pixels=12, trackpad=False), (smooth_zoom.NOTCH, True))
        zoom, ease = aim(angle=120, pixels=12, trackpad=True)
        self.assertFalse(ease)
        self.assertLess(zoom, smooth_zoom.NOTCH)
        self.assertEqual(aim(angle=0, pixels=0, trackpad=False), (1.0, False))

    def test_every_web_editor_page_carries_the_shared_curve(self):
        from features.notes_library.canvas.surface import _canvas_template
        from features.notes_library.neural_view.feed import template

        script = smooth_zoom_script()
        self.assertIn(json.dumps(smooth_zoom.web_constants()), script)
        self.assertNotIn("SMOOTH_ZOOM_CONSTANTS", script)
        for page in (_canvas_template(), template()):
            self.assertIn("function createSmoothZoom", page)
            self.assertEqual(page.count("function createSmoothZoom"), 1)
            # Safari/iPad trackpad pinches arrive as gesture events, not Ctrl+wheel.
            self.assertRegex(page, r"\.gestures\(canvas, ")
        # The graph uses the packaged bindings for the shared zoom commands.
        graph = template()
        bindings = json.loads(graph.split('const keymap = ', 1)[1].split(';', 1)[0])
        for command, key in (('zoom-in', 'plus'), ('zoom-in', '='), ('zoom-out', '-'), ('fit', '0')):
            self.assertIn(['mod', key], bindings[command])
        self.assertIn("['zoom-in', 'zoom-out', 'fit'].find(matches)", graph)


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


    def test_webkit_gesture_pinch_follows_its_scale_and_yields_to_finger_pinches(self):
        self.evaluate("""
            var fingers = 0;
            smooth.gestures(document.body, e => e.clientX, () => fingers > 0);
            var gesture = (type, scale) => {
                const e = new Event(type, {cancelable: true});
                Object.assign(e, {scale, clientX: 7});
                document.body.dispatchEvent(e);
                return e.defaultPrevented;
            }; 0""")
        self.assertTrue(self.evaluate("gesture('gesturestart', 1)"))
        self.assertAlmostEqual(self.evaluate("gesture('gesturechange', 1.5); zoom"), 1.5)
        self.assertEqual(self.evaluate("anchors.at(-1)"), 7)
        # Safari's echoed Ctrl+wheel never doubles a running gesture pinch.
        self.assertAlmostEqual(self.evaluate("smooth.wheel({deltaY: 10, deltaMode: 0, ctrlKey: true}); zoom"), 1.5)
        self.assertAlmostEqual(self.evaluate("gesture('gesturechange', 8); zoom"), 4)
        self.evaluate("gesture('gestureend', 8); 0")
        self.assertFalse(self.evaluate("smooth.pinching"))
        # iOS also reports finger pinches as gestures; the editor's own pinch keeps them.
        self.evaluate("fingers = 2; gesture('gesturestart', 1); gesture('gesturechange', .25); 0")
        self.assertAlmostEqual(self.evaluate("zoom"), 4)


if __name__ == "__main__":
    unittest.main()
