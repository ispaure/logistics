"""Page and zoom controls shared by the PDF reader and the Notes library preview.

``PageField`` is "‹ [12] of 40 ›": icon buttons around a number box that
takes whole numbers only and goes to that page on Enter or when focus leaves.
``ZoomControls`` sit at the right of a bar along the bottom, in the order the
desktop notebook editor uses. (Mobile viewers float their zoom at the bottom
centre instead, as the mobile notebook editor does.)
"""

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QIntValidator
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget

from commonUtils.ui.readers.reader_chrome import reader_button

ZOOM_STEPS = (0.25, 0.33, 0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0)


class PageField(QWidget):
    """Previous/next page buttons with an editable page number between them."""

    page_requested = Signal(int)  # zero-based

    def __init__(self, parent=None):
        super().__init__(parent)
        self.count, self.index = 0, 0
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.previous = reader_button(self, 'Previous page', icon='previous')
        self.following = reader_button(self, 'Next page', icon='next')
        self.number = QLineEdit(self)
        self.number.setAccessibleName('Page number')
        self.number.setToolTip('Type a page number, then press Enter')
        self.number.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.number.setValidator(QIntValidator(1, 1, self.number))
        self.number.setInputMethodHints(Qt.InputMethodHint.ImhDigitsOnly)
        self.total = QLabel(self)
        self.previous.clicked.connect(lambda: self.page_requested.emit(self.index - 1))
        self.following.clicked.connect(lambda: self.page_requested.emit(self.index + 1))
        self.number.editingFinished.connect(self.typed)
        for widget in (self.previous, self.number, self.total, self.following):
            row.addWidget(widget)

    def set_count(self, count):
        self.count = max(0, int(count))
        self.number.validator().setRange(1, max(1, self.count))
        self.total.setText(f'of {self.count}')
        digits = len(str(max(1, self.count)))
        self.number.setFixedWidth(self.number.fontMetrics().horizontalAdvance('8' * (digits + 1)) + 18)
        self.set_page(min(self.index, max(0, self.count - 1)))

    def set_page(self, index):
        self.index = index
        if not self.number.hasFocus():
            self.number.setText(str(index + 1) if self.count else '')
        self.previous.setEnabled(index > 0)
        self.following.setEnabled(index + 1 < self.count)

    def typed(self):
        text = self.number.text().strip()
        if text.isdigit() and 1 <= int(text) <= self.count and int(text) - 1 != self.index:
            self.page_requested.emit(int(text) - 1)
        else:
            self.number.setText(str(self.index + 1) if self.count else '')


class ZoomControls(QWidget):
    """Zoom controls for a ``QPdfView``, laid out like the desktop notebook
    editor's: zoom out, the level, zoom in, Fit page, Fit width and Reset.
    The caller places them at the right of a bar along the bottom."""

    def __init__(self, view: QPdfView, parent=None):
        super().__init__(parent)
        self.view = view
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.smaller = reader_button(self, 'Zoom out', text='−')
        self.level = QLabel(self)
        self.level.setAccessibleName('Current zoom')
        self.level.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.level.setMinimumWidth(44)
        self.larger = reader_button(self, 'Zoom in', text='+')
        self.page = reader_button(self, 'Fit page', text='Fit page')
        self.width = reader_button(self, 'Fit width', text='Fit width')
        self.reset = reader_button(self, 'Reset zoom', text='Reset')
        for button in (self.page, self.width):
            button.setCheckable(True)
        self.smaller.clicked.connect(lambda: self.step(-1))
        self.larger.clicked.connect(lambda: self.step(1))
        self.page.clicked.connect(lambda: self.fit(QPdfView.ZoomMode.FitInView))
        self.width.clicked.connect(lambda: self.fit(QPdfView.ZoomMode.FitToWidth))
        self.reset.clicked.connect(lambda: self.zoom(1.0))
        for widget in (self.smaller, self.level, self.larger, self.page, self.width, self.reset):
            row.addWidget(widget)
        view.zoomFactorChanged.connect(self.sync)
        view.zoomModeChanged.connect(self.sync)
        self.follower = _Follow(self)
        view.viewport().installEventFilter(self.follower)
        self.sync()

    def factor(self):
        # While easing, the level shown is the one the zoom is heading to.
        target = getattr(self.view, 'zoom_target', None)
        if target is not None:
            return target()
        if self.view.zoomMode() == QPdfView.ZoomMode.Custom:
            return self.view.zoomFactor()
        fitted = getattr(self.view, 'fitted_factor', None)
        return fitted() if fitted else 1.0

    def zoom(self, factor):
        factor = max(ZOOM_STEPS[0], min(ZOOM_STEPS[-1], factor))
        if hasattr(self.view, 'zoom_toward'):
            # The continuous view eases there, like Ctrl+wheel.
            self.view.zoom_toward(factor)
        else:
            self.view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.view.setZoomFactor(factor)
        self.sync()

    def step(self, direction):
        # Repeated presses step on from where the easing is heading.
        current = self.factor()
        steps = [s for s in ZOOM_STEPS if (s > current + 1e-3 if direction > 0 else s < current - 1e-3)]
        if steps:
            self.zoom(steps[0] if direction > 0 else steps[-1])

    def fit(self, mode):
        self.view.setZoomMode(mode)
        self.sync()

    def sync(self, *_):
        mode = self.view.zoomMode()
        self.page.setChecked(mode == QPdfView.ZoomMode.FitInView)
        self.width.setChecked(mode == QPdfView.ZoomMode.FitToWidth)
        self.level.setText(f'{round(self.factor() * 100)}%')


class _Follow(QObject):
    """Fit modes change the zoom level when the view is resized."""

    def __init__(self, controls):
        super().__init__(controls)
        self.controls = controls

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.controls.sync()
        return False
