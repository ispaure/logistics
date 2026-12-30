"""Files dropped on open Notes Library documents: links, board cards, notebook pictures, refusals."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt
from features.notes_library.files import drops
from features.notes_library.core.library import NotesLibrary
from ui_toolkit.qt.documents.file_drops import REFUSED_TITLE

TEST_STAGE = TestStage.REGRESSION

FILES = ['Home.md', 'a/doc.pdf', 'b/x/doc.pdf', 'c/x/doc.pdf', 'pic.png', 'n/Note.md', 'm/Note.md',
         'odd [1].pdf', 'only.pdf']


def library_files(root, names=FILES):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('x')


def picture(fmt='PNG', size=(40, 24)):
    image = qt.QImage(*size, qt.QImage.Format.Format_RGB32)
    image.fill(qt.QColor('tomato'))
    data = qt.QByteArray()
    buffer = qt.QBuffer(data)
    buffer.open(qt.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, fmt)
    buffer.close()
    return bytes(data)


def no_prompts(case):
    """Answer every message box with Discard, so a test never leaves a dialog on screen."""
    discard = qt.QMessageBox.StandardButton.Discard
    for kind in ('question', 'warning', 'information', 'critical'):
        case.enterContext(patch.object(qt.QMessageBox, kind, return_value=discard))
    case.enterContext(patch.object(qt.QMessageBox, 'exec', return_value=int(discard.value)))
    case.enterContext(patch.object(qt.QDialog, 'exec', return_value=0))
    case.enterContext(patch.object(qt.QFileDialog, 'getSaveFileName', return_value=('', '')))
    case.enterContext(patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=''))


class LinkResolutionTests(TestCase):
    def test_shortest_unique_suffix_resolves_back_to_the_dropped_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library_files(root)
            library = NotesLibrary(LocalFiles(root))
            expected = {
                'only.pdf': '[[only.pdf]]',             # unique: bare name
                'a/doc.pdf': '[[a/doc.pdf]]',           # three doc.pdf: shortest unique suffix
                'b/x/doc.pdf': '[[b/x/doc.pdf]]',       # x/doc.pdf is shared with c/x/doc.pdf
                'pic.png': '![[pic.png]]',              # pictures are embedded
                'n/Note.md': '[[n/Note]]',              # notes drop .md
            }
            for path, link in expected.items():
                with self.subTest(path=path):
                    text = drops.prepare_links(library, [path])
                    self.assertEqual(text, link)
                    target = text.lstrip('!')[2:-2]
                    self.assertEqual(library.link('m/Note.md', target)[0], path)
            self.assertEqual(drops.prepare_links(library, ['only.pdf', 'pic.png']), '[[only.pdf]]\n![[pic.png]]')

    def test_links_are_relative_to_a_library_inside_a_folder(self):
        by_name = {'doc.pdf': ['Vault/a/doc.pdf', 'Vault/b/doc.pdf'], 'one.pdf': ['Vault/one.pdf']}
        self.assertEqual(drops.wiki_link('Vault/a/doc.pdf', by_name, 'Vault'), '[[a/doc.pdf]]')
        self.assertEqual(drops.wiki_link('Vault/one.pdf', by_name, 'Vault'), '[[one.pdf]]')
        # A file the inventory skipped (hidden folder) still gets a working spelling.
        self.assertEqual(drops.wiki_link('Vault/x/new.pdf', by_name, 'Vault'), '[[new.pdf]]')

    def test_names_a_wiki_link_cannot_hold_get_a_markdown_link(self):
        link = drops.wiki_link('odd [1].pdf', {})
        self.assertEqual(link, '[odd \\[1\\]](<odd%20%5B1%5D.pdf>)')
        self.assertEqual(drops.wiki_link('a|b.png', {}), '![a|b](<a%7Cb.png>)')
        self.assertEqual(drops.link_label('![[pic.png]]'), 'pic.png')

    def test_what_each_document_accepts(self):
        drops.check_drop('markdown', 'a/doc.pdf')
        drops.check_drop('canvas', 'a/doc.pdf')
        drops.check_drop('notebook', 'photo.JPG')
        for target, name, directory in (('markdown', 'Folder', True), ('notebook', 'doc.pdf', False),
                                        ('notebook', 'clip.mp4', False), (None, 'doc.pdf', False)):
            with self.subTest(target=target, name=name), self.assertRaises(drops.DropRefused):
                drops.check_drop(target, name, directory=directory)
        self.assertEqual(drops.drop_target('x/Board.bettercanvas'), 'board')
        self.assertEqual(drops.drop_target('Note.MD'), 'markdown')
        self.assertIsNone(drops.drop_target('Base.base'))


class AttachmentTests(TestCase):
    def test_attachment_folder_follows_the_vault_setting(self):
        from features.notes_library.config.library_folder import attachment_folder
        cases = [(None, 'Notes/Trip'), ('/', ''), ('', ''), ('./', 'Notes/Trip'), ('./files', 'Notes/Trip/files'),
                 ('Attachments', 'Attachments'), ('Assets/img/', 'Assets/img'), ('../../outside', 'Notes/Trip')]
        for setting, folder in cases:
            with self.subTest(setting=setting):
                self.assertEqual(attachment_folder('', 'Notes/Trip/Day 1.md', setting), folder)
        self.assertEqual(attachment_folder('Vault', 'Vault/n/a.md', 'Attachments'), 'Vault/Attachments')
        self.assertEqual(attachment_folder('Vault', 'Vault/n/a.md', '/'), 'Vault')

    def test_outside_files_are_copied_without_replacing_anything(self):
        from features.notes_library.files.attachments import import_file
        with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            library_files(root, ['Notes/Day.md'])
            library = NotesLibrary(LocalFiles(root))
            source = Path(outside) / 'Scan.png'
            source.write_bytes(picture())
            # No setting: beside the note, like Add image or video.
            self.assertEqual(import_file(library, 'Notes/Day.md', source), 'Notes/Scan.png')
            self.assertEqual(import_file(library, 'Notes/Day.md', source), 'Notes/Scan (2).png')
            (root / '.obsidian').mkdir()
            (root / '.obsidian' / 'app.json').write_text(json.dumps({'attachmentFolderPath': 'Files/In'}))
            self.assertEqual(import_file(library, 'Notes/Day.md', source), 'Files/In/Scan.png')
            self.assertEqual((root / 'Files/In/Scan.png').read_bytes(), source.read_bytes())
            self.assertEqual(drops.prepare_links(library, ['Files/In/Scan.png']), '![[In/Scan.png]]')

    def test_external_paths_are_relative_to_the_receiving_library(self):
        from features.notes_library.config.library_folder import LibrarySettings, save_settings
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            provider = LocalFiles(root)
            for folder, target in [('Work', 'Assets'), ('Home', 'Images/2026')]:
                library_files(root / folder, ['Day.md', 'Existing/info.pdf'])
                library = NotesLibrary(provider, folder)
                save_settings(library, LibrarySettings.in_folder(target))
            for folder, target, other in [('Home', 'Images/2026', 'Work'), ('Work', 'Assets', 'Home')]:
                library = NotesLibrary(provider, folder)
                existing = root / folder / 'Existing/info.pdf'
                source = root / other / 'Day.md'
                result = drops.prepare_drop(library, 'markdown', folder + '/Day.md', [existing, source], local=True)
                self.assertEqual(result.copied, (f'{folder}/{target}/Day.md',))
                self.assertIn('[[info.pdf]]', result.content)
                self.assertFalse((root / folder / target / 'info.pdf').exists())
                self.assertEqual((root / result.copied[0]).read_bytes(), source.read_bytes())

    def test_library_settings_choose_the_attachment_folder(self):
        from features.notes_library.files.attachments import attachments_for
        from features.notes_library.config.library_folder import (
            LibrarySettings, clean_folder, read_settings, save_settings)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library_files(root, ['Notes/Day.md'])
            # An older library: an empty marker file, which becomes the settings folder.
            (root / '.noteslibrary').write_bytes(b'')
            (root / '.obsidian').mkdir()
            (root / '.obsidian' / 'app.json').write_text(json.dumps({'attachmentFolderPath': 'Vault files'}))
            library = NotesLibrary(LocalFiles(root))
            self.assertIsNone(read_settings(library).attachment_folder)
            self.assertEqual(attachments_for(library, 'Notes/Day.md'), 'Vault files')
            save_settings(library, LibrarySettings.in_folder('attachments/'))
            stored = json.loads((root / '.noteslibrary' / 'settings.json').read_text())
            self.assertEqual(stored, {'attachmentFolder': 'attachments'})
            self.assertEqual(read_settings(library).folder, 'attachments')
            self.assertEqual(attachments_for(library, 'Notes/Day.md'), 'attachments')
            # Other keys survive a rewrite; "./" means next to each note, "/" the top level.
            (root / '.noteslibrary' / 'settings.json').write_text(json.dumps({'attachmentFolder': 'x', 'other': 1}))
            save_settings(library, LibrarySettings('./'))
            stored = json.loads((root / '.noteslibrary' / 'settings.json').read_text())
            self.assertEqual(stored, {'attachmentFolder': './', 'other': 1})
            self.assertTrue(read_settings(library).beside_note)
            self.assertEqual(attachments_for(library, 'Notes/Day.md'), 'Notes')
            save_settings(library, LibrarySettings.in_folder(''))
            self.assertEqual(read_settings(library).folder, '')
            self.assertEqual(attachments_for(library, 'Notes/Day.md'), '')
            # Forgetting the choice brings back the vault's own setting.
            save_settings(library, LibrarySettings(None))
            self.assertEqual(attachments_for(library, 'Notes/Day.md'), 'Vault files')
            for bad in ('../out', '.hidden', 'a/../../b'):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    clean_folder(bad)

    def test_retry_continues_from_failed_attachment_and_rechecks_link_names(self):
        from services.documents.dropped_files import PastedFile
        from services.documents.storage import DocumentResource
        items = [PastedFile(f'{index}.pdf', bytes([index])) for index in range(3)]
        for failed in range(3):
            with self.subTest(failed=failed), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                library_files(root, ['Plan.md'])
                library = NotesLibrary(LocalFiles(root))
                original = DocumentResource.publish

                def interrupt(provider, path, data, **options):
                    if path == items[failed].name:
                        raise PermissionError('Storage became read-only')
                    return original(provider, path, data, **options)

                with patch.object(DocumentResource, 'publish', side_effect=interrupt):
                    result = drops.prepare_drop(library, 'markdown', 'Plan.md', items)
                self.assertEqual(result.copied, tuple(item.name for item in items[:failed]))
                self.assertIn(items[failed].name, result.interruption.message)
                self.assertIn('read-only', result.interruption.message)
                self.assertEqual(result.content, '\n'.join(f'[[{item.name}]]' for item in items[:failed]))
                retried = drops.prepare_drop(library, 'markdown', 'Plan.md', items, resume=result)
                self.assertIsNone(retried.interruption)
                self.assertEqual(retried.content.splitlines(), [f'[[{item.name}]]' for item in items])
                self.assertEqual(sorted(p.name for p in root.glob('*.pdf')), [item.name for item in items])
                self.assertEqual((root / 'Plan.md').read_text(), 'x')
                library.close()

    def test_inventory_failure_retries_links_without_republishing(self):
        from services.documents.dropped_files import PastedFile
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library_files(root, ['Plan.md'])
            library = NotesLibrary(LocalFiles(root))
            items = [PastedFile('First.txt', b'first')]
            with patch.object(library, 'file_inventory', side_effect=OSError('Offline')):
                result = drops.prepare_drop(library, 'markdown', 'Plan.md', items)
            self.assertIn('Offline', result.interruption.message)
            self.assertEqual(result.content, '')
            prepared = drops.prepare_drop(library, 'markdown', 'Plan.md', items, resume=result)
            self.assertEqual(prepared.content, '[[First.txt]]')
            self.assertEqual(sorted(root.glob('*.txt')), [root / 'First.txt'])
            library.close()

    def test_pasted_pictures_are_saved_in_the_attachment_folder(self):
        from datetime import datetime
        from services.documents.dropped_files import PastedFile
        from features.notes_library.config.library_folder import LibrarySettings, save_settings
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library_files(root, ['Notes/Day.md'])
            library = NotesLibrary(LocalFiles(root))
            save_settings(library, LibrarySettings.in_folder('attachments'))
            pasted = PastedFile.picture(picture(), now=datetime(2026, 12, 13, 9, 5, 7))
            self.assertEqual(pasted.name, 'Pasted image 20261213-090507.png')
            prepared = drops.prepare_drop(library, 'markdown', 'Notes/Day.md', [pasted], local=True)
            self.assertEqual(prepared.content, '![[Pasted image 20261213-090507.png]]')
            self.assertEqual(prepared.copied, ('attachments/Pasted image 20261213-090507.png',))
            self.assertEqual((root / prepared.copied[0]).read_bytes(), picture())
            canvas = drops.prepare_drop(library, 'canvas', 'Plans/Board.canvas', [pasted], local=True)
            self.assertEqual(canvas.content, ['attachments/Pasted image 20261213-090507 (2).png'])
            notebook = drops.prepare_drop(library, 'notebook', 'Sketch.rmdoc', [pasted], local=True)
            self.assertTrue(notebook.content[0].startswith('data:image/png;base64,'))

    def test_plain_canvas_uploads_are_saved_as_attachments(self):
        import base64
        from features.notes_library.canvas.runtime import canvas_snapshot, query
        from features.notes_library.config.library_folder import LibrarySettings, save_settings
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            library_files(root, ['Plans/Board.canvas'])
            (root / 'Plans/Board.canvas').write_text('{"nodes": [], "edges": []}')
            library = NotesLibrary(LocalFiles(root))
            snapshot = canvas_snapshot((root / 'Plans/Board.canvas').read_bytes(), 'Plans/Board.canvas')
            request = dict(op='embed', name='shot.png', data=base64.b64encode(picture()).decode(),
                           point=dict(x=1, y=2), serial=3)
            ask = lambda: query(library, 'Plans/Board.canvas', request, visible=lambda *a, **k: True,
                                cancelled=lambda: False, snapshot=snapshot)
            self.assertEqual(ask(), ('linked', ('Plans/shot.png', dict(x=1, y=2), 3)))
            save_settings(library, LibrarySettings.in_folder('attachments'))
            self.assertEqual(ask(), ('linked', ('attachments/shot.png', dict(x=1, y=2), 3)))
            self.assertEqual((root / 'attachments/shot.png').read_bytes(), picture())

    def test_added_media_links_from_the_note_to_its_folder(self):
        from services.documents.authoring.media_attachments import Attachment
        cases = [('Notes/Day.md', 'Notes/a b.png', './a%20b.png'),
                 ('Notes/Day.md', 'Notes/media/x.png', './media/x.png'),
                 ('Notes/Day.md', 'attachments/x.png', '../attachments/x.png'),
                 ('Day.md', 'x.png', './x.png')]
        for note, path, url in cases:
            with self.subTest(path=path):
                attachment = Attachment(None, note, path, None, 'x', True)
                self.assertEqual(attachment.url, url)
                self.assertTrue(attachment.referenced(f'![x]({url})'))

    def test_picture_sources_are_bounded(self):
        self.assertTrue(drops.picture_source('a.png', b'abc').startswith('data:image/png;base64,'))
        self.assertTrue(drops.picture_source('a.JPG', b'abc').startswith('data:image/jpeg;base64,'))
        with self.assertRaises(drops.DropRefused):
            drops.picture_source('a.pdf', b'abc')
        with self.assertRaises(drops.DropRefused):
            drops.picture_source('a.png', b'\0' * (drops.PICTURE_LIMIT + 1))


class DesktopDropTests(QtTestCase):
    def library_window(self, root):
        from shiboken6 import isValid
        from features.notes_library.browser.desktop.tabs import TabbedNotesLibrary
        self.app = qt.QApplication.instance() or qt.QApplication([])
        no_prompts(self)
        window = TabbedNotesLibrary(lambda: LocalFiles(root), 'Drop tests')
        window.resize(1000, 720)
        window.show()
        self.addCleanup(lambda: window.close() if isValid(window) else None)
        self.wait_until(lambda: not window.progress.busy)
        return window

    def popups(self):
        return self.enterContext(patch('commonUtils.ui.display_msg_box_ok'))

    def library_drop(self, pane, *paths, directories=None):
        from ui_toolkit.qt.documents.file_drops import DroppedFiles, library_token
        return DroppedFiles.of(zip(paths, directories or [False] * len(paths)), library_token(pane))

    def local_drop(self, *paths):
        from ui_toolkit.qt.documents.file_drops import DroppedFiles
        return DroppedFiles.of((path, path.is_dir()) for path in paths)

    def drop(self, widget, dropped, position):
        """Run one drop's flow on ``widget``, as the app filter does after the drag ends."""
        from ui_toolkit.qt.documents.file_drops import drop_surface, run_drop
        surface = drop_surface(widget)
        self.assertIsNotNone(surface)
        run_drop(surface, dropped, widget, position)
        return surface

    def open_markdown(self, window, path='Home.md'):
        pane = window.open_note(path, new_tab=True)
        self.wait_until(lambda: not pane.progress.busy and pane.index >= 0)
        pane.viewer.set_editing(True)
        pane.viewer.set_edit_mode('source')
        self.wait_until(lambda: pane.viewer.active_editor() is pane.viewer.editor)
        return pane

    def drag_and_drop(self, widget, point, mime, *, action=qt.Qt.DropAction.CopyAction):
        """Send a whole drag (enter, move, drop) to ``widget``; True when the drop was accepted."""
        buttons, modifiers = qt.Qt.MouseButton.LeftButton, qt.Qt.KeyboardModifier.NoModifier
        accepted = []
        for kind in (qt.QEvent.Type.DragEnter, qt.QEvent.Type.DragMove, qt.QEvent.Type.Drop):
            if kind == qt.QEvent.Type.DragEnter:
                event = qt.QDragEnterEvent(point.toPoint(), action, mime, buttons, modifiers)
            elif kind == qt.QEvent.Type.DragMove:
                event = qt.QDragMoveEvent(point.toPoint(), action, mime, buttons, modifiers)
            else:
                event = qt.QDropEvent(point, action, mime, buttons, modifiers)
            qt.QApplication.sendEvent(widget, event)
            accepted.append(event.isAccepted())
        return all(accepted)

    def end_point(self, editor):
        cursor = editor.textCursor()
        cursor.movePosition(qt.QTextCursor.MoveOperation.End)
        return qt.QPointF(editor.cursorRect(cursor).center())

    def test_markdown_drops_insert_resolved_links_where_dropped(self):
        from ui_toolkit.qt.documents.file_drops import add_library_paths, library_token
        with self.temporary_directory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            library_files(root)
            (root / 'Home.md').write_text('# Home\n\nSee ')
            window = self.library_window(root)
            pane = self.open_markdown(window)
            editor = pane.viewer.editor
            popup = self.popups()
            # A row dragged from Files, through the real event path: Qt delivers
            # the drop only to the widget that accepted the drag's entry.
            mime = add_library_paths(qt.QMimeData(), library_token(pane), [('b/x/doc.pdf', False)])
            self.assertTrue(self.drag_and_drop(editor.viewport(), self.end_point(editor), mime))
            self.wait_until(lambda: '[[b/x/doc.pdf]]' in editor.toPlainText())
            self.assertTrue(editor.toPlainText().endswith('See [[b/x/doc.pdf]]'))
            # A file from outside the library is copied in beside the note first.
            source = Path(outside) / 'Scan.png'
            source.write_bytes(picture())
            self.drop(editor.viewport(), self.local_drop(source), self.end_point(editor))
            self.wait_until(lambda: '![[Scan.png]]' in editor.toPlainText())
            self.assertEqual((root / 'Scan.png').read_bytes(), source.read_bytes())
            # Folders are refused with the OK dialog; the note is unchanged.
            text = editor.toPlainText()
            self.drop(editor.viewport(), self.library_drop(pane, 'a', directories=[True]), self.end_point(editor))
            self.wait_until(lambda: popup.called)
            self.assertEqual(popup.call_args[0][0], REFUSED_TITLE)
            self.assertIn('folder', popup.call_args[0][1])
            self.assertEqual(editor.toPlainText(), text)
            # Rows from another library window are not this library's files.
            from ui_toolkit.qt.documents.file_drops import DroppedFiles, drop_surface
            surface = drop_surface(editor.viewport())
            self.assertFalse(surface.accepts(DroppedFiles.of([('a/doc.pdf', False)], 'other')))
            # Only the text areas take drops, not the toolbar above them.
            self.assertIsNone(drop_surface(pane.viewer.edit_button))
            pane.viewer.save_document()

    def test_file_manager_urls_import_to_files_but_link_existing_in_editor(self):
        from features.notes_library.config.library_folder import LibrarySettings, save_settings
        with self.temporary_directory() as directory:
            root = Path(directory).resolve() / 'Notes'
            library_files(root)
            source = root.parent / 'scan.png'
            source.write_bytes(picture())
            window = self.library_window(root)
            save_settings(window.library, LibrarySettings.in_folder('Media'))
            tree = window.tree
            mime = qt.QMimeData()
            mime.setUrls([qt.QUrl.fromLocalFile(str(source))])
            point = qt.QPointF(tree.visualItemRect(window.items['a']).center())
            self.assertFalse(self.drag_and_drop(tree.viewport(), point, mime, action=qt.Qt.DropAction.MoveAction))
            for name in ('scan.png', 'scan (2).png'):
                point = qt.QPointF(tree.visualItemRect(window.items['a']).center())
                self.assertTrue(self.drag_and_drop(tree.viewport(), point, mime))
                self.wait_until(lambda: not window.progress.busy)
                self.assertEqual((root / 'a' / name).read_bytes(), source.read_bytes())
            self.assertFalse((root / 'Media').exists())
            pane = self.open_markdown(window)
            editor = pane.viewer.editor
            mime.setUrls([qt.QUrl.fromLocalFile(str(root / 'only.pdf')), qt.QUrl.fromLocalFile(str(source))])
            self.assertTrue(self.drag_and_drop(editor.viewport(), self.end_point(editor), mime))
            self.wait_until(lambda: '[[only.pdf]]' in editor.toPlainText() and not window.progress.busy)
            self.assertIn('![[Media/scan.png]]', editor.toPlainText())
            self.assertEqual([p.name for p in (root / 'Media').iterdir()], ['scan.png'])
            self.assertEqual((root / 'Media/scan.png').read_bytes(), source.read_bytes())
            pane.viewer.save_document()

    def test_retry_after_partial_import_does_not_duplicate_the_first_file(self):
        with self.temporary_directory() as directory:
            root = Path(directory).resolve() / 'Notes'
            library_files(root)
            first, second = root.parent / 'A.pdf', root.parent / 'B.pdf'
            first.write_bytes(b'first')
            window = self.library_window(root)
            pane = self.open_markdown(window)
            editor = pane.viewer.editor

            def recover(parent, prepared):
                self.assertIn('A.pdf', prepared.interruption.message)
                self.assertIn('B.pdf', prepared.interruption.message)
                second.write_bytes(b'second')
                return 'retry'

            with patch('features.notes_library.document.desktop.drops.recover_attachments',
                       side_effect=recover) as prompt:
                self.drop(editor.viewport(), self.local_drop(first, second), self.end_point(editor))
                self.wait_until(lambda: '[[B.pdf]]' in editor.toPlainText() and not window.progress.busy)
            prompt.assert_called_once()
            self.assertEqual(editor.toPlainText().count('[[A.pdf]]'), 1)
            self.assertFalse((root / 'A (2).pdf').exists())
            self.assertEqual((root / 'B.pdf').read_bytes(), b'second')
            pane.viewer.save_document()

    def test_reading_view_drop_switches_to_editing(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            library_files(root)
            window = self.library_window(root)
            pane = window.open_note('Home.md', new_tab=True)
            self.wait_until(lambda: not pane.progress.busy and pane.index >= 0)
            self.assertFalse(pane.viewer.edit_button.isChecked())
            browser = pane.viewer.browser
            self.drop(browser.viewport(), self.library_drop(pane, 'only.pdf'), qt.QPointF(20, 20))
            self.wait_until(lambda: '[[only.pdf]]' in pane.viewer.markdown_text())
            self.assertTrue(pane.viewer.edit_button.isChecked())

    def open_board(self, window, name):
        pane = window.open_note(name, new_tab=True)
        self.wait_until(lambda: bool(pane.structured_editors.get('canvas'))
                        and pane.structured_editors['canvas'].ready, timeout=15)
        editor = pane.structured_editors['canvas']

        def js(expression):
            result = []
            editor.web.page().runJavaScript(expression, 0, result.append)
            self.wait_until(lambda: bool(result), timeout=5)
            return result[0]
        return pane, editor, js

    def test_canvas_drops_place_file_cards_where_dropped(self):
        with self.temporary_directory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            library_files(root)
            (root / 'Plans').mkdir()
            (root / 'Plans/Board.canvas').write_text(json.dumps({'nodes': [], 'edges': []}))
            window = self.library_window(root)
            pane, editor, js = self.open_board(window, 'Plans/Board.canvas')
            js('board.zoomIn && board.zoomIn()')
            point = qt.QPointF(300, 220)
            zoom = editor.web.zoomFactor() or 1
            world = json.loads(js(f'(() => {{ const r = document.querySelector("canvas").getBoundingClientRect();'
                                  f' return JSON.stringify(board.world({{x: {point.x() / zoom} - r.left,'
                                  f' y: {point.y() / zoom} - r.top}})); }})()'))
            self.drop(editor.web, self.library_drop(pane, 'a/doc.pdf', 'pic.png'), point)
            self.wait_until(lambda: js('board.model.rows.nodes.length') == 2)
            nodes = json.loads(js('JSON.stringify(board.model.rows.nodes)'))
            self.assertEqual([n['file'] for n in nodes], ['a/doc.pdf', 'pic.png'])
            first, second = nodes
            self.assertAlmostEqual(first['x'] + first['width'] / 2, world['x'], delta=1)
            self.assertAlmostEqual(first['y'] + first['height'] / 2, world['y'], delta=1)
            self.assertAlmostEqual(second['x'] - first['x'], 30, delta=1)
            # System files are copied into the library (beside the canvas) and linked.
            source = Path(outside) / 'Brief.pdf'
            source.write_bytes(b'%PDF-1.4 brief')
            self.assertTrue(editor.drops.accepts(self.local_drop(source)))
            self.drop(editor.web, self.local_drop(source), point)
            self.wait_until(lambda: js('board.model.rows.nodes.length') == 3)
            self.assertEqual(js('board.model.rows.nodes[2].file'), 'Plans/Brief.pdf')
            self.assertEqual((root / 'Plans/Brief.pdf').read_bytes(), source.read_bytes())
            self.assertTrue(editor.save())
            self.wait_until(lambda: not editor.busy, timeout=15)
            saved = json.loads((root / 'Plans/Board.canvas').read_text())
            self.assertEqual([n['file'] for n in saved['nodes']], ['a/doc.pdf', 'pic.png', 'Plans/Brief.pdf'])
            self.assertTrue(all(n['type'] == 'file' for n in saved['nodes']))
            pane.retire()

    def test_better_canvas_links_library_files_and_still_embeds_outside_files(self):
        from features.notes_library.better_canvas.package import BoardArchive
        with self.temporary_directory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            library_files(root)
            (root / 'Trip.bettercanvas').write_bytes(BoardArchive.new().to_bytes())
            window = self.library_window(root)
            pane, editor, js = self.open_board(window, 'Trip.bettercanvas')
            self.assertTrue(editor.board)
            source = Path(outside) / 'Ticket.pdf'
            source.write_bytes(b'%PDF ticket')
            # The page embeds system files in the board itself, as before.
            self.assertFalse(editor.drops.accepts(self.local_drop(source)))
            self.drop(editor.web, self.library_drop(pane, 'b/x/doc.pdf'), qt.QPointF(200, 200))
            self.wait_until(lambda: js('board.model.rows.nodes.length') == 1)
            self.assertEqual(js('board.model.rows.nodes[0].file'), 'b/x/doc.pdf')
            self.assertFalse(js("'source' in board.model.rows.nodes[0]"))
            self.wait_until(lambda: not js('board.dirty()') and not editor.busy, timeout=15,
                            message=lambda: editor.status.message)
            saved = json.loads(BoardArchive.from_bytes((root / 'Trip.bettercanvas').read_bytes()).board)
            self.assertEqual([n['file'] for n in saved['nodes']], ['b/x/doc.pdf'])
            pane.retire()

    def open_notebook(self, window, name='Drawing.rmdoc'):
        pane = window.open_note(name, new_tab=True)
        self.wait_until(lambda: not pane.progress.busy and pane.canvas is not None
                        and getattr(pane.canvas, 'web', None) is not None, timeout=15)
        canvas = pane.canvas

        def js(expression):
            result = []
            canvas.web.page().runJavaScript(expression, 0, result.append)
            self.wait_until(lambda: bool(result), timeout=5)
            return result[0]
        self.wait_until(lambda: js('typeof window.notebookDropImage') == 'function', timeout=15)
        return pane, canvas, js

    def test_notebook_drops_convert_pictures_and_refuse_other_files(self):
        from features.notebooks.ink.native_images import image_data
        from features.notebooks.documents.notebook import Notebook
        with self.temporary_directory() as directory:
            root = Path(directory)
            library_files(root)
            (root / 'Drawing.rmdoc').write_bytes(Notebook.new('Drawing').to_bytes())
            (root / 'photo.bmp').write_bytes(picture('BMP', (60, 30)))
            window = self.library_window(root)
            pane, canvas, js = self.open_notebook(window)
            popup = self.popups()
            point = qt.QPointF(canvas.web.width() / 2, canvas.web.height() / 2)
            self.drop(canvas.web, self.library_drop(pane, 'photo.bmp'), point)

            def pictures():
                return list(image_data(canvas.editor.notebook, canvas.editor.index))
            self.wait_until(lambda: len(pictures()) == 1, timeout=10)
            (picture_row, data), = pictures()
            # A BMP becomes the notebook's own PNG picture.
            self.assertTrue(data.startswith(b'\x89PNG'))
            image = qt.QImage.fromData(data)
            self.assertEqual((image.width(), image.height()), (60, 30))
            self.assertFalse(popup.called)
            self.drop(canvas.web, self.library_drop(pane, 'a/doc.pdf'), point)
            self.wait_until(lambda: popup.called)
            title, text = popup.call_args[0]
            self.assertEqual(title, REFUSED_TITLE)
            self.assertIn('pictures only', text)
            self.assertEqual(len(pictures()), 1)


class PasteAndSettingsTests(QtTestCase):
    library_window = DesktopDropTests.library_window
    open_markdown = DesktopDropTests.open_markdown
    popups = DesktopDropTests.popups

    def picture_mime(self, text=''):
        mime = qt.QMimeData()
        mime.setImageData(qt.QImage.fromData(picture()))
        if text:
            mime.setText(text)
        return mime

    def test_pasted_picture_goes_to_the_attachment_folder(self):
        from features.notes_library.config.library_folder import LibrarySettings, save_settings
        with self.temporary_directory() as directory:
            root = Path(directory)
            library_files(root)
            (root / 'Home.md').write_text('# Home\n\nShot: ')
            save_settings(NotesLibrary(LocalFiles(root)), LibrarySettings.in_folder('attachments'))
            window = self.library_window(root)
            pane = self.open_markdown(window)
            editor = pane.viewer.editor
            editor.moveCursor(qt.QTextCursor.MoveOperation.End)
            # Paste (Ctrl+V, the Edit menu, the context menu) ends in insertFromMimeData.
            self.assertTrue(editor.canInsertFromMimeData(self.picture_mime()))
            editor.insertFromMimeData(self.picture_mime())
            self.wait_until(lambda: '![[Pasted image ' in editor.toPlainText())
            saved = list((root / 'attachments').glob('Pasted image *.png'))
            self.assertEqual(len(saved), 1)
            self.assertEqual(qt.QImage(str(saved[0])).size(), qt.QSize(40, 24))
            self.assertTrue(editor.toPlainText().endswith(f'Shot: ![[{saved[0].name}]]'))
            # Text, and pictures that come with text (a spreadsheet range), paste as text.
            editor.insertFromMimeData(self.picture_mime('A1\tB1'))
            self.assertTrue(editor.toPlainText().endswith('A1\tB1'))
            self.assertEqual(len(list((root / 'attachments').glob('*.png'))), 1)
            pane.viewer.save_document()

    def test_formatted_editing_keeps_dropped_pictures(self):
        with self.temporary_directory() as directory:
            root = Path(directory)
            library_files(root)
            (root / 'Home.md').write_text('# Home\n\nShot: ')
            window = self.library_window(root)
            pane = self.open_markdown(window)
            pane.viewer.set_edit_mode('formatted')
            editor = pane.viewer.formatted_editor
            self.wait_until(lambda: pane.viewer.active_editor() is editor)
            editor.moveCursor(qt.QTextCursor.MoveOperation.End)
            editor.insertFromMimeData(self.picture_mime())
            self.wait_until(lambda: '![[Pasted image ' in pane.viewer.markdown_text())
            self.assertNotIn('\\!', pane.viewer.markdown_text())
            pane.viewer.save_document()

    def test_settings_dialog_saves_where_attachments_go(self):
        from features.notes_library.desktop.settings_dialog import LibrarySettingsDialog
        self.app = qt.QApplication.instance() or qt.QApplication([])
        no_prompts(self)
        with self.temporary_directory() as directory, tempfile.TemporaryDirectory() as outside:
            root = Path(directory)
            library_files(root)
            library = NotesLibrary(LocalFiles(root))
            dialog = LibrarySettingsDialog(library)
            self.assertTrue(dialog.beside.isChecked())
            self.assertFalse(dialog.folder.isEnabled())
            dialog.in_folder.setChecked(True)
            self.assertTrue(dialog.folder.isEnabled())
            # Choose… keeps to the library; a folder elsewhere is explained, not saved.
            with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=outside), \
                    patch('features.notes_library.desktop.settings_dialog.show_error') as error:
                dialog.choose_folder()
            error.assert_called_once()
            self.assertEqual(dialog.folder.text(), 'attachments')
            with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(root / 'b' / 'x')):
                dialog.choose_folder()
            self.assertEqual(dialog.folder.text(), 'b/x')
            dialog.save()
            self.assertEqual(dialog.result(), qt.QDialog.DialogCode.Accepted)
            self.assertEqual(json.loads((root / '.noteslibrary/settings.json').read_text()),
                             {'attachmentFolder': 'b/x'})
            dialog = LibrarySettingsDialog(library)
            self.assertTrue(dialog.in_folder.isChecked())
            dialog.beside.setChecked(True)
            dialog.save()
            self.assertEqual(json.loads((root / '.noteslibrary/settings.json').read_text()),
                             {'attachmentFolder': './'})


class StandaloneMarkdownTests(QtTestCase):
    """Markdown files outside a library link files by relative path."""

    def open_window(self, path):
        from shiboken6 import isValid
        from ui_toolkit.qt.documents.markdown.window import ProgressMarkdownWindow
        self.app = qt.QApplication.instance() or qt.QApplication([])
        no_prompts(self)
        window = ProgressMarkdownWindow(path, allow_edit=True)
        window.show()
        self.addCleanup(lambda: window.close() if isValid(window) else None)
        window.viewer.set_editing(True)
        window.viewer.set_edit_mode('source')
        self.wait_until(lambda: window.viewer.active_editor() is window.viewer.editor)
        window.viewer.editor.moveCursor(qt.QTextCursor.MoveOperation.End)
        return window

    def drop_files(self, window, *paths):
        from ui_toolkit.qt.documents.file_drops import DroppedFiles, drop_surface, run_drop
        editor = window.viewer.editor
        surface = drop_surface(editor.viewport())
        self.assertIsNotNone(surface)
        run_drop(surface, DroppedFiles.of((path, False) for path in paths), editor, None)

    def test_files_link_where_they_are_and_pastes_ask_where_to_save(self):
        from services.documents.authoring import attachment_links
        with self.temporary_directory() as directory:
            root = Path(directory)
            note = root / 'notes' / 'Day.md'
            (root / 'notes' / 'media').mkdir(parents=True)
            note.write_text('# Day\n\n')
            (root / 'notes' / 'media' / 'photo.png').write_bytes(picture())
            (root / 'Report.pdf').write_bytes(b'%PDF-1.4')
            window = self.open_window(note)
            editor = window.viewer.editor
            popup = self.enterContext(patch('commonUtils.ui.display_msg_box_ok'))
            ask = self.enterContext(patch.object(qt.QFileDialog, 'getSaveFileName'))
            self.drop_files(window, root / 'notes' / 'media' / 'photo.png', root / 'Report.pdf')
            self.wait_until(lambda: 'Report.pdf' in editor.toPlainText())
            self.assertEqual(editor.toPlainText(), '# Day\n\n![photo](media/photo.png)\n[Report.pdf](../Report.pdf)')
            ask.assert_not_called()
            # A pasted picture has no file yet: the save dialog opens in the note's folder.
            ask.return_value = (str(root / 'notes' / 'media' / 'Shot one.png'), '')
            mime = qt.QMimeData()
            mime.setImageData(qt.QImage.fromData(picture()))
            editor.insertFromMimeData(mime)
            self.wait_until(lambda: 'Shot%20one' in editor.toPlainText())
            offered = Path(ask.call_args[0][2])
            self.assertEqual(offered.parent.resolve(), (root / 'notes').resolve())
            self.assertTrue(offered.name.startswith('Pasted image '))
            self.assertTrue(editor.toPlainText().endswith('![Shot one](media/Shot%20one.png)'))
            self.assertEqual(qt.QImage(str(root / 'notes' / 'media' / 'Shot one.png')).size(), qt.QSize(40, 24))
            # Cancelling the dialog adds nothing.
            text = editor.toPlainText()
            ask.return_value = ('', '')
            editor.insertFromMimeData(mime)
            self.app.processEvents()
            self.assertEqual(editor.toPlainText(), text)

            # A file no relative path reaches (another drive) is copied where the user says.
            far = root / 'far'
            far.mkdir()
            (far / 'Scan.pdf').write_bytes(b'%PDF-far')
            real = attachment_links.relative_target

            def reach(note_path, file):
                return None if Path(far) in Path(file).parents else real(note_path, file)
            self.enterContext(patch.object(attachment_links, 'relative_target', side_effect=reach))
            self.enterContext(patch('ui_toolkit.qt.documents.markdown.drops.relative_target', side_effect=reach))
            ask.return_value = (str(root / 'notes' / 'Scan.pdf'), '')
            self.drop_files(window, far / 'Scan.pdf')
            self.wait_until(lambda: editor.toPlainText().endswith('[Scan.pdf](Scan.pdf)'))
            self.assertEqual((root / 'notes' / 'Scan.pdf').read_bytes(), b'%PDF-far')
            # Saving the copy somewhere still out of reach is explained instead.
            ask.return_value = (str(far / 'Copy.pdf'), '')
            text = editor.toPlainText()
            self.drop_files(window, far / 'Scan.pdf')
            self.wait_until(lambda: popup.called)
            self.assertIn('another drive', popup.call_args[0][1])
            self.assertEqual(editor.toPlainText(), text)
            self.assertFalse((far / 'Copy.pdf').exists())
            window.viewer.save_document()

    def test_unsaved_notes_ask_to_be_saved_first(self):
        with self.temporary_directory() as directory:
            source = Path(directory) / 'photo.png'
            source.write_bytes(picture())
            window = self.open_window(None)
            popup = self.enterContext(patch('commonUtils.ui.display_msg_box_ok'))
            self.drop_files(window, source)
            self.wait_until(lambda: popup.called)
            self.assertIn('Save this note', popup.call_args[0][1])
            self.assertNotIn('photo', window.viewer.editor.toPlainText())


class _View:
    """A stand-in web view that records scripts it runs."""
    def __init__(self):
        self.scripts = []

    async def evaluate_javascript(self, script):
        self.scripts.append(script)


class _Formatted:
    def __init__(self):
        self.view, self.links = _View(), []

    async def capture_link_at(self, x, y):
        return (x, y)

    async def insert_attachment(self, token, asset):
        self.links.append((*token, asset.markdown, asset.label, asset.image))
        return True


class _Box:
    def __init__(self, *children):
        self.children = list(children)


class _Markdown:
    kind = 'markdown'

    def __init__(self, formatted=True):
        self.formatted = _Formatted()
        self.source = type('Source', (), {'value': '# Home'})()
        self.text = self.source.value
        self.view = _Box(self.formatted.view if formatted else self.source)

    def changed(self, text):
        self.text = text


class _Canvas:
    kind = 'canvas'

    def __init__(self):
        self.web, self.calls = _View(), []

    async def call(self, name, *args):
        self.calls.append((name, args))


class _Notebook:
    kind = 'notebook'
    writable = True

    def __init__(self):
        self.panel = type('Panel', (), {'web': _View()})()


class _Owner:
    def __init__(self, library, path, embedded=None):
        self.library, self.path, self.embedded = library, path, embedded
        self.web = _View()
        self.errors = []
        owner = self

        class Host:
            loop = None

            async def show_error(self, title, message):
                owner.errors.append((title, message))
        self.host = Host()

    def valid(self):
        return True

    def refresh_library_indexes(self, path):
        pass

    async def open_editor(self):
        self.embedded = _Markdown()
        return True


class MobileDropTests(TestCase):
    """The mobile flow (``document/mobile/drops.py``) with stand-in editors."""

    def run_drop(self, owner, source, x=40.0, y=60.0):
        import asyncio
        from features.notes_library.document.mobile.drops import DocumentDrop, open_document
        document = open_document(owner)
        items = [(source, owner.library.entry(source)['directory'])]
        return asyncio.run(DocumentDrop(owner, None).deliver(document, items, x, y))

    def library(self, directory):
        root = Path(directory)
        library_files(root)
        (root / 'photo.png').write_bytes(picture())
        return NotesLibrary(LocalFiles(root))

    def test_notes_get_resolved_links_where_dropped(self):
        with tempfile.TemporaryDirectory() as directory:
            library = self.library(directory)
            editor = _Markdown()
            owner = _Owner(library, 'Home.md', editor)
            self.assertTrue(self.run_drop(owner, 'b/x/doc.pdf'))
            self.assertEqual(editor.formatted.links, [(40.0, 60.0, '[[b/x/doc.pdf]]', 'b/x/doc.pdf', False)])
            self.assertTrue(self.run_drop(owner, 'pic.png'))
            self.assertEqual(editor.formatted.links[-1][2:], ('![[pic.png]]', 'pic.png', True))
            # Source editing: the link goes on its own line at the end.
            source_mode = _Markdown(formatted=False)
            self.assertTrue(self.run_drop(_Owner(library, 'Home.md', source_mode), 'only.pdf'))
            self.assertEqual(source_mode.source.value, '# Home\n[[only.pdf]]\n')
            self.assertEqual(source_mode.text, source_mode.source.value)

    def test_reading_view_opens_the_editor_first(self):
        with tempfile.TemporaryDirectory() as directory:
            owner = _Owner(self.library(directory), 'Home.md')
            self.assertTrue(self.run_drop(owner, 'only.pdf'))
            self.assertEqual(owner.embedded.formatted.links[0][2], '[[only.pdf]]')

    def test_boards_get_file_cards_and_notebooks_get_pictures(self):
        with tempfile.TemporaryDirectory() as directory:
            library = self.library(directory)
            board = _Canvas()
            self.assertTrue(self.run_drop(_Owner(library, 'Board.canvas', board), 'a/doc.pdf', 120, 80))
            self.assertEqual(board.calls, [('dropFiles', (['a/doc.pdf'], 120, 80))])
            notebook = _Notebook()
            self.assertTrue(self.run_drop(_Owner(library, 'Drawing.rmdoc', notebook), 'photo.png'))
            script, = notebook.panel.web.scripts
            self.assertIn('notebookDropImage', script)
            self.assertIn('data:image/png;base64,', script)

    def test_refused_files_show_the_ok_dialog(self):
        with tempfile.TemporaryDirectory() as directory:
            library = self.library(directory)
            notebook = _Notebook()
            owner = _Owner(library, 'Drawing.rmdoc', notebook)
            self.assertFalse(self.run_drop(owner, 'a/doc.pdf'))
            self.assertEqual(owner.errors[0][0], REFUSED_TITLE)
            self.assertIn('pictures only', owner.errors[0][1])
            self.assertEqual(notebook.panel.web.scripts, [])
            folder_owner = _Owner(library, 'Home.md', _Markdown())
            self.assertFalse(self.run_drop(folder_owner, 'a'))
            self.assertIn('folder', folder_owner.errors[0][1])
