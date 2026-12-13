"""Document retirement is a shared policy without feature or GUI import coupling."""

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
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from services.documents.mobile_views import retire_webview


class MobileViewRetirementTests(unittest.TestCase):
    def test_service_import_has_no_feature_or_native_ui_side_effects(self):
        root = Path(__file__).resolve().parents[3]
        result = subprocess.run([sys.executable, '-c',
            'import sys; import services.documents.mobile_views; '
            'assert not any(k.startswith(("features.", "toga", "PySide6")) for k in sys.modules)'],
            env=dict(os.environ, PYTHONPATH=str(root / 'Python')), capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_private_view_detaches_and_clears_without_loading_a_replacement_document(self):
        events = []
        view = SimpleNamespace(_font_binding=SimpleNamespace(dispose=lambda: events.append('font')),
            parent=SimpleNamespace(remove=lambda value: events.append('detach')),
            clear_private_content=lambda: events.append('clear'), set_content=Mock())
        retire_webview(view)
        self.assertEqual(events, ['font', 'detach', 'clear'])
        view.set_content.assert_not_called()

    def test_android_detaches_then_destroys_an_ordinary_webview_once(self):
        events = []
        native = SimpleNamespace(stopLoading=lambda: events.append('stop'),
            removeAllViews=lambda: events.append('clear-children'),
            destroy=lambda: events.append('destroy'))
        backend = type('AndroidWebView', (), {'__module__': 'toga_android.widgets.webview'})()
        backend.native, backend._markdown_font_resource = native, object()
        view = SimpleNamespace(parent=SimpleNamespace(remove=lambda value: events.append('detach')),
            _impl=backend, on_webview_load=object(), on_navigation_starting=object(), set_content=Mock())

        retire_webview(view)
        retire_webview(view)

        self.assertEqual(events, ['detach', 'stop', 'clear-children', 'destroy'])
        self.assertIsNone(view.on_webview_load)
        self.assertIsNone(view.on_navigation_starting)
        self.assertIsNone(backend._markdown_font_resource)
        view.set_content.assert_not_called()


class EditorKeyboardFocusTests(unittest.TestCase):
    """Hardware-keyboard shortcuts reach an editor page only while it has focus."""

    def view(self, backend, native):
        impl = type('Backend', (), {'__module__': backend + '.widgets.webview'})()
        impl.native = native
        return SimpleNamespace(_impl=impl)

    def test_ios_page_on_screen_becomes_first_responder(self):
        from services.documents.mobile_views import claim_keyboard
        native = SimpleNamespace(window=object(), becomeFirstResponder=Mock(return_value=True))
        self.assertTrue(claim_keyboard(self.view('toga_iOS', native)))
        native.becomeFirstResponder.assert_called_once_with()
        hidden = SimpleNamespace(window=None, becomeFirstResponder=Mock())
        self.assertFalse(claim_keyboard(self.view('toga_iOS', hidden)))
        hidden.becomeFirstResponder.assert_not_called()

    def test_android_page_requests_focus_only_when_shown_and_unfocused(self):
        from services.documents.mobile_views import claim_keyboard
        native = SimpleNamespace(isShown=lambda: True, hasFocus=lambda: False, requestFocus=Mock(return_value=True))
        self.assertTrue(claim_keyboard(self.view('toga_android', native)))
        native.requestFocus.assert_called_once_with()
        focused = SimpleNamespace(isShown=lambda: True, hasFocus=lambda: True, requestFocus=Mock())
        self.assertTrue(claim_keyboard(self.view('toga_android', focused)))
        focused.requestFocus.assert_not_called()
        retired = self.view('toga_android', native)
        retired._document_retired = True
        self.assertFalse(claim_keyboard(retired))

    def test_load_wrapper_claims_focus_then_runs_sync_and_async_handlers(self):
        import asyncio
        import inspect
        from unittest.mock import patch
        from services.documents import mobile_views
        events = []

        def loaded(widget, **kwargs):
            events.append(('sync', widget, kwargs))

        async def loaded_later(widget, **kwargs):
            events.append(('async', widget))
            return 'done'

        with patch.object(mobile_views, 'claim_keyboard', side_effect=lambda widget: events.append('claim')):
            mobile_views._keyboard_on_load(loaded)('page', url='x')
            later = mobile_views._keyboard_on_load(loaded_later)
            self.assertTrue(inspect.iscoroutinefunction(later))
            self.assertEqual(asyncio.run(later('page')), 'done')
            self.assertIsNone(mobile_views._keyboard_on_load(None)('page'))
            # A text editor takes focus from a tap into its text, never on load.
            mobile_views._keyboard_on_load(None)(SimpleNamespace(_document_editor=True))
        self.assertEqual(events, ['claim', ('sync', 'page', {'url': 'x'}), 'claim', ('async', 'page'), 'claim'])
