"""Provider-backed image document with bounded, cancellable folder navigation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.documents.keymap import qt_keys
from pathlib import Path
from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from features.images.viewer.document import adjacent_image


class ImageWindow(qt.QMainWindow):
    idle = qt.Signal()

    def __init__(self, choice):
        super().__init__()
        self.choice = choice
        self.closing = False
        self.document_read_only = True
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.destroyed.connect(lambda: choice.close())
        self.resize(900, 700)
        body = qt.QWidget()
        layout = qt.QVBoxLayout(body)
        self.setCentralWidget(body)
        row = qt.QHBoxLayout()
        self.previous = qt.QPushButton('‹ Previous image')
        self.following = qt.QPushButton('Next image ›')
        self.fit = qt.QPushButton('Fit image')
        for button in (self.previous, self.following, self.fit):
            row.addWidget(button)
        layout.addLayout(row)
        # The same image surface as the Notes Library, with smooth zoom.
        from .image_view import ImageView
        self.scroll = ImageView(body)
        self.canvas = self.scroll.canvas
        layout.addWidget(self.scroll, 1)
        self.operation = OperationProgress(self)
        layout.addWidget(self.operation)
        self.operation.completed.connect(self.completed)
        self.previous.clicked.connect(lambda: self.load(-1))
        self.following.clicked.connect(lambda: self.load(1))
        self.fit.clicked.connect(self.fit_image)
        self.pixmap = qt.QPixmap()
        from ui_toolkit.qt.menus.commands import Command, CommandMenus
        window = [
            Command("close", "Close", self.close, "File", qt_keys('features.images.viewer', 'close'), group="close"),
            Command("previous-image", "Previous Image", self.previous.click, "View", qt_keys('features.images.viewer', 'previous-image'),
                    self.previous.isEnabled, group="images"),
            Command("next-image", "Next Image", self.following.click, "View", qt_keys('features.images.viewer', 'next-image'),
                    self.following.isEnabled, group="images"),
        ]
        self.command_menus = CommandMenus(self, lambda: [window, self.scroll.commands()])
        self.setWindowTitle(Path(choice.path).name)
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        protect_private_view(self, choice.provider)
        self.load()

    def load(self, direction=0):
        if self.closing or self.operation.busy:
            return
        provider, key = self.choice.provider, self.choice.path
        self.previous.setEnabled(False)
        self.following.setEnabled(False)
        def read(report, cancelled):
            from services.documents.storage import document_operation
            from commonUtils.runtime.streams import read_up_to
            from features.images.viewer.validation import MAX_IMAGE, image_dimensions
            with document_operation(provider, cancelled):
                rows = provider.list(key.rpartition('/')[0], cancelled=cancelled)
                target = adjacent_image(rows, key, direction) if direction else key
                if target is None:
                    return key, None, rows
                with provider.open(target) as stream:
                    data = read_up_to(stream, MAX_IMAGE + 1, cancelled=cancelled)
                image_dimensions(data)
                return target, data, rows
        self.operation.start(read, message='Opening image…')

    def completed(self, result, error):
        self.operation.hide()
        if self.closing or getattr(getattr(self, '_private_view_guard', None), 'locked', False):
            self.idle.emit()
            return
        if error:
            qt.QMessageBox.warning(self, 'Image viewer', error)
            self.previous.setEnabled(True)
            self.following.setEnabled(True)
        elif result and not self.operation.cancelled.is_set():
            key, data, rows = result
            pixmap = qt.QPixmap()
            if data is not None:
                buffer = qt.QBuffer()
                buffer.setData(data)
                buffer.open(qt.QIODevice.OpenModeFlag.ReadOnly)
                decoder = qt.QImageReader(buffer)
                from features.images.viewer.desktop.decoding import read_oriented
                pixmap = qt.QPixmap.fromImage(read_oriented(decoder, data))
            if data is not None and pixmap.isNull():
                qt.QMessageBox.warning(self, 'Image viewer', 'Cannot decode this image.')
                self.previous.setEnabled(True)
                self.following.setEnabled(True)
            else:
                if data is not None:
                    self.pixmap = pixmap
                    self.choice.path = key
                    self.setWindowTitle(Path(key).name)
                    self.fit_image()
                self.previous.setEnabled(adjacent_image(rows, key, -1) is not None)
                self.following.setEnabled(adjacent_image(rows, key, 1) is not None)
        self.idle.emit()

    def fit_image(self):
        if self.scroll.pixmap is not self.pixmap:
            self.scroll.set_pixmap(self.pixmap)
        else:
            self.scroll.fit()

    def retire_private_content(self):
        self.operation.request_cancel()
        self.pixmap = qt.QPixmap()
        self.scroll.clear()

    def prepare_close(self):
        self.closing = True
        self.operation.request_cancel()
        return not self.operation.busy

    def closeEvent(self, event):
        if self.prepare_close():
            event.accept()
        else:
            event.ignore()
            self.operation.completed.connect(lambda *_: self.close())


def open_image_choice(choice, parent=None):
    from ui_toolkit.qt.documents.opening.editors import retain
    try:
        window = ImageWindow(choice)
        return retain(window)
    except BaseException:
        choice.close()
        raise


def open_image(path, parent=None):
    from ui_toolkit.qt.documents.opening.editors import local_document_choice
    return open_image_choice(local_document_choice(path), parent)


def launch(parent):
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
    from features.images.viewer.document import IMAGE_EXTENSIONS
    choice = choose_editor_resource(parent, 'open', extensions=tuple(sorted(IMAGE_EXTENSIONS)))
    return open_image_choice(choice, parent) if choice is not None else None
