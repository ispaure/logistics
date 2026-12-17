"""Logistics command bindings for the shared Qt image view."""

from commonUtils.runtime import smooth_zoom
from commonUtils.ui.pyside.image_view import ImageView as SharedImageView
from services.documents.keymap import qt_keys
from ui_toolkit.qt.menus.commands import Command


class ImageView(SharedImageView):
    def commands(self):
        shown = lambda: not self.pixmap.isNull()
        return [
            Command("zoom-in", "Zoom In", lambda: self.zoom_by(smooth_zoom.BUTTON), "View", qt_keys('services.documents.raster', 'zoom-in'),
                    shown, group="zoom"),
            Command("zoom-out", "Zoom Out", lambda: self.zoom_by(1 / smooth_zoom.BUTTON), "View", qt_keys('services.documents.raster', 'zoom-out'),
                    shown, group="zoom"),
            Command("fit-page", "Fit Image", self.fit, "View", qt_keys('services.documents.raster', 'fit-page'), shown, group="zoom"),
        ]

    # --- Zoom -------------------------------------------------------------------------------------------------------
