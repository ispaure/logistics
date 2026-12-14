"""Check that a WebView whose content process ended is redrawn without losing edits."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.SMOKE
import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from services.documents.mobile_views import (remember_webview_content, retire_webview,
                                             webview_content_terminated)


def backend_class():
    class Backend:
        def __init__(self, interface):
            self.interface = interface
            self.loads = []

        def set_content(self, root_url, content):
            self.loads.append(('content', root_url, content))

        def set_url(self, value, future=None):
            self.loads.append(('url', value))

    remember_webview_content(Backend)
    return Backend


def web_view(backend):
    view = SimpleNamespace()
    view._impl = backend(view)
    return view


class WebViewContentRecoveryTests(unittest.TestCase):
    def test_reloads_the_last_page_of_a_plain_view(self):
        backend = backend_class()
        remember_webview_content(backend)  # A second install keeps one wrapper.
        view = web_view(backend)
        view._impl.set_content('app-document://a/', '<p>One</p>')
        self.assertTrue(webview_content_terminated(view))
        self.assertEqual(view._impl.loads[-1], ('content', 'app-document://a/', '<p>One</p>'))
        self.assertEqual(len(view._impl.loads), 2)
        view._impl.set_url('https://example.invalid/')
        self.assertTrue(webview_content_terminated(view))
        self.assertEqual(view._impl.loads[-1], ('url', 'https://example.invalid/'))

    def test_owner_rebuilds_its_own_page(self):
        view = web_view(backend_class())
        view._on_content_terminated = Mock()
        view._impl.set_content('app-document://a/', '<p>Stale</p>')
        self.assertIsNone(view._impl._recovery_page)
        self.assertTrue(webview_content_terminated(view))
        view._on_content_terminated.assert_called_once_with()
        self.assertEqual(len(view._impl.loads), 1)

    def test_stale_html_never_replaces_an_unowned_editor(self):
        view = web_view(backend_class())
        view._document_editor = True
        view._impl.set_content('app-document://a/', '<p>Stale</p>')
        self.assertFalse(webview_content_terminated(view))
        self.assertEqual(len(view._impl.loads), 1)

    def test_closed_views_stay_closed(self):
        for state in ({'_document_retired': True}, {'private_closed': True}):
            view = web_view(backend_class())
            view._impl.set_content('app-document://a/', '<p>Private</p>')
            view._on_content_terminated = Mock()
            for name, value in state.items():
                setattr(view, name, value)
            self.assertFalse(webview_content_terminated(view))
            view._on_content_terminated.assert_not_called()
        self.assertFalse(webview_content_terminated(None))

    def test_retirement_drops_the_remembered_page(self):
        view = web_view(backend_class())
        view._impl.set_content('app-document://a/', '<p>Private</p>')
        view._on_content_terminated = Mock()
        view.parent = None
        view.clear_private_content = Mock()
        retire_webview(view)
        view.clear_private_content.assert_called_once_with()
        self.assertIsNone(view._impl._recovery_page)
        self.assertIsNone(view._on_content_terminated)
        self.assertFalse(webview_content_terminated(view))


class FormattedMarkdownRedrawTests(unittest.TestCase):
    def editor(self):
        from services.documents.authoring.markdown_editor import FormattedMarkdownInput
        editor = FormattedMarkdownInput.__new__(FormattedMarkdownInput)
        editor.closed, editor.text = False, 'Newest edit'
        return editor

    def test_redraws_from_the_text_already_received(self):
        editor = self.editor()
        seen = []
        def load(text, *, prepared=None):
            # load() skips identical text, so redraw must clear it first.
            seen.append((editor.text, text))
            editor.text = text
        editor.load = load
        editor.redraw()
        self.assertEqual(seen, [(None, 'Newest edit')])
        self.assertEqual(editor.text, 'Newest edit')

    def test_failed_redraw_keeps_the_text(self):
        editor = self.editor()
        editor.load = Mock(side_effect=ValueError('no'))
        with self.assertRaises(ValueError):
            editor.redraw()
        self.assertEqual(editor.text, 'Newest edit')

    def test_closed_or_empty_editors_do_nothing(self):
        for closed, text in ((True, 'x'), (False, None)):
            editor = self.editor()
            editor.closed, editor.text, editor.load = closed, text, Mock()
            editor.redraw()
            editor.load.assert_not_called()


class NotebookCanvasRedrawTests(unittest.TestCase):
    def test_remounts_the_visible_canvas_after_a_save(self):
        from features.notebooks.mobile.panel import NotebookPanel

        async def run():
            web = SimpleNamespace()
            panel = SimpleNamespace(closed=False, editor=object(), web=web, busy=True, view=object(),
                                    app=SimpleNamespace(active_host=True, loop=asyncio.get_running_loop()))
            web.parent = panel.view
            panel.mount_canvas = Mock()
            NotebookPanel.canvas_terminated(panel, web)
            await asyncio.sleep(.05)
            panel.mount_canvas.assert_not_called()
            panel.busy = False
            await asyncio.sleep(.2)
            panel.mount_canvas.assert_called_once_with()

            panel.web = SimpleNamespace()  # A replaced canvas ignores the old page.
            NotebookPanel.canvas_terminated(panel, web)
            await asyncio.sleep(.05)
            panel.mount_canvas.assert_called_once_with()

        asyncio.run(run())


if __name__ == '__main__':
    unittest.main()
