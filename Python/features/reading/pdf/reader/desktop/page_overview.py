"""A transient, in-memory PDF page overview."""

from collections import OrderedDict

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt
from PySide6.QtGui import QPalette, QPixmap
from PySide6.QtPdf import QPdfPageRenderer
from PySide6.QtWidgets import QDialog, QListView, QStyle, QStyledItemDelegate, QVBoxLayout


class _Pages(QAbstractListModel):
    def __init__(self, document, parent):
        super().__init__(parent)
        self.document = document
        self.count = document.pageCount()
        self.thumbnails = OrderedDict()
        self.pending = set()
        self.renderer = QPdfPageRenderer(self)
        self.renderer.setRenderMode(QPdfPageRenderer.RenderMode.MultiThreaded)
        self.renderer.setDocument(document)
        self.renderer.pageRendered.connect(self.rendered)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.count

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        page = index.row()
        if role == Qt.ItemDataRole.DisplayRole:
            return f'Page {page + 1}'
        if role != Qt.ItemDataRole.DecorationRole or self.document is None:
            return None
        if page in self.thumbnails:
            self.thumbnails.move_to_end(page)
            return self.thumbnails[page]
        if page not in self.pending:
            size = self.document.pagePointSize(page).toSize().scaled(96, 126, Qt.AspectRatioMode.KeepAspectRatio)
            if not size.isEmpty():
                self.pending.add(page)
                self.renderer.requestPage(page, size)
        return None

    def rendered(self, page, size, image, options, request_id):
        if self.document is None:
            return
        self.pending.discard(page)
        self.thumbnails[page] = QPixmap.fromImage(image)
        if len(self.thumbnails) > 80:
            self.thumbnails.popitem(last=False)
        index = self.index(page)
        self.dataChanged.emit(index, index, [Qt.ItemDataRole.DecorationRole])

    def retire(self):
        self.document = None
        self.renderer.setDocument(None)
        self.thumbnails.clear()
        self.pending.clear()


class PDFPageOverview(QDialog):
    def __init__(self, document, current, go, parent):
        super().__init__(parent)
        self.setWindowTitle('Pages Overview')
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(520, 420)
        self.pages = _Pages(document, self)
        tiles = QListView(self)
        tiles.setAccessibleName('PDF pages')
        tiles.setViewMode(QListView.ViewMode.IconMode)
        tiles.setMovement(QListView.Movement.Static)
        tiles.setResizeMode(QListView.ResizeMode.Adjust)
        tiles.setLayoutMode(QListView.LayoutMode.Batched)
        tiles.setUniformItemSizes(True)
        tiles.setIconSize(QSize(96, 126))
        tiles.setGridSize(QSize(124, 170))
        tiles.setItemDelegate(_Tile(tiles))
        tiles.setModel(self.pages)
        index = self.pages.index(current)
        tiles.setCurrentIndex(index)
        tiles.scrollTo(index)

        def choose(index):
            self.accept()
            go(index.row())

        tiles.clicked.connect(choose)
        tiles.activated.connect(choose)
        QVBoxLayout(self).addWidget(tiles)
        self.finished.connect(lambda _: self.pages.retire())


class _Tile(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(120, 166)

    def paint(self, painter, option, index):
        rect = option.rect.adjusted(4, 4, -4, -4)
        palette = option.palette
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        painter.save()
        try:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(palette.highlight() if selected else palette.alternateBase())
            painter.drawRoundedRect(rect, 7, 7)
            thumbnail = index.data(Qt.ItemDataRole.DecorationRole)
            if thumbnail is not None and not thumbnail.isNull():
                paper = QRect(rect.center().x() - thumbnail.width() // 2,
                              rect.top() + 5 + (126 - thumbnail.height()) // 2,
                              thumbnail.width(), thumbnail.height())
                painter.fillRect(paper, Qt.GlobalColor.white)
                painter.drawPixmap(paper.topLeft(), thumbnail)
                painter.setPen(palette.color(QPalette.ColorRole.Mid))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRect(paper.adjusted(-1, -1, 0, 0))
            label = rect.adjusted(0, rect.height() - 25, 0, 0)
            painter.setPen(palette.color(QPalette.ColorRole.HighlightedText if selected else QPalette.ColorRole.Text))
            painter.drawText(label, Qt.AlignmentFlag.AlignCenter, index.data())
        finally:
            painter.restore()
