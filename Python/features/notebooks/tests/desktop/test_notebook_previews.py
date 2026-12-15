"""Overview scenes are bounded, preserve brush data and leave the book alone."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import unittest
from io import BytesIO
from zipfile import ZipFile

from features.notebooks.documents.notebook import Notebook
from features.notebooks.ink.previews import BATCH, BATCH_POINTS, POINTS, page_previews


def members(book):
    """Archive contents by name; ZIP entry times follow the wall clock."""
    with ZipFile(BytesIO(book.to_bytes())) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class PagePreviewTests(unittest.TestCase):
    def test_file_thumbnail_draws_jpeg_and_transparent_png_in_scene_order(self):
        from PySide6.QtCore import QBuffer, QIODevice
        from PySide6.QtGui import QColor, QImage
        from features.notebooks.ink.native_images import add_picture
        from features.notebooks.documents.thumbnail import notebook_thumbnail

        def encoded(image, format):
            output = QBuffer()
            output.open(QIODevice.OpenModeFlag.WriteOnly)
            self.assertTrue(image.save(output, format))
            return bytes(output.data())

        book = Notebook.new()
        layer = book.page(0).layers[0][0]
        jpeg = QImage(8, 8, QImage.Format.Format_RGB32)
        jpeg.fill(QColor('red'))
        png = QImage(8, 8, QImage.Format.Format_RGBA8888)
        png.fill(QColor(0, 0, 0, 0))
        for y in range(4):
            for x in range(8):
                png.setPixelColor(x, y, QColor('blue'))
        corners = [[350, 350], [1050, 390], [1020, 1050], [320, 1010]]
        add_picture(book, 0, encoded(jpeg, 'JPEG'), layer, corners)
        add_picture(book, 0, encoded(png, 'PNG'), layer, corners)
        data = book.to_bytes()
        for dark in (False, True):
            thumbnail = QImage.fromData(notebook_thumbnail(data, 320, cancelled=lambda: False, dark=dark))
            top, bottom = thumbnail.pixelColor(120, 90), thumbnail.pixelColor(120, 150)
            self.assertGreater(top.blue(), 240)
            self.assertLess(top.red(), 15)
            self.assertGreater(bottom.red(), 240)
            self.assertLess(bottom.blue(), 15)

    def test_dark_thumbnail_lifts_blue_and_red_preview_pixels_only(self):
        from PySide6.QtGui import QImage
        from features.notebooks.documents.thumbnail import notebook_thumbnail

        book = Notebook.new()
        for y, color in ((468, 6), (936, 7)):
            stroke = book.page(0).add([[300, y, .8], [1100, y, .8]], tool=17, color=color, width=3)
            stroke.points = [[x, y, pressure, 30] for x, y, pressure, _ in stroke.points]
        data = book.to_bytes()
        light, dark = [QImage.fromData(notebook_thumbnail(data, 320, cancelled=lambda: False, dark=mode))
                       for mode in (False, True)]
        for row in (80, 160):
            x = dark.width() // 2
            self.assertGreater(dark.pixelColor(x, row).green(), light.pixelColor(x, row).green())
        self.assertEqual([s.color for s in Notebook.read(data).page(0).strokes], [6, 7])

    def test_graphite_pressure_survives_in_page_and_file_thumbnails(self):
        from PySide6.QtGui import QImage
        from features.notebooks.documents.thumbnail import notebook_thumbnail

        book = Notebook.new()
        for y, tool, pressure in ((374, 14, .24), (748, 14, .8), (1122, 13, .24), (1496, 13, .95)):
            book.page(0).add([[300, y, pressure], [1100, y, pressure]], tool=tool, width=3)
        data = book.to_bytes()
        book = Notebook.read(data)
        page, = page_previews(book, 0)
        self.assertEqual([item['points'][0][2:] for item in page['items']],
                         [stroke.points[0][2:] for stroke in book.page(0).strokes])

        for dark in (False, True):
            image = QImage.fromData(notebook_thumbnail(data, 320, cancelled=lambda: False, dark=dark))
            paper = 0 if dark else 255
            x = image.width() // 2
            depths = [max(abs(image.pixelColor(x, y).red() - paper) for y in range(row - 2, row + 3))
                      for row in (64, 128, 192, 256)]
            for light, firm in zip(depths[::2], depths[1::2]):
                self.assertGreater(light, 4)
                self.assertGreater(firm, light + 25)

    def test_file_thumbnail_dark_paper_dims_highlight_over_writing(self):
        from PySide6.QtGui import QImage
        from features.notebooks.documents.thumbnail import notebook_thumbnail
        from features.reading.pdf.annotation.notebook_copies import notebook_from_pdf
        from features.reading.tests.desktop.pdf.test_pdf_reader import pdf_bytes

        for book in (Notebook.new(), notebook_from_pdf(pdf_bytes(), 'PDF')):
            ink = book.page(0)
            ink.add([[300, 468, .8], [1100, 468, .8]], tool=17, width=3)
            ink.add([[300, 468, .8], [1100, 468, .8]], tool=18, color=13)
            scene = ink.to_bytes()
            data = book.to_bytes()
            light, dark = [QImage.fromData(notebook_thumbnail(data, 320, cancelled=lambda: False, dark=mode))
                           for mode in (False, True)]
            x = dark.width() // 2
            self.assertGreater(light.pixelColor(x, 90).red(), 245)
            self.assertLess(dark.pixelColor(x, 90).red(), 10)
            self.assertLess(dark.pixelColor(x, 78).red(), 100)
            self.assertGreater(dark.pixelColor(x, 79).red(), 150)
            self.assertEqual(ink.to_bytes(), scene)

    def test_round_trip_ink_beyond_nominal_page_is_visible_in_editor_and_overview(self):
        from features.notebooks.ink.commands import Editor
        from features.notebooks.ink.native_ink import HEIGHT, MAX_NOTEBOOK_HEIGHT

        book = Notebook.new()
        book.page(0).add([[605, 2034, .5], [788, 2198, .5]], page_height=2300)
        book.add_page()
        book = Notebook.read(book.to_bytes())
        before = members(book)
        editor = Editor(book)
        self.assertGreater(editor.state()['height'], 2198)
        self.assertEqual(page_previews(book, 0)[0]['height'], editor.state()['height'])
        self.assertEqual(page_previews(book, 0)[1]['height'], HEIGHT)
        self.assertEqual(members(book), before)

        book.page(0).strokes[0].points[0][1] = 1e30
        self.assertEqual(editor.state()['height'], MAX_NOTEBOOK_HEIGHT)

    def test_visible_ink_and_fixed_ranges_do_not_change_page_order_or_bytes(self):
        book = Notebook.new('Overview')
        ink = book.page(0)
        first = ink.add([[10, 20, .2], [40, 50, .8]], 15, 7, 2)
        ink.add_layer('Hidden')
        hidden = ink.layers[-1][0]
        ink.add([[100, 200, .5], [200, 300, .5]], 17, 6, 2, hidden)
        ink.layers = [(key, name, key != hidden) for key, name, shown in ink.layers]
        for _ in range(BATCH + 2):
            book.add_page()
        book = Notebook.read(book.to_bytes())
        before = members(book)
        order = [p.id for p in book.pages]
        rows = page_previews(book, 0)
        self.assertEqual(len(rows), BATCH)
        self.assertEqual(len(rows[0]['items']), 1)
        item = rows[0]['items'][0]
        self.assertEqual((item['tool'], item['color']), (15, 7))
        self.assertEqual([p[3] for p in item['points']], [p[3] for p in first.points])
        self.assertEqual([row['index'] for row in page_previews(book, BATCH)], [BATCH, BATCH + 1, BATCH + 2])
        self.assertEqual([p.id for p in book.pages], order)
        self.assertEqual(members(book), before)
        for start in (-1, len(book.pages), True):
            with self.assertRaises(ValueError):
                page_previews(book, start)

    def test_dense_page_preview_is_bounded_and_retains_stroke_endpoints(self):
        book = Notebook.new()
        samples = [[i / 10, i / 10, .5] for i in range(10000)]
        for i in range(3):
            if i:
                book.add_page()
            stroke = book.page(i).add(samples[:2], 17, 0, 2)
            stroke.points = [[x, y, pressure, 3.5] for x, y, pressure in samples]
        rows = page_previews(book, 0)
        self.assertEqual([row['index'] for row in rows], [0, 1])
        self.assertLessEqual(sum(len(row['items'][0]['points']) for row in rows), BATCH_POINTS)
        for row in [*rows, *page_previews(book, 2)]:
            points = row['items'][0]['points']
            self.assertLessEqual(len(points), POINTS)
            self.assertEqual(points[0][:2], [0, 0])
            self.assertEqual(points[-1][:2], [999.9, 999.9])

    def test_native_colors_and_rgba_reach_the_renderer_in_scene_order(self):
        book = Notebook.new()
        ink = book.page(0)
        for choice in (13, 10, 5, 6, -1, 1):
            ink.add([[10, 20, .5], [40, 50, .8]], tool=18, color=choice)
        shader = ink.add([[30, 20, .5]], tool=23, color=6)
        ink.order = [shader.id, *[s.id for s in ink.strokes if s.id != shader.id]]
        items = page_previews(book, 0)[0]['items']
        self.assertEqual((items[0]['tool'], items[0]['color_rgba']), (23, (48, 74, 224, 77)))
        self.assertEqual([item['color'] for item in items[1:]], [3, 4, 5, 14, 15, 16])
        self.assertTrue(all(item['color_rgba'] is None for item in items[1:]))

    def test_pasted_images_follow_scene_order_visibility_and_page_offset(self):
        from features.notebooks.ink.commands import Editor
        from Python.features.notebooks.tests.desktop.image_fixtures import paste_action

        book = Notebook.new()
        editor = Editor(book)
        editor.apply(paste_action())
        ink = book.page(0)
        picture = ink.images[0]
        ink.add([[10, 20, .5]])
        ink.add_layer('Hidden')
        hidden = ink.layers[-1][0]
        editor.apply(dict(paste_action(), layer=hidden))
        ink.layers = [(key, name, key != hidden) for key, name, _ in ink.layers]
        bounds = dict(x=-10, y=0, width=1424, height=1872)
        image, stroke = page_previews(book, 0, pdf_bounds=lambda _: bounds)[0]['items']
        self.assertEqual(image['src'], paste_action()['src'])
        self.assertEqual(image['corners'], [[x + 10, y] for x, y in picture.corners])
        self.assertEqual(stroke['points'][0][:2], [20, 20])
