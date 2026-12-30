"""Scrollable destinations and a grouped document-launcher overlay."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.appearance.typography import point_size, setting_size
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance import spacing
from commonUtils.ui.appearance.icons import set_painted_icon
from .launch_catalog import rail_entries


class DestinationIcon(qt.QIconEngine):
    def __init__(self, name):
        super().__init__()
        self.name = name

    def clone(self):
        return DestinationIcon(self.name)

    def paint(self, painter, rect, mode, state):
        painter.save()
        painter.setRenderHint(qt.QPainter.RenderHint.Antialiasing)
        painter.translate(rect.x(), rect.y())
        painter.scale(rect.width()/24, rect.height()/24)
        palette = qt.QApplication.palette()
        role = qt.QPalette.ColorRole.Highlight if state == qt.QIcon.State.On else qt.QPalette.ColorRole.ButtonText
        painter.setPen(qt.QPen(palette.color(role), 1.6))
        painter.setBrush(qt.Qt.BrushStyle.NoBrush)
        if self.name in ('browser', 'actions'):
            painter.drawRoundedRect(qt.QRectF(2, 6, 20, 15), 2, 2)
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(2, 9), qt.QPointF(2, 3), qt.QPointF(9, 3), qt.QPointF(12, 6)]))
            if self.name == 'actions':
                painter.drawArc(qt.QRectF(8, 10, 10, 8), 30 * 16, 280 * 16)
                painter.drawPolyline(qt.QPolygonF([qt.QPointF(16, 9), qt.QPointF(19, 11), qt.QPointF(16, 13)]))
        elif self.name == 'notes_library':
            painter.drawRoundedRect(qt.QRectF(5, 3, 16, 19), 2, 2)
            painter.drawLine(qt.QLineF(9, 3, 9, 22))
            for y in (7, 12, 17):
                painter.drawLine(qt.QLineF(3, y, 6, y))
            for y in (9, 13, 17):
                painter.drawLine(qt.QLineF(12, y, 18, y))
        elif self.name == 'rename':
            pen = painter.pen()
            pen.setCapStyle(qt.Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(qt.Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            glyph = qt.QPainterPath()
            glyph.moveTo(2, 17); glyph.lineTo(5, 7); glyph.lineTo(8, 17)
            glyph.moveTo(3, 14); glyph.lineTo(7, 14)
            glyph.moveTo(10, 12); glyph.lineTo(14, 12)
            glyph.moveTo(12, 10); glyph.lineTo(14, 12); glyph.lineTo(12, 14)
            glyph.moveTo(17, 7); glyph.lineTo(17, 17); glyph.lineTo(20, 17)
            glyph.arcTo(qt.QRectF(17.5, 12, 5, 5), -90, 180)
            glyph.lineTo(17, 12); glyph.lineTo(19.5, 12)
            glyph.arcTo(qt.QRectF(17, 7, 5, 5), -90, 180)
            glyph.lineTo(17, 7)
            painter.drawPath(glyph)
        elif self.name == 'hub':
            for y in (3, 10, 17):
                painter.drawRoundedRect(qt.QRectF(3, y, 18, 4), 1, 1)
                painter.drawPoint(qt.QPointF(17, y+2))
        elif self.name == 'home':
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in
                ((2, 11), (12, 3), (22, 11))]))
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in
                ((5, 9), (5, 21), (9, 21), (9, 14), (15, 14), (15, 21), (19, 21), (19, 9))]))
        elif self.name == 'smart_home':
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in
                ((2, 11), (12, 3), (22, 11))]))
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in
                ((5, 9), (5, 21), (19, 21), (19, 9))]))
            painter.drawLine(qt.QLineF(12, 11, 12, 15))
            painter.drawArc(qt.QRectF(8, 12, 8, 7), 30 * 16, 300 * 16)
        elif self.name == 'aviation':
            plane = qt.QPainterPath()
            for index, (x, y) in enumerate(((12, 2), (14, 10), (22, 15), (22, 17),
                    (14, 14), (14, 19), (17, 21), (17, 22), (12, 21),
                    (7, 22), (7, 21), (10, 19), (10, 14), (2, 17), (2, 15), (10, 10))):
                if index == 0: plane.moveTo(x, y)
                else: plane.lineTo(x, y)
            plane.closeSubpath()
            painter.drawPath(plane)
        elif self.name == 'blender':
            painter.drawEllipse(qt.QRectF(8, 8, 13, 11))
            painter.drawEllipse(qt.QRectF(12, 11, 5, 5))
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(10, 9), qt.QPointF(5, 4), qt.QPointF(15, 8)]))
            painter.drawLine(qt.QLineF(2, 9, 10, 9))
            painter.drawLine(qt.QLineF(3, 17, 9, 12))
        elif self.name == 'links':
            painter.save()
            painter.translate(12, 12); painter.rotate(-45)
            for y in (-9, 1):
                painter.drawRoundedRect(qt.QRectF(-4, y, 8, 8), 4, 4)
            painter.drawLine(qt.QLineF(0, -4, 0, 4))
            painter.restore()
        elif self.name == 'debug':
            painter.drawRoundedRect(qt.QRectF(7, 7, 10, 14), 5, 5)
            painter.drawArc(qt.QRectF(9, 3, 6, 8), 0, 180 * 16)
            painter.drawLine(qt.QLineF(12, 8, 12, 20))
            for y in (10, 15, 20):
                painter.drawLine(qt.QLineF(3, y-2, 7, y))
                painter.drawLine(qt.QLineF(17, y, 21, y-2))
        elif self.name == 'comic':
            pen = painter.pen()
            pen.setCapStyle(qt.Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(qt.Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawRoundedRect(qt.QRectF(4, 3, 16, 18), 1.5, 1.5)
            painter.drawLine(qt.QLineF(4, 11, 20, 11))
            painter.drawLine(qt.QLineF(12, 11, 12, 21))
        elif self.name == 'image':
            painter.drawRoundedRect(qt.QRectF(2, 4, 20, 16), 2, 2)
            painter.drawEllipse(qt.QPointF(16, 9), 2, 2)
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(3, 17), qt.QPointF(9, 11), qt.QPointF(17, 19)]))
        elif self.name == 'book':
            painter.drawRoundedRect(qt.QRectF(4, 2, 16, 20), 2, 2)
            painter.drawLine(qt.QLineF(8, 2, 8, 22))
            painter.drawLine(qt.QLineF(11, 8, 17, 8))
            painter.drawLine(qt.QLineF(11, 12, 15, 12))
        elif self.name == 'epub':
            book = qt.QPainterPath()
            book.moveTo(12, 6)
            book.cubicTo(9, 3, 5, 3, 2, 4); book.lineTo(2, 19)
            book.cubicTo(6, 18, 9, 19, 12, 21)
            book.cubicTo(15, 19, 18, 18, 22, 19); book.lineTo(22, 4)
            book.cubicTo(19, 3, 15, 3, 12, 6); book.closeSubpath()
            painter.drawPath(book)
            painter.drawLine(qt.QLineF(12, 6, 12, 21))
            for y in (9, 13):
                painter.drawLine(qt.QLineF(5, y, 9, y+1))
                painter.drawLine(qt.QLineF(15, y+1, 19, y))
        elif self.name in ('text', 'markdown'):
            painter.drawRoundedRect(qt.QRectF(2, 3, 20, 18), 2, 2)
            if self.name == 'text':
                for points in (((8, 8), (5, 12), (8, 16)), ((16, 8), (19, 12), (16, 16))):
                    painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in points]))
                painter.drawLine(qt.QLineF(14, 7, 10, 17))
            else:
                painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in
                    ((5, 16), (5, 8), (9, 13), (13, 8), (13, 16))]))
                painter.drawLine(qt.QLineF(17.5, 8, 17.5, 16))
                painter.drawPolyline(qt.QPolygonF([qt.QPointF(15.5, 14), qt.QPointF(17.5, 16), qt.QPointF(19.5, 14)]))
        elif self.name == 'notebooks':
            painter.drawRoundedRect(qt.QRectF(4, 3, 16, 18), 2, 2)
            painter.drawLine(qt.QLineF(8, 3, 8, 21))
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(x, y) for x, y in
                ((11, 16), (12, 12), (18, 6), (20, 8), (14, 14), (11, 16))]))
        elif self.name == 'documents':
            painter.drawRoundedRect(qt.QRectF(6, 3, 15, 18), 1, 1)
            painter.drawPolyline(qt.QPolygonF([qt.QPointF(3, 6), qt.QPointF(3, 21), qt.QPointF(17, 21)]))
            for y in (8, 12, 16):
                painter.drawLine(qt.QLineF(10, y, 17, y))
        elif self.name == 'controller':
            path = qt.QPainterPath()
            path.moveTo(7, 7); path.lineTo(17, 7)
            path.cubicTo(21, 7, 24, 20, 20, 20)
            path.cubicTo(18, 20, 17, 16, 15, 16)
            path.lineTo(9, 16)
            path.cubicTo(7, 16, 6, 20, 4, 20)
            path.cubicTo(0, 20, 3, 7, 7, 7)
            painter.drawPath(path)
            painter.drawLine(qt.QLineF(5, 11, 11, 11))
            painter.drawLine(qt.QLineF(8, 8, 8, 14))
            painter.drawEllipse(qt.QPointF(17, 10), .8, .8)
            painter.drawEllipse(qt.QPointF(19, 13), .8, .8)
        elif self.name == 'archives':
            painter.drawRoundedRect(qt.QRectF(4, 3, 16, 18), 2, 2)
            painter.drawLine(qt.QLineF(4, 8, 20, 8))
            for y in (4, 10, 13, 16):
                painter.drawLine(qt.QLineF(11, y, 13, y))
            painter.drawRoundedRect(qt.QRectF(10, 18, 4, 3), .5, .5)
        elif self.name == 'git':
            painter.drawLine(qt.QLineF(7, 6, 7, 18))
            path = qt.QPainterPath(qt.QPointF(7, 15))
            path.cubicTo(7, 10, 17, 15, 17, 7)
            painter.drawPath(path)
            for x, y in ((7, 4), (7, 20), (17, 5)):
                painter.setBrush(palette.color(qt.QPalette.ColorRole.Window))
                painter.drawEllipse(qt.QPointF(x, y), 2.5, 2.5)
        elif self.name == 'lm':
            bubble = qt.QPainterPath()
            bubble.moveTo(5, 4); bubble.lineTo(19, 4)
            bubble.quadTo(22, 4, 22, 7); bubble.lineTo(22, 15)
            bubble.quadTo(22, 18, 19, 18); bubble.lineTo(10, 18)
            bubble.lineTo(5, 22); bubble.lineTo(5, 18)
            bubble.quadTo(2, 18, 2, 15); bubble.lineTo(2, 7)
            bubble.quadTo(2, 4, 5, 4)
            painter.drawPath(bubble)
            for x in (7, 12, 17):
                painter.drawEllipse(qt.QPointF(x, 11), .8, .8)
        elif self.name == 'tools':
            for x in (4, 14):
                for y in (4, 14):
                    painter.drawRoundedRect(qt.QRectF(x, y, 6, 6), 1, 1)
        else:
            for y, x in ((5, 8), (12, 16), (19, 10)):
                painter.drawLine(qt.QLineF(3, y, 21, y))
                painter.drawEllipse(qt.QPointF(x, y), 2, 2)
        painter.restore()

    def pixmap(self, size, mode, state):
        pixmap = qt.QPixmap(size)
        pixmap.fill(qt.Qt.GlobalColor.transparent)
        painter = qt.QPainter(pixmap)
        self.paint(painter, pixmap.rect(), mode, state)
        painter.end()
        return pixmap


class DestinationGlyph(qt.QLabel):
    """A palette-aware, passive icon beside a document section's name."""

    def setIcon(self, icon):
        self.setPixmap(icon.pixmap(qt.QSize(24, 24)))


class _DestinationButton(qt.QToolButton):
    def nextCheckState(self):
        # The active page and document overlay own selection.
        pass


class ActivityButton(_DestinationButton):
    unread = 0

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.unread:
            painter = qt.QPainter(self)
            painter.setRenderHint(qt.QPainter.RenderHint.Antialiasing)
            painter.setPen(qt.Qt.PenStyle.NoPen)
            painter.setBrush(qt.QColor('#c84c4c'))
            badge = qt.QRectF(self.width() - 18, 1, 16, 16)
            painter.drawEllipse(badge)
            painter.setPen(qt.QColor('white'))
            font = painter.font(); font.setPointSizeF(point_size(6)); font.setBold(True); painter.setFont(font)
            painter.drawText(badge, qt.Qt.AlignmentFlag.AlignCenter, str(min(9, self.unread)))


class DestinationRail(qt.QWidget):
    selected = qt.Signal(object)
    home_requested = qt.Signal()

    def __init__(self, documents, parent=None):
        super().__init__(parent)
        self.documents = documents
        self.actions = None
        self.buttons = {}
        self.pages = {}
        self.setFixedWidth(46)
        self.setAccessibleName('Main destinations')
        outer = qt.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 1, 0)  # Leave the edge hairline uncovered.
        outer.setSpacing(spacing.NONE)
        icon_scroll = qt.resizable_scroll_area(
            self, framed=False, horizontal_policy=qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
        )
        icon_scroll.setFixedWidth(45)
        icons = qt.QWidget()
        icon_scroll.setWidget(icons)
        outer.addWidget(icon_scroll, 1)
        panel = self.document_overlay = qt.QFrame(self, qt.Qt.WindowType.Popup)
        panel.setObjectName('documentOverlay')
        panel.setAccessibleName('Document launchers and open documents')
        panel.installEventFilter(self)
        panel.setStyleSheet("""
            QFrame#documentOverlay { border: 1px solid palette(mid); border-radius: 10px; background: palette(window); }
            QFrame#documentOverlay QTreeWidget { border: none; background: palette(window); }
            QFrame#documentOverlay QTreeWidget::item,
            QFrame#documentOverlay QTreeWidget::item:hover,
            QFrame#documentOverlay QTreeWidget::item:selected { padding: 0px; margin: 0px; }
            QFrame#documentOverlay QToolButton { border: 1px solid palette(mid); border-radius: 6px; padding: 4px; }
            QFrame#documentOverlay QToolButton:hover { background: palette(midlight); }
            QFrame#documentOverlay QToolButton:focus { border: 1px solid palette(highlight); }
            QFrame#documentOverlay QToolButton:pressed { background: palette(highlight); color: palette(highlighted-text); }
            QFrame#documentOverlay QLabel#documentHeading { font-weight: bold; font-size: 14px; }
        """)
        panel.resize(420, 420)
        panel_layout = qt.QVBoxLayout(panel)
        panel_layout.setContentsMargins(*spacing.margins(spacing.GROUP))
        panel_layout.setSpacing(10)
        heading = qt.QHBoxLayout()
        title = qt.QLabel('Documents'); title.setObjectName('documentHeading')
        heading.addWidget(title, 1)
        close = qt.QToolButton(); close.setText('×'); close.setAccessibleName('Close document overlay')
        close.clicked.connect(panel.hide); heading.addWidget(close)
        panel_layout.addLayout(heading)
        self.document_tree = qt.QTreeWidget(panel)
        self.document_tree.setHeaderHidden(True)
        self.document_tree.setAccessibleName('Documents grouped by editor')
        self.document_tree.setIndentation(32)
        self.document_tree.setRootIsDecorated(False)
        self.document_tree.setItemsExpandable(False)
        self.document_tree.setExpandsOnDoubleClick(False)
        self.document_tree.setHorizontalScrollBarPolicy(qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.document_tree.itemClicked.connect(self._select_tree_document)
        panel_layout.addWidget(self.document_tree)
        self.launchers = {}
        self.editor_buttons = {}
        self.editor_new_buttons = {}
        self.editor_groups = {}
        layout = qt.QVBoxLayout(icons)
        layout.setContentsMargins(2, 10, 2, 10)
        layout.setSpacing(spacing.NORMAL)
        self.home_button = self._button('home', 'Home — landing page')
        self.home_button.setCheckable(False)
        self.home_button.clicked.connect(self._home)
        layout.addWidget(self.home_button)
        for key, title in [('browser', 'File Browser'), ('hub', 'Workspaces'),
                           ('actions', 'Workspace actions'), ('documents', 'Open documents')]:
            button = self._button(key, title)
            layout.addWidget(button)
            if key == 'actions':
                self.sync_destinations = qt.QVBoxLayout()
                self.sync_destinations.setContentsMargins(*spacing.NO_MARGINS)
                self.sync_destinations.setSpacing(spacing.NORMAL)
                layout.addLayout(self.sync_destinations)
            if key == 'documents':
                self.library_destinations = qt.QVBoxLayout()
                self.library_destinations.setContentsMargins(*spacing.NO_MARGINS)
                self.library_destinations.setSpacing(spacing.NORMAL)
                layout.addLayout(self.library_destinations)
                self.workspace_destinations = qt.QVBoxLayout()
                self.workspace_destinations.setContentsMargins(*spacing.NO_MARGINS)
                self.workspace_destinations.setSpacing(spacing.NORMAL)
                layout.addLayout(self.workspace_destinations)
        self.bulk_rename_button = self._button('rename', 'Bulk Rename')
        layout.addWidget(self.bulk_rename_button)
        self.bulk_rename_button.clicked.connect(self._open_bulk_rename)
        self.feature_destinations = qt.QVBoxLayout()
        self.feature_destinations.setContentsMargins(*spacing.NO_MARGINS)
        self.feature_destinations.setSpacing(spacing.NORMAL)
        layout.addLayout(self.feature_destinations)
        self.feature_buttons = set()
        # Retain the Misc/Tools menu and glyph for future nested destinations.
        # Remove them only when the user explicitly asks (see AGENTS.md).
        layout.addWidget(self._button('tools', 'Misc tools'))
        layout.addStretch()
        footer = qt.QVBoxLayout()
        footer.setContentsMargins(*spacing.margins(spacing.HAIRLINE, spacing.TIGHT))
        footer.setSpacing(spacing.TIGHT)
        footer.addWidget(self._button('debug', 'Debug'))
        footer.addWidget(self._button('settings', 'Settings'))
        outer.addLayout(footer)
        self.tools_menu = qt.QMenu(self)
        self.buttons['tools'].setMenu(self.tools_menu)
        self.buttons['tools'].setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        documents_button = self.buttons['documents']
        documents_button.clicked.connect(self._activate_documents)
        documents_button.setContextMenuPolicy(qt.Qt.ContextMenuPolicy.CustomContextMenu)
        documents_button.customContextMenuRequested.connect(self.show_document_overlay)
        documents_button.show()
        self.buttons['actions'].hide()
        self.buttons['debug'].hide()

    def paintEvent(self, event):
        # The rail draws the app's one region edge: a hairline beside every
        # page, so pages and panels never add their own left border.
        super().paintEvent(event)
        painter = qt.QPainter(self)
        painter.fillRect(self.width() - 1, 0, 1, self.height(), self.palette().color(qt.QPalette.ColorRole.Mid))
        painter.end()

    def _button(self, key, title, icon=None):
        button = ActivityButton(self) if key == 'actions' else _DestinationButton(self)
        button.setStyleSheet('QToolButton:checked { background: palette(midlight); } '
                             'QToolButton:focus { border: 2px solid palette(link); }')
        set_painted_icon(button, DestinationIcon, icon or key)
        button.setIconSize(qt.QSize(26, 26))
        # 34px buttons + 6px gaps keep destinations 40px apart (20% tighter).
        button.setFixedSize(42, 34)
        button.setCheckable(not key.startswith('editor:'))
        button.setAccessibleName(title)
        button.setToolTip(title)
        button.setText(title)
        button.setToolButtonStyle(qt.Qt.ToolButtonStyle.ToolButtonIconOnly)
        if key not in ('home', 'tools', 'documents', 'rename') and not key.startswith('editor:'):
            button.clicked.connect(lambda checked=False, name=key: self.selected.emit(self.pages.get(name)))
        self.buttons[key] = button
        return button

    def _home(self):
        self.document_overlay.hide()
        self.home_requested.emit()

    def refresh(self, tabs, core, *, catalog=None):
        self.pages = {}
        for key in self.feature_buttons:
            self.buttons[key].hide()
        self.tools_menu.clear()
        groups = {'library': self.library_destinations, 'sync': self.sync_destinations,
                  'workspace': self.workspace_destinations, 'feature': self.feature_destinations}
        ordered = {group: [] for group in ('sync', 'workspace', 'feature')}
        for entry in rail_entries(tabs, core, catalog, documents=self.documents, actions=self.actions):
            page, key = entry.page, entry.key
            if not key:
                action = self.tools_menu.addAction(entry.title)
                action.setData(page)
                action.setCheckable(True)
                action.setChecked(page is tabs.currentWidget())
                action.triggered.connect(lambda checked=False, target=page: self.selected.emit(target))
                continue
            self.pages[key] = page
            if entry.group:
                if key not in self.buttons:
                    button = self._button(key, entry.title, entry.icon)
                    groups[entry.group].addWidget(button)
                    self.feature_buttons.add(key)
                button = self.buttons[key]
                button.show()
                if entry.group in ordered:
                    ordered[entry.group].append((entry.order, entry.title, button))
        for group, entries in ordered.items():
            for position, (_, _, button) in enumerate(sorted(entries, key=lambda item: (item[0], item[1].casefold()))):
                groups[group].insertWidget(position, button)
        for key in ('browser', 'hub', 'debug', 'settings'):
            self.buttons[key].setVisible(key in self.pages)
        # The Bulk Rename feature's button follows its launch card.
        self.bulk_rename_button.setVisible(catalog is None or any(
            entry.key == 'bulk_rename' for entry in catalog.destinations))
        self.buttons['tools'].setVisible(bool(self.tools_menu.actions()))
        self.buttons['documents'].setVisible(True)
        self._refresh_editors(catalog)
        if self.actions is not None:
            self.pages['actions'] = self.actions
            button = self.buttons['actions']
            button.setVisible(bool(self.actions.count))
            button.unread = self.actions.unread_count
            button.setToolTip(f'Workspace actions ({self.actions.count}; {button.unread} unseen results)')
            button.setAccessibleName(button.toolTip())
            button.update()
        self.set_current(tabs.currentWidget())
        self.refresh_documents()

    def refresh_documents(self):
        detached = sum(record.detached and not record.closed for record in self.documents.records.values())
        self.buttons['documents'].setToolTip(
            f'Open documents ({self.documents.count}; {detached} detached)\nRight-click for document types and open tabs')
        if self.document_overlay.isVisible():
            if not hasattr(self, '_tree_timer'):
                self._tree_timer = qt.QTimer(self)
                self._tree_timer.setSingleShot(True)
                self._tree_timer.timeout.connect(self._populate_document_tree)
            self._tree_timer.start(0)

    def _activate_documents(self):
        self.document_overlay.hide()
        self.documents.activate()
        view = self.documents.workspace.active_view
        focus = view.focusWidget() if view is not None else None
        if focus is not None:
            focus.setFocus(qt.Qt.FocusReason.OtherFocusReason)

    def set_current(self, page):
        self.current_page = page
        is_tool = page is not None and page not in self.pages.values() and page is not self.documents
        for key, button in self.buttons.items():
            if key.startswith('editor:'):
                button.setChecked(False)
                continue
            if key == 'tools':
                checked = is_tool
            elif key == 'documents':
                checked = page is self.documents or self.document_overlay.isVisible()
            else:
                checked = page is not None and page is self.pages.get(key)
            button.setChecked(checked)
        for action in self.tools_menu.actions():
            action.setChecked(action.data() is page)

    def eventFilter(self, watched, event):
        if watched is self.document_overlay and event.type() in (qt.QEvent.Type.Show, qt.QEvent.Type.Hide):
            self.set_current(getattr(self, 'current_page', None))
        return super().eventFilter(watched, event)

    def _open_document(self, window, *, attach=False, tab=None):
        self.document_overlay.hide()
        if tab is not None:
            window.tabs.setCurrentWidget(tab)
        if attach:
            self.documents.attach(window)
        else:
            self.documents.present(window)

    def show_document_overlay(self):
        if self.document_overlay.isVisible():
            self.document_overlay.hide()
            return
        self._populate_document_tree()
        button = self.buttons['documents']
        point = button.mapToGlobal(qt.QPoint(button.width() + 8, 0))
        screen = button.screen().availableGeometry()
        overlay = self.document_overlay
        overlay.resize(min(420, screen.width()), min(420, screen.height()))
        point.setX(max(screen.left(), min(point.x(), screen.right() - overlay.width() + 1)))
        point.setY(max(screen.top(), min(point.y(), screen.bottom() - overlay.height() + 1)))
        overlay.move(point)
        overlay.show()
        self.document_tree.setFocus()

    def _refresh_editors(self, catalog=None):
        from .launch_catalog import document_launchers
        self.launchers = catalog.documents if catalog is not None else document_launchers()

    def _launch_editor(self, key, *, new=False):
        self.document_overlay.hide()
        from .launch_catalog import launch_document
        launch_document(self.launchers, key, self.documents, new=new)

    def _open_bulk_rename(self):
        from features.system_tools.subfeatures.bulk_rename.desktop.window import open_bulk_rename
        return open_bulk_rename(parent=self.window())

    def _populate_document_tree(self):
        self.document_tree.clear()
        self.editor_groups = {}
        self.editor_buttons = {}
        self.editor_new_buttons = {}
        for key, launcher in self.launchers.items():
            group = qt.QTreeWidgetItem(self.document_tree)
            group.setData(0, qt.Qt.ItemDataRole.AccessibleTextRole, launcher.name)
            group.setData(0, qt.Qt.ItemDataRole.UserRole, ('editor', key))
            group.setFlags(group.flags() & ~qt.Qt.ItemFlag.ItemIsSelectable)
            row = qt.QWidget(self.document_tree.viewport())
            row.setAutoFillBackground(True)
            row.setBackgroundRole(qt.QPalette.ColorRole.Window)
            layout = qt.QHBoxLayout(row)
            layout.setContentsMargins(*spacing.margins(spacing.TIGHT, spacing.RELAXED))
            layout.setSpacing(spacing.RELAXED)
            glyph = DestinationGlyph(); glyph.setFixedSize(24, 24)
            set_painted_icon(glyph, DestinationIcon, launcher.icon or key)
            layout.addWidget(glyph)
            label = qt.QLabel(launcher.name)
            label.setToolTip(launcher.name)
            layout.addWidget(label, 1)
            if launcher.new_document:
                new_button = qt.QToolButton(); new_button.setText('New')
                new_button.setFixedWidth(48)
                new_button.setAccessibleName('New '+launcher.name)
                new_button.setToolTip('Create a new document in '+launcher.name)
                new_button.clicked.connect(lambda checked=False, editor=key: self._launch_editor(editor, new=True))
                layout.addWidget(new_button)
                self.editor_new_buttons[key] = new_button
            else:
                layout.addSpacing(48)
            button = qt.QToolButton(); button.setText('Open…'); button.setFixedWidth(64)
            button.setAccessibleName('Open '+launcher.name)
            button.setToolTip('Open a document in '+launcher.name)
            button.clicked.connect(lambda checked=False, editor=key: self._launch_editor(editor))
            layout.addWidget(button)
            self.editor_buttons[key] = button
            row.ensurePolished()
            layout.activate()
            group.setSizeHint(0, row.sizeHint().expandedTo(row.minimumSizeHint()))
            self.document_tree.setItemWidget(group, 0, row)
            group.setExpanded(True)
            self.editor_groups[key] = group
        for window, label, tab, detached in getattr(self.documents, 'document_entries', lambda: [])():
            key = getattr(window, 'document_editor_id', 'other')
            if key not in self.editor_groups:
                self.editor_groups[key] = qt.QTreeWidgetItem(self.document_tree, [getattr(window, 'document_editor_name', 'Other documents')])
                self.editor_groups[key].setExpanded(True)
            item = qt.QTreeWidgetItem(self.editor_groups[key], [label + (' ↗' if detached else '')])
            item.setData(0, qt.Qt.ItemDataRole.UserRole, ('document', window, tab))
            item.setToolTip(0, label + (' — detached; click to reveal window' if detached else ''))
            if detached:
                back = qt.QToolButton(); back.setText('Bring back')
                back.clicked.connect(lambda checked=False, view=window, buffer=tab: self._open_document(view, tab=buffer, attach=True))
                row = qt.QWidget(); row.setAutoFillBackground(True); layout = qt.QHBoxLayout(row); layout.setContentsMargins(*spacing.NO_MARGINS)
                title = qt.QPushButton(label); title.setFlat(True)
                title.clicked.connect(lambda checked=False, view=window, buffer=tab: self._open_document(view, tab=buffer))
                layout.addWidget(title, 1); layout.addWidget(back)
                self.document_tree.setItemWidget(item, 0, row)

    def _select_tree_document(self, item, column):
        data = item.data(0, qt.Qt.ItemDataRole.UserRole)
        if not data:
            return
        if data[0] == 'document':
            self._open_document(data[1], tab=data[2])
