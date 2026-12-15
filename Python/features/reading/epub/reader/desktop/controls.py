"""Compact EPUB controls and discoverable reading panels, independent of loading."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.appearance.typography import point_size
from commonUtils.ui import pyside as qt
from commonUtils.ui.settings.forms import settings_form
from ui_toolkit.qt.menus.reader_menus import ReaderCommandMenus
from commonUtils.ui.readers.reader_chrome import ReaderLabel, ReaderFullscreen, reader_button, READER_MARGINS, READER_SPACING, reading_spin
from features.reading.epub.reader.themes import THEMES
from features.reading.epub.reader.desktop.text_view import BookText
from commonUtils.ui.readers.read_aloud import reader_text
from ....speech.desktop.read_aloud import BookReadAloud


def tool(page, action, name, icon=None):
    return reader_button(page, name, action=action, icon=icon)


def speech_widget(page):
    second = page.spread.second
    return second if second.isVisible() and second.textCursor().hasSelection() else page.text


def build_controls(page):
    layout = qt.QVBoxLayout(page)
    layout.setContentsMargins(*READER_MARGINS)
    layout.setSpacing(READER_SPACING)
    _build_reader_menus(page, layout)
    header = _build_reader_header(page, layout)
    _build_reading_appearance(page)
    page.splitter = qt.QSplitter()
    page.splitter.setChildrenCollapsible(False)
    _build_reading_sidebar(page)
    _build_reading_area(page, header)
    page.splitter.setStretchFactor(1, 1)
    page.splitter.setSizes([240, 900])
    # Contents/Bookmarks opens as wide as its tab row (as the Notes Library
    # side panel does) and keeps any width the person drags.
    from ui_toolkit.qt.pane_widths import fit_side
    page.sidebar_width = fit_side(
        page.splitter, 0,
        lambda: max(page.sidebar.minimumSizeHint().width(), page.sidebar.tabBar().sizeHint().width()),
        'books.sidebar')
    layout.addWidget(page.splitter, 1)
    _build_reading_footer(page, layout)


def _build_reader_menus(page, layout):
    from functools import partial
    from services.documents.keymap import qt_keys

    keys = partial(qt_keys, 'features.reading.epub.reader')
    bar = page._external_menu_bar
    if bar is None:
        bar = qt.QMenuBar(page)
        bar.setNativeMenuBar(False)  # Embedded tabs must not replace Logistics's menus.
        layout.setMenuBar(bar)
    page.menus = ReaderCommandMenus(page, bar, keys=keys, open_file=page.choose_book, open_path=page.open_book,
                                    edit_metadata=page.edit_metadata, close=page.close_reader,
                                    fullscreen=page.toggle_fullscreen, find=page.show_find,
                                    open_label='Open EPUB…', suffixes=('.epub',))
    page.fullscreen = ReaderFullscreen(page, page.menus.fullscreen_action)
    page.sidebar_action = page.menus.action('View', 'Show sidebar', page.toggle_sidebar, keys('sidebar'), checkable=True)
    page.sidebar_action.setChecked(True)
    page.appearance_action = page.menus.action('View', 'Reading appearance', page.show_appearance)
    page.previous_action = page.menus.action('Navigate', 'Previous chapter', lambda: page.go_chapter(page._current - 1), keys('previous-chapter'))
    page.next_action = page.menus.action('Navigate', 'Next chapter', lambda: page.go_chapter(page._current + 1), keys('next-chapter'))
    page.previous_page_action = page.menus.action('Navigate', 'Previous page', lambda: page.turn_page(-1))
    page.next_page_action = page.menus.action('Navigate', 'Next page', lambda: page.turn_page(1))
    page.go_page_action = page.menus.action('Navigate', 'Go to page…', page.go_to_page, keys('go-page'))
    page.add_bookmark_action = page.menus.action('Navigate', 'Add bookmark…', page.add_bookmark, keys('add-bookmark'))
    page.menus.action('Navigate', 'Show bookmarks', page.show_bookmarks)


def _build_reader_header(page, layout):
    header = qt.QHBoxLayout()
    page.workspace_controls = header
    header.setSpacing(READER_SPACING)
    page.open_button = tool(page, page.menus.open_action, 'Open EPUB')
    page.open_button.hide()  # Retain the legacy handle; File > Open owns this action.
    page.previous = tool(page, page.previous_page_action, 'Previous page', 'previous')
    page.next = tool(page, page.next_page_action, 'Next page', 'next')
    page.title = ReaderLabel('EPUB reader', page)
    page.title.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
    page.title.setSizePolicy(qt.QSizePolicy.Policy.Ignored, qt.QSizePolicy.Policy.Preferred)
    page.title.hide()
    header.addStretch(1)
    header.addWidget(tool(page, page.sidebar_action, 'Show or hide contents and bookmarks', 'sidebar'))
    page.appearance_button = tool(page, page.appearance_action, 'Reading appearance', 'appearance')
    header.addWidget(page.appearance_button)
    page.fullscreen_button = tool(page, page.menus.fullscreen_action, 'Full screen', 'fullscreen')
    header.addWidget(page.fullscreen_button)
    layout.addLayout(header)
    # Retain the previous handle for callers without keeping another visible row.
    page.metadata_button = tool(page, page.menus.metadata_action, 'Edit metadata')
    page.metadata_button.hide()
    return header


def _build_reading_appearance(page):
    page.appearance = qt.QDialog(page, qt.Qt.WindowType.Popup)
    page.appearance.setWindowTitle('Reading appearance')
    form = settings_form(page.appearance)
    form.setContentsMargins(16, 16, 16, 16)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(12)
    page.font_family = qt.QFontComboBox()
    page.font_family.setCurrentFont(page.reading_font())
    page.font_family.currentFontChanged.connect(lambda font: page._save_appearance('font_family', font.family()))
    page.font_family.setAccessibleName('Reading font')
    page.font_family.setMinimumHeight(32)
    form.addRow('Font', page.font_family)
    page.font_size = reading_spin(page.appearance, minimum=7, maximum=24,
        value=page._settings['font_size'], label='Reading font size', suffix=' pt', changed=lambda value: page._save_appearance('font_size', value))
    form.addRow('Text size', page.font_size)
    page.spacing = reading_spin(page.appearance, minimum=100, maximum=220,
        value=page._settings['line_spacing'], label='Line spacing', suffix='%', step=25, changed=lambda value: page._save_appearance('line_spacing', value))
    form.addRow('Line spacing', page.spacing)
    page.reading_width = reading_spin(page.appearance, minimum=480, maximum=1400,
        value=page._settings['reading_width'], label='Maximum reading width', suffix=' px', changed=lambda value: page._save_appearance('reading_width', value))
    form.addRow('Reading width', page.reading_width)
    page.theme = qt.QComboBox()
    for name in THEMES:
        page.theme.addItem(name.title(), name)
    page.theme.setCurrentIndex(page.theme.findData(page._settings['theme']))
    page.theme.currentIndexChanged.connect(lambda index: page._save_appearance('theme', page.theme.itemData(index)))
    page.theme.setAccessibleName('Reading theme')
    page.theme.setMinimumHeight(32)
    form.addRow('Theme', page.theme)


def _build_reading_sidebar(page):
    page.sidebar = qt.QTabWidget()
    page.sidebar.setMinimumWidth(170)
    page.sidebar.setMaximumWidth(420)
    from commonUtils.ui.outline import OutlineTree, OutlineList
    page.chapters = OutlineTree()
    page.chapters.setHeaderHidden(True)
    page.chapters.setAccessibleName('Book table of contents')
    page.chapters.itemClicked.connect(page._chapter_selected)
    page.chapters.itemActivated.connect(page._chapter_selected)
    page.sidebar.addTab(page.chapters, 'Contents')
    bookmarks_panel = qt.QWidget()
    bookmarks_layout = qt.QVBoxLayout(bookmarks_panel)
    bookmarks_layout.setContentsMargins(8, 8, 8, 8)
    bookmarks_layout.setSpacing(8)
    page.bookmark_list = OutlineList()
    page.bookmark_list.setAccessibleName('Bookmarked places')
    page.bookmark_list.itemActivated.connect(lambda item: page.open_bookmark(page.bookmark_list.row(item)))
    page.bookmark_list.itemClicked.connect(lambda item: page.open_bookmark(page.bookmark_list.row(item)))
    bookmarks_layout.addWidget(page.bookmark_list, 1)
    bookmark_buttons = qt.QHBoxLayout()
    page.bookmark_button = qt.QPushButton('Add…')
    page.bookmark_button.clicked.connect(page.add_bookmark)
    page.remove_bookmark = qt.QPushButton('Remove')
    page.remove_bookmark.clicked.connect(page.delete_bookmark)
    bookmark_buttons.addWidget(page.bookmark_button)
    bookmark_buttons.addWidget(page.remove_bookmark)
    bookmarks_layout.addLayout(bookmark_buttons)
    page.bookmarks = qt.QComboBox(page)  # Compatibility handle; list is the visible control.
    page.bookmarks.hide()
    page.bookmarks.activated.connect(page.open_bookmark)
    page.sidebar.addTab(bookmarks_panel, 'Bookmarks')
    page.splitter.addWidget(page.sidebar)


def _build_reading_area(page, header):
    page.reading_area = qt.QWidget()
    reading_layout = qt.QHBoxLayout(page.reading_area)
    reading_layout.setContentsMargins(0, 0, 0, 0)
    page.text = BookText()
    page.speech = BookReadAloud(page, lambda: reader_text(speech_widget(page), start=page.text.location()),
                            scope='the book from this page', text_widget=lambda: speech_widget(page),
                            start_provider=page.text.location,
                            on_finished=lambda: page.speech.advance(),
                            language_provider=lambda: next(iter(page.book.values('language')), '') if page.book else '')
    page.speech.positionChanged.connect(page.follow_speech)
    page.menus.adopt('View', page.speech.action)
    page.speech.anchor = reader_button(page, 'Read aloud', action=page.speech.action, icon='speaker')
    header.addWidget(page.speech.anchor)
    page.text.textChanged.connect(page.speech.stop)
    page.text.setMaximumWidth(page.reading_width.value())
    page.text.anchorClicked.connect(page._link_clicked)
    page.text.verticalScrollBar().valueChanged.connect(page._position_changed)
    page.text.pageTurn.connect(page.turn_page)
    page.text.paginationChanged.connect(page._position_changed)
    reading_layout.addWidget(page.text, 1)
    from features.reading.epub.reader.desktop.spread import BookSpread
    page.spread = BookSpread(page, reading_layout)
    page.empty_panel = qt.QWidget()
    empty = qt.QVBoxLayout(page.empty_panel)
    empty.setContentsMargins(32, 32, 32, 32)
    empty.setSpacing(16)
    empty.addStretch()
    heading = qt.QLabel('EPUB reader')
    heading.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
    font = heading.font()
    font.setPointSizeF(max(point_size(13.5), font.pointSizeF() * 1.6))
    font.setBold(True)
    heading.setFont(font)
    empty.addWidget(heading)
    hint = qt.QLabel('Open a book, choose a chapter, and turn pages with the arrow keys.\n'
                     'Adjust the font and theme with Reading appearance.')
    hint.setAlignment(qt.Qt.AlignmentFlag.AlignCenter)
    hint.setWordWrap(True)
    hint.setForegroundRole(qt.QPalette.ColorRole.PlaceholderText)
    empty.addWidget(hint)
    page.empty_open = qt.QPushButton('Open EPUB…')
    page.empty_open.clicked.connect(page.choose_book)
    empty.addWidget(page.empty_open, 0, qt.Qt.AlignmentFlag.AlignHCenter)
    empty.addStretch()
    reading_layout.addWidget(page.empty_panel, 1)
    page.text.hide()
    page.splitter.addWidget(page.reading_area)


def _build_reading_footer(page, layout):
    page.find_panel = qt.QWidget()
    search = qt.QHBoxLayout(page.find_panel)
    search.setContentsMargins(0, 0, 0, 0)
    page.query = qt.QLineEdit()
    page.query.setPlaceholderText('Find in this chapter…')
    page.query.setClearButtonEnabled(True)
    page.query.returnPressed.connect(page.find_next)
    search.addWidget(page.query, 1)
    find = qt.QPushButton('Find next')
    find.clicked.connect(page.find_next)
    search.addWidget(find)
    dismiss = reader_button(page, 'Close search', icon='close')
    dismiss.clicked.connect(page.hide_find)
    search.addWidget(dismiss)
    escape = qt.QShortcut(qt.QKeySequence('Esc'), page)
    escape.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
    escape.activated.connect(page.dismiss_overlay)
    layout.addWidget(page.find_panel)
    page.find_panel.hide()
    footer = qt.QHBoxLayout()
    footer.setSpacing(READER_SPACING)
    footer.addWidget(page.previous)
    footer.addWidget(page.next)
    from commonUtils.ui.appearance.status_line import StatusLine
    page.status = StatusLine('Open an EPUB to start reading.')
    footer.addWidget(page.status, 1)
    page.progress_label = qt.QLabel()
    page.progress_label.setAccessibleName('Reading progress')
    page.progress_label.setAlignment(qt.Qt.AlignmentFlag.AlignRight | qt.Qt.AlignmentFlag.AlignVCenter)
    footer.addWidget(page.progress_label)
    layout.addLayout(footer)
    from features.reading.epub.reader.desktop.progress import BookProgress
    page.book_progress = BookProgress(page)
    page.book_progress.requested.connect(page.seek_book)
    layout.addWidget(page.book_progress)
