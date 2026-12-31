"""Exact picker destinations, shared ID navigation and stale retrieval guards."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from io import BufferedReader, BytesIO
import json
import os
from pathlib import Path
import tarfile
from threading import Event
import unittest
from unittest.mock import patch
from uuid import UUID
from zipfile import ZipFile

from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.testing.stages import TestStage
from commonUtils.ui import pyside as qt
from features.notebooks.remarkable import download as remarkable_download, ssh as remarkable_ssh
from features.notebooks.documents.notebook import Notebook, json_bytes, read_archive
from features.notebooks.remarkable.send import SendDestination, SendRejected
from features.notebooks.remarkable.store import ROOT, TabletSnapshot
from features.notebooks.remarkable.transfer import prepare_upload
from features.notebooks.remarkable.desktop import destination as remarkable_destination, retrieval as remarkable_retrieval
from features.notebooks.remarkable.desktop.browser import TabletBrowser
from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture as upload_fixture

TEST_STAGE = TestStage.REGRESSION
FOLDER = '10000000-0000-4000-8000-000000000001'
OTHER = '10000000-0000-4000-8000-000000000002'
DOCUMENT = '10000000-0000-4000-8000-000000000003'
SECOND = '10000000-0000-4000-8000-000000000004'
EMPTY = '10000000-0000-4000-8000-000000000005'
STANDALONE = '10000000-0000-4000-8000-000000000006'


def fixture():
    return TabletSnapshot.from_metadata({FOLDER: dict(type='CollectionType', visibleName='Same', parent=ROOT),
        OTHER: dict(type='CollectionType', visibleName='Same', parent=ROOT),
        DOCUMENT: dict(type='DocumentType', visibleName='Journal', parent=FOLDER)})


class FakeTablet:
    """In-memory tablet with create-only publication and a simulated export stream."""

    def __init__(self, book):
        self.metadata = {
            FOLDER: dict(type='CollectionType', visibleName='Projects', parent=ROOT),
            OTHER: dict(type='CollectionType', visibleName='Projects', parent=FOLDER),
        }
        self.members = {}
        self.attempts = []
        self.after_publish = lambda _cancelled: None
        self.before_publish = lambda: None
        self.offline = False
        self.settled = set()
        self.exports = []
        self.after_export = lambda _identity, _cancelled: None
        self.store(book.id, OTHER, book.name, read_archive(book.to_bytes()), original_id=book.id)

    def store(self, identity, folder, title, entries, *, original_id):
        imported = {}
        for name, data in entries.items():
            if name.startswith(original_id):
                imported[identity + name[len(original_id):]] = data
        metadata_name = identity + '.metadata'
        metadata = json.loads(imported[metadata_name])
        metadata.update(visibleName=title, parent=folder)
        self.metadata[identity] = metadata
        imported[metadata_name] = json_bytes(metadata)
        self.members[identity] = imported

    def snapshot(self, _host=None, _cancelled=None, *, port=None):
        if self.offline:
            raise OSError('Fake tablet connection dropped.')
        return TabletSnapshot.from_metadata(self.metadata)

    def publish(self, target, candidate, *, keep_both, report, cancelled):
        self.attempts.append(target)
        self.before_publish()
        snapshot = self.snapshot()
        if (SendDestination.from_snapshot(snapshot, target.destination.identity) != target.destination
                or target.identity in snapshot.inventory or target.identity == candidate.receipt.document_id):
            raise SendRejected('The tablet destination or identity changed.')
        if not keep_both and any(snapshot.entries[key].title.casefold() == target.title.casefold()
                                 for key in snapshot.children[target.destination.identity]):
            raise SendRejected('An item already has this name. Refresh and choose again.')
        report(1, 2, 'Publishing to the fake tablet…')
        self.store(target.identity, target.destination.identity, target.title, read_archive(candidate.archive),
                   original_id=candidate.receipt.document_id)
        self.after_publish(cancelled)

    def confirm_absent(self, target, *, cancelled):
        return target.identity in self.settled

    @contextmanager
    def export_stream(self, _host, command, cancelled, *, port, connection=None):
        identity = command.splitlines()[0].split("'")[1]
        self.exports.append(identity)
        buffer = BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as archive:
            for name, data in self.members[identity].items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, BytesIO(data))
        with BufferedReader(BytesIO(buffer.getvalue())) as stream:
            yield stream
        self.after_export(identity, cancelled)

    @contextmanager
    def export_session(self, _host, _cancelled, *, port):
        if self.offline:
            raise OSError('Fake tablet connection dropped.')
        yield object()


def bulk_fixture():
    book = upload_fixture()
    tablet = FakeTablet(book)
    members = tablet.members.pop(book.id)
    del tablet.metadata[book.id]
    tablet.metadata[EMPTY] = dict(type='CollectionType', visibleName='Projects', parent=FOLDER)
    for identity, folder, title in ((DOCUMENT, OTHER, 'A/B'), (SECOND, OTHER, 'A:B'),
                                   (STANDALONE, ROOT, 'CON')):
        tablet.store(identity, folder, title, members, original_id=book.id)
    return tablet


class RemarkableRetrievalTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def picker(self, path, *, accepted=True, after_selection=lambda: None):
        def execute(dialog):
            self.assertEqual(dialog.acceptMode(), qt.QFileDialog.AcceptMode.AcceptSave)
            self.assertEqual(dialog.defaultSuffix(), 'rmdoc')
            self.assertFalse(dialog.testOption(qt.QFileDialog.Option.DontConfirmOverwrite))
            self.assertFalse(dialog.testOption(qt.QFileDialog.Option.DontUseNativeDialog))
            if not accepted:
                return qt.QDialog.DialogCode.Rejected
            dialog.selectFile(str(path))
            dialog.fileSelected.emit(dialog.selectedFiles()[0])
            after_selection()
            return qt.QDialog.DialogCode.Accepted
        return patch.object(qt.QFileDialog, 'exec', execute)

    def test_picker_resolves_default_suffix_before_capture_and_decline_returns_none(self):
        with self.temporary_directory() as folder:
            name = Path(folder) / 'Notebook'
            with self.picker(name):
                path, revision = remarkable_destination.choose_destination(None, name)
            self.assertEqual(path, name.with_suffix('.rmdoc'))
            self.assertIsNone(revision)
            path.write_bytes(b'existing')
            with self.picker(path, accepted=False):
                self.assertIsNone(remarkable_destination.choose_destination(None, path))
            self.assertEqual(path.read_bytes(), b'existing')

    def test_picker_captures_revision_once_and_never_retargets_a_different_extension(self):
        with self.temporary_directory() as folder:
            path = Path(folder) / 'Notebook.rmdoc'
            path.write_bytes(b'existing')
            expected = remarkable_destination.local_document_export_revision(path)
            with self.picker(path, after_selection=lambda: path.write_bytes(b'changed after selection')):
                self.assertEqual(remarkable_destination.choose_destination(None, path), (path, expected))
            with self.picker(path.with_suffix('.txt')):
                with self.assertRaisesRegex(ValueError, 'ending in .rmdoc'):
                    remarkable_destination.choose_destination(None, path)
            self.assertFalse(path.with_suffix('.txt.rmdoc').exists())

    def test_shared_browser_displays_names_and_navigates_empty_duplicate_folders(self):
        browser = TabletBrowser(fixture())
        self.assertEqual(browser.model.rowCount(browser.model.browse_index(ROOT)), 2)
        browser.navigate(OTHER)
        self.assertEqual(browser.model.rowCount(browser.model.browse_index(OTHER)), 0)
        self.assertEqual([button.text() for button in browser.breadcrumbs.buttons], ['My files', 'Same'])
        browser.up.click()
        browser.search.setText('Journal')
        self.assertTrue(browser.model.browse_index(FOLDER).isValid())
        self.assertFalse(browser.model.browse_index(OTHER).isValid())
        self.assertEqual(browser.model.data(browser.model.browse_index(DOCUMENT)), 'Journal')
        self.assertIn(DOCUMENT, browser.model.data(browser.model.browse_index(DOCUMENT), qt.Qt.ItemDataRole.ToolTipRole))
        browser.activate(browser.model.browse_index(FOLDER))
        self.assertEqual(browser.directory, FOLDER)
        self.assertEqual(browser.search.text(), '')
        browser.views.select_source(browser.model.browse_index(DOCUMENT))
        browser.view_selector.setCurrentIndex(1)
        self.assertEqual(browser.selected(), DOCUMENT)
        self.assertEqual(browser.directory, FOLDER)
        browser.step(-1)
        self.assertEqual(browser.directory, ROOT)
        browser.stop()

    def connected_dialog(self, snapshot=None):
        dialog = remarkable_retrieval.RetrievalDialog()
        dialog.host.setText('synthetic.invalid')
        with patch.object(remarkable_retrieval, 'list_snapshot', return_value=snapshot or fixture()):
            dialog.connect_tablet()
            self.wait_until(lambda: not dialog.progress.busy)
        return dialog

    def test_refresh_preserves_valid_location_and_removed_folder_returns_to_root(self):
        dialog = self.connected_dialog()
        dialog.browser.navigate(FOLDER)
        dialog.browser.views.select_source(dialog.browser.model.browse_index(DOCUMENT))
        previous = dialog.browser
        with patch.object(remarkable_retrieval, 'list_snapshot', return_value=fixture()):
            dialog.connect_tablet()
            self.assertFalse(dialog.save_button.isEnabled())
            self.wait_until(lambda: not dialog.progress.busy)
        self.assertTrue(previous.closing)
        self.assertEqual(dialog.browser.directory, FOLDER)
        self.assertEqual(dialog.browser.selected(), DOCUMENT)
        self.assertTrue(dialog.save_button.isEnabled())
        with patch.object(remarkable_retrieval, 'list_snapshot', return_value=TabletSnapshot.from_metadata({})):
            dialog.connect_tablet()
            self.wait_until(lambda: not dialog.progress.busy)
        self.assertEqual(dialog.browser.directory, ROOT)
        self.assertFalse(dialog.save_button.isEnabled())

    def test_endpoint_change_failure_and_stale_completion_disable_retrieval(self):
        dialog = self.connected_dialog()
        dialog.browser.navigate(FOLDER)
        dialog.browser.views.select_source(dialog.browser.model.browse_index(DOCUMENT))
        self.assertTrue(dialog.save_button.isEnabled())
        dialog.port.setValue(2222)
        self.assertFalse(dialog.save_button.isEnabled())
        with patch.object(remarkable_retrieval, 'list_snapshot', side_effect=OSError('Synthetic disconnect')):
            dialog.connect_tablet()
            self.wait_until(lambda: not dialog.progress.busy)
        self.assertIsNone(dialog.connected_endpoint)
        self.assertFalse(dialog.browser.isEnabled())
        dialog.completed((dialog.connection_generation - 1, ('synthetic.invalid', 2222), fixture()), '')
        self.assertIsNone(dialog.connected_endpoint)

    def test_retrieval_replaces_native_fixture_and_preserves_file_appearing_after_selection(self):
        book = Notebook.new('Synthetic retrieval', template='Blank')
        with ZipFile(BytesIO(book.to_bytes())) as archive:
            entries = {name: archive.read(name) for name in archive.namelist()}
        buffer = BytesIO()
        with tarfile.open(fileobj=buffer, mode='w') as archive:
            for name, data in entries.items():
                member = tarfile.TarInfo(name)
                member.size = len(data)
                archive.addfile(member, BytesIO(data))

        @contextmanager
        def stream(*args, **kwargs):
            with BufferedReader(BytesIO(buffer.getvalue())) as data:
                yield data

        snapshot = TabletSnapshot.from_metadata({book.id: dict(type='DocumentType', visibleName=book.name)})
        with self.temporary_directory() as folder, patch.object(remarkable_ssh, 'ssh_stream', stream):
            dialog = self.connected_dialog(snapshot)
            dialog.browser.views.select_source(dialog.browser.model.browse_index(book.id))
            path = Path(folder) / 'retrieved.rmdoc'
            path.write_bytes(b'old')
            with self.picker(path):
                dialog.choose_destination()
                self.wait_until(lambda: not dialog.progress.busy)
            self.assertEqual(Notebook.read(path.read_bytes()).name, book.name)
            with self.picker(path, accepted=False):
                before = path.read_bytes()
                dialog.choose_destination()
            self.assertEqual(path.read_bytes(), before)
            self.assertFalse(dialog.progress.busy)
            path.unlink()
            with self.picker(path, after_selection=lambda: path.write_bytes(b'concurrent creator')):
                dialog.choose_destination()
                self.wait_until(lambda: not dialog.progress.busy)
            self.assertEqual(path.read_bytes(), b'concurrent creator')
            self.assertIn('already exists', dialog.progress.message.text())

    def test_selection_cannot_retarget_to_a_new_endpoint_during_picker(self):
        dialog = self.connected_dialog()
        dialog.browser.navigate(FOLDER)
        dialog.browser.views.select_source(dialog.browser.model.browse_index(DOCUMENT))
        with self.temporary_directory() as folder:
            path = Path(folder) / 'copy.rmdoc'
            with self.picker(path, after_selection=lambda: dialog.port.setValue(2222)), \
                    patch.object(remarkable_retrieval, 'export_document') as export:
                dialog.choose_destination()
            export.assert_not_called()
            self.assertFalse(path.exists())

    def select_mixed(self, dialog):
        browser = dialog.browser
        browser.tree.expandAll()
        browser.views.select_source(browser.model.browse_index(FOLDER))
        for identity in (DOCUMENT, STANDALONE):
            browser.tree.selectionModel().select(browser.model.browse_index(identity),
                                                 qt.QItemSelectionModel.SelectionFlag.Select |
                                                 qt.QItemSelectionModel.SelectionFlag.Rows)
        self.assertEqual(set(browser.selected_identities()), {FOLDER, DOCUMENT, STANDALONE})
        self.assertTrue(dialog.download_button.isEnabled())
        self.assertFalse(dialog.save_button.isEnabled())

    def test_bulk_cancel_disconnect_retry_original_paths_and_single_retrieve(self):
        tablet = bulk_fixture()
        entered, release = Event(), Event()

        def pause(identity, _cancelled):
            if identity == SECOND:
                entered.set()
                release.wait(5)

        tablet.after_export = pause
        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot), \
                patch.object(remarkable_download, 'ssh_connection', tablet.export_session), \
                patch.object(remarkable_ssh, 'ssh_stream', tablet.export_stream):
            target = Path(folder)
            (target / 'Projects').mkdir()
            existing = target / 'Projects' / 'keep.txt'
            existing.write_bytes(b'existing folder contents')
            dialog = self.fake_dialog(tablet)
            self.select_mixed(dialog)
            first = target / 'Projects (2)' / 'Projects' / 'A_B.rmdoc'
            second = first.with_name('A_B (2).rmdoc')
            empty = target / 'Projects (2)' / 'Projects (2)'
            standalone = target / '_CON.rmdoc'

            def accept(preview):
                self.assertIn('Notebooks 3 · Folders 3', preview.summary.text())
                self.assertIn(str(target.resolve()), preview.summary.text())
                rows = {preview.paths.topLevelItem(i).text(0): preview.paths.topLevelItem(i).text(2)
                        for i in range(preview.paths.topLevelItemCount())}
                self.assertEqual(rows, {
                    'Projects (2)/': 'Name adjusted', 'Projects (2)/Projects/': '',
                    'Projects (2)/Projects/A_B.rmdoc': 'Name adjusted',
                    'Projects (2)/Projects/A_B (2).rmdoc': 'Name adjusted',
                    'Projects (2)/Projects (2)/': 'Name adjusted', '_CON.rmdoc': 'Name adjusted',
                })
                return qt.QDialog.DialogCode.Accepted

            with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=folder) as picker, \
                    patch.object(remarkable_retrieval.DownloadDetails, 'exec', accept):
                dialog.download_button.click()
            picker.assert_called_once()
            try:
                self.wait_until(entered.is_set)
                self.assertEqual(read_archive(first.read_bytes()), tablet.members[DOCUMENT])
                dialog.progress.cancel_button.click()
            finally:
                release.set()
                self.wait_until(lambda: not dialog.progress.busy)
            self.assertTrue(dialog.download_outcome.cancelled)
            self.assertFalse(second.exists())
            self.assertFalse(list(target.rglob('.document-export-*')))
            original = first.stat()

            def inspect_results(details):
                self.assertIn('Cancelled', details.summary.text())
                self.assertEqual(details.paths.topLevelItem(0).text(0), 'Projects (2)/Projects/A_B (2).rmdoc')
                self.assertEqual(details.paths.topLevelItem(0).text(2), 'Unfinished')
                return qt.QDialog.DialogCode.Rejected

            with patch.object(remarkable_retrieval.DownloadDetails, 'exec', inspect_results):
                dialog.results_button.click()

            def disconnect(identity, _cancelled):
                self.assertEqual(identity, SECOND)
                tablet.offline = True
                raise OSError('Fake tablet connection dropped.')

            tablet.after_export = disconnect
            dialog.retry_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            self.assertIn('Fake tablet connection dropped', dialog.progress.message.text())
            self.assertIn(SECOND, {item.identity for item in dialog.download_batch.remaining})
            self.assertFalse(second.exists())
            self.assertFalse(list(target.rglob('.document-export-*')))
            dialog.connect_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            self.assertFalse(dialog.retry_button.isEnabled())

            tablet.offline = False
            tablet.after_export = lambda *_: None
            tablet.metadata[SECOND]['visibleName'] = 'Renamed on tablet'
            dialog.connect_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            dialog.retry_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            self.assertEqual(dialog.download_batch.remaining, ())
            self.assertEqual(tablet.exports, [DOCUMENT, SECOND, SECOND, SECOND, STANDALONE])
            self.assertEqual((first.stat().st_ino, first.stat().st_mtime_ns), (original.st_ino, original.st_mtime_ns))
            self.assertEqual(read_archive(second.read_bytes()), tablet.members[SECOND])
            self.assertEqual(read_archive(standalone.read_bytes()), tablet.members[STANDALONE])
            self.assertEqual(list(empty.iterdir()), [])
            self.assertEqual(existing.read_bytes(), b'existing folder contents')
            self.assertEqual(set(target.rglob('*.rmdoc')), {first, second, standalone})

            dialog.browser.views.select_source(dialog.browser.model.browse_index(STANDALONE))
            self.assertTrue(dialog.save_button.isEnabled())
            single = target / 'Single.rmdoc'
            with self.picker(single):
                dialog.save_button.click()
                self.wait_until(lambda: not dialog.progress.busy)
            self.assertEqual(read_archive(single.read_bytes()), tablet.members[STANDALONE])

    def test_bulk_skip_existing_folder_keeps_its_tree_and_downloads_other_selection(self):
        tablet = bulk_fixture()
        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot), \
                patch.object(remarkable_download, 'ssh_connection', tablet.export_session), \
                patch.object(remarkable_ssh, 'ssh_stream', tablet.export_stream):
            target = Path(folder)
            existing = target / 'projects'
            existing.mkdir()
            dialog = self.fake_dialog(tablet)
            self.select_mixed(dialog)
            def skip(preview):
                preview.conflicts.setCurrentIndex(1)
                self.assertIn('Notebooks 1 · Folders 0', preview.summary.text())
                self.assertEqual(preview.paths.topLevelItem(0).text(2), 'Will skip')
                # Press Download on the hidden dialog; exec() would show it on screen.
                preview.download.click()
                return preview.result()

            with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=folder), \
                    patch.object(remarkable_retrieval.DownloadDetails, 'exec', skip):
                dialog.download_button.click()
                self.wait_until(lambda: not dialog.progress.busy)
            self.assertEqual(set(target.iterdir()), {existing, target / '_CON.rmdoc'})
            self.assertEqual(list(existing.iterdir()), [])
            self.assertEqual(tablet.exports, [STANDALONE])

    def test_bulk_refuses_file_created_during_export(self):
        tablet = bulk_fixture()
        snapshot = tablet.snapshot()
        with self.temporary_directory() as folder, \
                patch.object(remarkable_download, 'ssh_connection', tablet.export_session), \
                patch.object(remarkable_ssh, 'ssh_stream', tablet.export_stream):
            path = Path(folder) / '_CON.rmdoc'
            batch = remarkable_download.DownloadBatch(remarkable_download.plan_download(snapshot, (STANDALONE,), folder))
            tablet.after_export = lambda *_: path.write_bytes(b'concurrent file')
            outcome = batch.run(('synthetic.invalid', 22), snapshot, report=lambda *_: None, cancelled=lambda: False)
            self.assertTrue(outcome.error)
            self.assertEqual([item.identity for item in batch.remaining], [STANDALONE])
            self.assertEqual(path.read_bytes(), b'concurrent file')
            self.assertEqual(list(Path(folder).iterdir()), [path])

    @unittest.skipUnless(os.name == 'posix', 'requires replacing an open POSIX directory')
    def test_bulk_staged_file_never_publishes_through_substituted_symlink(self):
        tablet = bulk_fixture()
        snapshot = tablet.snapshot()
        with self.temporary_directory() as folder, \
                patch.object(remarkable_download, 'ssh_connection', tablet.export_session), \
                patch.object(remarkable_ssh, 'ssh_stream', tablet.export_stream):
            target = Path(folder) / 'destination'
            outside = Path(folder) / 'outside'
            target.mkdir()
            outside.mkdir()
            parent = target / 'Projects' / 'Projects'
            displaced = target / 'displaced'

            def substitute(*_):
                parent.rename(displaced)
                parent.symlink_to(outside, target_is_directory=True)

            tablet.after_export = substitute
            batch = remarkable_download.DownloadBatch(remarkable_download.plan_download(snapshot, (FOLDER,), target))
            outcome = batch.run(('synthetic.invalid', 22), snapshot, report=lambda *_: None, cancelled=lambda: False)
            self.assertTrue(outcome.error)
            self.assertEqual(tablet.exports, [DOCUMENT])
            self.assertEqual(list(outside.iterdir()), [])
            self.assertEqual(list(displaced.iterdir()), [])

    def test_bulk_empty_folder_and_plan_limit(self):
        tablet = bulk_fixture()
        with self.temporary_directory() as folder, patch.object(remarkable_download, 'ssh_connection') as connection:
            snapshot = tablet.snapshot()
            plan = remarkable_download.plan_download(snapshot, (EMPTY,), folder)
            batch = remarkable_download.DownloadBatch(plan)
            result = batch.run(('synthetic.invalid', 22), snapshot, report=lambda *_: None, cancelled=lambda: False)
            self.assertFalse(result.error)
            self.assertTrue((Path(folder) / 'Projects').is_dir())
            connection.assert_not_called()
            with patch.object(remarkable_download, 'MAX_ENTRIES', 2), self.assertRaisesRegex(ValueError, 'up to 2'):
                remarkable_download.plan_download(snapshot, (FOLDER,), folder)

    def fake_dialog(self, tablet):
        endpoint = ('disposable-tablet.invalid', 22)
        dialog = remarkable_retrieval.RetrievalDialog(
            qualified_send_route=lambda selected: tablet if selected == endpoint else None)
        dialog.host.setText(endpoint[0])
        dialog.connect_tablet()
        self.wait_until(lambda: not dialog.progress.busy)
        return dialog

    def confirmation(self, title, destination, button, *, collision=False):
        # Answer the prompt without exec(): a real modal would appear on the
        # developer's screen whenever tests run on a native Qt platform.
        def confirm(dialog):
            self.assertEqual(dialog.text(), f'Send “{title}” to {destination}?')
            buttons = {item.text(): item for item in dialog.buttons()}
            self.assertEqual(set(buttons), {'Keep both' if collision else 'Send', 'Cancel'})
            if collision:
                self.assertEqual(dialog.defaultButton(), buttons['Cancel'])
            self.assertFalse(dialog.isVisible())
            buttons[button].click()
            self.assertIs(dialog.clickedButton(), buttons[button])
            return dialog.result()
        return patch.object(qt.QMessageBox, 'exec', confirm)

    def send(self, dialog, path, destination, *, button='Send', collision=False):
        with patch.object(qt.QFileDialog, 'getOpenFileName', return_value=(str(path), '')) as picker, \
                self.confirmation('Synthetic upload', destination, button, collision=collision):
            dialog.send_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
        self.assertEqual(picker.call_count, 1)

    def test_paste_and_retrieve_use_the_current_tablet_folder(self):
        dialog = self.connected_dialog()
        self.assertTrue(dialog.send_button.isEnabled())
        self.assertEqual(dialog.send_button.text(), 'Paste')
        self.assertIn('My files', dialog.send_status.text())
        self.assertIn('.rmdoc', dialog.send_status.text())
        dialog.browser.navigate(FOLDER)
        self.assertIn('My files / Same', dialog.send_status.text())
        dialog.browser.views.select_source(dialog.browser.model.browse_index(DOCUMENT))
        self.assertTrue(dialog.save_button.isEnabled())
        with patch.object(qt.QFileDialog, 'getOpenFileName') as picker:
            dialog.choose_send_file()
        picker.assert_not_called()

    def test_paste_login_failure_does_not_reserve_an_unsubmitted_transfer(self):
        from features.notebooks.remarkable.desktop import paste
        with self.temporary_directory() as folder:
            path = Path(folder) / 'One.rmdoc'
            path.write_bytes(upload_fixture().to_bytes())
            dialog = self.connected_dialog()
            with (patch.object(paste, 'clipboard_files', return_value=((path,), True, b'test')),
                  patch.object(paste, 'open_route', side_effect=OSError('Login failed')) as route,
                  patch.object(dialog.paste, 'confirm', return_value=True)):
                dialog.send_button.click()
                self.wait_until(lambda: not dialog.progress.busy)
                self.assertEqual(route.call_count, 1)
                self.assertTrue(path.is_file())
                self.assertIn('Login failed', dialog.progress.message.text())
                self.assertEqual(dialog.send_button.text(), 'Paste')
                self.assertNotIn(dialog.connected_endpoint, paste._pending)

    def test_desktop_conflict_names_both_sources_and_skip_preserves_cut_file(self):
        from features.notebooks.remarkable.desktop import paste
        with self.temporary_directory() as folder:
            paths = tuple(Path(folder) / name for name in ('First.rmdoc', 'Second.rmdoc'))
            for path in paths:
                path.write_bytes(upload_fixture().to_bytes())
            dialog = self.connected_dialog()

            def skip(modal):
                buttons = {button.text(): button for button in modal.buttons()}
                self.assertEqual(set(buttons), {'Skip', 'Keep both', 'Cancel'})
                self.assertIn('First.rmdoc', modal.text())
                self.assertIn('Second.rmdoc', modal.text())
                self.assertIn('Synthetic upload', modal.text())
                buttons['Skip'].click()
                return modal.result()

            with (patch.object(paste, 'clipboard_files', return_value=(paths, True, b'test')),
                  patch.object(paste, 'open_route') as route,
                  patch.object(qt.QMessageBox, 'exec', skip),
                  patch.object(dialog.paste, 'confirm', return_value=False) as confirm):
                dialog.send_button.click()
                self.wait_until(lambda: not dialog.progress.busy)
                plan = confirm.call_args.args[0]
                self.assertEqual([book.filename for book in plan.books], ['First.rmdoc'])
                self.assertIn('Skipped 1', plan.prompt)
                route.assert_not_called()
                self.assertTrue(all(path.exists() for path in paths))

    def test_paste_regular_and_cut_selections_single_publication_and_readback(self):
        from contextlib import nullcontext
        from features.notebooks.remarkable.desktop import paste
        for moving in (False, True):
            tablet = FakeTablet(upload_fixture())
            prepared = {}
            verified = []

            class Route:
                def snapshot(self):
                    return tablet.snapshot()

                def stage(self, batch, target, candidate):
                    prepared[target.identity] = candidate

                def publish(self, targets):
                    for target in targets:
                        tablet.publish(target, prepared[target.identity], keep_both=True,
                                       report=lambda *_: None, cancelled=lambda: False)

                def verify(self, target, receipt, cancelled):
                    verified.append(target.identity)

            with self.subTest(move=moving), self.temporary_directory() as folder:
                paths = tuple(Path(folder) / name for name in ('A.rmdoc', 'B.rmdoc'))
                for path in paths:
                    path.write_bytes(upload_fixture().to_bytes())
                dialog = self.connected_dialog(tablet.snapshot())
                dialog.browser.navigate(FOLDER)
                with (patch.object(paste, 'clipboard_files', return_value=(paths, moving, b'test')),
                      patch.object(paste, 'open_route', return_value=nullcontext(Route())) as route,
                      patch.object(paste, 'prune_cut_clipboard') as prune,
                      patch.object(dialog.paste, 'ask', return_value='accept'),
                      patch.object(dialog.paste, 'confirm', return_value=True) as confirm):
                    dialog.send_button.click()
                    self.wait_until(lambda: not dialog.progress.busy)
                    self.assertEqual(confirm.call_count, 1, dialog.progress.message.text())
                    self.assertEqual(route.call_count, 1)
                    self.assertEqual(len(verified), 2, dialog.progress.message.text())
                    self.assertEqual(prune.call_count, int(moving))
                self.assertEqual(dialog.browser.directory, FOLDER)
                self.assertTrue(all(path.exists() != moving for path in paths))
                dialog.close()

    def test_send_and_retrieve_root_and_nested_copies_with_keep_both(self):
        book = upload_fixture(template='Logistics Grid')
        source = book.to_bytes()
        candidate = prepare_upload(source)
        prepared = read_archive(candidate.archive)
        tablet = FakeTablet(book)
        existing = dict(tablet.members[book.id])
        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, '_pending_sends', {}), \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot), \
                patch.object(remarkable_ssh, 'ssh_stream', tablet.export_stream):
            path = Path(folder) / 'local-file-name.rmdoc'
            path.write_bytes(source)
            dialog = self.fake_dialog(tablet)
            for directory, label, collision in ((ROOT, 'My files', False),
                                                (OTHER, 'My files / Projects / Projects', True)):
                dialog.browser.navigate(directory)
                if collision:
                    self.send(dialog, path, label, button='Cancel', collision=True)
                    self.assertEqual(len(tablet.attempts), 1)
                self.send(dialog, path, label, button='Keep both' if collision else 'Send', collision=collision)
                target = tablet.attempts[-1]
                self.assertEqual(target.destination.identity, directory)
                self.assertNotEqual(target.identity, book.id)
                self.assertEqual(dialog.browser.directory, directory)
                self.assertEqual(dialog.browser.selected(), target.identity)
                self.assertTrue(dialog.save_button.isEnabled())
                self.assertIn(f'Sent “{book.name}” to {label}', dialog.progress.message.text())
                retrieved = Path(folder) / f'{target.identity}.rmdoc'
                with self.picker(retrieved):
                    dialog.save_button.click()
                    self.wait_until(lambda: not dialog.progress.busy)
                self.assertTrue(retrieved.exists(), dialog.progress.message.text())
                restored = Notebook.read(retrieved.read_bytes())
                self.assertEqual((restored.id, restored.name, restored.content.get('fileType')),
                                 (target.identity, book.name, 'pdf'))
                for name, data in prepared.items():
                    if name.startswith(book.id) and name != book.id + '.metadata':
                        self.assertEqual(restored.members[target.identity + name[len(book.id):]], data)
            self.assertEqual(path.read_bytes(), source)
            self.assertEqual(tablet.members[book.id], existing)
            self.assertEqual(len(tablet.members), 3)

    def test_invalid_input_and_preparation_cancellation_never_submit(self):
        tablet = FakeTablet(Notebook.new('Original', template='Blank'))
        started = Event()
        release = Event()

        def prepare(_path, *, cancelled):
            started.set()
            if release.wait(5) and cancelled():
                raise OperationCancelled()
            raise AssertionError('Preparation did not receive cancellation.')

        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, '_pending_sends', {}), \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot):
            invalid = Path(folder) / 'broken.rmdoc'
            invalid.write_bytes(b'invalid archive')
            dialog = self.fake_dialog(tablet)
            with patch.object(qt.QFileDialog, 'getOpenFileName', return_value=(str(invalid), '')), \
                    patch.object(qt.QMessageBox, 'exec') as confirmation:
                dialog.send_button.click()
                self.wait_until(lambda: not dialog.progress.busy)
                self.assertIn('Operation failed', dialog.progress.message.text())
                self.assertEqual(invalid.read_bytes(), b'invalid archive')
                with patch.object(remarkable_retrieval, 'prepare_file', prepare):
                    dialog.send_button.click()
                    try:
                        self.wait_until(started.is_set)
                    finally:
                        dialog.progress.cancel_button.click()
                        release.set()
                        self.wait_until(lambda: not dialog.progress.busy)
                self.assertEqual(dialog.progress.message.text(), 'Cancelled.')
            confirmation.assert_not_called()
            self.assertEqual(tablet.attempts, [])

    def test_lost_acknowledgement_is_reconciled_after_reopen_without_resubmitting(self):
        book = upload_fixture()
        tablet = FakeTablet(book)

        def disconnect(_cancelled):
            tablet.offline = True
            raise OSError('Lost acknowledgement.')

        tablet.after_publish = disconnect
        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, '_pending_sends', {}), \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot):
            path = Path(folder) / 'send.rmdoc'
            path.write_bytes(book.to_bytes())
            dialog = self.fake_dialog(tablet)
            self.send(dialog, path, 'My files')
            self.assertIn('uncertain', dialog.progress.message.text())
            self.assertEqual(dialog.send_button.text(), 'Check Send Status')
            dialog.reject()
            tablet.offline = False
            dialog = self.fake_dialog(tablet)
            self.assertEqual(dialog.send_button.text(), 'Check Send Status')
            with patch.object(qt.QFileDialog, 'getOpenFileName') as picker:
                dialog.send_button.click()
                self.wait_until(lambda: not dialog.progress.busy)
            picker.assert_not_called()
            self.assertEqual(len(tablet.attempts), 1)
            self.assertEqual(dialog.browser.selected(), tablet.attempts[0].identity)
            self.assertEqual(dialog.send_button.text(), 'Send to tablet…')

    def test_cancel_after_publication_keeps_identity_available_for_readback(self):
        book = upload_fixture()
        tablet = FakeTablet(book)
        submitted = Event()
        release = Event()

        def await_cancel(cancelled):
            submitted.set()
            if release.wait(5) and cancelled():
                raise OperationCancelled()
            raise AssertionError('Publication did not receive cancellation.')

        tablet.after_publish = await_cancel
        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, '_pending_sends', {}), \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot):
            path = Path(folder) / 'send.rmdoc'
            path.write_bytes(book.to_bytes())
            dialog = self.fake_dialog(tablet)
            with patch.object(qt.QFileDialog, 'getOpenFileName', return_value=(str(path), '')), \
                    self.confirmation(book.name, 'My files', 'Send'):
                dialog.send_button.click()
                try:
                    self.wait_until(submitted.is_set)
                finally:
                    dialog.progress.cancel_button.click()
                    release.set()
                    self.wait_until(lambda: not dialog.progress.busy)
            self.assertIn('uncertain', dialog.progress.message.text())
            dialog.send_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            self.assertEqual(len(tablet.attempts), 1)
            self.assertEqual(dialog.browser.selected(), tablet.attempts[0].identity)

    def test_absence_requires_route_confirmation_before_another_send(self):
        book = upload_fixture()
        tablet = FakeTablet(book)

        def disconnect_before_commit():
            raise OSError('Submission interrupted.')

        tablet.before_publish = disconnect_before_commit
        with self.temporary_directory() as folder, \
                patch.object(remarkable_retrieval, '_pending_sends', {}), \
                patch.object(remarkable_retrieval, 'list_snapshot', tablet.snapshot):
            path = Path(folder) / 'send.rmdoc'
            path.write_bytes(book.to_bytes())
            dialog = self.fake_dialog(tablet)
            self.send(dialog, path, 'My files')
            dialog.send_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            self.assertIn('uncertain', dialog.progress.message.text())
            self.assertEqual(len(tablet.attempts), 1)
            tablet.settled.add(tablet.attempts[0].identity)
            dialog.send_button.click()
            self.wait_until(lambda: not dialog.progress.busy)
            self.assertIn('No notebook was published', dialog.progress.message.text())
            tablet.before_publish = lambda: None
            self.send(dialog, path, 'My files')
            self.assertEqual(len(tablet.attempts), 2)
            self.assertEqual(len(tablet.members), 2)
