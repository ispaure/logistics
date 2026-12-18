"""Navigation, resource boundaries and transactional EPUB metadata preservation."""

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
import json
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_STORED
from xml.etree import ElementTree as ET
from tests.mobile_runtime.books_fixture import make_book
from features.reading.epub.package import EPUBBook, BookError, OPF, DC, resolve_href
from features.reading.epub.metadata import save_metadata, package_metadata
from features.reading.epub.reader.desktop.content import chapter_html
from features.reading.epub.reader.reading_state import ReadingState


class EPUBTests(unittest.TestCase):
    def test_mobile_speech_index_retains_chapter_or_package_language(self):
        from types import SimpleNamespace
        from features.reading.epub.reader.mobile.content import indexed_chapter
        for declaration, expected in [('', 'fr'), ('xml:lang="ja"', 'ja'), ('lang="es"', 'es')]:
            book = SimpleNamespace(spine=['chapter.xhtml'], values=lambda key: ['fr'],
                read=lambda path: ('<html xmlns="http://www.w3.org/1999/xhtml" ' + declaration +
                                   '><body><p>Text 😀 intact.</p></body></html>').encode())
            _, chapter = indexed_chapter(book, 0)
            self.assertEqual(chapter.language, expected)
            self.assertEqual(chapter.text, 'Text 😀 intact.')
            self.assertEqual(chapter.length, 15)

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.path = make_book(self.folder / 'book.epub')

    def test_epub3_nested_toc_and_spine(self):
        book = EPUBBook(self.path)
        self.assertEqual(book.title, 'Sample Book')
        self.assertEqual(book.spine, ['OPS/Text/one.xhtml', 'OPS/Text/two.xhtml'])
        self.assertEqual([(ch.label, ch.depth, ch.fragment) for ch in book.chapters],
                         [('First chapter', 0, ''), ('Nested section', 1, 'nested'), ('Second chapter', 0, '')])

    def test_epub2_ncx(self):
        make_book(self.path, version='2.0', nav=False)
        book = EPUBBook(self.path)
        self.assertEqual(book.chapters[0].label, 'NCX first')
        # Older toc.ncx files use HTML entities too.
        with ZipFile(self.path) as source:
            entries = [(info, source.read(info)) for info in source.infolist()]
        with ZipFile(self.path, 'w') as target:
            for info, data in entries:
                if info.filename.endswith('.ncx'):
                    data = data.replace(b'NCX first', b'NCX&nbsp;first', 1)
                target.writestr(info, data)
        self.assertEqual(EPUBBook(self.path).chapters[0].label, 'NCX\u00a0first')
        self.assertEqual(book.chapters[1].depth, 1)

    def test_resource_boundary(self):
        self.assertEqual(resolve_href('OPS/Text/one.xhtml', '../two%20words.xhtml#part'), ('OPS/two words.xhtml', 'part'))
        for path in ('https://example.com/a', 'file:///etc/passwd', '//host/a', '../../../escape', '%2fetc/passwd', 'a\\b'):
            with self.subTest(path=path), self.assertRaises(BookError):
                resolve_href('OPS/Text/one.xhtml', path)

    def test_readable_inert_html_and_anchors(self):
        html = chapter_html(EPUBBook(self.path), 'OPS/Text/one.xhtml', foreground='#eeeeee', spacing=150)
        self.assertIn('HELLO world', html)
        self.assertIn('name="nested"', html)
        self.assertNotIn('danger()', html)
        self.assertNotIn('color:red', html)
        self.assertNotIn('ns0:', html)

    def test_html_entities_in_navigation_and_sectioned_chapters_load(self):
        # Older EPUBs use &nbsp; in chapters and the nav document. Loading the book
        # measures sections inside the chapter, so it must accept them as the renderer does.
        with ZipFile(self.path) as source:
            entries = [(info, source.read(info)) for info in source.infolist()]
        nav = next(info.filename for info, _ in entries if 'nav' in info.filename and info.filename.endswith('html'))
        changed = []
        with ZipFile(self.path, 'w') as target:
            for info, data in entries:
                if info.filename in ('OPS/Text/one.xhtml', nav):
                    patched = data.replace(b'</body>', b'<p>Fin&nbsp;&mdash;&nbsp;suite</p></body>', 1)
                    changed.append(patched != data)
                    data = patched
                target.writestr(info, data)
        self.assertEqual(changed, [True, True])
        book = EPUBBook(self.path)
        self.assertEqual([chapter.fragment for chapter in book.chapters], ['', 'nested', ''])
        self.assertIn(('OPS/Text/one.xhtml', 'nested'), book.section_offsets)

    def test_xhtml_named_entities_do_not_need_an_external_dtd(self):
        from types import SimpleNamespace
        book = SimpleNamespace(read=lambda path: b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>A&nbsp;B &copy; &amp; C</p></body></html>')
        html = chapter_html(book, 'chapter', foreground='#111111', spacing=150)
        self.assertIn('A\u00a0B © &amp; C', html)

    def test_second_reader_cannot_overwrite_first_metadata_save(self):
        first, second = EPUBBook(self.path), EPUBBook(self.path)
        save_metadata(first, {'title': ['First saved title']})
        with self.assertRaisesRegex(BookError, 'changed on disk'):
            save_metadata(second, {'title': ['Stale reader title']})
        self.assertEqual(EPUBBook(self.path).title, 'First saved title')

    def test_saving_through_symlink_updates_target_and_preserves_link(self):
        alias = self.folder / 'alias.epub'
        alias.symlink_to(self.path)
        save_metadata(EPUBBook(alias), {'title': ['Via alias']})
        self.assertTrue(alias.is_symlink())
        self.assertEqual(EPUBBook(self.path).title, 'Via alias')

    def test_save_preserves_resources_unknown_metadata_and_backups(self):
        original = self.path.read_bytes()
        with ZipFile(self.path) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        book, backup = save_metadata(EPUBBook(self.path), {'title': ['New Title'], 'creator': ['New Author', 'Second Author'],
                                                         'subject': ['New tag'], 'description': ['A description']})
        self.assertEqual(backup.read_bytes(), original)
        self.assertEqual(book.title, 'New Title')
        self.assertEqual(book.values('creator'), ['New Author', 'Second Author'])
        self.assertIn(b'custom comment', book.package_bytes)
        self.assertIn(b'xmlns:custom="urn:books-test"', book.package_bytes)
        self.assertIn(b'Preserve me', book.package_bytes)
        self.assertEqual(book.values('identifier'), ['urn:test:book'])
        with ZipFile(self.path) as archive:
            self.assertEqual(archive.infolist()[0].filename, 'mimetype')
            self.assertEqual(archive.infolist()[0].compress_type, ZIP_STORED)
            self.assertEqual(archive.comment, b'keep archive comment')
            for name, data in entries.items():
                if name != book.package_path:
                    self.assertEqual(archive.read(name), data)
        self.assertFalse(any(node.get('property') == 'file-as' for node in book.metadata_node))
        _, other_backup = save_metadata(book, {'title': ['Another title']})
        self.assertNotEqual(backup, other_backup)
        self.assertEqual(backup.read_bytes(), original)

    def test_external_change_rejected(self):
        book = EPUBBook(self.path)
        with ZipFile(self.path, 'a') as archive:
            archive.writestr('added', 'changed elsewhere')
        changed = self.path.read_bytes()
        with self.assertRaisesRegex(BookError, 'changed on disk'):
            save_metadata(book, {'title': ['Overwrite']})
        self.assertEqual(self.path.read_bytes(), changed)

    def test_cancel_and_replace_failure_preserve_original(self):
        original = self.path.read_bytes()
        with self.assertRaises(BookError):
            save_metadata(EPUBBook(self.path), {'title': ['Cancelled']}, cancelled=lambda: True)
        with patch('features.reading.epub.metadata.os.replace', side_effect=OSError('Cannot replace')):
            with self.assertRaises(OSError):
                save_metadata(EPUBBook(self.path), {'title': ['Cancelled']})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.folder.glob('.*.epub')))

    def test_cancellation_mid_save_and_backup_failure_keep_original(self):
        original = self.path.read_bytes()
        checks = [0]
        def cancel():
            checks[0] += 1
            return checks[0] >= 7
        with self.assertRaisesRegex(BookError, 'cancelled'):
            save_metadata(EPUBBook(self.path), {'title': ['Cancelled mid-save']}, cancelled=cancel)
        with patch('features.reading.epub.metadata.shutil.copymode', side_effect=[None, OSError('Backup permissions')]):
            with self.assertRaises(OSError):
                save_metadata(EPUBBook(self.path), {'title': ['Backup failed']})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.folder.glob('book.epub.bak*')))
        self.assertFalse(list(self.folder.glob('.*.epub')))

    def test_corrupted_backup_aborts_metadata_publication(self):
        import shutil
        original = self.path.read_bytes()
        copy_mode = shutil.copymode
        def corrupt_backup(source, target):
            result = copy_mode(source, target)
            if Path(target).name.startswith(self.path.name + '.bak'):
                Path(target).write_bytes(b'incomplete backup')
            return result
        with patch('features.reading.epub.metadata.shutil.copymode', side_effect=corrupt_backup):
            with self.assertRaisesRegex(BookError, 'backup'):
                save_metadata(EPUBBook(self.path), {'title': ['Must not publish']})
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.folder.glob('book.epub.bak*')))
        self.assertFalse(list(self.folder.glob('.*.epub')))

    def test_replaced_backup_path_is_preserved_and_never_admits_publication(self):
        from commonUtils.filesystem.snapshots import verified_file_snapshot
        for kind in ('different-bytes', 'same-bytes', 'link'):
            with self.subTest(replacement=kind):
                path = make_book(self.folder / (kind + '.epub'))
                original = path.read_bytes()
                external = self.folder / (kind + '-external')
                external.write_bytes(b'another writer owns this content')
                observed = {}
                def replace_backup(backup, **kwargs):
                    backup = Path(backup)
                    parked = backup.with_name(backup.name + '.owned')
                    backup.rename(parked)
                    if kind == 'link':
                        backup.symlink_to(external)
                    else:
                        backup.write_bytes(original if kind == 'same-bytes' else external.read_bytes())
                    observed.update(path=backup, parked=parked, content=backup.read_bytes())
                    return verified_file_snapshot(backup, **kwargs)
                with patch('commonUtils.filesystem.snapshots.verified_file_snapshot', side_effect=replace_backup):
                    with self.assertRaisesRegex(BookError, 'backup'):
                        save_metadata(EPUBBook(path), {'title': ['Must not publish']})
                self.assertEqual(path.read_bytes(), original)
                self.assertTrue(observed['path'].exists())
                self.assertEqual(observed['path'].read_bytes(), observed['content'])
                self.assertEqual(observed['parked'].read_bytes(), original)
                self.assertEqual(observed['path'].is_symlink(), kind == 'link')
                self.assertEqual(external.read_bytes(), b'another writer owns this content')
                self.assertFalse(list(self.folder.glob('.*.epub')))

    def test_required_fields_and_refinement_removal(self):
        book = EPUBBook(self.path)
        with self.assertRaises(BookError):
            package_metadata(book, {'title': []})
        metadata = ET.fromstring(package_metadata(book, {'creator': []})).find(f'{{{OPF}}}metadata')
        self.assertIsNone(metadata.find(f'{{{DC}}}creator'))
        self.assertFalse(any(node.get('refines') == '#author' for node in metadata))

    def test_resource_limit_and_drm(self):
        with patch('features.reading.epub.package.MAX_RESOURCE', 10), self.assertRaises(BookError):
            EPUBBook(self.path)
        with ZipFile(self.path, 'a') as archive:
            archive.writestr('META-INF/encryption.xml', '''<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"
              xmlns:e="http://www.w3.org/2001/04/xmlenc#"><e:EncryptedData><e:CipherData>
              <e:CipherReference URI="OPS/Text/one.xhtml"/></e:CipherData></e:EncryptedData></encryption>''')
        with self.assertRaisesRegex(BookError, 'DRM'):
            EPUBBook(self.path)

    def test_separate_reading_state_and_invalid_json(self):
        first = ReadingState(self.path, folder=self.folder / 'state')
        second = ReadingState(self.folder / 'other.epub', folder=self.folder / 'state')
        first.save({'position': .5})
        second.save({'position': .25})
        self.assertEqual(first.load()['position'], .5)
        self.assertEqual(second.load()['position'], .25)
        first.path.write_text('invalid')
        self.assertEqual(first.load(), {})

    def test_oversized_bookmarks_preserve_the_last_readable_state(self):
        state = ReadingState(self.path, folder=self.folder / 'state')
        state.save({'position': .5})
        before = state.path.read_bytes()
        bookmarks = [dict(label='😀' * 8192, path='OPS/Text/one.xhtml', position=.5)
                     for _ in range(5)]
        with self.assertRaisesRegex(ValueError, 'exceeds'):
            state.save({'position': .75, 'bookmarks': bookmarks})
        self.assertEqual(state.path.read_bytes(), before)
        self.assertEqual(state.load(), {'position': .5})

    def test_reading_state_enforces_limit_when_size_metadata_is_stale(self):
        from types import SimpleNamespace
        state = ReadingState(self.path, folder=self.folder / 'state')
        state.path.parent.mkdir()
        state.path.write_text(json.dumps({'position': .5, 'padding': 'x' * (128 * 1024)}))
        before = state.path.read_bytes()
        with patch.object(Path, 'stat', return_value=SimpleNamespace(st_size=0, st_mode=0)):
            self.assertEqual(state.load(), {})
        self.assertEqual(state.path.read_bytes(), before)

    def test_thumbnail_progress_supports_legacy_state_and_live_updates(self):
        from features.reading.epub.file_type import EPUBFile
        with patch('features.reading.epub.reader.reading_state.cache_directory', return_value=self.folder / 'cache'):
            state = ReadingState(self.path)
            item = EPUBFile(self.path)
            self.assertEqual(item.browser_thumbnail_badge(), '')
            state.save({'path': 'OPS/Text/two.xhtml', 'position': .5})
            item.browser_thumbnail((100, 140))
            self.assertEqual(item.browser_thumbnail_badge(), 'Ch 2/2')
            state.save({'path': 'OPS/Text/one.xhtml', 'chapter': 0, 'chapters': 2})
            self.assertEqual(item.browser_thumbnail_badge(), 'Ch 1/2')
            self.assertEqual(ReadingState(self.path).badge(), 'Ch 1/2')
            state.path.write_text('{"chapter":true,"chapters":2}')
            self.assertEqual(ReadingState(self.path).badge(), '')
            state.path.write_text('broken')
            self.assertEqual(item.browser_thumbnail_badge(), '')
