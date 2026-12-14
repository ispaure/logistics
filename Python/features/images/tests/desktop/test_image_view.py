"""The shared desktop image surface: fit, smooth zoom and fitting again."""

import unittest

from commonUtils.testing.stages import TestStage
from commonUtils.ui import pyside as qt

TEST_STAGE = TestStage.REGRESSION
app = qt.QApplication.instance() or qt.QApplication([])


class ImageViewTests(unittest.TestCase):
    def view(self, **options):
        from features.images.viewer.desktop.image_view import ImageView
        view = ImageView(**options)
        self.addCleanup(view.deleteLater)
        view.resize(220, 170)
        view.show()
        app.processEvents()
        pixmap = qt.QPixmap(400, 300)
        pixmap.fill(qt.QColor('red'))
        view.set_pixmap(pixmap)
        return view

    def test_fits_then_zooms_and_fits_again(self):
        view = self.view()
        fitted = view.canvas.size()
        self.assertLessEqual(fitted.width(), view.viewport().width())
        view.zoom_now(2)
        self.assertAlmostEqual(view.canvas.width(), fitted.width() * 2, delta=2)
        view.zoom_now(50)
        self.assertEqual(view.zoom, 8.0, 'Zoom stops at eight times the fitted size')
        view.fit()
        self.assertEqual(view.canvas.size(), fitted)

    def test_zoom_eases_toward_its_target(self):
        view = self.view()
        view.zoom_toward(2)
        self.assertGreater(view.zoom, 1)
        self.assertLess(view.zoom, 2, 'The first frame moves part of the way')
        self.assertEqual(view.zoom_target(), 2)
        for _ in range(40):
            view._frame(first=True)  # One 16 ms frame each.
        self.assertEqual(view.zoom, 2)

    def test_library_fits_the_page_width_without_enlarging(self):
        view = self.view(fit_width=True)
        self.assertLessEqual(view.canvas.width(), max(1, view.viewport().width() - 16))
        small = qt.QPixmap(40, 30)
        small.fill(qt.QColor('blue'))
        view.set_pixmap(small)
        self.assertEqual(view.canvas.width(), 40)


if __name__ == '__main__':
    unittest.main()
