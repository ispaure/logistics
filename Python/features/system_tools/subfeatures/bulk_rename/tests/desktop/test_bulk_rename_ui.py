"""Qt rename widget previews asynchronously and applies only selected files."""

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
from dataclasses import replace
from threading import Event
from pathlib import Path
import json
import time
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import patch
from commonUtils.ui import pyside as qt
from features.system_tools.subfeatures.bulk_rename.desktop.widget import BulkRenameWidget
from features.system_tools.subfeatures.bulk_rename.desktop.window import open_bulk_rename
from commonUtils.filesystem.rename import RenameRules


class BulkRenameWidgetTests(QtTestCase):
    def setUp(self):
        self.app = qt.QApplication.instance() or qt.QApplication([])
        self.temp = self.temporary_directory()
        self.root = Path(self.temp.name).resolve()
        self.first = self.root / 'page2.txt';self.first.write_text('two')
        self.second = self.root / 'page10.txt';self.second.write_text('ten')
        self.widget = BulkRenameWidget(self.root)
        self.preview_interval = self.widget.preview_timer.interval()
        # Debounce timing has a dedicated case; workflow tests await real workers.
        self.widget.preview_timer.setInterval(0)
        self.widget.resize(1280, 900)
        self.widget.show()
        self.addCleanup(self._close)
        self.wait_idle()

    def _close(self):
        self.widget.preview_timer.stop()
        self.widget.progress.request_cancel()
        self.wait_idle()
        self.widget.close()
        self.widget.deleteLater()
        self.app.processEvents()

    def wait_idle(self, widget=None):
        widget = self.widget if widget is None else widget

        def settled():
            if widget.progress.busy or widget.preview_timer.isActive():
                return False
            # Flush queued initial singleShots and finished signals once more.
            self.app.processEvents()
            return not widget.progress.busy and not widget.preview_timer.isActive()

        self.wait_until(settled, timeout=8, message='Rename UI worker did not finish')

    def test_rules_resize_hide_and_reflow_without_resetting(self):
        self.widget.controls.fields['prefix'].setText('keep_')
        self.wait_idle()
        self.widget.resize(680, 550)
        for _ in range(12):
            self.app.processEvents()
        self.assertLessEqual(self.widget.width(), 680)
        self.assertLess(self.widget.controls._columns, 4)
        self.assertGreaterEqual(self.widget.table.header().sectionSize(0), 100)
        self.assertGreaterEqual(self.widget.table.header().sectionSize(1), 100)
        before = self.widget.table.height()
        self.widget.rules_toggle.setChecked(False)
        self.app.processEvents()
        self.assertGreater(self.widget.table.height(), before)
        self.assertEqual(self.widget.controls.fields['prefix'].text(), 'keep_')
        self.widget.rules_toggle.setChecked(True)
        self.app.processEvents()
        self.assertEqual(self.widget.controls.fields['prefix'].text(), 'keep_')

    def test_wide_window_shows_all_rule_groups_without_scrolling(self):
        self.widget.resize(1600, 1000)
        for _ in range(12):
            self.app.processEvents()
        scroll = self.widget.controls.parentWidget().parentWidget()
        self.assertEqual(scroll.verticalScrollBar().maximum(), 0)
        self.assertGreaterEqual(self.widget.controls._columns, 5)
        for section in self.widget.controls._sections:
            self.assertTrue(section.isVisible())
            self.assertLessEqual(section.mapTo(self.widget.controls, qt.QPoint()).y() + section.height(),
                                 scroll.viewport().height())

    def test_footer_actions_remain_visible_at_narrow_width(self):
        widget = self.widget
        widget.resize(680, 650)
        for _ in range(12):
            self.app.processEvents()
        rectangles = []
        for button in (widget.preview_button, widget.reset_button, widget.undo_button, widget.rename_button):
            self.assertTrue(widget.action_area.isAncestorOf(button))
            self.assertTrue(button.isVisible())
            rectangle = qt.QRect(button.mapTo(widget.action_area, qt.QPoint()), button.size())
            self.assertTrue(widget.action_area.rect().contains(rectangle))
            for previous in rectangles:
                self.assertFalse(rectangle.intersects(previous), 'Footer actions overlap')
            rectangles.append(rectangle)

    def test_menu_actions_follow_preview_readiness_and_reuse_rule_controls(self):
        from features.system_tools.subfeatures.bulk_rename.desktop.menus import build_menus
        host = qt.QMainWindow()
        menus = build_menus(host, self.widget)
        self.addCleanup(host.deleteLater)
        menus['Rename'].aboutToShow.emit()
        rename = menus['Rename'].actions()[-1]
        self.assertFalse(rename.isEnabled())
        self.widget.controls.fields['prefix'].setText('new_')
        self.wait_idle()
        menus['Rename'].aboutToShow.emit()
        self.assertTrue(rename.isEnabled())
        self.assertFalse(menus['Rename'].actions()[2].isEnabled())
        menus['Rename'].actions()[1].trigger()
        self.wait_idle()
        self.assertEqual(self.widget.controls.fields['prefix'].text(), '')
        menus['Rename'].aboutToShow.emit()
        self.assertFalse(rename.isEnabled())

    def wait_folder_visible(self, path):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.app.processEvents()
            index = self.widget.folder_model.index(str(path))
            rectangle = self.widget.folder_tree.visualRect(index)
            if (index.isValid() and not rectangle.isEmpty() and self.widget.folder_tree.viewport().rect().intersects(rectangle)
                    and self.widget._folder_reveal_pending is None):
                return index
            time.sleep(.005)
        self.fail(f'Folder did not become visible in tree: {path}; '
                  f'pending={self.widget._folder_reveal_pending}; index_valid={index.isValid()}; '
                  f'row={rectangle.getRect()}; viewport={self.widget.folder_tree.viewport().rect().getRect()}; '
                  f'current={self.widget.folder_model.filePath(self.widget.folder_tree.currentIndex())}')

    def test_preview_bolds_changed_spans_and_prioritizes_filename_columns(self):
        from features.system_tools.subfeatures.bulk_rename.desktop.preview import RenamePreviewDelegate, preview_details
        for original, proposed, tooltip, ranges in (
            ('😀page2.txt', '😀page🦊.txt', '😀page🦊.txt', [(6, 2)]),
            ('old-page.txt', 'page.txt', 'page.txt\nRemoved: old-', []),
            ('aXbYc.txt', 'abc.txt', 'abc.txt\nRemoved: X · Y', []),
            ('page.txt', 'page.txt', 'page.txt', []),
            ('page.txt', '<b>page.txt', '<b>page.txt', [(0, 3)]),
            ('a\nb.txt', 'a\nb.txt', 'a\nb.txt', [(1, 1)]),
        ):
            with self.subTest(original=original, proposed=proposed):
                actual_tooltip, formats = preview_details(original, proposed)
                self.assertEqual(actual_tooltip, tooltip)
                self.assertEqual([(span.start, span.length) for span in formats], ranges)
                for span in formats:
                    self.assertEqual(span.format.fontWeight(), qt.QFont.Weight.Bold)
        self.assertIsInstance(self.widget.table.itemDelegateForColumn(1),RenamePreviewDelegate)
        header = self.widget.table.header()
        for column in (0,1):
            self.assertEqual(header.sectionResizeMode(column),qt.QHeaderView.ResizeMode.Stretch)
            self.assertGreater(self.widget.table.columnWidth(column), self.widget.table.columnWidth(2))
        self.widget.controls.set_rules(RenameRules(prefix='New_'))
        self.wait_idle()
        row = self.widget.table.topLevelItem(0)
        self.assertEqual(row.text(1),'New_'+row.text(0))
        self.assertEqual(row.toolTip(1),row.text(1))
        self.assertTrue(self.first.exists())

    def test_preview_reuses_row_diff_during_paint_and_unchanged_plans(self):
        from features.system_tools.subfeatures.bulk_rename.desktop import preview

        table = self.widget.table
        row = table.topLevelItem(0)
        index = table.indexFromItem(row, 1)
        with patch.object(preview, 'SequenceMatcher', wraps=preview.SequenceMatcher) as matcher:
            self.widget.controls.set_rules(RenameRules(prefix='😀', remove_digits=True))
            self.wait_idle()
            self.assertEqual(matcher.call_count, table.topLevelItemCount())
            self.assertEqual(row.toolTip(1), '😀page.txt\nRemoved: 2')

            self.widget.request_preview()
            self.wait_idle()
            self.assertEqual(matcher.call_count, table.topLevelItemCount())

            option = qt.QStyleOptionViewItem()
            option.initFrom(table)
            option.rect = qt.QRect(0, 0, 240, 30)
            image = qt.QImage(option.rect.size(), qt.QImage.Format.Format_ARGB32)
            image.fill(qt.Qt.GlobalColor.transparent)
            delegate = table.itemDelegateForColumn(1)
            set_formats = qt.QTextLayout.setFormats
            painted_ranges = []

            def record_formats(layout, formats):
                painted_ranges.append([(span.start, span.length) for span in formats])
                set_formats(layout, formats)

            painter = qt.QPainter(image)
            try:
                with patch.object(qt.QTextLayout, 'setFormats', record_formats):
                    for _ in range(10):
                        delegate.paint(painter, option, index)
            finally:
                painter.end()
            self.assertEqual(painted_ranges, [[(0, 2)]] * 10)
            self.assertEqual(matcher.call_count, table.topLevelItemCount())

            self.widget.controls.set_rules(RenameRules())
            self.wait_idle()
            self.assertEqual(row.toolTip(1), row.text(0))
            self.assertEqual(index.data(preview.PREVIEW_FORMATS_ROLE), ())
            self.assertEqual(matcher.call_count, table.topLevelItemCount())

    def test_root_load_is_observed_even_when_model_finishes_immediately(self):
        original = qt.QFileSystemModel.setRootPath

        def immediate_load(model, path):
            index = original(model, path)
            model.directoryLoaded.emit(path)
            return index

        with patch.object(qt.QFileSystemModel, 'setRootPath', immediate_load):
            widget = BulkRenameWidget(self.root)
        # No event processing: an early root notification must already be saved.
        self.assertIn(Path(widget._tree_anchor), widget._loaded_tree_directories)
        widget.preview_timer.stop()
        widget.close()
        widget.deleteLater()
        self.app.processEvents()

    def test_navigation_keeps_parent_siblings_and_existing_expanded_branches(self):
        parent = self.root / 'Parent'
        child = parent / 'Child'
        sibling = parent / 'Sibling'
        unrelated = self.root / 'Unrelated'
        for path in (child, sibling, unrelated / 'Leaf'):
            path.mkdir(parents=True)
        self.widget.load_directory(self.root)
        self.wait_idle()
        self.wait_folder_visible(self.root)
        original_root = self.widget.folder_tree.rootIndex()
        original_model_root = self.widget.folder_model.rootPath()
        unrelated_index = self.widget.folder_model.index(str(unrelated))
        self.widget.folder_tree.expand(unrelated_index)
        self.widget.load_directory(child)
        self.wait_idle()
        child_index = self.wait_folder_visible(child)
        self.assertEqual(self.widget.folder_tree.rootIndex(), original_root)
        self.assertEqual(self.widget.folder_model.rootPath(), original_model_root)
        self.assertEqual(self.widget.folder_tree.currentIndex(), child_index)
        self.assertEqual(Path(self.widget.folder_model.filePath(child_index.parent())), parent)
        self.assertTrue(self.widget.folder_tree.isExpanded(child_index.parent()))
        sibling_index = self.widget.folder_model.index(str(sibling))
        self.assertTrue(sibling_index.isValid())
        self.assertFalse(self.widget.folder_tree.visualRect(sibling_index).isEmpty())
        self.assertTrue(self.widget.folder_tree.isExpanded(self.widget.folder_model.index(str(unrelated))))
        # Clicking a sibling still opens its file list, without moving the tree root.
        self.widget.folder_tree.clicked.emit(sibling_index)
        self.wait_idle()
        self.wait_folder_visible(sibling)
        self.assertEqual(self.widget.directory, sibling)
        self.assertEqual(self.widget.folder_tree.rootIndex(), original_root)
        self.widget.up_button.click()
        self.wait_idle()
        self.wait_folder_visible(parent)
        self.assertEqual(self.widget.directory, parent)
        self.assertTrue(self.widget.folder_tree.isExpanded(self.widget.folder_model.index(str(unrelated))))

    def test_folder_reveal_retries_before_the_model_creates_its_index(self):
        self.wait_folder_visible(self.root)
        self.widget._folder_reveal_pending = self.root
        self.widget._folder_reveal_timer.stop()
        with patch.object(self.widget.folder_model, 'index', return_value=qt.QModelIndex()):
            self.widget._reveal_current_folder()
        self.assertTrue(self.widget._folder_reveal_timer.isActive())
        self.wait_folder_visible(self.root)
        self.assertIsNone(self.widget._folder_reveal_pending)

    def test_folder_reveal_loads_ancestors_before_requesting_a_missing_child(self):
        self.wait_folder_visible(self.root)
        child = self.root / 'Deferred child'
        child.mkdir()
        model = self.widget.folder_model
        original_index = model.index
        original_can_fetch = model.canFetchMore
        original_fetch = model.fetchMore
        requested = set()

        def index(path, *args):
            if path == str(child) and self.root not in requested:
                return qt.QModelIndex()
            return original_index(path, *args)

        def can_fetch(index):
            path = Path(model.filePath(index))
            return (path == self.root and path not in requested) or original_can_fetch(index)

        def fetch(index):
            requested.add(Path(model.filePath(index)))
            original_fetch(index)

        # QFileSystemModel may have an ancestor index before it has loaded the
        # children. Retrying only the missing leaf never starts that load.
        with patch.object(model, 'index', side_effect=index), \
                patch.object(model, 'canFetchMore', side_effect=can_fetch), \
                patch.object(model, 'fetchMore', side_effect=fetch):
            self.widget._folder_reveal_pending = child
            self.widget._reveal_current_folder()
            self.assertIn(self.root, requested)
            self.wait_folder_visible(child)

    def test_empty_folder_stays_visible_and_async_loads_do_not_reopen_collapsed_branches(self):
        empty = self.root / 'Empty'
        empty.mkdir()
        self.widget.load_directory(empty)
        self.wait_idle()
        index = self.wait_folder_visible(empty)
        self.assertEqual(self.widget.table.topLevelItemCount(), 0)
        self.assertEqual(self.widget.folder_tree.currentIndex(), index)
        self.assertIsNone(self.widget._folder_reveal_pending)
        self.widget.folder_tree.collapse(index.parent())
        self.widget._folder_directory_loaded(str(empty))
        self.widget._folder_directory_loaded(str(self.root))
        self.assertFalse(self.widget.folder_tree.isExpanded(index.parent()))


    def test_preview_apply_and_undo_use_background_work_and_preserve_data(self):
        self.assertEqual(len(self.widget.selected_paths()), 2)
        self.widget.controls.fields['prefix'].setText('new_')
        self.assertFalse(self.widget.rename_button.isEnabled())
        self.wait_idle()
        self.assertTrue(self.widget.rename_button.isEnabled())
        self.assertTrue(self.first.exists())
        self.assertFalse((self.root / 'new_page2.txt').exists())
        self.assertTrue(self.widget.apply())
        self.assertFalse(self.widget.controls.isEnabled())
        self.wait_idle()
        self.assertEqual((self.root / 'new_page2.txt').read_text(), 'two')
        self.assertEqual((self.root / 'new_page10.txt').read_text(), 'ten')
        self.assertTrue(self.widget.undo_button.isEnabled())
        self.assertFalse(self.widget.rename_button.isEnabled())
        self.assertTrue(self.widget.undo())
        self.wait_idle()
        self.assertEqual(self.first.read_text(), 'two')
        self.assertEqual(self.second.read_text(), 'ten')
        self.assertFalse(self.widget.undo_button.isEnabled())

    def test_undo_can_retry_after_rollback_but_not_after_incomplete_recovery(self):
        from commonUtils.filesystem import rename as rename_utils
        widget = self.widget
        widget.controls.fields['prefix'].setText('new_')
        self.wait_idle()
        self.assertTrue(widget.apply())
        self.wait_idle()

        renamed_first = self.root / 'new_page2.txt'
        renamed_second = self.root / 'new_page10.txt'
        original = rename_utils._rename_exclusive

        def fail_undo(source, target):
            if target == self.first:
                raise OSError('Could not restore original name')
            return original(source, target)

        with patch.object(rename_utils, '_rename_exclusive', side_effect=fail_undo):
            widget.undo_button.click()
            self.wait_idle()
        self.assertIn('Batch rolled back.', widget.status.text())
        self.assertTrue(widget.undo_button.isEnabled())
        self.assertEqual(renamed_first.read_text(), 'two')
        self.assertEqual(renamed_second.read_text(), 'ten')

        def fail_undo_and_rollback(source, target):
            if target == renamed_first:
                raise OSError('Could not restore renamed path')
            return fail_undo(source, target)

        with patch.object(rename_utils, '_rename_exclusive', side_effect=fail_undo_and_rollback):
            widget.undo_button.click()
            self.wait_idle()
        status = widget.status.text()
        self.assertIn('Manual recovery required:', status)
        self.assertNotIn('Batch rolled back.', status)
        self.assertFalse(widget.undo_button.isEnabled())
        staged, = self.root.glob('.bulk-rename-*')
        self.assertIn(f'{staged} → {renamed_first}: Could not restore renamed path', status)
        self.assertEqual(staged.read_text(), 'two')

    def test_selection_conflicts_and_invalid_regex_block_rename(self):
        self.widget.controls.set_rules(RenameRules(name_mode='fixed', fixed_name='same'))
        self.wait_idle()
        self.assertFalse(self.widget.rename_button.isEnabled())
        self.assertIn('errors', self.widget.status.text())
        self.widget.table.clearSelection()
        self.widget.table.topLevelItem(0).setSelected(True)
        self.wait_idle()
        self.assertTrue(self.widget.rename_button.isEnabled())
        self.assertEqual(len(self.widget.plan.entries), 1)
        self.widget.controls.fields['regex_pattern'].setText('[')
        self.wait_idle()
        self.assertFalse(self.widget.rename_button.isEnabled())
        self.assertIn('unterminated', self.widget.status.text())
        self.assertTrue(self.first.exists())

    def test_superseded_preview_does_not_enable_outdated_rename(self):
        from features.system_tools.subfeatures.bulk_rename.desktop import widget as module
        old_entered, release_old, new_entered, release_new = (Event() for _ in range(4))
        original = module.plan_renames
        initial_plan = self.widget.plan
        published = []
        self.widget.preview_ready.connect(lambda *args: published.append(args))

        def delayed(paths, rules, **kwargs):
            entered, release = (old_entered, release_old) if rules.prefix == 'old_' else (new_entered, release_new)
            entered.set()
            if not release.wait(5):
                raise TimeoutError('Preview barrier was not released')
            return original(paths, rules, **kwargs)

        with patch.object(module, 'plan_renames', side_effect=delayed):
            try:
                self.widget.controls.fields['prefix'].setText('old_')
                self.wait_until(old_entered.is_set)
                self.widget.controls.fields['prefix'].setText('latest_')
                self.assertFalse(self.widget.rename_button.isEnabled())
                release_old.set()
                # The replacement worker starts only after the old completion
                # has been handled. Hold it so an invalid transient plan is visible.
                self.wait_until(new_entered.is_set)
                self.assertIs(self.widget.plan, initial_plan)
                self.assertFalse(published)
                self.assertFalse(self.widget.rename_button.isEnabled())
            finally:
                release_old.set()
                release_new.set()
                self.wait_idle()
        self.assertTrue(all(entry.target.name.startswith('latest_') for entry in self.widget.plan.entries))
        self.assertEqual(len(self.widget.plan.entries), 2)
        self.assertTrue(self.widget.rename_button.isEnabled())
        self.assertEqual(len(published), 1)

    def test_rule_changes_are_debounced_into_one_latest_preview(self):
        from features.system_tools.subfeatures.bulk_rename.desktop import widget as module
        self.assertGreater(self.preview_interval, 0)
        self.widget.preview_timer.setInterval(self.preview_interval)
        with patch.object(module, 'plan_renames', wraps=module.plan_renames) as planned:
            self.widget.controls.fields['prefix'].setText('old_')
            self.widget.controls.fields['prefix'].setText('latest_')
            self.assertTrue(self.widget.preview_timer.isActive())
            self.assertFalse(self.widget.rename_button.isEnabled())
            planned.assert_not_called()
            self.wait_idle()
        planned.assert_called_once()
        self.assertEqual(planned.call_args.args[1].prefix, 'latest_')
        self.assertTrue(self.widget.rename_button.isEnabled())

    def test_selection_and_rule_previews_keep_layout_scroll_and_selection_stable(self):
        from features.system_tools.subfeatures.bulk_rename.desktop import widget as module
        for index in range(100):
            (self.root / f'sample{index}.txt').write_text('sample')
        self.widget.resize(1000, 800)
        self.widget.load_directory(self.root)
        self.wait_idle()
        self.widget.table.clearSelection()
        item = self.widget.table.topLevelItem(50)
        self.widget.table.setCurrentItem(item)
        item.setSelected(True)
        self.wait_idle()
        self.widget.table.verticalScrollBar().setValue(200)
        self.widget.table.horizontalScrollBar().setValue(100)
        self.app.processEvents()
        table_rect = self.widget.table.geometry()
        controls_rect = self.widget.controls.parentWidget().parentWidget().geometry()
        button_rect = self.widget.preview_button.geometry()
        selection = self.widget.selected_paths()
        vertical = self.widget.table.verticalScrollBar().value()
        horizontal = self.widget.table.horizontalScrollBar().value()
        entered, release = Event(), Event()
        original = module.plan_renames
        def delayed(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise TimeoutError('Preview barrier was not released')
            return original(*args, **kwargs)
        with patch.object(module, 'plan_renames', side_effect=delayed) as planned:
            try:
                self.widget.controls.fields['remove_digits'].setChecked(True)
                self.wait_until(entered.is_set)
                self.app.processEvents()
                self.assertTrue(self.widget.progress.busy)
                self.assertTrue(self.widget.progress.isHidden())
                self.assertEqual(self.widget.table.geometry(), table_rect)
                self.assertEqual(self.widget.controls.parentWidget().parentWidget().geometry(), controls_rect)
                self.assertEqual(self.widget.preview_button.geometry(), button_rect)
                self.assertEqual(self.widget.selected_paths(), selection)
            finally:
                release.set()
                self.wait_idle()
        planned.assert_called_once()
        self.assertEqual(self.widget.table.geometry(), table_rect)
        self.assertEqual(self.widget.controls.parentWidget().parentWidget().geometry(), controls_rect)
        self.assertEqual(self.widget.preview_button.geometry(), button_rect)
        self.assertEqual(self.widget.table.verticalScrollBar().value(), vertical)
        self.assertEqual(self.widget.table.horizontalScrollBar().value(), horizontal)
        self.assertEqual(self.widget.selected_paths(), selection)
        self.assertIs(self.widget.table.currentItem(), item)

    def test_quiet_preview_can_be_cancelled_from_existing_preview_button(self):
        from features.system_tools.subfeatures.bulk_rename.desktop import widget as module
        entered, release = Event(), Event()
        original = module.plan_renames
        def delayed(*args, **kwargs):
            entered.set()
            if not release.wait(5):
                raise TimeoutError('Preview barrier was not released')
            return original(*args, **kwargs)
        with patch.object(module, 'plan_renames', side_effect=delayed) as planned:
            try:
                self.widget.request_preview()
                self.wait_until(entered.is_set)
                self.assertEqual(self.widget.preview_button.text(), 'Cancel preview')
                self.assertTrue(self.widget.preview_button.isEnabled())
                self.widget.preview_button.click()
                self.assertTrue(self.widget.progress.cancelled.is_set())
                self.assertTrue(self.widget.progress.busy)
            finally:
                release.set()
                self.wait_idle()
        planned.assert_called_once()
        self.assertEqual(self.widget.preview_button.text(), 'Preview')
        self.assertIn('cancelled', self.widget.status.text())
        self.assertFalse(self.widget.rename_button.isEnabled())

    def test_json_presets_round_trip_and_bad_preset_is_atomic(self):
        preset = self.root / 'rules.json'
        expected = RenameRules(prefix='Photo_', number_mode='suffix', number_padding=3)
        self.widget.controls.set_rules(expected)
        self.wait_idle()
        with patch.object(qt.QFileDialog, 'getSaveFileName', return_value=(str(preset), '')):
            self.assertTrue(self.widget.save_preset())
        self.widget.controls.set_rules(RenameRules())
        self.wait_idle()
        with patch.object(qt.QFileDialog, 'getOpenFileName', return_value=(str(preset), '')):
            self.assertTrue(self.widget.load_preset())
        self.assertEqual(self.widget.controls.rules(), expected)
        self.wait_idle()
        preset.write_text(json.dumps({'prefix': 'wrong_', 'remove_first': 'bad'}))
        with patch.object(qt.QFileDialog, 'getOpenFileName', return_value=(str(preset), '')):
            self.assertFalse(self.widget.load_preset())
        self.assertEqual(self.widget.controls.rules(), expected)

    def test_explicit_paths_limit_initial_scope(self):
        window = open_bulk_rename(paths=[self.first])
        self.wait_idle(window.renamer)
        self.assertEqual(window.renamer.selected_paths(), (self.first,))
        window.close()
        self.app.processEvents()

    def test_closing_busy_widget_requests_cancel_and_waits_for_rollback(self):
        from commonUtils.filesystem import rename as renameUtils
        self.widget.controls.fields['prefix'].setText('new_')
        self.wait_idle()
        entered, release = Event(), Event()
        original = renameUtils._rename_exclusive
        def delayed(source, target):
            if source == self.first:
                entered.set()
                release.wait(3)
            return original(source, target)
        with patch.object(renameUtils, '_rename_exclusive', side_effect=delayed):
            try:
                self.widget.apply()
                self.wait_until(entered.is_set, timeout=3)
                self.assertFalse(self.widget.can_close())
                self.assertTrue(self.widget.progress.busy)
            finally:
                release.set()
                self.wait_idle()
        self.assertTrue(self.widget.can_close())
        self.assertEqual(self.first.read_text(), 'two')
        self.assertEqual(self.second.read_text(), 'ten')
        self.assertFalse(list(self.root.glob('.bulk-rename-*')))

    def test_parent_window_close_waits_for_child_rename_to_cancel(self):
        from commonUtils.filesystem import rename as renameUtils
        host = qt.QMainWindow()
        host.show()
        window = open_bulk_rename(paths=[self.first, self.second], parent=host)
        renamer = window.renamer
        entered, release = Event(), Event()
        original = renameUtils._rename_exclusive
        def delayed(source, target):
            if source == self.first:
                entered.set()
                release.wait(3)
            return original(source, target)
        try:
            self.wait_idle(renamer)
            renamer.controls.fields['prefix'].setText('new_')
            self.wait_idle(renamer)
            with patch.object(renameUtils, '_rename_exclusive', side_effect=delayed):
                renamer.apply()
                self.wait_until(entered.is_set, timeout=3)
                self.assertFalse(host.close())
                self.assertTrue(host.isVisible())
                self.assertTrue(renamer.progress.busy)
                release.set()
                self.wait_until(lambda: not host.isVisible())
                self.assertEqual(self.first.read_text(), 'two')
                self.assertEqual(self.second.read_text(), 'ten')
        finally:
            release.set()
            # A failure before releasing the worker must still drain it before
            # destroying its parent and the filesystem fixture.
            self.wait_until(host.close, timeout=8)
            host.deleteLater()
            self.app.processEvents()

    def test_stale_source_error_keeps_ui_and_files_available(self):
        self.widget.controls.fields['prefix'].setText('new_')
        self.wait_idle()
        self.first.write_text('edited after preview')
        self.widget.apply()
        self.wait_idle()
        self.assertIn('changed since preview', self.widget.status.text())
        self.assertEqual(self.first.read_text(), 'edited after preview')
        self.assertFalse(self.widget.rename_button.isEnabled())


class FolderTreeLayoutTests(QtTestCase):
    """Exercise tree layout without starting a rename scan and preview."""

    def setUp(self):
        self.app = qt.QApplication.instance()

    def test_late_model_layout_preserves_visible_selection_but_respects_manual_scroll(self):
        from features.system_tools.subfeatures.bulk_rename.desktop.folder_tree import FolderTree
        model = qt.QStandardItemModel()
        parent = qt.QStandardItem('Parent')
        model.appendRow(parent)
        for number in range(80):
            parent.appendRow(qt.QStandardItem(f'Folder {number}'))
        tree = FolderTree(model)
        self.addCleanup(tree.deleteLater)
        self.addCleanup(tree.close)
        tree.resize(300, 200)
        tree.show()
        parent_index = model.index(0, 0)
        tree.expand(parent_index)
        index = model.index(60, 0, parent_index)
        tree.setCurrentIndex(index)
        tree.scrollTo(index)
        self.app.processEvents()
        def visible():
            rectangle = tree.visualRect(tree.currentIndex())
            return not rectangle.isEmpty() and tree.viewport().rect().intersects(rectangle)
        self.assertTrue(visible())
        # Model sorting can adjust scrolling after the reveal request finishes.
        model.layoutAboutToBeChanged.emit()
        tree.verticalScrollBar().setValue(0)
        model.layoutChanged.emit()
        self.wait_until(visible, message='Late model layout hid the selected folder')
        # A user who already scrolled away should keep their chosen position.
        tree.verticalScrollBar().setValue(0)
        self.assertFalse(tree.viewport().rect().intersects(tree.visualRect(index)))
        model.layoutAboutToBeChanged.emit()
        model.layoutChanged.emit()
        self.app.processEvents()
        self.assertEqual(tree.verticalScrollBar().value(), 0)
        tree.scrollTo(index)
        self.assertTrue(visible())
        model.layoutAboutToBeChanged.emit()
        tree.collapse(parent_index)
        model.layoutChanged.emit()
        self.app.processEvents()
        self.assertFalse(tree.isExpanded(parent_index))

    def test_late_model_layout_keeps_a_deep_folder_horizontally_visible(self):
        from features.system_tools.subfeatures.bulk_rename.desktop.folder_tree import FolderTree
        model = qt.QStandardItemModel()
        parent = model.invisibleRootItem()
        for number in range(13):
            folder = qt.QStandardItem(f'Folder {number}')
            parent.appendRow(folder)
            parent = folder
        index = parent.index()
        tree = FolderTree(model)
        self.addCleanup(tree.deleteLater)
        self.addCleanup(tree.close)
        tree.setHeaderHidden(True)
        tree.setHorizontalScrollMode(qt.QAbstractItemView.ScrollMode.ScrollPerPixel)
        tree.resize(200, 300)
        tree.show()
        tree.expandAll()
        tree.setColumnWidth(0, 400)
        tree.setCurrentIndex(index)
        self.app.processEvents()
        tree.horizontalScrollBar().setValue(200)
        self.app.processEvents()

        def visible():
            rectangle = tree.visualRect(index)
            return not rectangle.isEmpty() and tree.viewport().rect().intersects(rectangle)

        self.assertTrue(visible())
        # Qt's scrollTo can align the column's left edge, leaving the indented
        # folder entirely to the right of a narrow viewport after layout.
        model.layoutAboutToBeChanged.emit()
        model.layoutChanged.emit()
        self.app.processEvents()
        self.assertTrue(visible(), f'Layout hid the folder: {tree.visualRect(index).getRect()}')


class BulkRenameActionTests(unittest.TestCase):
    """Action routing needs paths and a host double, not a live rename widget."""

    def test_opt_in_browser_provider_uses_selection_and_refreshes_after_rename(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from features.system_tools.subfeatures.bulk_rename.desktop.browser_actions import bulk_rename_actions
        first = Path("/synthetic/page2.txt")
        browser = MagicMock()
        context = SimpleNamespace(selection=(SimpleNamespace(path=first),), widget=browser, browser=browser)
        actions = bulk_rename_actions(None, context)
        self.assertEqual(actions[0].title, 'Bulk Rename…')
        self.assertEqual(actions[0].category, 'rename')
        with patch('features.system_tools.subfeatures.bulk_rename.desktop.browser_actions.open_bulk_rename') as opened:
            actions[0].run(context)
            opened.assert_called_once_with(paths=[first], parent=browser.window())
            callback = opened.return_value.renamer.renamed.connect.call_args.args[0]
            callback(None)
            browser.refresh.assert_called_once_with()
        self.assertEqual(bulk_rename_actions(None, SimpleNamespace(selection=())), ())
        from feature_registry.application import registry
        with patch.object(registry, 'is_feature_enabled', return_value=False) as enabled:
            self.assertEqual(bulk_rename_actions(None, context), ())
        enabled.assert_called_once_with('system_tools.bulk_rename')
