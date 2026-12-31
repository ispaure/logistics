"""Rendered landing geometry and pointer feedback under the application theme."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION

import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtTest import QTest
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance.typography import point_size
from commonUtils.ui.appearance.theme import SLATE_DARK, SLATE_LIGHT, theme_palette, theme_stylesheet
from feature_registry.contributions import DocumentLauncherContribution
from desktop.shell.landing import LandingPage, LaunchSurface


class LandingAppearanceTests(QtTestCase):
    def setUp(self):
        super().setUp()
        self.app = qt.QApplication.instance() or qt.QApplication([])
        palette, stylesheet = self.app.palette(), self.app.styleSheet()
        self.addCleanup(self.app.setPalette, palette)
        self.addCleanup(self.app.setStyleSheet, stylesheet)

    def page(self, colors):
        self.app.setPalette(theme_palette(colors))
        self.app.setStyleSheet(theme_stylesheet(colors))
        page = LandingPage()
        self.addCleanup(page.deleteLater)
        descriptions = (
            'Browse and organize files.',
            'Browse configured folders and services.',
            'Preview and rename files and folders.',
            'Inspect repository changes, stage files and manage commits.',
            'Work on code projects with editing, search and code analysis.',
            'Open this workspace.',
            'Chat with an existing LM server and keep conversations locally.',
            'Control rooms, brightness and color presets.',
            'Calculate flight distances, headings and aircraft performance.',
            'Open your configured websites and service shortcuts from one page.',
            'Manage versions and isolated user presets.',
        )
        page.set_tool_launchers([(str(i), 'Workspace ' + str(i), detail, 'git')
                                 for i, detail in enumerate(descriptions)])
        page.set_document_launchers({str(i): DocumentLauncherContribution(
            str(i), 'Text Editor', lambda: None, 'text', i, lambda: None,
            description='Read and edit documents in this format.') for i in range(6)})
        return page

    def show_pointer_page(self, page, width):
        # Global pointer targets must stay on screen after Qt applies display scaling.
        work_area = page.screen().availableGeometry().adjusted(20, 40, -20, -20)
        page.resize(min(width, work_area.width()), min(600, work_area.height()))
        page.move(work_area.topLeft())
        page.show()
        page.raise_()
        page.activateWindow()
        self.wait_until(page.windowHandle().isExposed, message='Home window was not exposed')

    def test_section_headers_align_and_share_the_large_font(self):
        page = self.page(SLATE_LIGHT)
        page.resize(1250, 800)
        page.show()
        self.app.processEvents()
        page._settle_layout()
        headings = {label.text(): label for label in page.findChildren(qt.QLabel, 'sectionTitle')}
        self.assertEqual(set(headings), {'Features', 'Favourites', 'Recent', 'Read & edit'})
        for label in headings.values():
            self.assertAlmostEqual(label.font().pointSizeF(), point_size(19.5), places=1)
            self.assertTrue(label.font().bold())
        self.assertEqual(headings['Features'].mapTo(page, qt.QPoint()).y(),
                         headings['Favourites'].mapTo(page, qt.QPoint()).y())

    def test_read_edit_shares_feature_column_and_chooser_stays_in_first_viewport(self):
        page = self.page(SLATE_LIGHT)
        page.resize(1250, 800)
        page.show()
        self.app.processEvents()
        page._settle_layout()
        self.assertTrue(page.document_section.isVisible())
        self.assertIs(page.document_section.parentWidget(), page.choices)
        self.assertEqual(page.document_grid.getItemPosition(1)[:2], (0, 1))
        self.assertGreaterEqual(page._document_columns, 2)
        opened = []
        page.chooser_requested.connect(lambda: opened.append(True))
        page.resize(850, 550)
        self.app.processEvents()
        self.assertFalse(page.open_chooser.visibleRegion().isEmpty())
        page.open_chooser.click()
        self.assertEqual(opened, [True])

    def test_launch_columns_use_two_to_one_width_and_saved_lists_stack_on_the_right(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        row = dict(title='Example.txt', source=dict(type='local', path='Example.txt'), opener={})
        store = SimpleNamespace(entries=lambda *args, **kwargs: [row], errors=[])
        self.enterContext(patch('desktop.documents.catalog.catalog', return_value=store))
        self.enterContext(patch('desktop.documents.catalog.unlocked_ciphers', return_value=[]))
        page = self.page(SLATE_LIGHT)
        page.resize(1250, 800)
        page.show()
        self.app.processEvents()
        page._settle_layout()
        self.assertNotIn('hub', page.buttons)
        self.assertLessEqual(abs(page.choices.width() - 2 * page.saved_files.width()), 2)
        self.assertEqual(page.saved_files.x() - page.choices.geometry().right() - 1, 48)
        self.assertEqual(page.tool_grid.getItemPosition(1)[:2], (0, 1))
        self.assertEqual(page.tool_grid.getItemPosition(2)[:2], (1, 0))
        favourites = page.favourites_layout.itemAt(0).widget()
        recent = page.recent_layout.itemAt(0).widget()
        self.assertLess(favourites.y(), recent.y())
        page.resize(650, 800)
        self.app.processEvents()
        page._settle_layout()
        self.assertGreater(page.saved_files.y(), page.choices.geometry().bottom())
        self.assertEqual(page.tool_grid.getItemPosition(1)[:2], (1, 0))

    def test_empty_home_reserves_header_clearance_and_keeps_chooser_visible(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        self.enterContext(patch('desktop.documents.catalog.catalog',
                                return_value=SimpleNamespace(entries=lambda *args, **kwargs: [], errors=[])))
        self.enterContext(patch('desktop.documents.catalog.unlocked_ciphers', return_value=[]))
        page = self.page(SLATE_LIGHT)
        surface = LaunchSurface()
        self.addCleanup(surface.deleteLater)
        layout = qt.QVBoxLayout(surface)
        layout.addWidget(page)
        font = page.font()
        font.setPointSize(font.pointSize() + 4)
        page.setFont(font)
        surface.show()
        for width in (640, 900, 1180):
            with self.subTest(width=width):
                surface.resize(width, 590)
                self.app.processEvents()
                page._settle_layout()
                self.assertTrue(page.saved_files.isHidden())
                self.assertEqual(page.choices.width(), page.content.width())
                self.assertFalse(page.open_chooser.visibleRegion().isEmpty())
                for button in page.findChildren(qt.QPushButton):
                    if button.visibleRegion().isEmpty():
                        continue
                    bounds = qt.QRect(button.mapTo(surface, qt.QPoint()), button.size())
                    self.assertFalse(bounds.intersects(surface.settings_button.geometry()))

    def test_long_saved_filenames_preserve_columns_and_reopen_the_full_entry(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        title = 'A very long favourite filename ' * 15 + '.md'
        row = dict(title=title, source=dict(type='local', path=title), opener={})
        store = SimpleNamespace(entries=lambda *args, **kwargs: [row], errors=[])
        with patch('desktop.documents.catalog.catalog', return_value=store), \
                patch('desktop.documents.catalog.unlocked_ciphers', return_value=[]), \
                patch('desktop.documents.catalog.reopen') as reopen:
            page = self.page(SLATE_LIGHT)
            page.resize(850, 550)
            page.show()
            self.app.processEvents()
            page._settle_layout()
            self.assertLessEqual(abs(page.choices.width() - 2 * page.saved_files.width()), 2)
            for layout in (page.favourites_layout, page.recent_layout):
                container = layout.itemAt(1).widget()
                button = container.findChild(qt.QPushButton)
                self.assertLessEqual(button.width(), page.saved_files.width())
                self.assertEqual(button.toolTip(), title)
                self.assertEqual(button.accessibleName(), title)
                self.assertIn("…", button.text())
                button.click()
                reopen.assert_called_with(row, page)
            page.resize(650, 550)
            self.app.processEvents()
            page._settle_layout()
            self.assertEqual(page.saved_files.width(), page.content.width())

    def test_location_and_title_updates_never_restore_cleared_history(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from desktop.documents.workspace import DocumentPane
        from desktop.documents.catalog import catalog, remember
        from desktop.settings.reader_history import ReaderHistoryPanel
        from desktop.browser.location_context import location_catalog
        with TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / 'Schedule.txt'
            path.write_text('Morning')
            self.enterContext(patch('desktop.documents.catalog.cache_directory', return_value=root))
            self.enterContext(patch('commonUtils.filesystem.storage.cache_directory', return_value=root))
            self.enterContext(patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes))
            window = qt.QMainWindow()
            window.setWindowFilePath(str(path))
            pane = DocumentPane(window)
            self.addCleanup(pane.deleteLater)
            pane.document_ready()
            remember(window, favourite=True)
            page = self.page(SLATE_LIGHT)
            page.show()
            self.app.processEvents()
            panel = ReaderHistoryPanel()
            self.addCleanup(panel.deleteLater)
            panel.clear(False)
            panel.clear_favourites()
            self.app.processEvents()
            self.assertEqual(catalog(recent=True).entries('recent'), [])
            location_catalog().changed.emit()
            window.setWindowTitle('Schedule *')
            pane.refresh_title()
            pane.document_ready()
            self.assertEqual(catalog(recent=True).entries('recent'), [])
            self.assertFalse(any(button.isVisible() and button.text() == path.name
                                 for button in page.saved_files.findChildren(qt.QPushButton)))
            window.setWindowFilePath(str(root / 'Saved As.txt'))
            pane.document_ready()
            pane.document_ready()
            self.assertEqual([item['title'] for item in catalog(recent=True).entries('recent')], ['Saved As.txt'])

    def test_saved_rows_use_right_click_without_adding_favourites_or_dragging(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from services.documents.catalog import DocumentCatalog
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            liked, plain = root / 'Liked.md', root / 'Plain.md'
            for path in (liked, plain):
                path.write_text('# ' + path.stem)
            stores = {False: DocumentCatalog(root / 'state'), True: DocumentCatalog(root / 'state', recent=True)}
            notes = dict(editor='notes', root=str(root))
            for path in (plain, liked):
                stores[True].remember(dict(type='local', path=str(path)), path.name, notes)
            stores[False].remember(dict(type='local', path=str(liked)), liked.name, notes, favourite=True)
            with patch('desktop.documents.catalog.catalog', side_effect=lambda recent=False: stores[recent]), \
                    patch('desktop.documents.catalog.unlocked_ciphers', return_value=[]), \
                    patch('desktop.documents.catalog.reopen') as reopen:
                page = self.page(SLATE_LIGHT)
                page.resize(1250, 800)
                page.show()
                self.app.processEvents()

                def menu_for(layout, title):
                    button = next(widget for widget in page.saved_files.findChildren(qt.QPushButton)
                                  if widget.text() == title and layout.indexOf(widget.parentWidget()) >= 0)
                    self.assertEqual(button.contextMenuPolicy(), qt.Qt.ContextMenuPolicy.CustomContextMenu)
                    self.assertFalse([tool for tool in button.parentWidget().findChildren(qt.QToolButton)
                                      if tool.text() in ('…', '⋯')])
                    button.customContextMenuRequested.emit(qt.QPoint(2, 2))
                    menu = button.row_menu
                    self.addCleanup(lambda: menu.close() if __import__('shiboken6').isValid(menu) else None)
                    return {action.text(): action for action in menu.actions() if not action.isSeparator()}

                self.assertEqual(set(menu_for(page.recent_layout, plain.name)), {'Open'})
                self.assertEqual(set(menu_for(page.recent_layout, liked.name)), {'Open', 'Remove from Favourites'})
                actions = menu_for(page.favourites_layout, liked.name)
                self.assertEqual(set(actions), {'Open', 'Remove from Favourites'})
                actions['Open'].trigger()
                self.assertEqual(reopen.call_args.args[0]['opener'], notes)
                actions['Remove from Favourites'].trigger()
                self.assertEqual(stores[False].entries(), [])

    def test_reader_and_image_glyphs_differ_from_the_settings_fallback(self):
        from desktop.shell.sidebar import DestinationIcon
        def render(key):
            return DestinationIcon(key).pixmap(qt.QSize(24, 24), qt.QIcon.Mode.Normal, qt.QIcon.State.Off).toImage()
        reader, image, settings = map(render, ('book', 'image', 'settings'))
        self.assertNotEqual(reader, settings)
        self.assertNotEqual(image, settings)
        self.assertNotEqual(reader, image)

    def test_duplicate_protected_names_never_show_private_folders(self):
        from desktop.documents.catalog import _row_labels
        rows = [dict(title='Résumé.md', source=dict(type=kind, path='secret/Résumé.md', remote='Team',
                                                  config='/private/config', package='/private/package'))
                for kind in ('remote', 'crypt')]
        self.assertEqual(list(_row_labels(rows)), ['Résumé.md · Team (1)', 'Résumé.md · Team (2)'])

    def test_hidden_saved_list_drops_locked_rows_without_waiting_for_show(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from desktop.documents.catalog import signals
        row = dict(title='Private.md', source=dict(type='remote', path='Private.md', remote='Team'), opener={})
        rows = [row]
        store = SimpleNamespace(entries=lambda *args, **kwargs: list(rows), errors=[])
        with patch('desktop.documents.catalog.catalog', return_value=store), \
                patch('desktop.documents.catalog.unlocked_ciphers', return_value=[]):
            page = self.page(SLATE_LIGHT)
            page.show()
            self.app.processEvents()
            page.hide()
            rows.clear()
            signals.lists_changed.emit()
            self.app.processEvents()
            self.assertEqual(page.favourites_layout.itemAt(1).widget().findChild(qt.QPushButton).text(), row['title'])
            page._catalog_locked()
            for layout in (page.favourites_layout, page.recent_layout):
                self.assertIsInstance(layout.itemAt(1).widget(), qt.QLabel)
            self.assertTrue(all(not model.items for model in page._saved_models.values()))

    def test_saved_labels_accessible_and_bounded_with_literal_ampersands(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        rows = [dict(title='R&D.md', source=dict(type='local', path=f'/{i}/team/R&D.md'), opener={})
                for i in range(100)]
        store = SimpleNamespace(entries=lambda *args, **kwargs: rows, errors=[])
        with patch('desktop.documents.catalog.catalog', return_value=store), patch('desktop.documents.catalog.reopen') as reopen:
            page = self.page(SLATE_DARK)
            page.resize(850, 550)
            page.show()
            self.app.processEvents()
            self.assertFalse(page.open_chooser.visibleRegion().isEmpty())
            self.assertEqual(page.favourites_layout.count(), 7)
            first = page.favourites_layout.itemAt(1).widget().findChild(qt.QPushButton)
            second = page.favourites_layout.itemAt(2).widget().findChild(qt.QPushButton)
            self.assertNotEqual(first.accessibleName(), second.accessibleName())
            self.assertIn('R&D.md', first.accessibleName())
            self.assertIn('R&&D.md', first.text())
            self.assertTrue(first.shortcut().isEmpty())
            first.click()
            reopen.assert_called_once_with(rows[0], page)
            second.setFocus()
            self.assertIs(page.focusWidget(), second)
            page.refresh_saved_lists()
            self.assertIs(page.favourites_layout.itemAt(2).widget().findChild(qt.QPushButton), second)
            rows[0] = dict(rows[0], updated=1)
            page.refresh_saved_lists()
            self.app.processEvents()
            self.assertIs(page.focusWidget(), page.favourites_layout.itemAt(2).widget().findChild(qt.QPushButton))
            toggle = page.favourites_layout.itemAt(6).widget()
            toggle.setFocus()
            QTest.keyClick(toggle, qt.Qt.Key.Key_Space)
            self.app.processEvents()
            self.assertEqual(len(page._saved_models[False].items), 15)
            revealed = page.favourites_layout.itemAt(6).widget().findChild(qt.QPushButton)
            self.assertIs(page.focusWidget(), revealed)
            self.assertFalse(revealed.visibleRegion().isEmpty())
            fifth = page.favourites_layout.itemAt(5).widget().findChild(qt.QToolButton)
            fifth.setFocus()
            QTest.keyClick(fifth, qt.Qt.Key.Key_Tab)
            self.assertIs(page.focusWidget(), revealed)
            for i in range(4):
                page._saved_buttons[False]['toggle:False'].click()
                self.app.processEvents()
            self.assertEqual(len(page._saved_models[False].items), 55)
            self.assertIs(page.favourites_layout.itemAt(6).widget().findChild(qt.QPushButton), revealed)
            del rows[35]
            page.refresh_saved_lists()
            self.assertNotIn('R&D.md · 35/team', [button.accessibleName() for button in page._saved_buttons[False].values()])
            page._saved_buttons[False]['collapse:False'].click()
            self.assertEqual(len(page._saved_models[False].items), 5)
            with patch.object(store, 'entries', side_effect=ValueError('unreadable')):
                page.refresh_saved_lists()
                self.assertEqual(page.favourites_layout.itemAt(2).widget().text(), 'Retry')
            page.favourites_layout.itemAt(2).widget().click()
            self.assertEqual(page.favourites_layout.count(), 7)

    def test_first_paint_preserves_positions_across_scrollbar_column_breakpoint(self):
        for colors in (SLATE_LIGHT, SLATE_DARK):
            for width, height in ((920, 800), (1250, 800), (850, 550)):
                with self.subTest(theme=colors.window, width=width, height=height):
                    page = self.page(colors)
                    self.assertEqual(page.scroll.verticalScrollBarPolicy(), qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
                    self.assertEqual(page.scroll.horizontalScrollBarPolicy(), qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                    page.resize(width, height)
                    widgets = [page.content, *page.content.findChildren(qt.QWidget)]
                    def geometry():
                        return [(w.mapTo(page, qt.QPoint()), w.size(), w.font().toString()) for w in widgets]
                    first = []
                    class Observer(qt.QObject):
                        def eventFilter(self, watched, event):
                            if event.type() == qt.QEvent.Type.Paint and not first:
                                first.extend(geometry())
                            return False
                    observer = Observer(page)
                    page._tool_cards[0].installEventFilter(observer)
                    page.show()
                    self.wait_until(lambda: bool(first))
                    for _ in range(20):
                        self.app.processEvents()
                    self.assertEqual(first, geometry())
                    page.hide()

    def test_hover_tints_both_card_types_without_moving_content(self):
        for colors in (SLATE_LIGHT, SLATE_DARK):
            with self.subTest(theme=colors.window):
                page = self.page(colors)
                self.show_pointer_page(page, 1100)
                for card in (page._tool_cards[0], page._document_cards[0]):
                    page.scroll.ensureWidgetVisible(card)
                    self.app.processEvents()
                    handle = page.windowHandle()
                    clear = page.scroll.viewport().mapTo(page, qt.QPoint(1, 1))
                    QTest.mouseMove(handle, clear)
                    self.wait_until(lambda: card.grab().toImage().pixelColor(10, 10) == qt.QColor(colors.surface),
                                    message='Card did not clear its initial hover')
                    before = card.grab().toImage()
                    geometry = card.geometry()
                    label = card.findChild(qt.QLabel, 'launchTitle')
                    QTest.mouseMove(handle, label.mapTo(page, label.rect().center()))
                    self.wait_until(lambda: card.grab().toImage().pixelColor(10, 10) == qt.QColor(colors.hover),
                                    message='Card did not highlight under the pointer')
                    hovered = card.grab().toImage()
                    self.assertNotEqual(before.pixelColor(10, 10), hovered.pixelColor(10, 10))
                    self.assertEqual(hovered.pixelColor(10, 10), qt.QColor(colors.hover))
                    self.assertEqual(card.geometry(), geometry)
                    QTest.mouseMove(handle, clear)
                    self.wait_until(lambda: card.grab().toImage().pixelColor(10, 10) == before.pixelColor(10, 10),
                                    message='Card did not clear its hover when the pointer left')
                page.hide()

    def test_missing_native_entry_recovers_home_card_hover(self):
        from commonUtils.ui.pyside.pointer_entry import PointerEntryRecovery
        page = self.page(SLATE_LIGHT)
        self.show_pointer_page(page, 750)
        helper = PointerEntryRecovery(self.app)
        self.addCleanup(helper.deleteLater)
        self.addCleanup(self.app.removeEventFilter, helper)
        for card in (page._tool_cards[0], page._document_cards[0]):
            page.scroll.ensureWidgetVisible(card)
            self.app.processEvents()
            handle = page.windowHandle()
            self.app.sendEvent(handle, qt.QEvent(qt.QEvent.Type.Leave))
            label = card.findChild(qt.QLabel, 'launchTitle')
            position = label.mapToGlobal(label.rect().center())
            self.assertTrue(helper.eligible(page))
            target = self.app.widgetAt(position)
            self.assertIsNotNone(target, f'Home pointer target at {position} was outside the visible window')
            self.assertIs(target.window(), page)
            self.app.sendEvent(handle, qt.QMouseEvent(
                qt.QEvent.Type.MouseMove, qt.QPointF(page.mapFromGlobal(position)),
                qt.QPointF(position), qt.Qt.MouseButton.NoButton,
                qt.Qt.MouseButton.NoButton, qt.Qt.KeyboardModifier.NoModifier))
            self.assertTrue(card.underMouse())
            self.assertEqual(card.grab().toImage().pixelColor(10, 10), qt.QColor(SLATE_LIGHT.hover))

    def test_delayed_font_and_width_changes_never_paint_overlapping_rows(self):
        for colors in (SLATE_LIGHT, SLATE_DARK):
            with self.subTest(theme=colors.window):
                page = self.page(colors)
                host = qt.QMainWindow()
                self.addCleanup(host.deleteLater)
                stack = qt.QStackedWidget()
                stack.addWidget(page)
                host.setCentralWidget(stack)
                host.resize(1250, 800)
                host.show()
                for _ in range(10):
                    self.app.processEvents()
                frames = []
                bad_gaps = []
                def geometry():
                    return (page.content.geometry().getRect(),
                            tuple(c.geometry().getRect() for c in page._tool_cards + page._document_cards))
                class Observer(qt.QObject):
                    def eventFilter(self, watched, event):
                        if event.type() == qt.QEvent.Type.Paint:
                            frames.append(geometry())
                            for cards, columns in ((page._tool_cards, page._tool_columns),
                                                   (page._document_cards, page._document_columns)):
                                for i, card in enumerate(cards[:-columns]):
                                    below = cards[i + columns]
                                    gap = below.y() - card.y() - card.height()
                                    if gap < 16:
                                        bad_gaps.append((card.geometry().getRect(), below.geometry().getRect(), gap))
                        return False
                observer = Observer(page)
                page._tool_cards[0].installEventFilter(observer)
                for width, size in ((1250, 14), (920, 18), (650, 24), (420, 10), (1250, 10)):
                    with self.subTest(width=width, font=size):
                        frames.clear()
                        host.resize(width, 800)
                        font = qt.QFont(page.font())
                        font.setPointSizeF(point_size(size))
                        for card in page._tool_cards + page._document_cards:
                            for label in card.findChildren(qt.QLabel):
                                label.setFont(font)
                        self.wait_until(lambda: bool(frames))
                        for _ in range(12):
                            self.app.processEvents()
                        self.assertEqual(bad_gaps, [])
                        self.assertEqual(frames[0], geometry())
                        self.assertFalse(page._card_timer.isActive(), 'Layout must settle without an idle timer loop')
                host.hide()
