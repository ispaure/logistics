"""Notebooks and PDFs keep separate app-wide paper choices that open views follow."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from commonUtils.testing.stages import TestStage
from services.documents import paper_appearance as paper
from ui_toolkit.qt.documents import paper_appearance as desktop

TEST_STAGE = TestStage.REGRESSION


class Watcher:
    def __init__(self):
        self.changes = []

    def paper_changed(self, kind, value):
        self.changes.append((kind, value))


class Preferences:
    def __init__(self):
        self.values = {}

    def save(self, **changes):
        self.values.update(changes)


class PaperAppearanceChoiceTests(unittest.TestCase):
    def test_desktop_keeps_one_choice_per_type_and_tells_open_views(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(desktop, 'desktop_path', lambda kind: Path(directory) / kind / 'paper.json'):
                watcher = paper.watch(Watcher())
                self.assertEqual(desktop.desktop_appearances(), {'notebook': 'system', 'pdf': 'system'})
                desktop.save_appearance('pdf', 'dark')
                self.assertEqual(desktop.desktop_appearances(), {'notebook': 'system', 'pdf': 'dark'})
                desktop.save_appearance('notebook', 'light')
                self.assertEqual(desktop.desktop_appearances(), {'notebook': 'light', 'pdf': 'dark'})
                self.assertEqual(watcher.changes, [('pdf', 'dark'), ('notebook', 'light')])
                with self.assertRaises(ValueError):
                    desktop.save_appearance('pdf', 'sepia')
                with self.assertRaises(ValueError):
                    desktop.load_appearance('epub')

    def test_mobile_choices_live_in_preferences(self):
        preferences = Preferences()
        wrapped = SimpleNamespace(feature_preferences=preferences)
        watcher = paper.watch(Watcher())
        self.assertEqual(paper.mobile_appearances(wrapped), {'notebook': 'system', 'pdf': 'system'})
        self.assertEqual(paper.mobile_appearance(None, 'pdf'), 'system')
        paper.save_mobile_appearance(wrapped, 'pdf', 'dark')
        self.assertEqual(preferences.values, {'pdf_paper_appearance': 'dark'})
        self.assertEqual(paper.mobile_appearances(wrapped), {'notebook': 'system', 'pdf': 'dark'})
        self.assertEqual(watcher.changes, [('pdf', 'dark')])
        preferences.values['pdf_paper_appearance'] = 'sepia'
        self.assertEqual(paper.mobile_appearance(wrapped, 'pdf'), 'system')

    def test_a_failing_view_does_not_stop_the_others(self):
        class Broken:
            def paper_changed(self, kind, value):
                raise RuntimeError('closed')

        broken, watcher = paper.watch(Broken()), paper.watch(Watcher())
        paper.notify('pdf', 'light')
        self.assertEqual(watcher.changes, [('pdf', 'light')])
        del broken


class DesktopPDFDarkPaperTests(unittest.TestCase):
    def test_dark_thumbnails_are_inverted_by_the_pdf_renderer(self):
        import io
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, NameObject
        from commonUtils.ui import pyside as qt
        qt.QApplication.instance() or qt.QApplication([])
        from features.reading.pdf.reader.thumbnail import pdf_thumbnail
        writer = PdfWriter()
        page = writer.add_blank_page(200, 300)
        ink = DecodedStreamObject()
        ink.set_data(b'q 0 g 50 50 40 40 re f Q')
        page[NameObject('/Contents')] = writer._add_object(ink)
        data = io.BytesIO()
        writer.write(data)
        image = qt.QImage.fromData(pdf_thumbnail(data.getvalue(), 300, dark=True))
        scale = image.width() / 200
        # Paper turns black and the black square turns white.
        self.assertEqual(image.pixelColor(round(150 * scale), round(150 * scale)).name(), '#000000')
        self.assertEqual(image.pixelColor(round(150 * scale), round(150 * scale)).alpha(), 255)
        self.assertEqual(image.pixelColor(round(70 * scale), image.height() - round(70 * scale)).name(), '#ffffff')
        # A PDF pypdf cannot rewrite still shows its light page.
        with patch('features.reading.pdf.reader.thumbnail.dark_page', side_effect=ValueError('unreadable')):
            self.assertTrue(pdf_thumbnail(data.getvalue(), 300, dark=True))

    def test_dark_paper_inverts_pages_and_keeps_the_gutter(self):
        import io
        from pypdf import PdfWriter
        from commonUtils.ui import pyside as qt
        app = qt.QApplication.instance() or qt.QApplication([])
        from features.reading.pdf.reader.desktop.reader_view import PDFReaderView
        writer = PdfWriter()
        writer.add_blank_page(200, 300)
        data = io.BytesIO()
        writer.write(data)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(desktop, 'desktop_path', lambda kind: Path(directory) / kind / 'paper.json'):
                reader = PDFReaderView()
                try:
                    reader.open(data.getvalue())
                    reader.resize(400, 500)

                    def colours():
                        app.processEvents()
                        image = reader.view.viewport().grab().toImage()
                        return (image.pixelColor(image.width() // 2, image.height() // 2).name(),
                                image.pixelColor(2, 2).name())

                    page, gutter = colours()
                    self.assertEqual(page, '#ffffff')
                    reader.set_paper_appearance('dark')
                    self.assertEqual(colours(), ('#000000', gutter))
                    checked = {command.id: command.checked() for command in reader.paper_commands()}
                    self.assertEqual(checked, {'pdf-paper-system': False, 'pdf-paper-light': False,
                                               'pdf-paper-dark': True})
                    desktop.save_appearance('pdf', 'light')
                    self.assertEqual(colours(), ('#ffffff', gutter))
                finally:
                    reader.close_document()
                    reader.deleteLater()
                    app.processEvents()


class MediaAppearanceTests(unittest.TestCase):
    def test_desktop_refresh_and_ghost_masks_leave_unchanged_pixels_clear(self):
        from PIL import Image, ImageDraw
        from commonUtils.ui import pyside as qt
        from ui_toolkit.qt.skin_refresh import Overlay

        app = qt.QApplication.instance() or qt.QApplication([])
        window = qt.QWidget()
        self.addCleanup(window.deleteLater)
        overlay = Overlay(window)
        previous, current = (Image.new('RGBA', (16, 8)) for _ in range(2))
        for mask, x in ((previous, 4), (current, 8)):
            draw = ImageDraw.Draw(mask)
            draw.rectangle((0, 0, 3, 7), fill=(20, 20, 20, 110))
            draw.rectangle((x, 0, x+3, 7), fill=(20, 20, 20, 255))
        overlay.previous = previous
        with patch.object(overlay, 'sample', return_value=current):
            overlay.refresh(True, True)
        for layer, expected in (('ghost', [0, 255, 0, 0]), ('refresh', [0, 0, 255, 0])):
            pixels = overlay.layers[layer][0].toImage()
            self.assertEqual([pixels.pixelColor(x, 4).alpha() for x in (1, 5, 9, 13)], expected)
        overlay.apply_profile(False, True)
        self.assertEqual(set(overlay.layers), {'ghost'})
        overlay.apply_profile(False, False)
        self.assertEqual(overlay.layers, {})
        app.processEvents()

    def test_role_preferences_refresh_live_displays_and_revert(self):
        from services.skins import media, web
        original = media.current()
        self.addCleanup(media.configure, original)

        class Observer:
            def refresh(view):
                view.last = media.current()

        observer = Observer()
        media.follow(observer, Observer.refresh)
        self.addCleanup(media.unfollow, observer)
        media.configure(media.MediaPreferences.read(dict(media_thumbnail_str='old',
                                                         media_image_str='grayscale').get))
        self.assertEqual(observer.last, media.MediaPreferences(image='grayscale'))
        self.assertIn('saturate(0)', web.stylesheet())
        self.assertNotIn('video,', web.stylesheet())
        media.configure(media.MediaPreferences())
        self.assertEqual(observer.last, media.MediaPreferences())
        self.assertEqual(web.stylesheet(), '')

    def test_desktop_raster_treatment_preserves_source_and_alpha(self):
        from commonUtils.ui import pyside as qt
        from services.skins.media import TREATMENTS
        from ui_toolkit.qt.media_appearance import image_for_display
        image = qt.QImage(7, 9, qt.QImage.Format.Format_RGBA8888)
        image.fill(qt.QColor(210, 45, 10, 140))
        image.setDevicePixelRatio(2)
        self.assertIs(image_for_display(image, TREATMENTS['original']), image)
        result = image_for_display(image, TREATMENTS['grayscale'])
        red, green, blue, alpha = result.pixelColor(0, 0).getRgb()
        self.assertEqual((red, green, blue), (red, red, red))
        self.assertEqual(alpha, 140)
        self.assertEqual(result.devicePixelRatio(), 2)
        self.assertEqual(image.pixelColor(0, 0).getRgb(), (210, 45, 10, 140))

    def test_high_contrast_resolves_legacy_and_optional_simulation(self):
        from services.skins import high_contrast, media, web
        from services.skins.profile import CONTRAST, GHOST, REFRESH, SIMULATE, Profile
        legacy = media.MediaPreferences.mobile({'android_eink': 'true'})
        self.assertTrue(legacy.profile.high_contrast)
        self.assertFalse(legacy.profile.simulate)
        standard = media.MediaPreferences.mobile({'android_eink': 'true', CONTRAST: 'standard',
                                                  SIMULATE: 'true', REFRESH: 'true', GHOST: 'true'})
        self.assertFalse(standard.profile.refresh)
        self.assertFalse(standard.profile.ghost)
        self.assertEqual(standard.for_role('image'), media.DEFAULT)
        contrast = media.MediaPreferences(profile=Profile(high_contrast=True))
        self.assertLess(contrast.for_role('image').saturation, 1)
        self.assertEqual(media.MediaPreferences(image='original', profile=contrast.profile).for_role('image'), media.DEFAULT)
        simulation = media.MediaPreferences(profile=Profile(True, True, False, True))
        self.assertTrue(simulation.for_role('thumbnail').paper)
        self.assertTrue(simulation.profile.ghost)
        self.assertFalse(simulation.profile.refresh)
        self.assertNotEqual(high_contrast.colors(contrast.profile)['window'],
                            high_contrast.colors(simulation.profile)['window'])
        self.assertIn('url(#logistics-paper)', web.stylesheet(simulation))
        self.assertIn('logistics-paper-texture', web.stylesheet(simulation))
        self.assertNotIn('logistics-paper-texture', web.stylesheet(contrast))
        for dark, selection in ((False, '#000000'), (True, '#ffffff')):
            colors = high_contrast.colors(simulation.profile, dark)
            self.assertEqual(colors['window'], colors['surface'])
            self.assertEqual(colors['window'], colors['settings_group'])
            self.assertEqual(colors['selection'], selection)

    def test_paper_dither_keeps_colors_and_has_stable_detail(self):
        from PIL import Image
        from services.skins import media
        from services.skins.profile import Profile
        source = Image.new('RGBA', (24, 21), (173, 102, 66, 161))
        treatment = media.MediaPreferences(profile=Profile(True, True)).for_role('image')
        painted = media.paint(source, treatment)
        self.assertEqual(painted.tobytes(), media.paint(source, treatment).tobytes())
        self.assertGreater(len(painted.getcolors()), 1)
        self.assertTrue(all(red > blue and alpha == 161 for _, (red, _, blue, alpha) in painted.getcolors()))
        self.assertEqual(source.getpixel((0, 0)), (173, 102, 66, 161))

    def test_texture_and_paper_tone_are_independent_and_default_to_the_current_shade(self):
        from io import BytesIO
        from PIL import Image
        from services.skins import high_contrast, paper
        from services.skins.profile import CONTRAST, SIMULATE, TEXTURE, TONE, Profile

        settings = {CONTRAST: 'high-contrast', SIMULATE: 'true'}
        default = Profile.mobile(settings)
        self.assertEqual(high_contrast.colors(default)['window'], '#d9d8d1')
        self.assertEqual(high_contrast.colors(default, True)['window'], '#232420')
        smooth = Profile.mobile({**settings, TEXTURE: '0'})
        self.assertEqual(high_contrast.colors(smooth), high_contrast.colors(default))
        self.assertFalse(Image.open(BytesIO(paper.texture_png(False, smooth.texture))).getchannel('A').getbbox())
        for dark in (False, True):
            dim = Profile.mobile({**settings, TONE: '0'})
            bright = Profile.mobile({**settings, TONE: '100'})
            self.assertLess(high_contrast.colors(dim, dark)['window'], high_contrast.colors(bright, dark)['window'])
            self.assertEqual(dim.texture, bright.texture)
            self.assertEqual(high_contrast.colors(bright, dark)['control_border'], '#ffffff' if dark else '#000000')


if __name__ == '__main__':
    unittest.main()
