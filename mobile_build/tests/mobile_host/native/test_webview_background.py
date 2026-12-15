"""A new document web view shows the window colour, not white, until its page draws."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from mobile.ui.appearance import surfaces


class RubiconWebView:
    """Like Rubicon on a WKWebView: ``opaque`` reads through ``isOpaque`` and has no attribute setter."""

    def __init__(self):
        self._opaque = True
        self.backgroundColor = None
        self.scrollView = NS(backgroundColor=None)

    @property
    def opaque(self):
        return self.isOpaque

    @opaque.setter
    def opaque(self, value):
        pass  # Assigning the attribute never reaches -[UIView setOpaque:].

    def isOpaque(self):
        return self._opaque

    def setOpaque_(self, value):
        self._opaque = bool(value)


def ios_view(native):
    backend = type('WebView', (), {'__module__': 'toga_iOS.widgets.webview'})
    return NS(_impl=NS(native=native), factory=NS(WebView=backend))


class WebViewBackgroundTests(unittest.TestCase):
    def test_ios_web_view_is_transparent_over_the_window_colour_before_first_paint(self):
        native = RubiconWebView()
        with patch.object(surfaces, 'apple_color', side_effect=lambda role: 'dynamic-' + role):
            surfaces.paint_webview_background(ios_view(native))
        # An opaque WKWebView draws white until its page paints: a flash on a dark theme.
        self.assertFalse(native.isOpaque())
        self.assertEqual(native.backgroundColor, 'dynamic-window')
        self.assertEqual(native.scrollView.backgroundColor, 'dynamic-window')


if __name__ == '__main__':
    unittest.main()
