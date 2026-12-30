"""Real desktop Notes Library documents: lazy providers, navigation and revocation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from pathlib import Path
from unittest.mock import patch
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from commonUtils.runtime.resources.local import LocalFiles
from features.notes_library.browser.desktop.window import NotesLibraryWindow
from features.notes_library.desktop.folder_actions import actions
from services.folders.managed_folders import FolderEntry
from services.folders.managed_folders import LocalFolder


class RemoteFiles(LocalFiles):
    private = remote_storage = True
    def __init__(self, root):
        super().__init__(root);self.calls=[];self.closed=False
    def list(self, path='', **kw):
        self.calls.append(path);return super().list(path, **kw)
    def _check_active(self):
        if self.closed:raise ValueError('Credentials revoked')
    def acquire(self):return self.close
    def close(self):self.closed=True


class PrivateFiles(RemoteFiles):
    remote_storage = False


class NotesLibraryDesktopTests(QtTestCase):
    def run(self, result=None):
        # A failed Save/assertion must not become an unattended dialog in cleanup.
        # Keep these guards around QtTestCase.run, which owns all widget cleanup.
        if self._testMethodName not in (
                'test_saved_note_refreshes_content_matches_and_visible_connections',
                'test_held_note_publication_keeps_pending_until_real_save_and_refresh_complete'):
            return super().run(result)
        from contextlib import ExitStack
        import faulthandler
        import sys
        def unexpected(name):
            def fail(*args, **kwargs):
                raise AssertionError('Unexpected native dialog in saved-note refresh test: ' + name)
            return fail
        with ExitStack() as scope:
            for owner, name in ((qt.QMessageBox, 'warning'), (qt.QMessageBox, 'question'),
                                (qt.QMessageBox, 'critical'), (qt.QFileDialog, 'getSaveFileName')):
                scope.enter_context(patch.object(owner, name, side_effect=unexpected(name)))
            # Diagnostic only: never terminates the test or changes its deadline.
            faulthandler.dump_traceback_later(15, repeat=True, file=sys.stderr)
            try:
                return super().run(result)
            finally:
                faulthandler.cancel_dump_traceback_later()

    def test_side_panel_opens_as_wide_as_its_tab_row(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Vault').mkdir()
            from ui_toolkit.qt.pane_widths import pane_width_store
            store = pane_width_store()
            store.save('notes_library.side', None)
            self.addCleanup(lambda: pane_width_store().save('notes_library.side', None))
            window = NotesLibraryWindow(lambda: LocalFiles(root), 'Vault', root='Vault')
            window.resize(1400, 900)
            window.show()
            self.addCleanup(lambda: window.close() if __import__('shiboken6').isValid(window) else None)
            self.wait_until(lambda: not window.progress.busy)
            # The tab row, or the tab widget's own minimum where its frame is
            # wider (Linux styles).
            row = max(window.panel_tabs.tabBar().sizeHint().width(), window.panel_tabs.minimumSizeHint().width())
            self.wait_until(lambda: window.split.sizes()[0] == row,
                            message=lambda: f'side panel {window.split.sizes()[0]} px, expected {row} px')
            self.assertLessEqual(window.calendar_panel.minimumSizeHint().width(), row,
                                 'The calendar never widens the side panel past its tabs')
            window.resize(2200, 1200)
            self.wait_until(lambda: window.split.sizes()[0] == row and window.split.sizes()[1] > 1500)
            # A width chosen by dragging the divider is kept when the window grows.
            sizes = window.split.sizes()
            window.split.setSizes([row + 150, sizes[1] - 150, sizes[2]])
            window.split.splitterMoved.emit(row + 150, 1)
            window.resize(2400, 1300)
            self.wait_until(lambda: window.split.sizes()[1] > 1700)
            self.assertEqual(window.split.sizes()[0], row + 150)
            # Saved as pixels, not as a share of the window, for the next window.
            self.wait_until(lambda: store.load('notes_library.side') == row + 150)

    def test_move_dialog_browses_library_folders_and_rename_keeps_parent(self):
        from commonUtils.ui.resources.picker import ResourcePicker
        from time import monotonic
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Vault/Destination').mkdir(parents=True)
            (root / 'Vault/Home.md').write_text('# Home')
            window = NotesLibraryWindow(lambda: LocalFiles(root), 'Vault', root='Vault')
            window.show()
            self.addCleanup(lambda: window.close() if __import__('shiboken6').isValid(window) else None)
            self.wait_until(lambda: not window.progress.busy)
            with patch.object(qt.QInputDialog, 'getText', return_value=('Renamed.md', True)) as prompt:
                window.rename_path('Vault/Home.md')
            self.assertEqual(prompt.call_args.kwargs['text'], 'Home.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertTrue((root / 'Vault/Renamed.md').exists())
            def choose(locations, **options):
                dialog = ResourcePicker(locations, **options)
                deadline = monotonic() + 5
                navigated = False
                def tick():
                    nonlocal navigated
                    if monotonic() > deadline:
                        dialog.reject()
                        return
                    if dialog.browser and not dialog.browser.busy and not dialog.operation.busy:
                        if not navigated:
                            navigated = True
                            dialog.browser.navigate(dialog.provider.root / 'Destination')
                        else:
                            dialog.choose()
                            return
                    qt.QTimer.singleShot(10, tick)
                qt.QTimer.singleShot(10, tick)
                dialog.exec()
                self.assertIsNotNone(dialog.choice, dialog.notice.text())
                dialog.deleteLater()
                return dialog.choice
            with patch('commonUtils.ui.resources.picker.choose_resource', side_effect=choose):
                window.move_path('Vault/Renamed.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual((root / 'Vault/Destination/Renamed.md').read_text(), '# Home')
            self.assertFalse((root / 'Vault/Renamed.md').exists())

    def test_nested_images_and_videos_use_navigation_resolution_and_reject_ambiguity(self):
        from features.notes_library.core.library import NotesLibrary
        from commonUtils.tests.formats.test_gif_headers import GIF
        from commonUtils.ui.native.markdown_preview import markdown_body
        with self.temporary_directory() as directory:
            root = Path(directory)
            folder = root / 'Archive/Katia Hair VFX Exploration'
            folder.mkdir(parents=True)
            (folder / 'photo.gif').write_bytes(GIF)
            (folder / 'clip.mp4').write_bytes(b'video fixture')
            library = NotesLibrary(LocalFiles(root))
            self.addCleanup(library.close)
            image = 'Katia%20Hair%20VFX%20Exploration/photo.gif'
            video = 'Katia%20Hair%20VFX%20Exploration/clip.mp4'
            load = library.image_source('Home.md')
            self.assertEqual(library.link('Home.md', image)[0], 'Archive/Katia Hair VFX Exploration/photo.gif')
            self.assertEqual(load(image), ('image/gif', GIF))
            self.assertIn('<img', markdown_body(r'![Photo]\(' + image + ')', image_source=load))
            self.assertEqual(load(video)[0], 'video/mp4')
            owner = library._media['Home.md']
            self.assertEqual(list(owner.videos), [library.link('Home.md', video)[0]])
            # A conventional attachment folder must not silently win over an
            # ambiguous library link, for either raster or video embeds.
            (root / 'Attachments').mkdir()
            (root / 'Attachments/photo.gif').write_bytes(GIF)
            (root / 'Attachments/clip.mp4').write_bytes(b'video fixture')
            for target in ('photo.gif', 'clip.mp4'):
                with self.subTest(target=target):
                    with self.assertRaisesRegex(ValueError, 'Several'):
                        library.link('Home.md', target)
                    html = markdown_body('![Media](' + target + ')', image_source=load)
                    self.assertIn('Several', html)
                    self.assertNotIn('<img', html)
                    self.assertNotIn('<video', html)

    def test_desktop_failed_image_keeps_source_and_readable_placeholder(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            source = '# Missing image\n\n![Photo](missing.png)\n'
            (root / 'Home.md').write_text(source)
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            storage = window.viewer.storage
            self.assertIn('not found', storage.resources.errors[(root / 'missing.png').resolve()])
            image = storage.load_resource(qt.QTextDocument.ResourceType.ImageResource,
                                          qt.QUrl.fromLocalFile(str(root / 'missing.png')))
            self.assertFalse(image.isNull())
            window.viewer.set_editing(True)
            self.assertEqual(window.viewer.markdown_text(), source)
            window.close()

    def test_prepared_images_preserve_url_key_with_literal_filename_fallback(self):
        from commonUtils.tests.formats.test_gif_headers import GIF
        from services.documents.markdown import prepare_markdown
        with self.temporary_directory() as directory:
            root = Path(directory).resolve()
            page = root / 'Home.md'
            literal, decoded = root / 'Two%20Words.gif', root / 'Two Words.gif'
            literal.write_bytes(GIF + b'literal')
            data = b'![Photo](Two%20Words.gif)'
            _, resources = prepare_markdown(LocalFiles(root), page, data=data)
            self.assertEqual(resources[decoded], GIF + b'literal')
            decoded.write_bytes(GIF + b'decoded')
            _, resources = prepare_markdown(LocalFiles(root), page, data=data)
            self.assertEqual(resources[decoded], GIF + b'decoded')

    def test_viewer_preserves_encoded_target_for_literal_link_fallback(self):
        with self.temporary_directory() as directory:
            root = Path(directory).resolve() / 'base%20folder'
            root.mkdir()
            (root / '.obsidian').mkdir()
            (root / 'Home.md').write_text('# Home')
            (root / 'Two%20Words.md').write_text('# Literal')
            window = NotesLibraryWindow(lambda: LocalFiles(root), 'Encoded links')
            from shiboken6 import isValid
            self.addCleanup(lambda: window.close() if isValid(window) else None)
            window.show()
            self.wait_until(lambda: not window.progress.busy)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.follow_link('Two%20Words.md#literal')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Two%20Words.md')
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.follow_link(qt.QUrl.fromLocalFile(str(root / 'Two Words.md')))
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Two%20Words.md')
            with patch.object(window, 'open_note') as opened:
                window.viewer.follow_link('Two%2520Words.md#literal')
                opened.assert_not_called()
                outside = qt.QUrl.fromLocalFile(str(root / 'Two Words.md'))
                outside.setHost('another-host')
                window.viewer.follow_link(outside)
                opened.assert_not_called()
            (root / 'Two Words.md').write_text('# Decoded')
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.follow_link('Two%20Words.md#decoded')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Two Words.md')

    def test_embedded_notebook_progress_uses_outer_footer_and_retires_on_navigation(self):
        from threading import Event
        from shiboken6 import isValid
        from features.notebooks.documents.notebook import Notebook
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / '.obsidian').mkdir()
            (root / 'Home.md').write_text('# Home')
            (root / 'Drawing.rmdoc').write_bytes(Notebook.new('Drawing').to_bytes())
            window = TabbedNotesLibrary(lambda: LocalFiles(root), 'Notebook progress')
            self.addCleanup(lambda: window.close() if isValid(window) else None)
            window.show()
            self.wait_until(lambda: not window.progress.busy)
            first = window.open_note('Home.md', new_tab=True)
            self.wait_until(lambda: not first.progress.busy and first.index >= 0)
            child = window.open_note('Drawing.rmdoc', new_tab=True)
            self.wait_until(lambda: not child.progress.busy and child.canvas is not None, timeout=30,
                            message='Embedded notebook never finished opening')
            canvas = child.canvas
            canvas.perform({'op': 'add-page'})
            started, release = Event(), Event()
            save = canvas.document.save
            def write(**kwargs):
                started.set()
                release.wait(30)
                return save(**kwargs)
            with patch.object(canvas.document, 'save', side_effect=write):
                try:
                    self.assertTrue(canvas.save_document())
                    self.wait_until(started.is_set, timeout=30, message='Notebook save never started')
                    self.app.processEvents()
                    self.assertTrue(canvas.operation.isVisible())
                    self.assertGreater(canvas.operation.mapTo(window, qt.QPoint()).y(),
                                       window.split.geometry().bottom())
                    self.assertGreater(canvas.operation.width(), window.split.width() * .9)
                    group = window.document_tabs.active_group
                    group.setCurrentWidget(first)
                    self.app.processEvents()
                    self.assertFalse(canvas.operation.isVisible())
                    group.setCurrentWidget(child)
                    self.app.processEvents()
                    self.assertTrue(canvas.operation.isVisible())
                finally:
                    release.set()
                    self.wait_until(lambda: not canvas.busy)
            self.assertTrue(canvas.operation.isHidden())
            self.assertEqual(len(Notebook.read((root / 'Drawing.rmdoc').read_bytes()).pages), 2)
            previous = canvas.operation
            window.open_note('Home.md')
            self.wait_until(lambda: not child.progress.busy)
            self.wait_until(lambda: not isValid(previous))
            self.assertIsNone(canvas.operation)
            window.open_note('Drawing.rmdoc')
            self.wait_until(lambda: not child.progress.busy)
            self.assertIs(canvas.operation.parentWidget(), child.operation_footer)
            self.assertTrue(canvas.operation.isHidden())
            self.assertTrue(window.document_tabs.close_tab(child))
            window.close()

    def test_standalone_loading_and_notices_stay_below_splitter(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            viewer = window.viewer
            viewer.status.setText('Document notice')
            self.app.processEvents()
            self.assertGreater(viewer.status.mapTo(window, qt.QPoint()).y(),
                               window.split.geometry().bottom())
            def render(url, scroll=None):
                self.app.processEvents()
                self.assertTrue(viewer.page_loading.isVisible())
                self.assertGreater(viewer.page_loading.mapTo(window, qt.QPoint()).y(),
                                   window.split.geometry().bottom())
                raise ValueError('Render failure')
            with patch.object(viewer, '_render_page', side_effect=render):
                with self.assertRaisesRegex(ValueError, 'Render failure'):
                    viewer._render(qt.QUrl.fromLocalFile(str(root / 'Home.md')))
            self.assertTrue(viewer.page_loading.isHidden())
            viewer.status.clear()
            self.wait_until(lambda: window.operation_footer.height() <= 1)
            window.close()

    def test_sidebar_tabs_own_their_controls_and_search_footer_collapses(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            window = self.open_library(root)
            self.assertEqual([window.panel_tabs.tabText(i) for i in range(window.panel_tabs.count())],
                             ['Files', 'Search', 'Calendar', 'Playlist'])
            self.assertIs(window.panel_tabs.currentWidget(), window.files_panel)
            self.assertTrue(window.tree.isVisible())
            self.assertTrue(window.note_controls.isVisible())
            self.assertFalse(window.search.isVisible())
            window.panel_tabs.setCurrentWidget(window.search_panel)
            self.assertTrue(window.search.isVisible())
            self.assertFalse(window.tree.isVisible())
            self.assertFalse(window.note_controls.isVisible())
            self.assertFalse(window.calendar.isVisible())
            results = window.search_results_stack
            def footer_collapsed():
                return (window.search_footers.isHidden()
                        and results.geometry().bottom() == window.search_panel.contentsRect().bottom())

            self.wait_until(footer_collapsed)
            self.assertTrue(window.search_notice.isHidden())
            window.search_notice.setText('Searching…')
            self.wait_until(lambda: results.geometry().bottom() < window.search_footers.geometry().top())
            self.assertFalse(window.search_notice.isHidden())
            window.search_notice.setText('Some items could not be searched.')
            self.assertFalse(window.search_notice.isHidden())
            window.search_notice.setText('')
            self.wait_until(footer_collapsed)
            window.search_notice.setText('Search failed.')
            window.search_notice.clear()
            self.wait_until(footer_collapsed)
            self.assertTrue(window.search_notice.isHidden())
            window.panel_tabs.setCurrentWidget(window.calendar_panel)
            self.assertTrue(window.calendar.isVisible())
            self.assertFalse(window.search.isVisible())
            self.wait_until(lambda: not window.aux.busy)

    def test_playlist_crud_picker_and_keyboard_reorder_keep_source_notes(self):
        from PySide6.QtTest import QTest
        from types import SimpleNamespace
        from unittest.mock import Mock
        from commonUtils.runtime.resources.selection import ResourceChoice
        from commonUtils.ui.resources import picker
        with self.temporary_directory() as directory:
            root = Path(directory)
            library = root / 'library'
            library.mkdir()
            for name in ('Home.md', 'Plan.MD', 'Moved.md'):
                (library / name).write_text('# Note')
            with patch('commonUtils.filesystem.storage.cache_directory', return_value=root / 'app'):
                window = self.open_library(library)
                panel = window.playlist_panel
                window.panel_tabs.setCurrentWidget(panel)
            self.assertIn('Create a playlist', panel.notice.text())
            with patch.object(qt.QInputDialog, 'getText', return_value=('Morning', True)):
                panel.new_button.click()
            self.assertEqual(panel.header.text(), 'Morning')
            self.assertIn('actions', panel.notice.text())
            for path in ('Home.md', 'Plan.MD'):
                with patch.object(qt.QInputDialog, 'getItem', return_value=('1. Morning', True)):
                    panel.add_note(path)
            self.wait_until(lambda: panel.rows.count() == 2)
            with patch.object(panel.speech, 'play') as play:
                QTest.mouseClick(panel.rows.viewport(), qt.Qt.MouseButton.LeftButton,
                                 pos=panel.rows.visualItemRect(panel.rows.item(1)).center())
                self.wait_until(lambda: not window.progress.busy)
                self.assertEqual(window.history[window.index], 'Plan.MD')
                play.assert_not_called()
                panel.play_button.click()
                play.assert_called_once_with(panel.playlist.id, anchor=panel.play_button)
            self.assertLess(panel.detail_actions.geometry().bottom(), panel.rows.geometry().top())
            self.assertFalse(panel.play_button.icon().isNull())
            self.assertFalse(hasattr(panel, 'selected_play_button'))
            self.assertFalse(hasattr(panel, 'spoken'))
            self.assertEqual(panel.notice.text(), '')
            panel.rows.drop_slot = 1
            panel.rows.viewport().update()
            self.wait_until(lambda: panel.rows.drop_indicator.isVisible())
            self.assertLessEqual(abs(panel.rows.drop_indicator.y() -
                                     panel.rows.visualItemRect(panel.rows.item(1)).top()), 1)
            panel.rows.drop_slot = None
            panel.rows.viewport().update()
            from features.notes_library.playlists.desktop.panel import actions_rect
            self.assertFalse(any(panel.rows.itemWidget(panel.rows.item(row)) for row in range(panel.rows.count())))
            opened = window.history[window.index]
            with patch.object(panel, 'show_entry_actions') as show_actions:
                QTest.mouseClick(panel.rows.viewport(), qt.Qt.MouseButton.LeftButton,
                                 pos=actions_rect(panel.rows.visualItemRect(panel.rows.item(0))).center())
                show_actions.assert_called_once()
                self.assertEqual(show_actions.call_args.args[0], panel.rows.item(0).data(qt.Qt.ItemDataRole.UserRole))
                panel.rows.setCurrentRow(0)
                panel.rows.setFocus()
                QTest.keyClick(panel.rows, qt.Qt.Key.Key_F10, qt.Qt.KeyboardModifier.ShiftModifier)
                self.wait_until(lambda: show_actions.call_count == 2)
            self.assertEqual(window.history[window.index], opened)
            panel.rows.setCurrentRow(1)
            menu = panel.entry_actions(panel.selected)
            self.assertEqual([action.text() for action in menu.actions()],
                             ['Move up', 'Move down', 'Repair reference…', 'Remove entry'])
            menu.actions()[0].trigger()
            self.wait_until(lambda: panel.rows.item(0).text() == 'Plan.MD')
            self.assertEqual(panel.rows.currentRow(), 0)
            target = panel.rows.visualItemRect(panel.rows.item(1)).bottomLeft()
            event = SimpleNamespace(source=lambda: panel.rows, position=lambda: qt.QPointF(target),
                                    ignore=Mock(), acceptProposedAction=Mock())
            panel.rows.dropEvent(event)
            event.acceptProposedAction.assert_called_once()
            self.wait_until(lambda: panel.rows.item(1).text() == 'Plan.MD')
            self.assertEqual(panel.rows.currentRow(), 1)
            with patch.object(picker, 'choose_resource', return_value=ResourceChoice(
                window.provider, 'Moved.md', lambda: None
            )):
                menu = panel.entry_actions(panel.selected)
                menu.actions()[2].trigger()
            self.wait_until(lambda: panel.rows.item(1).text() == 'Moved.md')
            menu = panel.entry_actions(panel.selected)
            menu.actions()[3].trigger()
            self.wait_until(lambda: panel.rows.count() == 1)
            with patch.object(qt.QInputDialog, 'getText', return_value=('Evening', True)):
                panel.rename()
            self.wait_until(lambda: panel.header.text() == 'Evening')
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                panel.delete()
            self.wait_until(lambda: panel.rows.count() == 0)
            self.assertEqual({path.name for path in library.iterdir() if path.is_file()},
                             {'Home.md', 'Plan.MD', 'Moved.md'})

    def test_playlist_speech_follows_file_boundaries_and_yields_to_standalone(self):
        from commonUtils.tests.appearance.test_read_aloud import SilentEngine
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        with self.temporary_directory() as directory:
            root = Path(directory)
            for name, source in (
                    ('Start.md', ' '.join('first' + str(i) for i in range(30))),
                    ('Empty.md', '![Private alt](missing.png)'),
                    ('End.md', ' '.join('last' + str(i) for i in range(70)))):
                (root / name).write_text(source)
            with patch('commonUtils.filesystem.storage.cache_directory', return_value=root / 'app'):
                window = TabbedNotesLibrary(lambda: LocalFiles(root), 'Playlist speech')
                window.show()
                self.wait_until(lambda: not window.progress.busy)
                window.library.index_database = root / 'index.sqlite3'
                panel = window.playlist_panel
                window.panel_tabs.setCurrentWidget(panel)
            record = panel.catalog.create('Spoken notes')
            for path in ('Start.md', 'Empty.md', 'End.md'):
                record = panel.catalog.add(record.id, path)
            playback = panel.speech
            playback.controls.engine_factory = SilentEngine
            window.viewer.speech.engine_factory = SilentEngine
            with patch('commonUtils.ui.readers.read_aloud.passage_language', return_value=''):
                playback.play(record.id, anchor=panel.play_button)
                self.wait_until(lambda: playback.state == 'speaking', message=lambda: playback.controls.message.text())
                self.assertEqual(playback.active_id, record.entries[0].id)
                document = window.document_tabs.current
                self.assertEqual(window.document_tabs.path(document), 'Start.md')
                playback.controls._range_changed(0, 5)
                self.assertTrue(document.viewer.browser.extraSelections())
                self.assertEqual(document.viewer.speech.action.text(), 'Playlist read aloud')
                self.assertEqual(panel.notice.text(), '')
                with patch.object(playback, 'play') as show:
                    document.viewer.speech.action.trigger()
                    show.assert_called_once_with(record.id, anchor=document.viewer.speech.anchor)
                self.assertIsNone(document.viewer.speech.session)
                playback.controls.toggle_pause()
                playback.controls.skip(15)
                self.wait_until(lambda: playback.active_id == record.entries[2].id)
                self.assertEqual(playback.state, 'paused')
                self.assertEqual(window.document_tabs.path(window.document_tabs.current), 'End.md')
                self.assertEqual(playback.queue.position, playback.queue.current.words[15])
                playback.controls.skip(-15)
                self.wait_until(lambda: playback.active_id == record.entries[0].id)
                self.assertEqual(playback.queue.position, 0)
                self.assertEqual(window.document_tabs.path(window.document_tabs.current), 'Start.md')
                playback.controls.stop()
                document = window.document_tabs.current
                self.assertEqual(document.viewer.speech.action.text(), 'Read aloud…')
                document.viewer.speech.engine_factory = SilentEngine
                document.viewer.speech.action.trigger()
                document.viewer.speech.start()
                self.assertEqual(playback.state, 'stopped')
                self.assertEqual(document.viewer.speech.session.state, 'speaking')

    def test_breadcrumb_centers_between_buttons_and_wraps_at_larger_fonts(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Design references').mkdir()
            path = 'Design references/A note with a long title.md'
            (root / path).write_text('# Note')
            window = self.open_library(root)
            wide_width = 1800
            window.resize(wide_width, window.height())
            window.open_note(path)
            self.wait_until(lambda: not window.progress.busy and window.breadcrumb_viewport.isVisible())
            self.assertNotIn('<br>', window.breadcrumbs.text())

            def center(widget):
                return widget.mapToGlobal(widget.rect().center())

            def check_alignment():
                left, right = window.up, window.document_actions_button
                left_edge = left.mapToGlobal(left.rect().topRight()).x()
                right_edge = right.mapToGlobal(right.rect().topLeft()).x()
                viewport_center = center(window.breadcrumb_viewport)
                self.assertLessEqual(abs(viewport_center.x() - (left_edge + right_edge) / 2), 2)
                self.assertLessEqual(abs(center(window.breadcrumbs).x() - viewport_center.x()), 1)
                for widget in (window.breadcrumbs, left, right):
                    self.assertLessEqual(abs(center(widget).y() - viewport_center.y()), 1)

            check_alignment()
            initial_height = window.breadcrumb_viewport.height()
            font = window.breadcrumbs.font()
            font.setPointSize(20)
            window.breadcrumbs.setFont(font)
            width = window.width() - window.breadcrumb_viewport.width()
            width += round(window.breadcrumbs.width() * .8)
            window.resize(width, window.height())
            self.wait_until(lambda: '<br>' in window.breadcrumbs.text()
                            and window.breadcrumb_viewport.height() > initial_height
                            and window.navigation.height() == window.breadcrumb_viewport.height())
            self.assertEqual(window.breadcrumbs.text().count('<br>'), 1)
            self.assertIn('height="14" style="vertical-align:middle"><br>', window.breadcrumbs.text())
            self.assertGreaterEqual(window.breadcrumb_viewport.viewport().height(),
                                    window.breadcrumbs.height())
            check_alignment()
            window.resize(wide_width, window.height())
            self.wait_until(lambda: '<br>' not in window.breadcrumbs.text()
                            and abs(center(window.up).y() - center(window.breadcrumb_viewport).y()) <= 1)
            check_alignment()
            window.close()

    def test_breadcrumbs_link_only_folder_notes_and_follow_every_document_kind(self):
        from features.notes_library.core.breadcrumbs import fit_breadcrumbs
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Topics/Plain').mkdir(parents=True)
            (root / 'Topics/Topics.md').write_text('# Topics')
            image = qt.QImage(20, 20, qt.QImage.Format.Format_RGB32)
            image.fill(qt.QColor('blue'))
            image.save(str(root / 'Topics/Plain/Image.png'))
            for name, data in [('Current.md', b'# Current'),
                               ('Data.json', b'{}'), ('Unknown.bin', b'\x00')]:
                (root / 'Topics/Plain' / name).write_bytes(data)
            window = self.open_library(root)
            self.assertTrue(window.items['Topics'].font(0).underline())
            for name in ('Current.md', 'Image.png', 'Data.json', 'Unknown.bin'):
                window.open_note('Topics/Plain/' + name)
                self.wait_until(lambda: not window.progress.busy)
                self.assertEqual(window.breadcrumbs.entries,
                    [('Topics', 'Topics/Topics.md'), ('Plain', None), (name, None)])
                self.assertIn('href="0"', window.breadcrumbs.text())
                self.assertIn('href="1"', window.breadcrumbs.text())
                self.assertNotIn('href="2"', window.breadcrumbs.text())
                self.assertEqual(window.breadcrumbs.text().count('data:image/png;base64,'), 5)
                self.assertIn(name, window.breadcrumbs.text())
            window.breadcrumb_viewport.setFixedWidth(35)
            self.app.processEvents()
            bar = window.breadcrumb_viewport.horizontalScrollBar()
            self.assertGreater(bar.maximum(), 0)
            self.assertEqual(bar.value(), bar.maximum())
            bar.setValue(0)
            self.assertEqual(bar.value(), 0)
            window.breadcrumbs.linkActivated.emit('1')
            self.assertEqual(window.reveal_path, 'Topics/Plain')
            self.wait_until(lambda: not window.progress.busy)
            window.breadcrumbs.linkActivated.emit('0')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Topics/Topics.md')
            window.panel_tabs.setCurrentWidget(window.search_panel)
            history = window.history[:]
            with patch.object(window, 'open_note', wraps=window.open_note) as opened:
                window.breadcrumbs.linkActivated.emit('0')
                opened.assert_not_called()
            self.wait_until(lambda: not window.progress.busy)
            self.assertIs(window.panel_tabs.currentWidget(), window.files_panel)
            self.assertIs(window.tree.currentItem(), window.items['Topics'])
            self.assertTrue(window.items['Topics'].isExpanded())
            self.assertEqual(window.history, history)
            window.navigate(-1)
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Topics/Plain/Unknown.bin')
            fitted = fit_breadcrumbs(['Technology', 'Accessories', 'Devices', 'Sennheiser', 'Current Page.md'], 45)
            self.assertEqual(fitted[-1], 'Current Page.md')
            self.assertTrue(all(value.endswith('…') for value in fitted[:-1]))
            self.assertLessEqual(len(' / '.join(value for value in fitted if value)), 45)
            long_name = 'A very long current filename.md'
            self.assertEqual(fit_breadcrumbs(['An even longer ancestor folder', long_name], 36)[-1], long_name)
            deep = fit_breadcrumbs(['Deep ancestor'] * 100 + ['Current.md'], 80, minimum=6, padding=4)
            self.assertEqual(deep[-1], 'Current.md')
            self.assertTrue(any(deep[:-1]))
            self.assertLessEqual(sum(max(6, len(value)) + 7 for value in deep[:-1] if value) + len(deep[-1]), 80)
            palette = window.breadcrumbs.palette()
            palette.setColor(qt.QPalette.ColorRole.WindowText, qt.QColor('#abcdef'))
            window.breadcrumbs.setPalette(palette)
            self.assertIn('#abcdef', window.breadcrumbs.text())
            window.clear_document()
            self.assertEqual(window.breadcrumbs.text(), '')
            window.close()

    def test_failed_and_late_cancelled_note_attempts_retire_media_and_keep_current(self):
        from services.documents.markdown import prepare_markdown
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            current = window.library._media['Home.md']
            for cancel in (False, True):
                attempts = []
                def prepare(*args, **kwargs):
                    attempts.append(window.library._media['Other.md'])
                    if not cancel:
                        raise ValueError('Rejected preview')
                    result = prepare_markdown(*args, **kwargs)
                    window.progress.cancelled.set()
                    return result
                with patch('services.documents.markdown.prepare_markdown', side_effect=prepare):
                    window.open_note('Other.md')
                    self.wait_until(lambda: not window.progress.busy)
                self.assertEqual(window.history[window.index], 'Home.md')
                self.assertTrue(attempts[0].closed)
                self.assertFalse(current.closed)
                self.assertEqual(set(window.library._media), {'Home.md'})
            window.close()

    def test_cancelled_standalone_markdown_preparation_closes_video_transport(self):
        from threading import Event
        from services.documents.markdown import prepare_markdown
        from services.documents.markdown_media import MarkdownMedia
        from commonUtils.runtime.operations import OperationCancelled
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'potato.mp4').write_bytes(b'video fixture')
            stopped, sources, transports = Event(), [], []
            original = MarkdownMedia.__call__
            def source(owner, target):
                result = original(owner, target)
                sources.append(owner)
                transports.extend(transport for _, transport in owner.videos.values())
                stopped.set()
                return result
            with patch.object(MarkdownMedia, '__call__', source):
                with self.assertRaises(OperationCancelled):
                    prepare_markdown(LocalFiles(root), root / 'Home.md', data=b'![[potato.mp4]]', cancelled=stopped.is_set)
            self.assertTrue(sources)
            self.assertTrue(all(owner.closed for owner in sources))
            self.assertTrue(all(transport.closed.is_set() for transport in transports))


    def click_name_editor(self, window, path):
        from PySide6.QtTest import QTest
        tree = window.tree
        item = window.items[path]
        tree.scrollToItem(item)
        position = tree.visualItemRect(item).center()
        QTest.mouseClick(tree.viewport(), qt.Qt.MouseButton.LeftButton, pos=position)
        self.wait_until(lambda: not window.progress.busy)
        # Separate the two clicks so Qt treats the second as SelectedClicked.
        QTest.qWait(self.app.doubleClickInterval() + 50)
        QTest.mouseClick(tree.viewport(), qt.Qt.MouseButton.LeftButton, pos=position)
        self.wait_until(lambda: tree.findChild(qt.QLineEdit) is not None)
        return tree.findChild(qt.QLineEdit)

    def test_selected_name_click_renames_files_and_nested_folders(self):
        from PySide6.QtTest import QTest
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Nested').mkdir()
            (root / 'Nested/Home.md').write_text('# Home')
            (root / 'Nested/Nested.md').write_text('# Landing')
            window = self.open_library(root)
            window.items['Nested'].setExpanded(True)
            self.wait_until(lambda: not window.progress.busy)
            editor = self.click_name_editor(window, 'Nested/Home.md')
            editor.setText('Renamed.md')
            QTest.keyClick(editor, qt.Qt.Key.Key_Return)
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual((root / 'Nested/Renamed.md').read_text(), '# Home')
            self.assertEqual(window.history[window.index], 'Nested/Renamed.md')
            editor = self.click_name_editor(window, 'Nested')
            editor.setText('Moved folder')
            QTest.keyClick(editor, qt.Qt.Key.Key_Return)
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual((root / 'Moved folder/Renamed.md').read_text(), '# Home')
            self.assertEqual(window.history[window.index], 'Moved folder/Moved folder.md')
            self.assertEqual((root / 'Moved folder/Moved folder.md').read_text(), '# Landing')
            self.assertEqual(window.folder_pages['Moved folder'], 'Moved folder/Moved folder.md')
            self.assertFalse((root / 'Moved folder/Nested.md').exists())
            self.assertNotIn(window.library.root, window.items)
            window.close()

    def test_inline_rename_cancel_invalid_name_and_collision_keep_original(self):
        from PySide6.QtTest import QTest
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Taken.md').write_text('# Taken')
            window = self.open_library(root)
            editor = self.click_name_editor(window, 'Home.md')
            editor.setText('Cancelled.md')
            QTest.keyClick(editor, qt.Qt.Key.Key_Escape)
            QTest.qWait(1)
            self.assertFalse((root / 'Cancelled.md').exists())
            for name in ('../Escape.md', '', 'Taken.md', 'Wrong.txt'):
                window.tree.editItem(window.items['Home.md'])
                editor = window.tree.findChild(qt.QLineEdit)
                self.assertIsNotNone(editor)
                self.assertTrue(editor.isVisible())
                editor.setText(name)
                QTest.keyClick(editor, qt.Qt.Key.Key_Return)
                self.wait_until(lambda: not window.progress.busy)
                QTest.qWait(1)
                self.assertEqual(window.items['Home.md'].text(0), 'Home.md')
                self.assertEqual((root / 'Home.md').read_text(), '# Home')
                self.assertEqual((root / 'Taken.md').read_text(), '# Taken')
            window.close()

    def test_desktop_sidebar_stays_visible_and_markdown_tools_follow_breadcrumbs(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            window = self.open_library(root)
            for button in (window.new_note_button, window.new_folder_button, window.collapse_button):
                self.assertFalse(button.icon().isNull())
                self.assertTrue(button.accessibleName())
                self.assertEqual(button.text(), '')
            window.tree.topLevelItem(0).setExpanded(True)
            window.collapse_button.click()
            self.assertFalse(window.tree.topLevelItem(0).isExpanded())
            self.assertTrue(window.menu.isHidden())
            window.show_sidebar(False)
            self.assertFalse(window.panel_tabs.isHidden())
            self.assertTrue(window.open_card.isHidden())
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.document_controls.indexOf(window.navigation), 0)
            self.assertTrue(window.viewer.navigation.isHidden())
            self.app.processEvents()
            breadcrumb_bottom = window.controls_bar.mapToGlobal(window.controls_bar.rect().bottomLeft()).y()
            for button in (window.viewer.toc_button, window.viewer.edit_button):
                self.assertLess(breadcrumb_bottom, button.mapToGlobal(button.rect().topLeft()).y())
            self.assertFalse(window.split.isCollapsible(0))
            window.close()

    def test_right_click_empty_sidebar_offers_folder_and_document_types(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Projects').mkdir()
            (root / 'Projects' / 'Plan.md').write_text('# Plan')
            window = self.open_library(root)
            menus = []

            class Menu(qt.QMenu):
                def exec(self, *args):
                    menus.append(self)
            created = []
            with patch.object(qt, 'QMenu', Menu), \
                    patch.object(window, 'new_entry', lambda **kwargs: created.append(
                        (kwargs, window.selected_parent()))):
                window.tree.setCurrentItem(window.items['Projects'])
                empty = window.tree.viewport().rect().bottomLeft() - qt.QPoint(-4, 4)
                self.assertIsNone(window.tree.itemAt(empty))
                window.file_actions(window.tree, empty)
                menu = menus[-1]
                titles = [action.text() for action in menu.actions()]
                self.assertEqual(titles, ['New Folder…', 'New Document'])
                types = [action.text() for action in menu.actions()[1].menu().actions()]
                self.assertEqual(types, ['Remarkable Document', 'Markdown', 'Canvas', 'Better Canvas', 'Base', 'Kanban'])
                submenu = menu.actions()[1].menu()
                self.assertTrue(all(not action.icon().isNull() for action in submenu.actions()))
                self.assertEqual(menu.style().pixelMetric(qt.QStyle.PixelMetric.PM_SubMenuOverlap, None, menu), 0)
                menu.actions()[1].menu().actions()[3].trigger()
                menu.actions()[0].trigger()
                self.assertEqual(created, [(dict(extension='bettercanvas', parent=window.library.root), window.library.root),
                                           (dict(folder=True, parent=window.library.root), window.library.root)])
                # A folder's own menu creates inside it, before its other actions.
                window.file_actions(window.tree, window.tree.visualItemRect(window.items['Projects']).center())
                folder_titles = [action.text() for action in menus[-1].actions()]
                self.assertEqual(folder_titles[:2], ['New Folder…', 'New Document'])
                self.assertIn('Rename…', folder_titles)
                menus[-1].actions()[0].trigger()
                self.assertEqual(created[-1], (dict(folder=True, parent='Projects'), 'Projects'))
            window.close()

    def test_miscellaneous_files_are_visible_and_open_inside_library(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            for name in ('clip.mp4', 'archive.bin', 'LICENSE', '.secret'):
                (root / name).write_bytes(b'content')
            window = self.open_library(root)
            self.assertTrue({'clip.mp4', 'archive.bin', 'LICENSE'} <= window.items.keys())
            self.assertNotIn('.secret', window.items)
            with patch('desktop.documents.catalog.open_resource', side_effect=AssertionError('Must stay in library')):
                window.open_note('archive.bin')
                self.wait_until(lambda: not window.progress.busy)
                self.assertEqual(window.history[window.index], 'archive.bin')
                self.assertIs(window.document_stack.currentWidget(), window.file_preview)
                self.assertIn('No preview is available', window.file_preview.browser.toPlainText())
            window.close()

    def setUp(self):
        from features.notebooks.documents.desktop import storage as notebook_storage

        self.app = qt.QApplication.instance() or qt.QApplication([])
        recovery = notebook_storage.desktop_repository(Path(self.temporary_directory().name))
        self.enterContext(patch.object(notebook_storage, 'desktop_repository', return_value=recovery))

    def open_library(self, root):
        (root / '.obsidian').mkdir(exist_ok=True)
        window = NotesLibraryWindow(lambda: LocalFiles(root), 'Parity')
        window.show()
        self.wait_until(lambda: not window.progress.busy)
        index_directory = self.temporary_directory()
        window.library.index_database = Path(index_directory.name) / 'directory-index.sqlite3'
        self.addCleanup(lambda: window.close() if __import__('shiboken6').isValid(window) else None)
        return window

    def test_favourite_keeps_library_root_and_reopens_the_note(self):
        from desktop.documents.catalog import reference, reopen
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            source, title, opener, cipher = reference(window)
            self.assertIsNone(cipher)
            self.assertEqual(opener, dict(editor='notes', root=str(root.resolve())))
            with patch.object(qt.QMessageBox, 'warning', side_effect=AssertionError('Favourite could not reopen')):
                restored = reopen(dict(source=source, title=title, opener=opener))
            self.addCleanup(lambda: restored.close() if __import__('shiboken6').isValid(restored) else None)
            self.wait_until(lambda: not restored.progress.busy and restored.index >= 0)
            self.assertEqual(restored.history[restored.index], 'Home.md')
            restored.close()
            window.close()

    def test_file_menu_favourite_records_the_notes_library_context(self):
        from desktop.documents import catalog as document_catalog
        from services.documents.catalog import DocumentCatalog
        with self.temporary_directory() as directory, self.temporary_directory() as state:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            store = DocumentCatalog(Path(state))
            with patch.object(document_catalog, 'catalog', return_value=store):
                action = document_catalog.install_favourite_menu(window)
                file_menu, = [item.menu() for item in window.menuBar().actions() if item.text() == 'File']
                self.assertIn(action, file_menu.actions())
                file_menu.aboutToShow.emit()
                self.assertEqual(action.text(), 'Add to Favourites')
                action.trigger()
                row, = store.entries()
                self.assertEqual(row['opener'], dict(editor='notes', root=str(root.resolve())))
                file_menu.aboutToShow.emit()
                self.assertEqual(action.text(), 'Remove from Favourites')
                action.trigger()
                self.assertEqual(store.entries(), [])
            window.close()

    def test_search_activation_opens_nested_document_from_its_provider_path(self):
        from PySide6.QtTest import QTest
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Nested').mkdir()
            (root / 'Nested/Target.md').write_text('# Target note')
            window = self.open_library(root)
            window.panel_tabs.setCurrentWidget(window.search_panel)
            window.search.setText('Target')
            window.filter()
            self.wait_until(lambda: not window.aux.busy and bool(window.search_rows))
            item = window.search_results.topLevelItem(0)
            self.assertEqual(item.text(0), 'Target.md')
            window.search_results.setCurrentItem(item)
            window.search_results.setFocus()
            QTest.keyClick(window.search_results, qt.Qt.Key.Key_Return)
            self.wait_until(lambda: not window.progress.busy and window.index >= 0)
            self.assertEqual(window.history[window.index], 'Nested/Target.md')
            self.assertIn('Target note', window.viewer.browser.toPlainText())
            window.close()

    def test_attachment_image_decodes_on_worker_then_publishes_oriented_pixels(self):
        from threading import get_ident
        from PIL import Image
        from services.documents.raster import qt as decoding

        with self.temporary_directory() as directory:
            root = Path(directory)
            image = Image.new('RGB', (80, 40), 'blue')
            exif = image.getexif()
            exif[274] = 6
            image.save(root / 'Rotated.jpg', exif=exif)
            window = self.open_library(root)
            ui = get_ident()
            threads = []
            decode_qt = decoding.decode_qt

            def decode(data, **options):
                threads.append(get_ident())
                return decode_qt(data, **options)

            with patch.object(decoding, 'decode_qt', side_effect=decode):
                window.open_note('Rotated.jpg')
                self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(len(threads), 1)
            self.assertNotEqual(threads[0], ui)
            self.assertEqual(window.file_preview.browser.pixmap.size(), qt.QSize(40, 80))
            window.close()

    def test_new_note_in_selected_folder_and_drag_into_another(self):
        from types import SimpleNamespace
        with self.temporary_directory() as directory:
            root = Path(directory)
            for folder in ('Ideas', 'Archive'):
                (root / folder).mkdir()
            window = self.open_library(root)
            tree = window.tree
            tree.setCurrentItem(window.items['Ideas'])
            with patch.object(qt.QInputDialog, 'getText', return_value=('Plan', True)) as prompt:
                window.new_note_button.click()
                prompt.assert_called_once()
            self.wait_until(lambda: not window.progress.busy and window.index >= 0)
            self.assertEqual(window.history[window.index], 'Ideas/Plan.md')
            self.assertTrue(window.viewer.edit_button.isChecked())
            self.assertTrue(window.items['Ideas'].isExpanded())
            self.assertIs(tree.currentItem(), window.items['Ideas/Plan.md'])
            menu = window.new_note_button.menu()
            menu.aboutToShow.emit()
            self.assertGreater(len(menu.actions()), 1)
            window.items['Ideas'].setExpanded(True)
            self.wait_until(lambda: not window.progress.busy)
            mime = tree.mimeData([window.items['Ideas/Plan.md']])
            tree.setCurrentItem(window.items['Archive'])
            action = []
            event = SimpleNamespace(ignore=lambda: None, source=lambda: tree, mimeData=lambda: mime,
                position=lambda: qt.QPointF(tree.visualItemRect(window.items['Archive']).center()),
                setDropAction=action.append, accept=lambda: None)
            tree.dropEvent(event)
            self.assertEqual(action, [qt.Qt.DropAction.MoveAction])
            self.wait_until(lambda: not window.progress.busy)
            self.assertTrue((root / 'Archive/Plan.md').exists())
            self.assertFalse((root / 'Ideas/Plan.md').exists())
            self.assertEqual(window.history[window.index], 'Archive/Plan.md')
            self.assertTrue(window.items['Ideas'].isExpanded())
            self.assertTrue(window.items['Archive'].isExpanded())
            self.assertIs(tree.currentItem(), window.items['Archive/Plan.md'])
            window.close()

    def test_late_attachment_refresh_preserves_the_latest_selection(self):
        from threading import Event
        with self.temporary_directory() as directory:
            root = Path(directory)
            for path in ('A.md', 'B.md'):
                (root / path).write_text(path)
            window = self.open_library(root)
            window.tree.setCurrentItem(window.items['A.md'])
            started, release = Event(), Event()

            def publish(cancelled):
                started.set()
                release.wait(10)
                (root / 'Attachment.pdf').write_bytes(b'fixture')
                return 'Attachment.pdf'

            window.mutate(publish, leave=False, reveal=False)
            try:
                self.wait_until(started.is_set)
                window.tree.setCurrentItem(window.items['B.md'])
            finally:
                release.set()
            self.wait_until(lambda: not window.progress.busy)
            self.assertIn('Attachment.pdf', window.items)
            self.assertIs(window.tree.currentItem(), window.items['B.md'])

    def test_tree_drop_on_empty_space_moves_nested_file_to_top_level(self):
        from types import SimpleNamespace
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Nested').mkdir()
            (root / 'Nested/Move.md').write_text('# Preserve me')
            window = self.open_library(root)
            window.items['Nested'].setExpanded(True)
            self.wait_until(lambda: not window.progress.busy)
            window.tree.setCurrentItem(window.items['Nested/Move.md'])
            # The library folder itself is never a row; its entries are the top level.
            self.assertNotIn(window.library.root, window.items)
            self.assertEqual(window.tree.topLevelItem(0).text(0), 'Nested')
            self.assertIsNone(window.tree.itemAt(4, window.tree.viewport().height() - 4))
            mime = window.tree.mimeData([window.tree.currentItem()])
            event = SimpleNamespace(ignore=lambda: None, source=lambda: window.tree, mimeData=lambda: mime,
                setDropAction=lambda action: None, accept=lambda: None,
                position=lambda: qt.QPointF(4, window.tree.viewport().height() - 4))
            window.tree.dropEvent(event)
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual((root / 'Move.md').read_text(), '# Preserve me')
            self.assertFalse((root / 'Nested/Move.md').exists())
            window.close()

    def test_save_before_navigation_continues_once_and_failure_keeps_current_note(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.insertPlainText('Saved draft ')
            # Storage that cannot autosave asks before leaving.
            no_autosave = patch('features.notes_library.document.desktop.autosave.autosaves', return_value=False)
            no_autosave.start()
            self.addCleanup(no_autosave.stop)
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Save) as prompt:
                window.open_note('Other.md')
                self.wait_until(lambda: not window.progress.busy)
                self.assertEqual(prompt.call_count, 1)
            self.assertEqual(window.history, ['Home.md', 'Other.md'])
            self.assertIn('Saved draft', (root / 'Home.md').read_text())
            window.viewer.editor.insertPlainText('Unpublished ')
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Save), \
                    patch('services.documents.storage.DocumentResource.save', side_effect=OSError('Disk full')):
                window.open_note('Home.md')
                self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Other.md')
            self.assertTrue(window.viewer.is_modified)
            self.assertIsNone(window._after_document_save)
            window.viewer.save_document()
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Other.md')
            window.close()

    def test_save_shows_only_where_documents_do_not_save_themselves(self):
        from features.notes_library.document.desktop import autosave
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Plan.base').write_text('views:\n  - type: table\n    name: All\n')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            # Local storage saves itself: Markdown shows no Save, even while edited.
            window.viewer.set_editing(True)
            self.assertTrue(window.save_button.isHidden())
            window.viewer.set_editing(False)
            # Storage that cannot save itself shows Save while Markdown is edited.
            with patch.object(autosave, 'autosaves', return_value=False):
                window.refresh_save()
                self.assertTrue(window.save_button.isHidden())
                window.viewer.set_editing(True)
                self.assertFalse(window.save_button.isHidden())
                window.viewer.set_editing(False)
                self.assertTrue(window.save_button.isHidden())
                # A base shows the same Save, which saves it.
                window.open_note('Plan.base')
                self.wait_until(lambda: not window.progress.busy)
                self.assertFalse(window.save_button.isHidden())
            window.refresh_save()
            self.assertTrue(window.save_button.isHidden())
            window.close()

    def test_library_notes_and_text_save_themselves(self):
        from features.notes_library.document.desktop import autosave
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Other.md').write_text('# Other')
            (root / 'script.py').write_text('print(1)\n')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.insertPlainText('Kept ')
            window.autosave.check()
            self.assertTrue(window.viewer.is_modified, 'Nothing saves while input is recent')
            with patch.object(autosave, 'QUIET_MS', 0):
                window.autosave.check()
            self.wait_until(lambda: not window.document_saving)
            self.assertIn('Kept', (root / 'Home.md').read_text())
            self.assertFalse(window.viewer.is_modified)
            # Leaving with fresh changes saves without asking.
            window.viewer.editor.insertPlainText('Left ')
            with patch.object(qt.QMessageBox, 'warning') as prompt:
                window.open_note('Other.md')
                self.wait_until(lambda: not window.progress.busy and window.history[window.index] == 'Other.md')
            prompt.assert_not_called()
            self.assertIn('Left', (root / 'Home.md').read_text())
            window.open_note('script.py')
            self.wait_until(lambda: not window.progress.busy)
            text = window.text_document
            self.assertFalse(text.save_button.isVisible())
            text.editor.insertPlainText('# edited\n')
            with patch.object(autosave, 'QUIET_MS', 0):
                window.autosave.check()
            self.assertFalse(text.editor.isReadOnly(), 'Typing goes on while the file is written')
            text.editor.insertPlainText('# during\n')
            self.wait_until(lambda: not text.busy)
            self.assertIn('# edited', (root / 'script.py').read_text())
            self.assertTrue(text.dirty, 'Text typed during the write still needs saving')
            window.close()

    def test_save_before_move_continues_for_markdown_and_drawing(self):
        from features.notebooks.documents.notebook import Notebook
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Drawing.rmdoc').write_bytes(Notebook.new('Drawing').to_bytes())
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.insertPlainText('Preserved ')
            # Local storage autosaves: the move saves the note first, without asking.
            with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Save) as prompt:
                window.move_entry('Home.md', 'Moved.md')
                self.wait_until(lambda: not window.progress.busy)
                self.assertEqual(prompt.call_count, 0)
            self.assertFalse((root / 'Home.md').exists())
            self.assertIn('Preserved', (root / 'Moved.md').read_text())
            window.open_note('Drawing.rmdoc')
            self.wait_until(lambda: not window.progress.busy)
            window.canvas.perform({'op': 'add-page'})
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Save) as prompt:
                window.move_entry('Drawing.rmdoc', 'Moved.rmdoc')
                self.wait_until(lambda: not window.canvas.busy and not window.progress.busy)
                prompt.assert_not_called()
            self.assertFalse((root / 'Drawing.rmdoc').exists())
            self.assertEqual(len(Notebook.read((root / 'Moved.rmdoc').read_bytes()).pages), 2)
            self.assertEqual(window.history[window.index], 'Moved.rmdoc')
            window.close()

    def test_close_during_save_supersedes_deferred_navigation(self):
        from threading import Event
        from shiboken6 import isValid
        from services.documents.storage import DocumentResource
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home')
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.insertPlainText('Keep saved ')
            entered, release = Event(), Event()
            original = DocumentResource.save
            def slow(resource, *args, **kwargs):
                entered.set()
                release.wait(5)
                return original(resource, *args, **kwargs)
            try:
                with patch.object(DocumentResource, 'save', new=slow), \
                        patch.object(window.library, 'read', wraps=window.library.read) as read:
                    with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Save):
                        window.open_note('Other.md')
                    self.wait_until(entered.is_set)
                    with patch.object(qt.QMessageBox, 'warning', side_effect=AssertionError('Save already authorized')):
                        window.close()
                    self.assertTrue(window.pending_close)
                    self.assertIsNone(window._after_document_save)
                    release.set()
                    self.wait_until(lambda: not isValid(window))
                    read.assert_not_called()
                self.assertIn('Keep saved', (root / 'Home.md').read_text())
            finally:
                release.set()

    def test_failed_drawing_close_does_not_close_after_later_manual_save(self):
        from shiboken6 import isValid
        from features.notebooks.documents.notebook import Notebook
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Drawing.rmdoc').write_bytes(Notebook.new('Drawing').to_bytes())
            window = self.open_library(root)
            window.open_note('Drawing.rmdoc')
            self.wait_until(lambda: not window.progress.busy)
            window.canvas.perform({'op': 'add-page'})
            with patch.object(qt.QMessageBox, 'question') as prompt, \
                    patch('services.documents.storage.DocumentResource.save', side_effect=OSError('Disk full')):
                window.close()
                self.wait_until(lambda: not window.canvas.busy)
                prompt.assert_not_called()
            self.assertTrue(isValid(window))
            self.assertFalse(window.pending_close)
            self.assertTrue(window.canvas.document.dirty)
            window.canvas.save_document()
            self.wait_until(lambda: not window.canvas.busy)
            self.assertTrue(isValid(window))
            self.assertFalse(window.canvas.document.dirty)
            self.assertEqual(len(Notebook.read((root / 'Drawing.rmdoc').read_bytes()).pages), 2)
            window.close()

    def test_deleting_other_note_preserves_current_duplicate_history_entry(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            for name in ('A.md', 'B.md', 'C.md'):
                (root / name).write_text('# ' + name)
            window = self.open_library(root)
            for path in ('A.md', 'B.md', 'A.md', 'C.md'):
                window.open_note(path)
                self.wait_until(lambda: not window.progress.busy)
            window.navigate(-1)
            self.wait_until(lambda: not window.progress.busy)
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                window.delete_entry('B.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history, ['A.md', 'A.md', 'C.md'])
            self.assertEqual(window.index, 1)
            window.navigate(1)
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'C.md')
            window.close()

    def test_delayed_search_cannot_cancel_calendar_or_restart_hidden_scan(self):
        from threading import Event
        from features.notes_library.files.operations import daily_notes
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / '2026-11-02.md').write_text('# Today')
            window = self.open_library(root)
            entered, release = Event(), Event()
            def slow(*args, **kwargs):
                entered.set()
                release.wait(5)
                return daily_notes(*args, **kwargs)
            try:
                with patch('features.notes_library.files.operations.daily_notes', side_effect=slow) as scan:
                    window.panel_tabs.setCurrentWidget(window.calendar_panel)
                    self.wait_until(entered.is_set)
                    generation = window.aux_generation
                    window.search.setText('query')
                    window.filter()  # Delayed callback from Search.
                    self.assertEqual(window.aux_generation, generation)
                    self.assertFalse(window.aux.cancelled.is_set())
                    release.set()
                    self.wait_until(lambda: not window.aux.busy)
                    self.assertIn('2026-11-02', window.calendar_entries)
                    window.search.clear()
                    window.panel_tabs.setCurrentWidget(window.files_panel)
                    window.refresh_calendar()  # A retained button callback.
                    self.assertEqual(scan.call_count, 1)
                    self.assertFalse(window.aux.busy)
            finally:
                release.set()
            window.close()

    def test_close_releases_a_notebook_that_finishes_opening_after_cancellation(self):
        from threading import Event
        from shiboken6 import isValid
        from features.notebooks.documents.notebook import Notebook
        from features.notebooks.documents.storage import NotebookDocument
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Drawing.rmdoc').write_bytes(Notebook.new('Drawing').to_bytes())
            window = self.open_library(root)
            entered, release = Event(), Event()
            documents = []
            def construct(*args, **kwargs):
                document = NotebookDocument(*args, **kwargs)
                documents.append(document)
                entered.set()
                release.wait(30)
                return document
            try:
                with patch('features.notebooks.documents.desktop.storage.NotebookDocument', side_effect=construct):
                    window.open_note('Drawing.rmdoc')
                    # Background opening imports and parses the notebook; a loaded host needs more than 5 s.
                    self.wait_until(entered.is_set, timeout=30, message='Notebook opening never started')
                    window.close()
                    self.assertTrue(isValid(window))
                    release.set()
                    self.wait_until(lambda: not isValid(window), timeout=30,
                                    message='Window stayed open after the notebook finished opening')
                    self.assertTrue(documents[0].resource.closed)
            finally:
                release.set()

    def test_saved_note_refreshes_content_matches_and_visible_connections(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Needle\n\n[[Missing]]')
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            window.panel_tabs.setCurrentWidget(window.search_panel)
            window.search_mode.setCurrentText('Search within Documents')
            window.search.setText('needle')
            window.filter()
            self.wait_until(lambda: not window.aux.busy)
            self.assertEqual([row['path'] for row in window.search_rows], ['Home.md'])
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.toggle_links()
            self.wait_until(lambda: not window.connections_progress.busy)
            self.assertEqual(window.links_tree.topLevelItem(2).text(0), 'Unresolved links (1)')
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.selectAll()
            window.viewer.editor.insertPlainText('# Changed\n\n[[Other]]')
            def save_state():
                return dict(document_saving=window.document_saving,
                    save_pending=window.viewer.document_state.save_pending,
                    progress=window.progress.busy, search=window.aux.busy,
                    connections=window.connections_progress.busy,
                    modified=window.viewer.is_modified, status=window.viewer.status.text(),
                    worker_error=window.progress._result[1],
                    disk=(root / 'Home.md').read_text())
            # Keep this original, unheld save path: a control delay must not hide
            # the actual publication or callback ordering exercised here.
            window.viewer.save_document()
            self.wait_until(lambda: not window.document_saving and not window.progress.busy
                and not window.aux.busy and not window.connections_progress.busy,
                message=lambda: str(save_state()))
            self.assertEqual((root / 'Home.md').read_text(), '# Changed\n\n[[Other]]', save_state())
            self.assertEqual(window.progress._result[1], '', save_state())
            self.assertFalse(window.viewer.document_state.save_pending, save_state())
            self.assertFalse(window.viewer.is_modified, save_state())
            self.assertEqual(window.search_rows, [], save_state())
            self.assertEqual(window.links_tree.topLevelItem(1).text(0), 'Outgoing links (1)')
            self.assertEqual(window.links_tree.topLevelItem(2).text(0), 'Unresolved links (0)')
            close_state = save_state()
            self.assertTrue(window.close(), close_state)

    def test_held_note_publication_keeps_pending_until_real_save_and_refresh_complete(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Needle\n\n[[Missing]]')
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            window.panel_tabs.setCurrentWidget(window.search_panel)
            window.search_mode.setCurrentText('Search within Documents')
            window.search.setText('needle')
            window.filter()
            self.wait_until(lambda: not window.aux.busy)
            self.assertEqual([row['path'] for row in window.search_rows], ['Home.md'])
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.toggle_links()
            self.wait_until(lambda: not window.connections_progress.busy)
            self.assertEqual(window.links_tree.topLevelItem(2).text(0), 'Unresolved links (1)')
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.selectAll()
            window.viewer.editor.insertPlainText('# Changed\n\n[[Other]]')
            from threading import Event
            entered, release = Event(), Event()
            replace_created = window.provider.replace_created
            def delayed_replace(*args, **kwargs):
                entered.set()
                if not release.wait(5):
                    raise TimeoutError('The controlled note publication was not released')
                return replace_created(*args, **kwargs)
            def save_state():
                return dict(document_saving=window.document_saving,
                    save_pending=window.viewer.document_state.save_pending,
                    progress=window.progress.busy, search=window.aux.busy,
                    connections=window.connections_progress.busy,
                    modified=window.viewer.is_modified, status=window.viewer.status.text(),
                    worker_error=window.progress._result[1],
                    disk=(root / 'Home.md').read_text())
            with patch.object(window.provider, 'replace_created', side_effect=delayed_replace):
                try:
                    self.assertFalse(window.viewer.save_document())  # Pending, not completed.
                    self.wait_until(entered.is_set, message=lambda: str(save_state()))
                    self.assertTrue(window.document_saving, save_state())
                    self.assertTrue(window.viewer.document_state.save_pending, save_state())
                    self.assertTrue(window.viewer.is_modified, save_state())
                    # A genuine blocked LocalFiles write also keeps the old fence
                    # false; do not mislabel this as a reproduced idle-fence race.
                    self.assertFalse(not window.progress.busy and not window.aux.busy
                                     and not window.connections_progress.busy, save_state())
                    self.assertEqual((root / 'Home.md').read_text(), '# Needle\n\n[[Missing]]')
                finally:
                    release.set()
                self.wait_until(lambda: not window.document_saving and not window.progress.busy
                    and not window.aux.busy and not window.connections_progress.busy,
                    message=lambda: str(save_state()))
            self.assertEqual((root / 'Home.md').read_text(), '# Changed\n\n[[Other]]', save_state())
            self.assertFalse(window.viewer.document_state.save_pending, save_state())
            self.assertFalse(window.viewer.is_modified, save_state())
            self.assertEqual(window.search_rows, [], save_state())
            self.assertEqual(window.links_tree.topLevelItem(1).text(0), 'Outgoing links (1)')
            self.assertEqual(window.links_tree.topLevelItem(2).text(0), 'Unresolved links (0)')
            close_state = save_state()
            self.assertTrue(window.close(), close_state)

    def test_failed_mutation_resumes_search_and_connections(self):
        from commonUtils.search.providers import search_resources
        from features.notes_library.links.connections import connections
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Needle\n\n[[Other]]')
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.panel_tabs.setCurrentWidget(window.search_panel)
            window.search_mode.setCurrentText('Search within Documents')
            window.search.setText('needle')
            window.filter()
            window.toggle_links()
            self.wait_until(lambda: not window.aux.busy and not window.connections_progress.busy)
            with patch.object(window, '_entry_destination', return_value='Other.md'), \
                    patch('features.notes_library.files.operations.search_resources', wraps=search_resources) as search, \
                    patch('features.notes_library.links.connections.connections', wraps=connections) as links:
                window.copy_entry('Home.md')
                self.wait_until(lambda: not window.progress.busy and not window.aux.busy and not window.connections_progress.busy)
                self.assertGreaterEqual(search.call_count, 1)
                self.assertGreaterEqual(links.call_count, 1)
            self.assertEqual([row['path'] for row in window.search_rows], ['Home.md'])
            self.assertEqual(window.links_tree.topLevelItem(1).text(0), 'Outgoing links (1)')
            self.assertEqual((root / 'Other.md').read_text(), '# Other')
            window.close()

    def test_recursive_search_modes_prioritize_names_and_exclude_hidden_configuration(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Nested').mkdir()
            (root / 'Nested/turtle red.md').write_text('Name match')
            (root / 'Body.md').write_text('A turtle followed by red.')
            window = self.open_library(root)
            (root / '.obsidian/turtle red.md').write_text('Private configuration')
            window.panel_tabs.setCurrentWidget(window.search_panel)
            self.assertEqual(window.search_mode.currentText(), 'Search in File Names')
            self.assertIs(window.search_inputs.currentWidget(), window.search)
            self.assertEqual(window.search.placeholderText(), 'Search file names')
            window.search.setText('turtle red')
            self.wait_until(lambda: bool(window.search_rows) and not window.aux.busy)
            self.assertEqual([row['path'] for row in window.search_rows], ['Nested/turtle red.md'])
            self.assertNotIn('Nested', window.loaded)
            window.search_mode.setCurrentText('Search within Documents')
            self.assertEqual(window.search.text(), '')
            window.search.setText('turtle red')
            window.filter()
            self.wait_until(lambda: not window.aux.busy)
            self.assertEqual([row['path'] for row in window.search_rows], ['Nested/turtle red.md', 'Body.md'])
            window.search.clear()
            window.filter()
            self.assertEqual(window.search_results.topLevelItemCount(), 0)
            self.assertIs(window.panel_tabs.currentWidget(), window.search_panel)
            window.close()

    def test_calendar_handles_nested_duplicates_and_confirmed_creation(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Nested').mkdir()
            for path in ['2026-10-15.md', 'Nested/2026-10-15.md']:
                (root / path).write_text('# Daily')
            window = self.open_library(root)
            window.panel_tabs.setCurrentWidget(window.calendar_panel)
            self.wait_until(lambda: not window.aux.busy)
            self.assertEqual(len(window.calendar_entries['2026-10-15']), 2)
            with patch.object(qt.QInputDialog, 'getItem', return_value=('Nested/2026-10-15.md', True)):
                window.open_daily_note(qt.QDate(2026, 10, 15))
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Nested/2026-10-15.md')
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.No):
                window.open_daily_note(qt.QDate(2026, 10, 16))
            self.assertFalse((root / '2026-10-16.md').exists())
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                window.open_daily_note(qt.QDate(2026, 10, 16))
            self.wait_until(lambda: not window.progress.busy and not window.aux.busy)
            self.assertTrue((root / '2026-10-16.md').exists())
            self.assertEqual(window.history[window.index], '2026-10-16.md')
            self.assertTrue(window.viewer.edit_button.isChecked())
            window.close()

    def test_connections_open_targets_and_report_unresolved_links(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Home\n\n[[Other]] [[Missing]]')
            (root / 'Other.md').write_text('[[Home]]')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.toggle_links()
            self.wait_until(lambda: not window.connections_progress.busy)
            self.assertGreater(window.links_tree.width(), 100)
            self.assertEqual(window.links_panel.currentIndex(), 0)
            self.assertEqual(window.backlinks_tree.topLevelItem(0).text(0), 'Backlinks (1)')
            self.assertEqual(window.links_tree.topLevelItem(1).text(0), 'Outgoing links (1)')
            self.assertEqual(window.links_tree.topLevelItem(2).child(0).text(0), 'Missing')
            window.choose_connection(window.links_tree.topLevelItem(1).child(0))
            self.wait_until(lambda: not window.progress.busy and not window.connections_progress.busy)
            self.assertEqual(window.history[window.index], 'Other.md')
            window.close()

    def test_copy_collision_and_delete_resolve_unsaved_changes(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('Original')
            window = self.open_library(root)
            with patch.object(window, '_entry_destination', return_value='Copy.md'):
                window.copy_entry('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual((root / 'Copy.md').read_text(), 'Original')
            (root / 'Copy.md').write_text('Keep destination')
            with patch.object(window, '_entry_destination', return_value='Copy.md'):
                window.copy_entry('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual((root / 'Copy.md').read_text(), 'Keep destination')
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('source')
            window.viewer.editor.insertPlainText('Draft ')
            draft = window.viewer.markdown_text()
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes), \
                    patch.object(qt.QMessageBox, 'warning', side_effect=AssertionError('Unrelated delete must keep draft')):
                window.delete_entry('Copy.md')
                self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.viewer.markdown_text(), draft)
            self.assertTrue(window.viewer.is_modified)
            with patch.object(qt.QMessageBox, 'question', return_value=qt.QMessageBox.StandardButton.Yes):
                with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Cancel):
                    window.delete_entry('Home.md')
                self.assertTrue((root / 'Home.md').exists())
                with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Discard):
                    window.delete_entry('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            self.assertFalse((root / 'Home.md').exists())
            self.assertEqual(window.history, [])
            self.assertIs(window.document_stack.currentWidget(), window.welcome)
            self.assertFalse(window.up.isEnabled())
            window.close()

    def test_connections_do_not_cancel_file_search_and_close_waits_for_both(self):
        from threading import Event
        from shiboken6 import isValid
        from features.notes_library.links.connections import connections
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Home.md').write_text('# Searchable home')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            entered, release = Event(), Event()
            def slow(*args, **kwargs):
                entered.set()
                release.wait(5)
                return connections(*args, **kwargs)
            try:
                with patch('features.notes_library.links.connections.connections', side_effect=slow):
                    window.toggle_links()
                    self.wait_until(entered.is_set)
                    window.panel_tabs.setCurrentWidget(window.search_panel)
                    window.search_mode.setCurrentText('Search within Documents')
                    window.search.setText('Searchable')
                    window.filter()
                    self.wait_until(lambda: not window.aux.busy)
                    self.assertEqual([row['path'] for row in window.search_rows], ['Home.md'])
                    self.assertTrue(window.connections_progress.busy)
                    window.close()
                    self.assertTrue(isValid(window))
                    release.set()
                    self.wait_until(lambda: not isValid(window))
            finally:
                release.set()

    def test_folder_landing_notes_and_reading_positions(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Topics').mkdir()
            (root / 'Topics/Topics.md').write_text('# Topics\n\n' + '\n\n'.join(f'Paragraph {i}' for i in range(200)))
            (root / 'Other.md').write_text('# Other')
            window = self.open_library(root)
            self.assertFalse(window.items['Topics'].icon(0).isNull())
            self.assertIn('same-named note', window.items['Topics'].toolTip(0))
            self.assertFalse(window.items['Other.md'].icon(0).isNull())
            self.assertIn('File', window.items['Other.md'].toolTip(0))
            window.choose(window.items['Topics'])
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(window.history[window.index], 'Topics/Topics.md')
            bar = window.viewer.browser.verticalScrollBar()
            self.wait_until(lambda: bar.maximum() > 500)
            bar.setValue(400)
            window.open_note('Other.md')
            self.wait_until(lambda: not window.progress.busy)
            window.navigate(-1)
            self.wait_until(lambda: not window.progress.busy)
            self.assertEqual(bar.value(), 400)
            window.parent_folder()
            self.wait_until(lambda: not window.progress.busy)
            self.assertIn('Topics', window.loaded)
            window.close()

    def test_close_waits_for_cancelled_background_scan(self):
        from threading import Event
        from shiboken6 import isValid
        from commonUtils.filesystem.index import DirectoryCache
        with self.temporary_directory() as directory:
            root = Path(directory)
            window = self.open_library(root)
            entered, release = Event(), Event()
            original = DirectoryCache.get
            def slow(*args, **kwargs):
                entered.set()
                release.wait(5)
                return original(*args, **kwargs)
            try:
                with patch.object(DirectoryCache, 'get', autospec=True, side_effect=slow):
                    window.panel_tabs.setCurrentWidget(window.search_panel)
                    window.search.setText('query')
                    window.filter()
                    self.wait_until(entered.is_set)
                    window.close()
                    self.assertTrue(isValid(window))
                    self.assertTrue(window.closing)
                    release.set()
                    self.wait_until(lambda: not isValid(window))
            finally:
                release.set()

    def test_remarkable_document_uses_the_same_library_window(self):
        from features.notes_library.core.library import NotesLibrary
        from features.notebooks.documents.notebook import Notebook
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / '.obsidian').mkdir()
            (root / 'Home.md').write_text('# [[Tech]]\n')
            provider = LocalFiles(root)
            NotesLibrary(provider).create('Drawing', extension='rmdoc')
            window = NotesLibraryWindow(lambda: provider, 'Mixed documents')
            window.show()
            self.wait_until(lambda: not window.progress.busy)
            self.assertIs(window.document_stack.currentWidget(), window.welcome)
            window.open_note('Drawing.rmdoc')
            self.wait_until(lambda: not window.progress.busy)
            self.assertIsNotNone(window.canvas)
            self.assertIs(window.document_stack.currentWidget(), window.canvas)
            from desktop.browser.location_context import document_location
            self.assertEqual(document_location(window), (root / 'Drawing.rmdoc', provider))
            window.canvas.perform({'op': 'add-page'})
            self.assertTrue(window.canvas.document.dirty)
            # Library notebooks on local storage save themselves: no Save button,
            # and the change is written once input has paused.
            self.assertFalse(window.save_button.isVisible())
            from features.notes_library.document.desktop import autosave
            with patch.object(autosave, 'QUIET_MS', 0):
                window.autosave.check()
            self.wait_until(lambda: not window.canvas.busy and not window.canvas.document.dirty)
            self.assertEqual(len(Notebook.read((root / 'Drawing.rmdoc').read_bytes()).pages), 2)
            window.canvas.perform({'op': 'add-page'})
            with patch.object(qt.QMessageBox, 'question') as prompt:
                window.open_note('Home.md')
                self.wait_until(lambda: not window.canvas.busy and not window.progress.busy)
                prompt.assert_not_called()
            self.assertEqual(len(Notebook.read((root / 'Drawing.rmdoc').read_bytes()).pages), 3)
            self.assertIs(window.document_stack.currentWidget(), window.viewer)
            window.close()

    def test_formatted_wiki_heading_can_be_edited_and_saved(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / '.obsidian').mkdir()
            (root / 'Home.md').write_text('# [[Tech]]\n')
            window = NotesLibraryWindow(lambda: LocalFiles(root), 'Wiki')
            window.show()
            self.wait_until(lambda: not window.progress.busy)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            window.viewer.set_editing(True)
            window.viewer.set_edit_mode('formatted')
            editor = window.viewer.formatted_editor
            cursor = editor.textCursor()
            cursor.movePosition(qt.QTextCursor.MoveOperation.End)
            cursor.insertText(' updated')
            window.viewer.save_document()
            self.wait_until(lambda: not window.progress.busy)
            self.assertIn('[[Tech]]', (root / 'Home.md').read_text())
            self.assertIn('updated', (root / 'Home.md').read_text())
            window.close()


    def test_action_uses_only_selected_storage_context(self):
        from dataclasses import replace
        from features.notes_library.desktop.folder_actions import sources
        from features.rclone.composition.desktop_service import service
        with self.temporary_directory() as directory:
            root = Path(directory)
            self.fixture(root)
            entry = FolderEntry('Notes', local=LocalFolder(root), remote_name='Notes',
                                remote_source='rclone', remote_context=root / 'keys.conf')
            with patch.object(service.remotes, 'open', side_effect=lambda location: LocalFiles(root)) as remote:
                local_actions = actions(replace(entry, storage_scope='local'))
                remote.assert_not_called()
                self.assertEqual([action.name for action in local_actions], ['Open as Notes Library'])
                cloud_actions = actions(replace(entry, storage_scope='remote'))
                remote.assert_not_called()
                self.assertEqual(cloud_actions, [])
                with patch('features.notes_library.browser.desktop.window.open_notes') as opened:
                    local_actions[0].callback()
                    self.assertFalse(opened.call_args.kwargs['remote'])
            self.assertEqual([item[0] for item in sources(replace(entry, local=None, storage_scope='local'))], [])

    def test_workspace_library_starts_reading_and_saves_in_local_context(self):
        with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Discard):
            with self.temporary_directory() as directory:
                root = Path(directory)
                self.fixture(root)
                window = NotesLibraryWindow(lambda: LocalFiles(root), 'Notes')
                window.show()
                self.wait_until(lambda: not window.progress.busy)
                window.open_note('Home.md')
                self.wait_until(lambda: not window.progress.busy)
                self.assertTrue(window.viewer.allow_edit)
                self.assertFalse(window.viewer.edit_button.isChecked())
                window.viewer.set_editing(True)
                window.viewer.set_edit_mode('source')
                window.viewer.editor.insertPlainText('Edited locally. ')
                window.viewer.save_document()
                self.wait_until(lambda: not window.progress.busy)
                self.assertIn('Edited locally.', (root / 'Home.md').read_text(), window.viewer.status.text())
                self.assertFalse(window.viewer.is_modified)
                window.viewer.editor.insertPlainText('Unsaved ')
                # The prompt path, as on storage that cannot autosave.
                no_autosave = patch('features.notes_library.document.desktop.autosave.autosaves', return_value=False)
                no_autosave.start()
                self.addCleanup(no_autosave.stop)
                with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Cancel):
                    window.open_note('Nested/Next.md')
                    self.assertFalse(window.progress.busy)
                    self.assertFalse(window.prepare_close())
                    self.assertEqual(window.history[window.index], 'Home.md')
                with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Discard) as prompt:
                    window.open_note('Nested/Next.md')
                    self.wait_until(lambda: not window.progress.busy)
                    prompt.assert_called_once()
                self.assertTrue(window.viewer.edit_button.isChecked())
                window.viewer.editor.insertPlainText('Saved on close. ')
                with patch.object(qt.QMessageBox, 'warning', return_value=qt.QMessageBox.StandardButton.Save):
                    self.assertFalse(window.prepare_close())
                from shiboken6 import isValid
                self.wait_until(lambda: not isValid(window) or not window.progress.busy)
                self.assertIn('Saved on close.', (root / 'Nested/Next.md').read_text())

    def test_note_reads_complete_short_chunks_and_enforce_the_total_preview_limit(self):
        from contextlib import contextmanager
        from io import BytesIO
        from features.notes_library.core.library import NotesLibrary
        from features.notes_library.core.documents import MAX_NOTE
        class ShortReads(BytesIO):
            def read(self, count):
                return super().read(min(3, count))
        with self.temporary_directory() as directory:
            root = Path(directory)
            data = b'# Complete note\n'
            (root / 'Note.md').write_bytes(data)
            provider = LocalFiles(root)
            library = NotesLibrary(provider)
            @contextmanager
            def opened(path):
                with ShortReads(data) as stream:
                    yield stream
            for limit in (4, MAX_NOTE):
                with self.subTest(limit=limit), patch.object(provider, 'open', side_effect=opened), \
                        patch('features.notes_library.core.library.MAX_NOTE', limit):
                    if limit < len(data):
                        with self.assertRaisesRegex(ValueError, 'too large'):
                            library.read('Note.md')
                    else:
                        self.assertEqual(library.read('Note.md'), data)

    def fixture(self, root):
        (root/'.obsidian').mkdir();(root/'Nested').mkdir()
        (root/'Home.md').write_text('# Home\n\n[Next](Nested/Next.md)')
        (root/'Nested/Next.md').write_text('# Next\n\nA nested note.')
        (root/'.obsidian/private.md').write_text('# Hidden')
        (root/'Other.txt').write_text('Not Markdown')

    def test_location_action_and_library_host_open_library(self):
        from commonUtils.ui.document_host import register_document_host
        from features.notes_library.desktop.page import NotesLibraryPage
        with self.temporary_directory() as directory:
            root=Path(directory);self.fixture(root)
            commands=actions(FolderEntry('Notes',local=LocalFolder(root)))
            self.assertEqual([item.name for item in commands], ['Open as Notes Library'])
            host=NotesLibraryPage();host.show()
            try:
                window=commands[0].callback()
                self.wait_until(lambda:not window.progress.busy)
                self.assertIn(window,host.records)
                self.assertIsNotNone(window.search)
                self.assertEqual(window.tree.topLevelItemCount(),3)
                child=window.open_note('Home.md');self.wait_until(lambda:not child.progress.busy and child.index >= 0)
                self.assertIn('Home',child.viewer.browser.toPlainText())
                child=window.open_note('Nested/Next.md');self.wait_until(lambda:not child.progress.busy and child.index >= 0)
                self.assertIn('nested note',child.viewer.browser.toPlainText())
                window.navigate(-1);self.wait_until(lambda:not child.progress.busy)
                self.assertEqual(window.history[window.index],'Home.md')
                window.panel_tabs.setCurrentWidget(window.search_panel)
                window.search.setText('Home')
                self.assertFalse(window.items['Home.md'].isHidden())
            finally:
                self.app._commonutils_document_hosts.pop('notes_library', None)
                host.prepare_close()
                host.close()
                host.deleteLater()

    def test_plus_menu_and_new_library_creates_marked_folder_and_opens_it(self):
        from features.notes_library.desktop.page import NotesLibraryPage
        from features.notes_library.config.library_folder import LIBRARY_MARKER
        with self.temporary_directory() as directory:
            host = NotesLibraryPage(); host.show()
            try:
                with patch('features.notes_library.desktop.landing.recent_libraries', return_value=[]):
                    menu = host.new_document_chooser(host.workspace)
                    texts = [action.text() for action in menu.actions()]
                    menu.close()
                # Same order as the Git and IDE "+": Open, New, then Recent; no Clone.
                self.assertEqual(texts, ['Open Library…', 'New Library…', 'Recent', 'No recent library yet'])
                with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=directory), \
                        patch.object(qt.QInputDialog, 'getText', return_value=('Journal', True)):
                    window = host.new_library(host.workspace)
                self.assertTrue((Path(directory) / 'Journal' / LIBRARY_MARKER).is_file())
                self.wait_until(lambda: not window.progress.busy)
                self.assertIn(window, host.records)
                with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=directory), \
                        patch.object(qt.QInputDialog, 'getText', return_value=('Journal', True)), \
                        patch.object(qt.QMessageBox, 'warning') as warning:
                    self.assertIsNone(host.new_library(host.workspace))
                warning.assert_called_once()
            finally:
                self.app._commonutils_document_hosts.pop('notes_library', None)
                host.prepare_close()
                host.close()
                host.deleteLater()

    def test_remote_no_search_no_recursive_index_and_revoked_text_clears(self):
        with self.temporary_directory() as directory:
            root=Path(directory);self.fixture(root)
            provider=RemoteFiles(root)
            window=NotesLibraryWindow(lambda:provider,'Remote',remote=True)
            window.show();self.wait_until(lambda:not window.progress.busy)
            self.assertIsNone(window.library)
            self.assertIn('local copy', window.progress.message.text())
            self.assertEqual(provider.calls, [])
            self.assertTrue(provider.closed)
            window.close()

    def test_marker_file_and_escape_never_open(self):
        with self.temporary_directory() as directory:
            root=Path(directory);(root/'.obsidian').write_text('not directory')
            entry = FolderEntry('Notes', local=LocalFolder(root))
            self.assertEqual(actions(entry), [])
            (root / '.noteslibrary').touch()
            self.assertEqual([command.name for command in actions(entry)], ['Open as Notes Library'])
            (root/'.obsidian').unlink();self.fixture(root)
            window=NotesLibraryWindow(lambda:LocalFiles(root),'Notes')
            window.show();self.wait_until(lambda:not window.progress.busy)
            window.open_note('../outside.md')
            self.assertFalse(window.progress.busy)
            self.assertEqual(window.storage.data,b'')
            window.open_note('.obsidian/private.md')
            self.assertEqual(window.storage.data,b'')

    def test_closing_during_listing_waits_for_worker_and_releases_provider(self):
        from threading import Event
        from shiboken6 import isValid
        with self.temporary_directory() as directory:
            root = Path(directory);self.fixture(root)
            provider = PrivateFiles(root)
            entered, released = Event(), Event()
            original = provider.list
            def blocked(path='', **kwargs):
                entered.set()
                if not released.wait(5):raise RuntimeError('Fixture timed out')
                return original(path, **kwargs)
            with patch.object(provider, 'list', side_effect=blocked):
                window = NotesLibraryWindow(lambda: provider, 'Slow private local')
                window.show()
                try:
                    self.wait_until(entered.is_set)
                    window.close()
                    self.assertTrue(window.closing)
                    self.assertTrue(window.progress.busy)
                finally:
                    released.set()
                self.wait_until(lambda: not isValid(window) or not window.progress.busy)
                self.assertTrue(provider.closed)

    def test_late_private_read_does_not_publish_after_provider_revocation(self):
        from contextlib import contextmanager
        with self.temporary_directory() as directory:
            root = Path(directory);self.fixture(root)
            provider = PrivateFiles(root)
            window = NotesLibraryWindow(lambda: provider, 'Private local')
            window.show();self.wait_until(lambda:not window.progress.busy)
            original = provider.open
            @contextmanager
            def revoked_read(path):
                with original(path) as stream:
                    yield stream
                provider.closed = True
            with patch.object(provider, 'open', side_effect=revoked_read):
                window.open_note('Home.md')
                from shiboken6 import isValid
                self.wait_until(lambda:not isValid(window) or not window.progress.busy)
                if isValid(window):
                    self.assertEqual(window.storage.data, b'')
                    self.assertIsNone(window.viewer.document_state.source_bytes)

    def test_provider_library_embeds_load_from_memory_in_both_modes(self):
        from PIL import Image
        from urllib.parse import quote
        from commonUtils.formats.markdown.images import image_targets
        from services.documents.markdown import prepare_markdown
        for provider_kind in ('local', 'private-local'):
            with self.subTest(provider=provider_kind), self.temporary_directory() as directory:
                root = Path(directory)
                self.fixture(root)
                (root / 'Attachments').mkdir()
                embeds = []
                for kind in ('PNG', 'JPEG', 'WEBP', 'GIF'):
                    filename = 'photo #1.' + kind.lower()
                    Image.new('RGB', (800, 400), 'blue').save(root / 'Attachments' / filename, kind)
                    embeds.append('![[Attachments/' + filename + '|900]]')
                    embeds.append('![Caption.jpg](Attachments/' + quote(filename) + ')')
                    embeds.append('![Caption.jpg]\\(Attachments/' + quote(filename) + ')')
                source = '\n\n'.join(embeds) + '\n\nFollowing text'
                path = root / 'Nested/Next.md'
                path.write_text(source)
                provider = PrivateFiles(root) if provider_kind == 'private-local' else LocalFiles(root)
                with patch.object(provider, 'list_names', wraps=provider.list_names) as inventories:
                    window = NotesLibraryWindow(lambda: provider, 'Images')
                    window.show()
                    self.wait_until(lambda: not window.progress.busy)
                    window.open_note('Nested/Next.md')
                    self.wait_until(lambda: not window.progress.busy)
                    self.assertEqual(len(window.storage.resources), 4)
                    for editing in ((False,) if provider_kind == 'private-local' else (False, True)):
                        window.viewer.set_editing(editing)
                        window.viewer.set_edit_mode('formatted')
                        surface = window.viewer.formatted_editor if editing else window.viewer.browser
                        for target in image_targets(source):
                            url = surface.document().baseUrl().resolved(qt.QUrl(target))
                            image = surface.document().resource(qt.QTextDocument.ResourceType.ImageResource, url)
                            self.assertIsInstance(image, qt.QImage)
                            self.assertFalse(image.isNull(), target)
                        self.assertFalse(window.viewer.is_modified)
                    if provider_kind == 'private-local':
                        # Windows validates local link caches through list_names.
                        # Adapted local providers delegate those inventories to list.
                        self.assertEqual(provider.calls, [''] + [
                            call.args[0] for call in inventories.call_args_list])
                        window.retire()
                        self.assertEqual(window.storage.resources, {})
                    window.close()
                # Direct provider Markdown also collects wiki images, references,
                # spaces and literal hashes, ignoring fenced code.
                sibling = root / 'Nested/photo #1.png'
                Image.new('RGB', (800, 400), 'blue').save(sibling)
                direct = b'![[photo #1.png|500]]\n\n![Caption.jpg]\\(photo%20%231.png)\n\n![Reference][pic]\n\n[pic]: <photo #1.png>\n\n```\n![[absent.png]]\n```'
                _, resources = prepare_markdown(LocalFiles(root), path, data=direct)
                self.assertEqual(set(resources), {sibling.resolve()})

    def test_search_scopes_retain_independent_controls_results_and_pagination(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Plan.md').write_text('Filename result')
            (root / 'Body.md').write_text('Unique phrase in the body')
            window = self.open_library(root)
            window.panel_tabs.setCurrentWidget(window.search_panel)
            window.search_mode.setCurrentText('Search within Documents')
            window.search.setText('Unique phrase')
            window.filter()
            self.wait_until(lambda: not window.aux.busy)
            documents_input, documents_tree = window.search, window.search_results
            documents_item = documents_tree.topLevelItem(0)
            documents_tree.setCurrentItem(documents_item)
            window.search_shown = 150
            window.search_mode.setCurrentIndex(1)
            self.assertIsNot(window.search, documents_input)
            self.assertIsNot(window.search_results, documents_tree)
            self.assertEqual(window.search.text(), '')
            names_input, names_tree = window.search, window.search_results
            names_input.setText('Plan')
            window.filter()
            self.wait_until(lambda: not window.aux.busy)
            window.search_shown = 100
            names_item = names_tree.topLevelItem(0)
            names_tree.setCurrentItem(names_item)
            with patch.object(window, 'request_aux', side_effect=AssertionError('Completed scope rescanned')):
                window.panel_tabs.setCurrentWidget(window.files_panel)
                window.panel_tabs.setCurrentWidget(window.search_panel)
                self.assertIs(window.search_results.currentItem(), names_item)
                window.search_mode.setCurrentIndex(0)
                self.assertIs(window.search, documents_input)
                self.assertEqual(window.search.text(), 'Unique phrase')
                self.assertIs(window.search_results.currentItem(), documents_item)
                self.assertEqual(window.search_shown, 150)
                window.search_mode.setCurrentIndex(1)
                self.assertIs(window.search, names_input)
                self.assertEqual(window.search.text(), 'Plan')
                self.assertIs(window.search_results.currentItem(), names_item)
                self.assertEqual(window.search_shown, 100)
                window.filter_search_input(documents_input)
            window.retire()
            self.assertEqual(documents_input.text(), '')
            self.assertEqual(names_input.text(), '')
            self.assertEqual(documents_tree.topLevelItemCount(), 0)
            self.assertEqual(names_tree.topLevelItemCount(), 0)
            window.close()

    def test_late_document_scope_cannot_overwrite_filename_results(self):
        from threading import Event
        with self.temporary_directory() as directory:
            root = Path(directory)
            (root / 'Plan.md').write_text('Filename result')
            (root / 'Body.md').write_text('Unique phrase')
            window = self.open_library(root)
            window.panel_tabs.setCurrentWidget(window.search_panel)
            window.search_mode.setCurrentText('Search within Documents')
            started, release = Event(), Event()
            original = window.library.read_text
            def slow(*args, **kwargs):
                started.set()
                release.wait(5)
                return original(*args, **kwargs)
            try:
                with patch.object(window.library, 'read_text', side_effect=slow):
                    window.search.setText('Unique phrase')
                    window.filter()
                    self.wait_until(started.is_set)
                    documents_input = window.search
                    window.search_mode.setCurrentIndex(1)
                    window.search.setText('Plan')
                    window.filter()
                    release.set()
                    self.wait_until(lambda: not window.aux.busy and window.aux_pending is None)
                    self.assertEqual(window.search.text(), 'Plan')
                    self.assertEqual(documents_input.text(), 'Unique phrase')
                    self.assertEqual([row['path'] for row in window.search_rows], ['Plan.md'])
            finally:
                release.set()
                window.close()

    def test_video_embeds_have_inline_controls_in_reading_and_formatted_editing(self):
        import shutil
        with self.temporary_directory() as directory:
            root = Path(directory)
            source = '# Video\n\n![[potato.mp4]]\n\nFollowing text\n'
            (root / 'Home.md').write_text(source)
            (root / 'Media').mkdir()
            shutil.copyfile(Path(__file__).parents[4] / 'video/tests/desktop/fixtures/video/h264-aac.mp4', root / 'Media/potato.mp4')
            window = self.open_library(root)
            window.open_note('Home.md')
            self.wait_until(lambda: not window.progress.busy)
            self.wait_until(lambda: bool(window.viewer.browser.inline_videos.cards))
            self.assertEqual(len(window.viewer.browser.inline_videos.cards), 1)
            card = next(iter(window.viewer.browser.inline_videos.cards.values()))
            self.assertTrue(card.play.isVisible())
            self.assertIsNone(card.player)
            self.assertIn('Following text', window.viewer.browser.toPlainText())
            window.viewer.set_editing(True)
            self.wait_until(lambda: bool(window.viewer.formatted_editor.inline_videos.cards))
            self.assertEqual(window.viewer.markdown_text(), source)
            media = window.library.image_source('Home.md')
            transports = [transport for _, transport in media.videos.values()]
            with patch('desktop.documents.catalog.open_resource') as opened:
                window.open_note('Media/potato.mp4')
                opened.assert_called_once_with(window.provider, 'Media/potato.mp4', window)
            self.assertIsNone(card.player)
            self.assertIs(window.document_stack.currentWidget(), window.viewer)
            window.close()
            self.assertTrue(all(transport.closed.is_set() for transport in transports))
