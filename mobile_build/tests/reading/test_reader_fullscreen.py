"""Reader chrome distinguishes immersive text from edge-to-edge comic images."""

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
from unittest.mock import PropertyMock, Mock, patch
import toga
from mobile.reading.reader_controls import ReadingFrame
from mobile.reading.reader_chrome import sync_comic_chrome


class ReaderFullscreenTests(unittest.TestCase):
    def test_text_fullscreen_keeps_margins_and_restores_controls(self):
        content, header, footer = toga.Box(), toga.Box(), toga.Box()
        frame = ReadingFrame(content, [header, footer])
        app = NS(_impl=NS(), adaptive=NS(secondary=None, split=None, detail_routes=[]),
                 routes=NS(screens={'documents': []}),
                 native_host=NS(adapter=None, chrome=Mock(), state=NS(destination='documents')))
        for comic in (False, True):
            frame.set_immersive(True, comic=comic)
            sync_comic_chrome(app, frame.widget)
            self.assertTrue(app._reader_chrome_hidden)
            self.assertEqual(app._comic_chrome_hidden, comic)
            self.assertEqual(frame.widget.style.margin_top, 0 if comic else 16)
            self.assertNotIn(header, frame.widget.children)
            frame.set_immersive(False, comic=comic)
            sync_comic_chrome(app, frame.widget)
            self.assertFalse(app._reader_chrome_hidden)
            self.assertFalse(app._comic_chrome_hidden)
            self.assertEqual(list(frame.widget.children), [header, content, footer])
            app.native_host.chrome.set_hidden.assert_called_with(False, navigation=None)

    def test_a_side_rail_title_stays_until_the_bars_actually_hide(self):
        # A comic enters reading mode on its first page without syncing the bars.
        # Beside the iPhone Duo's side rail the title sits above the page, so it
        # must not vanish while the rail is still on screen.
        content, header, footer, title = toga.Box(), toga.Box(), toga.Box(), toga.Box()
        frame = ReadingFrame(content, [header, footer])
        frame.widget._document_title_header = title
        frame.controls.insert(0, title)
        frame.top_controls += 1
        frame.widget.insert(0, title)
        app = NS(_reader_chrome_hidden=False)
        with patch.object(type(frame.widget), 'app', new_callable=PropertyMock, return_value=app):
            frame.set_immersive(True, comic=True)
            self.assertEqual(list(frame.widget.children), [title, content])
            frame.set_immersive(False, comic=True)
            self.assertEqual(list(frame.widget.children), [title, header, content, footer])
            app._reader_chrome_hidden = True
            frame.set_immersive(True, comic=True)
            self.assertEqual(list(frame.widget.children), [content])

    def test_status_policy_is_window_local_and_distinguishes_images(self):
        from mobile.platform.ios import reader_chrome as chrome
        app = NS(_reader_chrome_hidden=True, _comic_chrome_hidden=False)
        with patch.object(chrome, '_hosts', {7: app}):
            self.assertTrue(chrome.fullscreen(NS(ptr=NS(value=7))))
            self.assertFalse(chrome.fullscreen(NS(ptr=NS(value=7)), images=True))
            self.assertFalse(chrome.fullscreen(NS(ptr=NS(value=8))))
            self.assertFalse(chrome.fullscreen(None))

    def test_provider_epub_can_restore_controls_without_changing_location(self):
        from mobile.documents.providers.provider_ui.provider_ui import ProviderUI
        restore = toga.Button('Show reading controls')
        frame = ReadingFrame(toga.Box(), [toga.Box(), toga.Box()], restore=restore)
        reader = NS(kind='.epub', book=object(), editable=False)
        owner = NS(crypt_reader=reader, crypt_immersive=False, reading_frame=frame,
                   crypt_view=frame.widget, reader_restore=restore,
                   refresh_transfer_status=Mock(), resume_crypt=Mock(), epub_offset=1234)
        ProviderUI.toggle_private_reading_mode(owner)
        self.assertTrue(frame.widget._reader_fullscreen)
        self.assertFalse(frame.widget._comic_fullscreen)
        self.assertIn(owner.reader_restore, frame.widget.children)
        self.assertEqual(frame.widget.style.margin_top, 16)
        ProviderUI.toggle_private_reading_mode(owner)
        self.assertFalse(frame.widget._reader_fullscreen)
        self.assertNotIn(owner.reader_restore, frame.widget.children)
        self.assertEqual(owner.epub_offset, 1234)
