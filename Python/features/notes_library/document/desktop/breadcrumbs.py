"""The desktop document header's breadcrumb trail and status line."""

from pathlib import PurePosixPath
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.status_line import StatusLine
from commonUtils.ui.file_browser.navigation import BreadcrumbSeparator
from ...browser.desktop.icons import breadcrumb_chevron_source, breadcrumb_icon_source
from ...core.documents import NEURAL_VIEW_ENTRY, NEURAL_VIEW_TITLE
from ...core.breadcrumbs import breadcrumb_folders


class BreadcrumbViewport(qt.QScrollArea):
    """Center the trail and allow horizontal scrolling when two lines overflow."""
    def __init__(self, label):
        super().__init__()
        self.setFrameShape(qt.QFrame.Shape.NoFrame)
        self.setMinimumWidth(0)
        self.setFixedHeight(max(28, label.sizeHint().height() + 4))
        self.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.setWidget(label)
        # The trail sits on its row's colour: no fill of its own (editor-controls.md).
        self.viewport().setAutoFillBackground(False)
        label.setAutoFillBackground(False)
        self.horizontalScrollBar().rangeChanged.connect(
            lambda minimum, maximum: self.horizontalScrollBar().setValue(maximum))
        qt.QScroller.grabGesture(self.viewport(), qt.QScroller.ScrollerGestureType.TouchGesture)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self.widget().render_path()

    def wheelEvent(self, event):
        delta = event.pixelDelta()
        movement = delta.x() or delta.y()
        if not movement:
            delta = event.angleDelta()
            movement = (delta.x() or delta.y()) / 3
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - int(movement))
        event.accept()


class NotesBreadcrumbs(qt.QLabel):
    """The full folder path beside history, with every ancestor reachable."""
    def __init__(self, owner):
        super().__init__()
        self.owner, self.entries, self.folders = owner, [], []
        self._path = None
        self.setMinimumWidth(0)
        self.setSizePolicy(qt.QSizePolicy.Policy.Ignored, qt.QSizePolicy.Policy.Preferred)
        self.setTextFormat(qt.Qt.TextFormat.RichText)
        self.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        self.setTextInteractionFlags(qt.Qt.TextInteractionFlag.LinksAccessibleByMouse |
                                     qt.Qt.TextInteractionFlag.LinksAccessibleByKeyboard)
        self.linkActivated.connect(self.activate)

    def activate(self, index):
        try:
            index = int(index)
        except (TypeError, ValueError):
            return
        if not 0 <= index < len(self.entries):
            return
        target = self.entries[index][1]
        if target and target != self._path:
            self.owner.open_note(target)
        elif index < len(self.folders):
            self.owner.reveal_folder(self.folders[index])

    def clear_path(self):
        self._path = None
        self.entries.clear()
        self.folders.clear()
        self.setToolTip('')
        self.setAccessibleName('')
        self.render_path()

    def show_path(self, path):
        changed = path != self._path
        self._path = path
        if path == NEURAL_VIEW_ENTRY:
            # The Neural view has no folder trail; its title stands alone.
            self.folders, self.entries = [], [(NEURAL_VIEW_TITLE, None)]
        else:
            self.folders = breadcrumb_folders(self.owner.library.root, path)
            # A board holding the open notebook opens the board itself.
            self.entries = [(PurePosixPath(folder).name,
                             folder if folder.lower().endswith('.bettercanvas')
                             else self.owner.folder_pages.get(folder))
                            for folder in self.folders]
            self.entries.append((PurePosixPath(path).name, None))
        self.setToolTip(' > '.join(label for label, _ in self.entries))
        self.setAccessibleName(self.toolTip())
        self.render_path()
        viewport = getattr(self.owner, 'breadcrumb_viewport', None)
        if changed and viewport is not None:
            # Equal-width paths do not emit rangeChanged. A new document must
            # still reveal its end, while refreshes of the same path preserve
            # the user's manual scroll position.
            bar = viewport.horizontalScrollBar()
            bar.setValue(bar.maximum())

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, 'entries') and event.type() in (qt.QEvent.Type.PaletteChange, qt.QEvent.Type.FontChange):
            self.render_path()

    def render_path(self):
        from html import escape
        from itertools import accumulate

        viewport = getattr(self.owner, 'breadcrumb_viewport', None)
        chevron_width = BreadcrumbSeparator.WIDTH
        muted = self.palette().color(qt.QPalette.ColorRole.PlaceholderText).name(qt.QColor.NameFormat.HexArgb)
        chevron = breadcrumb_chevron_source(muted)
        separator = (f'<img src="{chevron}" width="{chevron_width}" height="{chevron_width}" '
                     'style="vertical-align:middle">')
        icon_size = 14
        palette_key = qt.QApplication.palette().cacheKey()
        color = self.palette().color(qt.QPalette.ColorRole.WindowText).name()
        parts = []
        for i, (label, page) in enumerate(self.entries):
            directory = i < len(self.folders)
            source = breadcrumb_icon_source(directory, bool(page), palette_key)
            title = escape(label)
            if page:
                title = f'<span style="text-decoration:underline">{title}</span>'
            crumb = (title if self._path == NEURAL_VIEW_ENTRY else
                     f'<img src="{source}" width="{icon_size}" height="{icon_size}" '
                     f'style="vertical-align:middle">&nbsp;{title}')
            if directory:
                crumb = f'<a href="{i}" style="color:{color};text-decoration:none">{crumb}</a>'
            parts.append(crumb)
        lines = [separator.join(parts)]
        if viewport is not None and len(parts) > 1:
            measure = qt.QFontMetricsF(self.font()).horizontalAdvance
            gap = chevron_width
            icon_width = icon_size + measure('\u00a0')
            widths = list(accumulate(icon_width + measure(label) + gap for label, _ in self.entries))
            if widths[-1] - gap > viewport.viewport().width():
                # Leave the chevron at the line break so the trail reads continuously.
                split = min(range(1, len(parts)),
                            key=lambda i: abs(2 * widths[i - 1] - widths[-1] + chevron_width))
                lines = [separator.join(parts[:split]) + separator, separator.join(parts[split:])]
        self.setText('<br>'.join(lines))
        size = self.sizeHint()
        self.resize(size)
        if viewport is not None:
            viewport.setFixedHeight(max(28, size.height() + 4))


class NotesStatusLine(StatusLine):
    """Keep an empty nested document footer out of the workspace layout."""
    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))
