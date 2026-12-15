"""Incremental suggestions and floating list helpers use disposable libraries."""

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
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from commonUtils.tests.qt_test_case import QtTestCase
from unittest.mock import patch
import zipfile

import pyzipper

from commonUtils.filesystem.local_access import protect_local_root
from features.reading.comics.metadata.catalog import LibraryCatalog, split_values
from features.reading.comics.metadata.comic_document import ComicDocument


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'comic.cbz'
        self.catalog = LibraryCatalog(self.root)

    def comic(self, path=None, writer='Alice, Bob', publisher='Publisher'):
        with zipfile.ZipFile(path or self.path, 'w') as archive:
            archive.writestr('01.png', b'original pages')
            archive.writestr('ComicInfo.xml', f'<ComicInfo><Writer>{writer}</Writer><Publisher>{publisher}</Publisher></ComicInfo>')

    def require_reusable_revision(self):
        info = self.path.stat()
        if (os.name != 'posix' or not info.st_dev or not info.st_ino
                or info.st_ctime_ns % 1_000_000_000 == 0):
            self.skipTest('The test filesystem does not provide a reusable revision')

    def count_zip_opens(self):
        return patch.object(zipfile.ZipFile, '__init__', autospec=True, side_effect=zipfile.ZipFile.__init__)

    def test_cold_scan_opens_once_and_warm_scan_opens_no_archives(self):
        self.comic()
        self.require_reusable_revision()
        with self.count_zip_opens() as opened:
            cold = self.catalog.refresh()
            self.assertEqual(opened.call_count, 1)
            opened.reset_mock()
            warm = LibraryCatalog(self.root).refresh()
            opened.assert_not_called()
        self.assertEqual((cold['count'], cold['parsed'], cold['errors']), (1, 1, []))
        self.assertEqual((warm['count'], warm['parsed'], warm['errors']), (1, 0, []))
        self.assertEqual(cold['suggestions'], warm['suggestions'])

    def test_unchanged_archives_skip_xml_and_changed_deleted_new_files_refresh(self):
        self.comic()
        self.require_reusable_revision()
        first = self.catalog.refresh()
        self.assertEqual(first['suggestions']['Writer'], ['Alice', 'Bob'])
        before = self.catalog.path.read_bytes()
        with self.count_zip_opens() as opened:
            cached = self.catalog.refresh()
        opened.assert_not_called()
        self.assertEqual(cached['parsed'], 0)
        self.assertEqual(before, self.catalog.path.read_bytes())
        ComicDocument(self.path).save({'Writer': 'Carol'})
        extra = self.root / 'extra.CBZ'
        self.comic(extra, 'Dave')
        updated = self.catalog.refresh()
        self.assertEqual(updated['parsed'], 2)
        self.assertEqual(updated['suggestions']['Writer'], ['Carol', 'Dave'])
        self.path.unlink()
        self.assertEqual(self.catalog.refresh()['suggestions']['Writer'], ['Dave'])
        data = json.loads(self.catalog.path.read_text())
        self.assertEqual(set(data['files']), {'extra.CBZ'})
        self.assertEqual(data['files']['extra.CBZ'][0][2:4], [extra.stat().st_size, extra.stat().st_mtime_ns])
        self.assertEqual(data['suggestions']['Writer'], ['Dave'])

    def test_compact_cache_stores_only_unique_nonempty_autofill_values(self):
        self.comic(writer='Repeated author')
        document = ComicDocument(self.path)
        document.save({'Series': 'Do not cache this series', 'Title': 'Do not cache this title'})
        extra = self.root / 'extra.cbz'
        extra.write_bytes(self.path.read_bytes())
        self.catalog.refresh()
        data = json.loads(self.catalog.path.read_text())
        self.assertEqual(set(data['suggestions']), {'Writer', 'Publisher'})
        self.assertEqual(data['suggestions']['Writer'], ['Repeated author'])
        self.assertEqual(data['files']['comic.cbz'][1], {'Writer': [0], 'Publisher': [0]})
        text = self.catalog.path.read_text()
        self.assertEqual(text.count('Repeated author'), 1)
        self.assertNotIn('Do not cache', text)
        self.assertNotIn('metadata_sha256', text)
        self.assertNotIn('Inker', text)
        self.assertNotIn(': ', text)

    def test_legacy_caches_rebuild_from_archives(self):
        self.comic()
        signature = self.path.stat()
        self.catalog.path.parent.mkdir()
        old_record = {
            'signature': [signature.st_size, signature.st_mtime_ns, signature.st_ctime_ns,
                          signature.st_dev, signature.st_ino],
            'metadata_sha256': 'obsolete hash',
            'fields': {'Writer': 'Stale writer', 'Publisher': 'Publisher', 'Series': 'Unused'},
        }
        pooled_record = [signature.st_mtime_ns, signature.st_size, {'Writer': [0]}]
        for version in (1, 2, 3):
            with self.subTest(version=version):
                old = {'version': version, 'files': {'comic.cbz': old_record if version == 1 else pooled_record},
                       'suggestions': {'Writer': ['Stale writer']}}
                self.catalog.path.write_text(json.dumps(old))
                with self.count_zip_opens() as opened:
                    result = self.catalog.refresh()
                self.assertEqual(opened.call_count, 1)
                self.assertEqual(result['parsed'], 1)
                self.assertEqual(result['suggestions'], {'Writer': ['Alice', 'Bob'], 'Publisher': ['Publisher']})
                data = json.loads(self.catalog.path.read_text())
                self.assertEqual(data['version'], self.catalog.VERSION)
                self.assertNotIn('Stale writer', self.catalog.path.read_text())

    def test_weak_revision_reopens_archive_on_each_scan(self):
        self.comic()

        def whole_second_revision(info):
            return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns,
                    info.st_ctime_ns // 1_000_000_000 * 1_000_000_000)

        with patch('features.reading.comics.metadata.catalog._revision', side_effect=whole_second_revision):
            self.catalog.refresh()
            before = json.loads(self.catalog.path.read_text())
            self.assertIsNone(before['files']['comic.cbz'][0])
            with self.count_zip_opens() as opened:
                result = self.catalog.refresh()
            self.assertEqual(opened.call_count, 1)
            self.assertEqual(result['parsed'], 1)
            self.assertEqual(result['suggestions']['Writer'], ['Alice', 'Bob'])

    def test_in_place_edit_with_restored_mtime_invalidates_cached_fields(self):
        self.comic(writer='Alice')
        self.catalog.refresh()
        before = self.path.stat()
        changed = self.root / 'changed.zip'
        self.comic(changed, writer='Carol')
        self.path.write_bytes(changed.read_bytes())
        os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
        after = self.path.stat()
        self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns),
                         (before.st_ino, before.st_size, before.st_mtime_ns))
        with self.count_zip_opens() as opened:
            result = self.catalog.refresh()
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(result['suggestions']['Writer'], ['Carol'])
        self.assertEqual(result['errors'], [])

    def test_protected_replacement_with_same_size_and_mtime_evicts_cached_fields(self):
        replacement = self.root / 'replacement.zip'
        with pyzipper.AESZipFile(replacement, 'w') as archive:
            archive.writestr('ComicInfo.xml', '<ComicInfo><Writer>Private writer</Writer></ComicInfo>')
            archive.setpassword(b'test-only')
            archive.setencryption(pyzipper.WZ_AES, nbits=256)
            archive.writestr('01.png', b'protected page')
        self.comic()
        with zipfile.ZipFile(self.path, 'a') as archive:
            archive.comment = bytes(replacement.stat().st_size - self.path.stat().st_size)
        self.assertEqual(self.catalog.refresh()['suggestions']['Writer'], ['Alice', 'Bob'])
        before = self.path.stat()
        os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
        replacement.replace(self.path)
        after = self.path.stat()
        self.assertEqual((after.st_size, after.st_mtime_ns), (before.st_size, before.st_mtime_ns))
        with self.count_zip_opens() as opened, patch.object(zipfile.ZipFile, 'open') as member_opened:
            result = self.catalog.refresh()
        self.assertEqual(opened.call_count, 1)
        member_opened.assert_not_called()
        self.assertEqual(result, {'suggestions': {}, 'count': 0, 'parsed': 0, 'errors': []})
        self.assertEqual(json.loads(self.catalog.path.read_text())['files'], {})

    def test_ambiguous_metadata_evicts_cached_fields(self):
        self.comic()
        self.catalog.refresh()
        with zipfile.ZipFile(self.path, 'a') as archive:
            archive.writestr('nested/comicinfo.xml', '<ComicInfo><Writer>Ambiguous</Writer></ComicInfo>')
        result = self.catalog.refresh()
        self.assertEqual(result['suggestions'], {})
        self.assertEqual(result['count'], 0)
        self.assertIn('Multiple ComicInfo.xml', result['errors'][0])
        self.assertEqual(json.loads(self.catalog.path.read_text())['files'], {})

    def test_new_storage_boundary_evicts_cached_fields(self):
        self.comic()
        self.require_reusable_revision()
        self.catalog.refresh()
        self.addCleanup(protect_local_root(self, self.path, 'Protected by its storage provider'))
        with self.count_zip_opens() as opened:
            result = self.catalog.refresh()
        opened.assert_not_called()
        self.assertEqual(result['suggestions'], {})
        self.assertIn('Protected by its storage provider', result['errors'][0])
        self.assertEqual(json.loads(self.catalog.path.read_text())['files'], {})

    def test_replacement_during_scan_discards_both_cold_and_cached_candidates(self):
        self.comic()
        for had_cache in (False, True):
            with self.subTest(had_cache=had_cache):
                if had_cache:
                    self.assertEqual(self.catalog.refresh()['suggestions']['Writer'], ['Alice', 'Bob'])
                extra = self.root / 'extra.cbz'
                self.comic(extra, writer='Other')
                replacement = self.root / 'replacement.zip'
                self.comic(replacement, writer='New')
                read_member = zipfile.ZipFile.open

                def replace_earlier_archive(archive, member, *args, **kwargs):
                    if Path(archive.filename) == extra:
                        replacement.replace(self.path)
                    return read_member(archive, member, *args, **kwargs)

                with patch.object(zipfile.ZipFile, 'open', replace_earlier_archive):
                    result = self.catalog.refresh()
                self.assertEqual(result['suggestions']['Writer'], ['Other'])
                self.assertEqual(result['count'], 1)
                self.assertIn('Archive changed during indexing', result['errors'][0])
                self.assertEqual(set(json.loads(self.catalog.path.read_text())['files']), {'extra.cbz'})
                self.assertEqual(self.catalog.refresh()['suggestions']['Writer'], ['New', 'Other'])
                self.comic()
                extra.unlink()

    def test_empty_metadata_keeps_only_change_tracking_and_is_reused(self):
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('01.png', b'original pages')
        self.require_reusable_revision()
        self.catalog.refresh()
        data = json.loads(self.catalog.path.read_text())
        self.assertEqual(data['suggestions'], {})
        self.assertEqual(data['files']['comic.cbz'][1], {})
        with self.count_zip_opens() as opened:
            self.assertEqual(self.catalog.refresh()['parsed'], 0)
        opened.assert_not_called()

    def test_bad_pooled_reference_rebuilds_only_the_affected_file(self):
        self.comic()
        self.require_reusable_revision()
        extra = self.root / 'extra.cbz'
        self.comic(extra, 'Carol')
        self.catalog.refresh()
        data = json.loads(self.catalog.path.read_text())
        data['files']['comic.cbz'][1]['Writer'] = [-1]
        self.catalog.path.write_text(json.dumps(data))
        with self.count_zip_opens() as opened:
            result = self.catalog.refresh()
        self.assertEqual(result['parsed'], 1)
        self.assertEqual(opened.call_count, 1)
        self.assertEqual(Path(opened.call_args.args[1].name), self.path)
        self.assertEqual(result['suggestions']['Writer'], ['Alice', 'Bob', 'Carol'])

    def test_whitespace_normalizes_new_and_cached_suggestions_without_changing_xml(self):
        self.comic(writer='Alice  Writer, Bob', publisher='Publisher&#10;')
        self.require_reusable_revision()
        before = self.path.read_bytes()
        result = self.catalog.refresh()
        self.assertEqual(result['suggestions']['Publisher'], ['Publisher'])
        self.assertEqual(result['suggestions']['Writer'], ['Alice Writer', 'Bob'])
        data = json.loads(self.catalog.path.read_text())
        data['suggestions']['Publisher'] = ['  Publisher\r\n', 'Publisher']
        data['files']['comic.cbz'][1]['Publisher'] = [0, 1]
        self.catalog.path.write_text(json.dumps(data))
        with self.count_zip_opens() as opened:
            warm = self.catalog.refresh()
        opened.assert_not_called()
        self.assertEqual(warm['suggestions']['Publisher'], ['Publisher'])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(json.loads(self.catalog.path.read_text())['version'], self.catalog.VERSION)

    def test_tags_are_indexed_from_standard_xml_field(self):
        self.comic()
        ComicDocument(self.path).save({'Tags': 'One tag, Second tag'})
        self.assertEqual(self.catalog.refresh()['suggestions']['Tags'], ['One tag', 'Second tag'])

    def test_index_reads_only_metadata_and_preserves_archive_bytes(self):
        self.comic()
        before = self.path.read_bytes()
        original_open = zipfile.ZipFile.open
        opened = []
        def open_member(archive, member, *args, **kwargs):
            opened.append(member.filename if isinstance(member, zipfile.ZipInfo) else member)
            return original_open(archive, member, *args, **kwargs)
        with patch.object(zipfile.ZipFile, 'open', open_member):
            self.catalog.refresh()
        self.assertEqual(opened, ['ComicInfo.xml'])
        self.assertEqual(before, self.path.read_bytes())

    def test_corrupt_cache_bad_archive_and_write_failure_are_recoverable(self):
        self.comic()
        self.catalog.path.parent.mkdir()
        self.catalog.path.write_text('invalid JSON')
        broken = self.root / 'broken.cbz'
        broken.write_bytes(b'not a zip')
        with patch('commonUtils.persistence.atomic.os.replace', side_effect=PermissionError('read only')):
            result = self.catalog.refresh()
        self.assertEqual(result['suggestions']['Writer'], ['Alice', 'Bob'])
        self.assertEqual(result['count'], 1)
        self.assertEqual(len(result['errors']), 2)
        self.assertFalse(list(self.catalog.path.parent.glob('*.tmp')))
        self.assertEqual(self.catalog.refresh()['parsed'], 1)

    def test_cancelled_index_keeps_previous_cache_and_skips_links_data_folder(self):
        self.comic()
        self.catalog.refresh()
        before = self.catalog.path.read_bytes()
        (self.root / 'link.cbz').symlink_to(self.path)
        self.comic(self.catalog.path.parent / 'ignored.cbz', 'Ignored')
        self.assertEqual(self.catalog.refresh()['count'], 1)
        self.assertIsNone(self.catalog.refresh(lambda: True))
        self.assertEqual(self.catalog.path.read_bytes(), before)

    def test_list_normalization_preserves_order_and_deduplicates(self):
        self.assertEqual(split_values(' A, B\nC\r\nA, , B '), ['A', 'B', 'C'])


class PopupTests(QtTestCase):
    def setUp(self):
        from commonUtils.ui import pyside as qt
        self.app = qt.QApplication.instance() or qt.QApplication([])

    def form(self, values=None):
        from features.reading.comics.metadata.desktop.form import MetadataForm
        form = MetadataForm()
        form.load_values(values or [{field: '' for field in form.editors}])
        self.addCleanup(form.deleteLater)
        return form

    def test_three_modes_preserve_untouched_values_and_update_one_pending_field(self):
        from commonUtils.ui import pyside as qt
        form = self.form()
        values = {field: '' for field in form.editors}
        values['Writer'] = 'Alice,Bob'
        form.load_values([values])
        form.set_suggestions({'Writer': ['Alice', 'Bob', 'Carol']})
        form.open_list('Writer')
        popup = form.popup
        self.assertTrue(popup.windowFlags() & qt.Qt.WindowType.Popup)
        self.assertEqual([popup.tabs.tabText(i) for i in range(3)], ['Lists', 'Check', 'Text'])
        for tab in range(3):
            popup.tabs.setCurrentIndex(tab)
        self.assertEqual(form.changes(), {})
        popup.tabs.setCurrentIndex(0)
        popup.available.item(0).setSelected(True)
        popup._add()
        self.assertEqual(form.changes(), {'Writer': 'Alice, Bob, Carol'})
        popup.tabs.setCurrentIndex(1)
        item = next(popup.checks.item(i) for i in range(popup.checks.count()) if popup.checks.item(i).text() == 'Bob')
        item.setCheckState(qt.Qt.CheckState.Unchecked)
        self.assertEqual(form.changes(), {'Writer': 'Alice, Carol'})
        popup.tabs.setCurrentIndex(2)
        popup.text.setPlainText('New\nOther, New')
        self.assertEqual(form.changes(), {'Writer': 'New, Other'})
        popup.close()
        self.assertTrue(form.editors['Writer'].property('pendingChange'))
        form.revert_field('Writer')
        self.assertEqual(form.editors['Writer'].text(), 'Alice,Bob')
        self.assertFalse(form.changes())

    def test_suggestion_refresh_preserves_pending_values_and_removes_stale_dropdown_items(self):
        form = self.form()
        form.editors['Publisher'].setEditText('Pending')
        form.set_suggestions({'Publisher': ['Old', 'Existing']})
        self.assertEqual(form.changes(), {'Publisher': 'Pending'})
        form.set_suggestions({'Publisher': ['New']})
        self.assertEqual(form.editors['Publisher'].currentText(), 'Pending')
        self.assertEqual(form.editors['Publisher'].findData('Old'), -1)
        self.assertGreaterEqual(form.editors['Publisher'].findData('New'), 0)
        self.assertEqual(form.changes(), {'Publisher': 'Pending'})

    def test_publisher_display_is_normalized_while_original_xml_value_is_retained(self):
        from features.reading.comics.metadata.desktop.widgets import editor_value
        form = self.form()
        values = {field: '' for field in form.editors}
        values['Publisher'] = '  Publisher\n'
        form.load_values([values])
        form.set_suggestions({'Publisher': ['Publisher']})
        self.assertEqual(form.editors['Publisher'].currentText(), 'Publisher')
        self.assertEqual(editor_value(form.editors['Publisher']), values['Publisher'])
        self.assertFalse(form.changes())

    def test_characters_display_lines_preserve_original_and_save_comma_separated_edits(self):
        from features.reading.comics.metadata.desktop.widgets import editor_value
        form = self.form()
        values = {field: '' for field in form.editors}
        values['Characters'] = 'Pepper,  Carrot'
        form.load_values([values])
        editor = form.editors['Characters']
        form.resize(770, 550)
        form.setCurrentIndex(1)
        form.show()
        self.app.processEvents()
        self.assertGreater(editor.height(), 60)
        self.assertEqual(editor.toPlainText(), 'Pepper\nCarrot')
        self.assertEqual(editor_value(editor), values['Characters'])
        self.assertFalse(form.changes())
        editor.setPlainText('Pepper\nCarrot, New character')
        self.assertEqual(form.changes(), {'Characters': 'Pepper, Carrot, New character'})
        form.revert_field('Characters')
        self.assertEqual(editor.toPlainText(), 'Pepper\nCarrot')
        self.assertEqual(editor_value(editor), values['Characters'])
        self.assertFalse(form.changes())

    def test_mixed_popup_open_is_noop_new_values_and_clear_are_explicit(self):
        form = self.form()
        first = {field: '' for field in form.editors}
        second = dict(first, Tags='Original')
        form.load_values([first, second])
        form.open_list('Tags')
        self.assertEqual(form.changes(), {})
        popup = form.popup
        popup._clear()
        self.assertEqual(form.changes(), {'Tags': ''})
        form.revert_field('Tags')
        popup.new_value.setText('New tag')
        popup._new()
        self.assertEqual(form.changes(), {'Tags': 'New tag'})
        popup._clear()
        self.assertEqual(form.changes(), {'Tags': ''})
        popup.close()
