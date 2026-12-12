"""Desktop Notes Library playlist navigation and queue editing."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath

from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.icons import set_painted_icon
from commonUtils.ui.readers.reader_chrome import ReaderIcon


ENTRY_ROLE = qt.Qt.ItemDataRole.UserRole + 1
ACTIONS_WIDTH = 28


def actions_rect(rect):
    """The trailing "…" control painted on an entry row."""
    return qt.QRect(rect.right() - ACTIONS_WIDTH - 1, rect.top() + 4, ACTIONS_WIDTH, max(0, rect.height() - 8))


class PlaylistRows(qt.QListWidget):
    """Entries are painted by one delegate; no widget is created per row."""
    reorder = qt.Signal(object, int)
    actions_requested = qt.Signal(object, qt.QPoint)
    drop_slot = None

    def __init__(self):
        super().__init__()
        self.hover_row = -1
        self.viewport().setMouseTracking(True)
        self.drop_indicator = qt.QWidget(self.viewport())
        self.drop_indicator.setAttribute(qt.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.drop_indicator.setAutoFillBackground(True)
        self.drop_indicator.setBackgroundRole(qt.QPalette.ColorRole.Window)
        self.drop_indicator.hide()

    def slot_at(self, point):
        item = self.itemAt(point)
        return self.count() if item is None else self.row(item) + int(
            point.y() >= self.visualItemRect(item).center().y())

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)
        slot = self.slot_at(event.position().toPoint())
        source = self.currentRow()
        self.drop_slot = slot if event.source() is self and slot - int(slot > source) != source else None
        self.viewport().update()

    def dragLeaveEvent(self, event):
        self.drop_slot = None
        self.viewport().update()
        super().dragLeaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.drop_slot is not None and self.count():
            slot = self.drop_slot
            rect = self.visualItemRect(self.item(min(slot, self.count() - 1)))
            y = rect.top() if slot < self.count() else rect.bottom()
            palette = self.palette()
            palette.setColor(qt.QPalette.ColorRole.Window, palette.color(qt.QPalette.ColorRole.Text))
            self.drop_indicator.setPalette(palette)
            self.drop_indicator.setGeometry(2, max(0, y - 1), self.viewport().width() - 4, 2)
            self.drop_indicator.show()
            self.drop_indicator.raise_()
        else:
            self.drop_indicator.hide()

    def entry_button_at(self, point):
        """The entry item whose "…" control is under ``point``, if any."""
        item = self.itemAt(point)
        if item is not None and item.data(ENTRY_ROLE) and actions_rect(self.visualItemRect(item)).contains(point):
            return item
        return None

    def open_actions(self, item, point=None):
        self.setCurrentItem(item)
        rect = actions_rect(self.visualItemRect(item))
        anchor = point if point is not None else rect.bottomLeft()
        self.actions_requested.emit(item.data(qt.Qt.ItemDataRole.UserRole), self.viewport().mapToGlobal(anchor))

    def mousePressEvent(self, event):
        item = self.entry_button_at(event.position().toPoint())
        if item is not None and event.button() == qt.Qt.MouseButton.LeftButton:
            # Like the former row button: open the menu, never the note.
            event.accept()
            self.open_actions(item)
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.entry_button_at(event.position().toPoint()) is not None:
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseMoveEvent(self, event):
        item = self.entry_button_at(event.position().toPoint())
        row = self.row(item) if item is not None else -1
        if row != self.hover_row:
            for changed in {row, self.hover_row} - {-1}:
                if self.item(changed) is not None:
                    self.viewport().update(self.visualItemRect(self.item(changed)))
            self.hover_row = row
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        if self.hover_row >= 0 and self.item(self.hover_row) is not None:
            self.viewport().update(self.visualItemRect(self.item(self.hover_row)))
        self.hover_row = -1
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        # Menu key or Shift+F10 opens the current entry's actions on every
        # platform, including keyboards without a Menu key.
        item = self.currentItem()
        menu_key = event.key() == qt.Qt.Key.Key_Menu or (
            event.key() == qt.Qt.Key.Key_F10 and event.modifiers() & qt.Qt.KeyboardModifier.ShiftModifier)
        if menu_key and item is not None and item.data(ENTRY_ROLE):
            event.accept()
            self.open_actions(item)
            return
        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        # Right-click, or the Menu key / Shift+F10 for keyboard users.
        keyboard = event.reason() == qt.QContextMenuEvent.Reason.Keyboard
        item = self.currentItem() if keyboard else self.itemAt(event.pos())
        if item is None or not item.data(ENTRY_ROLE):
            return super().contextMenuEvent(event)
        event.accept()
        self.open_actions(item, None if keyboard else event.pos())

    def dropEvent(self, event):
        event.ignore()
        self.drop_slot = None
        self.viewport().update()
        if event.source() is not self or self.currentItem() is None:
            return
        source = self.currentRow()
        point = event.position().toPoint()
        slot = self.slot_at(point)
        target = slot - (slot > source)
        if source != target:
            self.reorder.emit(self.currentItem().data(qt.Qt.ItemDataRole.UserRole), target)
            event.acceptProposedAction()


class PlaylistRowDelegate(qt.QStyledItemDelegate):
    """Paint an entry's name and its trailing "…" control.

    Saved-playlist rows use the standard item painting.
    """

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if index.data(ENTRY_ROLE):
            size.setHeight(max(36, size.height()))
        return size

    def paint(self, painter, option, index):
        if not index.data(ENTRY_ROLE):
            super().paint(painter, qt.QStyleOptionViewItem(option), index)
            return
        view = self.parent()
        opt = qt.QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        style = view.style() if view is not None else qt.QApplication.style()
        style.drawPrimitive(qt.QStyle.PrimitiveElement.PE_PanelItemViewItem, opt, painter, view)
        selected = bool(opt.state & qt.QStyle.StateFlag.State_Selected)
        group = (qt.QPalette.ColorGroup.Active if opt.state & qt.QStyle.StateFlag.State_Active
                 else qt.QPalette.ColorGroup.Inactive)
        role = qt.QPalette.ColorRole.HighlightedText if selected else qt.QPalette.ColorRole.Text
        color = opt.palette.color(group, role)
        button = actions_rect(opt.rect)
        text_rect = qt.QRect(opt.rect.left() + 6, opt.rect.top(), max(0, button.left() - opt.rect.left() - 10),
                             opt.rect.height())
        painter.save()
        painter.setFont(opt.font)
        painter.setPen(color)
        text = opt.fontMetrics.elidedText(opt.text, qt.Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, int(qt.Qt.AlignmentFlag.AlignLeft | qt.Qt.AlignmentFlag.AlignVCenter), text)
        painter.restore()
        painter.save()
        painter.setRenderHint(qt.QPainter.RenderHint.Antialiasing)
        if getattr(view, 'hover_row', -1) == index.row():
            # The same quiet hover wash as an auto-raised tool button.
            wash = qt.QColor(color)
            wash.setAlphaF(.16)
            painter.setPen(qt.Qt.PenStyle.NoPen)
            painter.setBrush(wash)
            painter.drawRoundedRect(qt.QRectF(button), 5, 5)
        painter.setFont(opt.font)
        painter.setPen(color)
        painter.drawText(button, int(qt.Qt.AlignmentFlag.AlignCenter), '…')
        painter.restore()


class PlaylistPanel(qt.QWidget):
    catalog_changed = qt.Signal()

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.catalog = self.speech = None
        self.playlist = self.selected = None
        self.unsubscribe = lambda: None
        self.header = qt.QLabel()
        self.header.setWordWrap(True)
        self.notice = qt.QLabel('Open a library to manage playlists.')
        self.notice.setWordWrap(True)
        for label in (self.header, self.notice):
            label.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.rows = PlaylistRows()
        self.rows.setItemDelegate(PlaylistRowDelegate(self.rows))
        self.rows.setDropIndicatorShown(False)
        self.rows.actions_requested.connect(self.show_entry_actions)
        self.rows.setAccessibleName('Saved playlists')
        self.rows.itemClicked.connect(self.activate)
        self.rows.itemActivated.connect(self.activate)
        self.rows.currentItemChanged.connect(self.select)
        self.rows.reorder.connect(self.move)
        self.catalog_changed.connect(self.refresh, qt.Qt.ConnectionType.QueuedConnection)
        self.list_actions = qt.QWidget()
        list_layout = qt.QHBoxLayout(self.list_actions)
        list_layout.setContentsMargins(0, 0, 0, 0)
        self.new_button = self.button('edit', 'New playlist…', self.create, list_layout)
        list_layout.addStretch()
        self.detail_actions = qt.QWidget()
        detail = qt.QHBoxLayout(self.detail_actions)
        detail.setContentsMargins(0, 0, 0, 0)
        self.button('previous', 'All playlists', self.back, detail)
        detail.addStretch()
        self.play_button = self.button('speaker', 'Read aloud playlist', self.play, detail)
        self.more_button = self.button(None, 'Playlist actions', None, detail)
        self.more_button.setText('…')
        menu = qt.QMenu(self.more_button)
        menu.addAction('Rename playlist…', self.rename)
        menu.addSeparator()
        menu.addAction('Delete playlist…', self.delete)
        self.more_button.setMenu(menu)
        self.more_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        layout = qt.QVBoxLayout(self)
        layout.addWidget(self.list_actions)
        layout.addWidget(self.detail_actions)
        layout.addWidget(self.header)
        layout.addWidget(self.notice)
        layout.addWidget(self.rows, 1)
        self.detail_actions.hide()
        self.new_button.setEnabled(False)

    @staticmethod
    def button(icon, label, handler, layout):
        button = qt.QToolButton()
        button.setAutoRaise(True)
        button.setStyleSheet('QToolButton::menu-indicator { image: none; width: 0px; }')
        if icon:
            set_painted_icon(button, ReaderIcon, icon)
        button.setAccessibleName(label)
        button.setToolTip(label)
        if handler:
            button.clicked.connect(handler)
        layout.addWidget(button)
        return button

    def connect_library(self):
        from commonUtils.filesystem.storage import cache_directory
        from ..playlists import PlaylistStore
        from .playlist_speech import PlaylistSpeech

        self.catalog = PlaylistStore(cache_directory(create=False)).for_library(self.owner.library)
        self.unsubscribe = self.catalog.subscribe(self.catalog_changed.emit)
        self.speech = PlaylistSpeech(self.owner, self.catalog, self.refresh_state)
        if self.owner.panel_tabs.currentWidget() is self:
            self.refresh()

    def usable(self):
        return self.catalog is not None and not self.owner.locked and not self.owner.closing

    def close_library(self):
        self.unsubscribe()
        self.unsubscribe = lambda: None
        self.playlist = self.selected = None
        if self.speech is not None:
            self.speech.close()
        self.speech = self.catalog = None
        self.rows.clear()
        self.header.clear()
        self.notice.clear()

    def read(self):
        if self.usable():
            try:
                return self.catalog.list()
            except (OSError, ValueError):
                self.notice.setText('Playlists could not be opened. Unlock the library or try again.')
                self.notice.show()
        return None

    def refresh(self):
        records = self.read()
        if records is None:
            self.playlist = self.selected = None
            self.rows.clear()
            self.header.clear()
            self.list_actions.show()
            self.detail_actions.hide()
            self.new_button.setEnabled(False)
            return
        identity = self.playlist.id if self.playlist else None
        self.playlist = next((record for record in records if record.id == identity), None)
        playlist = self.playlist
        self.header.setText(playlist.name if playlist else '')
        self.header.setVisible(playlist is not None)
        self.list_actions.setVisible(playlist is None)
        self.detail_actions.setVisible(playlist is not None)
        self.new_button.setEnabled(True)
        self.rows.setAccessibleName('Playlist entries' if playlist else 'Saved playlists')
        self.rows.setDragDropMode(qt.QAbstractItemView.DragDropMode.InternalMove if playlist
                                  else qt.QAbstractItemView.DragDropMode.NoDragDrop)
        self.rows.setDefaultDropAction(qt.Qt.DropAction.MoveAction)
        with qt.QSignalBlocker(self.rows):
            self.rows.drop_slot = None
            self.rows.hover_row = -1
            self.rows.clear()
            for record in playlist.entries if playlist else records:
                item = qt.QListWidgetItem(self.rows)
                item.setData(qt.Qt.ItemDataRole.UserRole, record.id)
                if playlist:
                    item.setFlags(item.flags() | qt.Qt.ItemFlag.ItemIsDragEnabled)
                    item.setData(ENTRY_ROLE, True)
                    item.setToolTip(record.path)
                    item.setData(qt.Qt.ItemDataRole.AccessibleDescriptionRole,
                                 'Press the Menu key or right-click for entry actions.')
                else:
                    item.setText(record.name + (' · This session' if record.session_only else ''))
                if record.id == self.selected:
                    self.rows.setCurrentItem(item)
            if playlist and self.rows.currentRow() < 0:
                for row, entry in enumerate(playlist.entries):
                    if entry.id == playlist.active_id:
                        self.rows.setCurrentRow(row)
                        break
        self.select(self.rows.currentItem())
        if playlist is None:
            self.notice.setText('' if records else 'Create a playlist to arrange notes for read-aloud.')
        self.notice.setVisible(bool(self.notice.text()))
        self.refresh_state()

    def refresh_state(self):
        playlist, speech = self.playlist, self.speech
        if playlist is None or not self.usable():
            return
        for row, entry in enumerate(playlist.entries):
            parts = [PurePosixPath(entry.path).name]
            if entry.id in speech.unavailable:
                parts.append('Missing or inaccessible')
            item = self.rows.item(row)
            if item is not None and item.text() != ' · '.join(parts):
                item.setText(' · '.join(parts))
        detail = '' if playlist.entries else 'Use a note’s or folder note’s actions to add it to this playlist.'
        if playlist.session_only:
            detail += ' This playlist lasts for the current session.'
        if self.notice.text() != detail:
            self.notice.setText(detail)
        self.notice.setVisible(bool(detail))

    def select(self, item, previous=None):
        self.selected = item.data(qt.Qt.ItemDataRole.UserRole) if item is not None else None
        self.play_button.setEnabled(self.playlist is not None and self.rows.count() > 0)

    def entry_actions(self, identity):
        """A menu of actions for one entry, built when it is requested."""
        menu = qt.QMenu(self)
        menu.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.entry_menu(identity, menu)
        return menu

    def show_entry_actions(self, identity, position):
        menu = self.entry_actions(identity)
        if menu.actions():
            menu.popup(position)
        else:
            menu.close()

    def entry_menu(self, identity, menu):
        menu.clear()
        if not self.usable() or self.playlist is None:
            return
        index = next((i for i, entry in enumerate(self.playlist.entries) if entry.id == identity), None)
        if index is None:
            return
        self.rows.setCurrentRow(index)
        menu.addAction('Move up', lambda: self.move_selected(-1)).setEnabled(index > 0)
        menu.addAction('Move down', lambda: self.move_selected(1)).setEnabled(index < self.rows.count() - 1)
        menu.addAction('Repair reference…', self.repair)
        menu.addAction('Remove entry', self.remove)

    def activate(self, item):
        if not self.usable():
            return
        identity = item.data(qt.Qt.ItemDataRole.UserRole)
        if self.playlist is None:
            self.open_playlist(identity)
        else:
            entry = next((entry for entry in self.playlist.entries if entry.id == identity), None)
            if entry is not None:
                self.owner.open_note(entry.path)

    def open_playlist(self, identity):
        records = self.read()
        self.playlist = next((record for record in records or () if record.id == identity), None)
        self.selected = None
        self.refresh()

    def back(self):
        self.playlist = self.selected = None
        self.refresh()

    def change(self, method, *args):
        if not self.usable():
            return None
        try:
            return getattr(self.catalog, method)(*args)
        except (OSError, ValueError):
            self.notice.setText('Could not update the playlist. Check the selection and library access.')
            self.notice.show()
            return None

    def create(self):
        if not self.usable():
            return
        name, accepted = qt.QInputDialog.getText(self, 'New playlist', 'Name')
        if accepted:
            playlist = self.change('create', name)
            if playlist:
                self.open_playlist(playlist.id)

    def rename(self):
        if not self.usable() or self.playlist is None:
            return
        playlist = self.playlist
        name, accepted = qt.QInputDialog.getText(self, 'Rename playlist', 'Name', text=playlist.name)
        if accepted:
            self.change('rename', playlist.id, name)

    def delete(self):
        if not self.usable() or self.playlist is None:
            return
        playlist = self.playlist
        choice = qt.QMessageBox.question(self, 'Delete playlist?',
            'Delete this playlist and its saved position? The source notes will be kept.',
            qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.Cancel,
            qt.QMessageBox.StandardButton.Cancel)
        if choice == qt.QMessageBox.StandardButton.Yes:
            self.change('delete', playlist.id)

    def repair(self):
        if not self.usable() or self.playlist is None:
            return
        from commonUtils.ui.resources.picker import choose_resource

        identity, entry = self.playlist.id, self.selected
        if entry is None:
            return
        provider = self.owner.library.provider
        choice = choose_resource(
            [('Current library', lambda: (provider, provider.acquire() if hasattr(provider, 'acquire') else lambda: None))],
            parent=self, extensions=('.md', '.markdown'), directory=self.owner.library.root)
        if choice:
            try:
                self.change('replace', identity, entry, choice.path)
            finally:
                choice.close()

    def add_note(self, path):
        records = self.read()
        if records is None:
            return
        if not records:
            name, accepted = qt.QInputDialog.getText(self, 'New playlist', 'Name')
            record = self.change('create', name) if accepted else None
        else:
            names = [f'{index + 1}. {record.name}' for index, record in enumerate(records)]
            name, accepted = qt.QInputDialog.getItem(self, 'Add to playlist',
                PurePosixPath(path).name, names, editable=False)
            record = records[names.index(name)] if accepted else None
        if record and self.change('add', record.id, path):
            self.owner.panel_tabs.setCurrentWidget(self)
            self.open_playlist(record.id)

    def remove(self):
        if self.selected is not None:
            self.change('remove', self.playlist.id, self.selected)

    def move(self, entry, index):
        if self.playlist is not None:
            self.change('move', self.playlist.id, entry, index)

    def move_selected(self, distance):
        index = self.rows.currentRow() + distance
        if self.selected is not None and 0 <= index < self.rows.count():
            self.move(self.selected, index)

    def play(self):
        if self.usable() and self.playlist is not None:
            self.speech.play(self.playlist.id, anchor=self.play_button)
