"""Notes Library start view: open a folder or continue a recent library."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import time
from pathlib import Path
from commonUtils.ui import pyside as qt

RECENT_LIMIT = 5

STYLE = '''
QWidget#notesLanding { background: palette(window); }
QLabel#notesLandingTitle { font-weight: 600; }
QLabel#notesLandingGlyph { background: palette(accent); border-radius: 18px; }
QLabel#notesLandingLead, QLabel#notesLandingHint, QLabel#notesRecentDetail,
QLabel#notesRecentWhen { color: palette(placeholder-text); }
QLabel#notesRecentHeading { color: palette(placeholder-text); font-weight: 600; }
QPushButton#notesOpenLibrary { background: palette(highlight); color: palette(highlighted-text);
    border: none; border-radius: 8px; padding: 8px 20px; font-weight: 600; }
QPushButton#notesOpenLibrary:hover { background: palette(link); }
QPushButton#notesOpenLibrary:disabled { background: palette(midlight); color: palette(placeholder-text); }
QPushButton#notesNewLibrary { border-radius: 8px; padding: 8px 20px; }
QPushButton#notesRecentRow { background: palette(base); border: 1px solid palette(mid); border-radius: 8px;
    text-align: left; padding: 0px; }
QPushButton#notesRecentRow:hover { background: palette(midlight); border-color: palette(highlight); }
QPushButton#notesRecentRow:focus { border: 2px solid palette(highlight); }
'''


def relative_time(nanoseconds, now=None):
    seconds = max(0, (now or time.time()) - nanoseconds / 1e9)
    for limit, size, unit in ((60, 1, None), (3600, 60, 'minute'), (86400, 3600, 'hour'),
                              (86400 * 7, 86400, 'day'), (86400 * 30, 86400 * 7, 'week')):
        if seconds < limit:
            if unit is None:
                return 'Just now'
            count = int(seconds // size)
            return f'{count} {unit}{"" if count == 1 else "s"} ago'
    return time.strftime('%b %d, %Y', time.localtime(nanoseconds / 1e9))


def recent_libraries(limit=RECENT_LIMIT):
    """Most recent note per library from the Recent catalog, newest first.

    Encrypted catalogs contribute only while their session is unlocked. Local
    libraries whose folder no longer exists are left out.
    """
    from desktop.document_catalog import catalog, unlocked_ciphers
    try:
        rows = catalog(recent=True).entries('recent', ciphers=unlocked_ciphers(), strict=False)
    except (OSError, ValueError, PermissionError):
        return []
    libraries, seen = [], set()
    for row in rows:
        opener = row.get('opener') or {}
        root = opener.get('root')
        if opener.get('editor') != 'notes' or root is None:
            continue
        local = row['source'].get('type') == 'local'
        key = (row['source'].get('type'), root)
        if key in seen or (local and not Path(root).is_dir()):
            continue
        seen.add(key)
        libraries.append(row)
        if len(libraries) >= limit:
            break
    return libraries


def library_name(row):
    """The label a recent library row shows: its folder, or its remote for encrypted copies."""
    root = row['opener']['root']
    if row['source'].get('type') == 'local':
        return Path(root).name
    return row['source'].get('remote') or Path(root).name or 'Library'


class RecentLibraryRow(qt.QPushButton):
    """One recent library; activating it reopens the library at its last note."""

    def __init__(self, row, parent=None):
        super().__init__(parent)
        self.row = row
        self.setObjectName('notesRecentRow')
        self.setCursor(qt.Qt.CursorShape.PointingHandCursor)
        local = row['source'].get('type') == 'local'
        root = row['opener']['root']
        name = library_name(row)
        layout = qt.QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 10)
        layout.setSpacing(12)
        icon = qt.QLabel()
        icon.setAttribute(qt.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        from desktop.pages.workspace_icons import folder_icon
        icon.setPixmap(folder_icon(self, None if local else 'unlocked').pixmap(28, 28))
        layout.addWidget(icon)
        text = qt.QVBoxLayout()
        text.setSpacing(2)
        title = qt.QLabel(name)
        title.setObjectName('notesLandingTitle')
        detail = qt.QLabel(f'Last note: {row["title"]}')
        detail.setObjectName('notesRecentDetail')
        for label in (title, detail):
            label.setTextFormat(qt.Qt.TextFormat.PlainText)
            label.setAttribute(qt.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            text.addWidget(label)
        layout.addLayout(text, 1)
        when = qt.QLabel(relative_time(row.get('updated', 0)))
        when.setObjectName('notesRecentWhen')
        when.setAttribute(qt.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(when)
        location = root if local else f'{row["source"].get("remote", "Encrypted copy")} · {root}'
        self.setToolTip(f'{location}\nReopens {row["title"]}')
        self.setAccessibleName(f'Open {name}')
        self.setAccessibleDescription(f'Last note {row["title"]}, {when.text()}')
        self.setMinimumHeight(60)


class NotesLibraryLanding(qt.QWidget):
    """Calm start view: what the Library does, one primary action, then recents."""

    def __init__(self, open_folder, open_recent, open_path=None, parent=None, *, new_library=None):
        super().__init__(parent)
        self.setObjectName('notesLanding')
        self.setAttribute(qt.Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self.open_recent = open_recent
        self.open_path = open_path
        self.setAcceptDrops(open_path is not None)
        outer = qt.QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 24)
        outer.addStretch(2)
        column = qt.QWidget()
        column.setMaximumWidth(520)
        body = qt.QVBoxLayout(column)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)

        glyph = qt.QLabel()
        glyph.setObjectName('notesLandingGlyph')
        from desktop.sidebar import DestinationIcon
        glyph.setPixmap(qt.QIcon(DestinationIcon('notes_library')).pixmap(qt.QSize(36, 36)))
        glyph.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        glyph.setFixedSize(72, 72)
        body.addWidget(glyph, alignment=qt.Qt.AlignmentFlag.AlignHCenter)
        body.addSpacing(16)
        title = qt.QLabel('Notes Library')
        title.setObjectName('notesLandingTitle')
        font = title.font()
        font.setPointSizeF(font.pointSizeF() * 1.6)
        title.setFont(font)
        title.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        body.addWidget(title)
        body.addSpacing(6)
        lead = qt.QLabel('Read, link and edit the Markdown notes in a folder.')
        lead.setObjectName('notesLandingLead')
        lead.setWordWrap(True)
        lead.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        body.addWidget(lead)
        body.addSpacing(22)

        self.open_button = qt.QPushButton('Open Folder…')
        self.open_button.setObjectName('notesOpenLibrary')
        self.open_button.setCursor(qt.Qt.CursorShape.PointingHandCursor)
        self.open_button.setDefault(True)
        self.open_button.setToolTip('Choose a local folder or an unlocked LocalCrypt copy (Ctrl+O)')
        self.open_button.clicked.connect(open_folder)
        shortcut = qt.QShortcut(qt.QKeySequence(qt.QKeySequence.StandardKey.Open), self)
        shortcut.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(lambda: self.open_button.click() if self.open_button.isEnabled() else None)
        buttons = qt.QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch()
        buttons.addWidget(self.open_button)
        self.new_button = None
        if new_library is not None:
            self.new_button = qt.QPushButton('New Library…')
            self.new_button.setObjectName('notesNewLibrary')
            self.new_button.setCursor(qt.Qt.CursorShape.PointingHandCursor)
            self.new_button.setToolTip('Create a folder for a new library, marked so Logistics on desktop '
                                       'and mobile recognizes it')
            self.new_button.clicked.connect(new_library)
            buttons.addWidget(self.new_button)
        buttons.addStretch()
        body.addLayout(buttons)
        body.addSpacing(10)
        self.hint = qt.QLabel('Local folders and unlocked LocalCrypt copies. You can also drop a folder here.'
                              if open_path is not None else 'Local folders and unlocked LocalCrypt copies.')
        self.hint.setObjectName('notesLandingHint')
        self.hint.setWordWrap(True)
        self.hint.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.hint)

        self.recent_section = qt.QWidget()
        recent = qt.QVBoxLayout(self.recent_section)
        recent.setContentsMargins(0, 32, 0, 0)
        recent.setSpacing(8)
        heading = qt.QLabel('RECENT LIBRARIES')
        heading.setObjectName('notesRecentHeading')
        recent.addWidget(heading)
        self.recent_rows = qt.QVBoxLayout()
        self.recent_rows.setSpacing(8)
        recent.addLayout(self.recent_rows)
        body.addWidget(self.recent_section)

        row = qt.QHBoxLayout()
        row.addStretch()
        row.addWidget(column, 100)
        row.addStretch()
        outer.addLayout(row)
        outer.addStretch(3)
        self.refresh_recent()

    def set_enabled(self, enabled):
        self.open_button.setEnabled(enabled)
        if self.new_button is not None:
            self.new_button.setEnabled(enabled)
        self.recent_section.setEnabled(enabled)
        self.setAcceptDrops(enabled and self.open_path is not None)
        self.hint.setText('Turn on Notes Library in Settings › Features to open a library.' if not enabled else
                          'Local folders and unlocked LocalCrypt copies. You can also drop a folder here.'
                          if self.open_path is not None else 'Local folders and unlocked LocalCrypt copies.')

    def refresh_recent(self):
        while self.recent_rows.count():
            item = self.recent_rows.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        rows = recent_libraries()
        for data in rows:
            button = RecentLibraryRow(data, self)
            button.clicked.connect(lambda checked=False, data=data: self.open_recent(data))
            self.recent_rows.addWidget(button)
        self.recent_section.setVisible(bool(rows))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_recent()

    @staticmethod
    def _dropped_folder(event):
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        return path if path.is_dir() else None

    def dragEnterEvent(self, event):
        if self._dropped_folder(event) is not None:
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = self._dropped_folder(event)
        if path is not None and self.open_path is not None:
            event.acceptProposedAction()
            # Open after the drop completes; a modal loader must not run inside drag handling.
            qt.QTimer.singleShot(0, self, lambda: self.open_path(path))
