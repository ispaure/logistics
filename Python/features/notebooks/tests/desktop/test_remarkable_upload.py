"""Generated folder uploads against an in-memory create-only tablet route."""

from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from commonUtils.filesystem.local_access import protect_local_root
from commonUtils.runtime.operations import OperationCancelled
from commonUtils.testing.stages import TestStage
from commonUtils.tests.qt_test_case import QtTestCase
from commonUtils.ui import pyside as qt

from features.notebooks.remarkable import upload_source as local
from features.notebooks.documents.notebook import Notebook, read_archive
from features.notebooks.remarkable.send import SendDestination, SendRejected, prepare_file
from features.notebooks.remarkable.store import ROOT, TabletSnapshot
from features.notebooks.remarkable.transfer import prepare_upload
from features.notebooks.remarkable.upload import ConflictChoice, UploadBatch, plan_upload
from features.notebooks.remarkable.desktop import retrieval as remarkable_retrieval, upload as remarkable_upload
from Python.features.notebooks.tests.desktop.test_remarkable_retrieval import FakeTablet, FOLDER, OTHER
from Python.features.notebooks.tests.desktop.test_remarkable_transfer import fixture

TEST_STAGE = TestStage.REGRESSION


class FolderTablet(FakeTablet):
    def __init__(self, book):
        super().__init__(book)
        self.folder_calls = []
        self.after_folder = lambda: None
        self.late_folder = False

    def snapshot(self, *args, cancelled=None, **kwargs):
        return super().snapshot(*args, **kwargs)

    def create_folder(self, target, *, report, cancelled):
        self.folder_calls.append(target)
        if self.late_folder:
            raise OSError('Lost folder acknowledgement')
        snapshot = self.snapshot()
        if (target.identity in self.metadata or
                SendDestination.from_snapshot(snapshot, target.destination.identity) != target.destination or
                any(snapshot.entries[key].title.casefold() == target.title.casefold()
                    for key in snapshot.children[target.destination.identity])):
            raise SendRejected('Destination changed before folder creation.')
        self.metadata[target.identity] = dict(type='CollectionType', visibleName=target.title,
                                              parent=target.destination.identity)
        self.after_folder()


class FolderUploadTests(QtTestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = qt.QApplication.instance() or qt.QApplication([])

    def setUp(self):
        super().setUp()
        self.book = fixture(template='Logistics Grid')
        self.tablet = FolderTablet(self.book)
        self.root = Path(self.temporary_directory().name) / 'Projects'
        self.root.mkdir()
        self.original = self.book.to_bytes()
        self.progress = []
        self.cancelled = Event()
        self.callbacks = dict(report=lambda *args: self.progress.append(args), cancelled=self.cancelled.is_set)
        self.endpoint = ('folder-fixture.invalid', 22)
        self.addCleanup(patch.stopall)
        patch.object(remarkable_upload, '_pending_uploads', {}).start()
        patch.object(remarkable_retrieval, 'list_snapshot', self.tablet.snapshot).start()

    def source(self):
        return local.scan_upload(self.root, **self.callbacks)

    def batch(self, choice=ConflictChoice.KEEP, directory=ROOT):
        snapshot = self.tablet.snapshot()
        dest = SendDestination.from_snapshot(snapshot, directory)
        return UploadBatch(plan_upload(self.source(), snapshot, dest, choice))

    def execute(self, batch):
        return batch.run(self.tablet, **self.callbacks)

    def test_preview_conflicts_and_merged_tree_retain_sources_assets_and_existing_ids(self):
        nested = self.root / 'Projects'
        nested.mkdir()
        (nested / 'Empty').mkdir()
        for path in (nested / 'one.rmdoc', self.root / 'first.rmdoc', self.root / 'second.RMDOC'):
            path.write_bytes(self.original)
        (self.root / 'manual.txt').write_text('unrelated')
        (self.root / 'broken.rmdoc').write_bytes(b'invalid')
        old = deepcopy(self.tablet.metadata)
        old_notebook = dict(self.tablet.members[self.book.id])
        skip = self.batch(ConflictChoice.SKIP)
        self.assertEqual(skip.included, ())
        merge = self.batch(ConflictChoice.MERGE)
        by_path = {item.source.relative.relative_to(self.root.name): item for item in merge.plan.items}
        self.assertEqual(by_path[Path()].target.identity, FOLDER)
        self.assertEqual(by_path[Path('Projects')].target.identity, OTHER)
        self.assertEqual(by_path[Path('Projects/one.rmdoc')].action, 'Skipped name conflict')
        self.assertEqual(by_path[Path('second.RMDOC')].action, 'Skipped name conflict')
        self.assertEqual(by_path[Path('manual.txt')].action, 'Unsupported file')
        self.assertIn('Invalid', by_path[Path('broken.rmdoc')].action)
        self.assertEqual(self.execute(merge).message, 'Upload complete.')
        empty_id = by_path[Path('Projects/Empty')].target.identity
        self.assertEqual(self.tablet.snapshot().children[empty_id], ())
        self.assertEqual(self.tablet.metadata[empty_id]['parent'], OTHER)
        self.assertEqual(len(self.tablet.attempts), 1)
        self.assertEqual(self.tablet.attempts[0].destination.identity, FOLDER)
        self.assertEqual({key: self.tablet.metadata[key] for key in old}, old)
        self.assertEqual(self.tablet.members[self.book.id], old_notebook)
        self.assertEqual((self.root / 'broken.rmdoc').read_bytes(), b'invalid')
        self.assertEqual((self.root / 'first.rmdoc').read_bytes(), self.original)
        # A numbered sibling preserves every supported local notebook, even with repeated archive titles/IDs.
        keep = self.batch()
        self.assertEqual(self.execute(keep).message, 'Upload complete.')
        self.assertEqual(len(keep.verified), 6)
        root = keep.included[0].target
        self.assertEqual(self.tablet.metadata[root.identity]['visibleName'], 'Projects (2)')
        self.assertEqual([self.tablet.metadata[key]['visibleName'] for key in self.tablet.snapshot().children[root.identity]],
                         ['Projects', self.book.name, self.book.name + ' (2)'])
        child = next(item.target for item in keep.included if item.source.relative == Path('Projects/Projects'))
        self.assertEqual(child.destination.identity, root.identity)
        self.assertEqual({self.tablet.metadata[key]['visibleName'] for key in self.tablet.snapshot().children[child.identity]},
                         {'Empty', self.book.name})
        copy = self.tablet.attempts[-1].identity
        candidate = read_archive(prepare_upload(self.original).archive)
        members = self.tablet.members[copy]
        assets = [name for name in candidate if name.endswith(('.rm', '.png', '.pdf'))]
        self.assertEqual({Path(name).suffix for name in assets}, {'.rm', '.png', '.pdf'})
        for name in assets:
            self.assertEqual(members[copy + name[len(self.book.id):]], candidate[name])
        self.assertEqual(self.progress[-1][:2], (6, 6))

    def test_ambiguous_or_mixed_type_merge_skips_whole_branch(self):
        (self.root / 'Empty').mkdir()
        for kind in ('CollectionType', 'DocumentType'):
            with self.subTest(kind=kind):
                identity = str(uuid4())
                self.tablet.metadata[identity] = dict(type=kind, visibleName='PROJECTS', parent=ROOT)
                batch = self.batch(ConflictChoice.MERGE)
                self.assertFalse(batch.included)
                self.assertEqual(batch.plan.items[1].action, 'Skipped with parent folder')
                del self.tablet.metadata[identity]

    def test_cancel_after_notebook_and_retry_uses_the_same_folder_and_notebook_uuids(self):
        for name in ('one', 'two'):
            (self.root / f'{name}.rmdoc').write_bytes(self.original)
        batch = self.batch(directory=OTHER)
        self.tablet.after_publish = lambda _cancelled: self.cancelled.set()
        self.assertIn('cancelled', self.execute(batch).message)
        first = batch.pending.target
        root = batch.included[0].target
        self.assertEqual(batch.verified, {root.identity})
        self.assertEqual(self.tablet.metadata[first.identity]['parent'], root.identity)
        self.cancelled.clear()
        self.tablet.after_publish = lambda _cancelled: None
        self.assertEqual(self.execute(batch).message, 'Upload complete.')
        self.assertEqual(len(self.tablet.folder_calls), 1)
        self.assertEqual([call.identity for call in self.tablet.attempts], [i.target.identity for i in batch.included[1:]])
        self.assertEqual(batch.verified, {i.target.identity for i in batch.included})

    def test_absent_folder_requires_settlement_before_retrying_reserved_uuid(self):
        batch = self.batch()
        self.tablet.late_folder = True
        self.execute(batch)
        target = batch.pending.target
        self.tablet.late_folder = False
        self.assertIn('unsettled', self.execute(batch).message)
        self.assertEqual(self.tablet.folder_calls, [target])
        self.tablet.settled.add(target.identity)
        self.assertEqual(self.execute(batch).message, 'Upload complete.')
        self.assertEqual(self.tablet.folder_calls, [target, target])

    def test_replaced_or_moved_folder_and_duplicate_observation_block_retry(self):
        (self.root / 'book.rmdoc').write_bytes(self.original)
        batch = self.batch()
        self.tablet.after_folder = self.cancelled.set
        self.execute(batch)
        target = batch.pending.target
        self.cancelled.clear()
        self.tablet.after_folder = lambda: None
        self.tablet.metadata[target.identity]['visibleName'] = 'Other name'
        self.tablet.metadata[str(uuid4())] = dict(type='CollectionType', visibleName=target.title, parent=ROOT)
        self.assertIn('differs', self.execute(batch).message)
        self.tablet.metadata[target.identity].update(visibleName=target.title, parent=OTHER)
        self.assertIn('differs', self.execute(batch).message)
        self.tablet.metadata[target.identity]['parent'] = ROOT
        observations = [(key, 'read') for key in self.tablet.metadata] + [(target.identity, 'read')]
        ambiguous = TabletSnapshot.from_metadata(self.tablet.metadata, observations=observations)
        with patch.object(self.tablet, 'snapshot', return_value=ambiguous):
            self.assertIn('differs', self.execute(batch).message)
        self.assertIs(batch.pending.target, target)
        self.assertFalse(self.tablet.attempts)
        self.assertEqual(self.tablet.folder_calls, [target])

    def test_display_fallbacks_and_wrong_type_cannot_verify_a_pending_folder(self):
        self.root = self.root.rename(self.root.with_name('Untitled folder'))
        batch = self.batch()
        self.tablet.after_folder = self.cancelled.set
        self.execute(batch)
        self.cancelled.clear()
        target = batch.pending.target
        record = self.tablet.metadata[target.identity]
        for field, value in (('visibleName', None), ('parent', None), ('type', 'DocumentType')):
            with self.subTest(field=field):
                original = record[field]
                record[field] = value
                self.assertIn('differs', self.execute(batch).message)
                self.assertEqual(batch.verified_count, 0)
                self.assertEqual(batch.pending.target, target)
                record[field] = original
        self.assertEqual(self.execute(batch).message, 'Upload complete.')
        self.assertEqual(self.tablet.folder_calls, [target])

    def test_local_change_and_late_collision_preserve_files_and_created_folders(self):
        path = self.root / 'one.rmdoc'
        path.write_bytes(self.original)
        batch = self.batch()
        path.write_bytes(Notebook.new('Different', template='Blank').to_bytes())
        self.assertIn('changed', self.execute(batch).message)
        folder = self.tablet.folder_calls[0]
        self.assertEqual(batch.verified, {folder.identity})
        path.write_bytes(self.original)
        late = dict(type='DocumentType', visibleName=self.book.name, parent=folder.identity)
        self.tablet.metadata[str(uuid4())] = late
        self.assertIn('after the preview', self.execute(batch).message)
        self.assertFalse(self.tablet.attempts)
        self.assertEqual(self.tablet.folder_calls, [folder])
        self.assertIsNone(batch.pending)
        self.tablet.metadata[folder.identity]['parent'] = FOLDER
        self.assertIn('differs', self.execute(batch).message)

    def test_last_snapshot_rechecks_earlier_copies_without_recreating_them(self):
        for name in ('one', 'two'):
            (self.root / f'{name}.rmdoc').write_bytes(self.original)
        batch = self.batch()
        def move_first(_cancelled):
            if len(self.tablet.attempts) == 2:
                self.tablet.metadata[self.tablet.attempts[0].identity]['parent'] = OTHER
        self.tablet.after_publish = move_first
        self.assertIn('differs', self.execute(batch).message)
        self.assertTrue(batch.unfinished)
        self.assertEqual(batch.verified_count, 2)
        self.assertIn('differs', self.execute(batch).message)
        self.assertEqual(len(self.tablet.attempts), 2)
        self.tablet.metadata[self.tablet.attempts[0].identity]['parent'] = batch.included[0].target.identity
        self.assertEqual(self.execute(batch).message, 'Upload complete.')
        self.assertFalse(batch.unfinished)
        self.assertEqual(len(self.tablet.attempts), 2)

    def test_racing_conflict_is_rejected_at_commit_and_ambiguous_merge_at_readback(self):
        batch = self.batch(ConflictChoice.MERGE)
        self.tablet.metadata[str(uuid4())] = dict(type='CollectionType', visibleName=self.root.name, parent=ROOT)
        self.assertIn('ambiguous', self.execute(batch).message)
        self.assertEqual(self.tablet.folder_calls, [])
        (self.root / 'book.rmdoc').write_bytes(self.original)
        batch = self.batch()
        book = batch.included[-1].target
        existing = str(uuid4())
        def race():
            self.tablet.metadata[existing] = dict(type='DocumentType', visibleName=book.title,
                                                  parent=book.destination.identity)
        self.tablet.before_publish = race
        self.assertIn('already has this name', self.execute(batch).message)
        self.assertIsNone(batch.pending)
        self.assertNotIn(book.identity, self.tablet.metadata)
        self.assertEqual(self.tablet.snapshot().children[book.destination.identity], (existing,))

    def test_limits_include_unsupported_files_and_links_and_allow_scanning_cancellation(self):
        (self.root / 'book.rmdoc').write_bytes(self.original)
        (self.root / 'other.txt').touch()
        with patch.object(local, 'MAX_ENTRIES', 2), self.assertRaisesRegex(ValueError, 'up to 2 local entries'):
            self.source()
        with patch.object(local, 'MAX_DEPTH', 1), self.assertRaisesRegex(ValueError, 'path components'):
            self.source()
        with patch.object(local, 'MAX_SOURCE_BYTES', 1), self.assertRaisesRegex(ValueError, 'MiB'):
            self.source()
        self.cancelled.set()
        with self.assertRaises(OperationCancelled):
            self.source()

    def test_linked_file_and_folder_reported_and_never_traversed(self):
        try:
            (self.root / 'back').symlink_to(self.root, target_is_directory=True)
            (self.root / 'book.rmdoc').symlink_to(self.root / 'missing')
        except OSError as error:
            self.skipTest(f'Link creation unavailable: {error}')
        items = self.source().items
        self.assertEqual(len(items), 3)
        self.assertTrue(all('Skipped link' in item.issue for item in items[1:]))

    def test_source_reads_respect_provider_boundaries_and_original_directory_identity(self):
        protected = self.root / 'Private'
        protected.mkdir()
        path = protected / 'book.rmdoc'
        path.write_bytes(self.original)
        batch = self.batch()
        release = protect_local_root(object(), protected, 'Open this folder through its provider.')
        try:
            with self.assertRaisesRegex(PermissionError, 'provider'):
                self.source()
            with self.assertRaisesRegex(PermissionError, 'provider'):
                prepare_file(path, cancelled=self.cancelled.is_set)
        finally:
            release()
        protected.rename(self.root / 'Original')
        protected.mkdir()
        path.write_bytes(self.original)
        self.assertIn('folder changed', self.execute(batch).message)
        self.assertFalse(self.tablet.attempts)

    def dialog(self, *, qualified):
        route = lambda endpoint: self.tablet if endpoint == self.endpoint else None
        dialog = remarkable_retrieval.RetrievalDialog(qualified_send_route=route,
                                                       qualified_upload_route=route if qualified else None)
        dialog.host.setText(self.endpoint[0])
        dialog.connect_tablet()
        self.wait_until(lambda: not dialog.progress.busy)
        return dialog

    def preview(self, dialog, callback):
        with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(self.root)), \
                patch.object(remarkable_upload.UploadDetails, 'exec', callback):
            dialog.upload.choose.click()
            self.wait_until(lambda: not dialog.progress.busy)

    def test_browser_read_only_preview_and_independent_batch_qualification_gate(self):
        dialog = self.dialog(qualified=False)
        seen = []
        def inspect(details):
            seen.append(details.summary.text())
            self.assertFalse(details.submit.isEnabled())
            self.assertEqual(details.tree.topLevelItem(0).text(0), self.root.name)
            details.choices.setCurrentIndex(2)
            self.assertFalse(details.submit.isEnabled())
            return qt.QDialog.DialogCode.Accepted
        self.preview(dialog, inspect)
        self.assertIn(remarkable_upload.UNAVAILABLE, seen[0])
        self.assertEqual(self.tablet.folder_calls, [])
        self.assertFalse(remarkable_upload._pending_uploads)

    def test_browser_stale_confirmation_rejects_generation_destination_and_route_changes(self):
        dialog = self.dialog(qualified=True)
        def stale(change):
            def confirm(details):
                details.choices.setCurrentIndex(2)
                self.assertTrue(details.submit.isEnabled())
                change()
                return qt.QDialog.DialogCode.Accepted
            self.preview(dialog, confirm)
            self.assertIn('changed', dialog.progress.message.text())
        stale(lambda: setattr(dialog, 'connection_generation', dialog.connection_generation + 1))
        stale(lambda: dialog.browser.navigate(OTHER))
        stale(lambda: setattr(dialog.upload, 'route_for', lambda _endpoint: None))
        self.assertEqual(self.tablet.folder_calls, [])

    def test_browser_reopen_reconciles_lost_folder_ack_and_refuses_other_route(self):
        (self.root / 'book.rmdoc').write_bytes(self.original)
        dialog = self.dialog(qualified=True)
        def disconnect():
            self.tablet.offline = True
            raise OSError('Lost acknowledgement')
        self.tablet.after_folder = disconnect
        def confirm(details):
            self.assertFalse(details.submit.isEnabled())
            details.choices.setCurrentIndex(2)
            self.assertTrue(details.submit.isEnabled())
            self.assertIn('My files', details.summary.text())
            self.assertEqual(details.tree.topLevelItem(0).text(1), 'Projects (2)')
            return qt.QDialog.DialogCode.Accepted
        self.preview(dialog, confirm)
        self.assertIn('original UUID', dialog.progress.message.text())
        self.assertTrue(dialog.upload.retry.isEnabled())
        dialog.reject()
        self.tablet.offline = False
        self.tablet.after_folder = lambda: None
        dialog = self.dialog(qualified=True)
        folder = self.tablet.folder_calls[0]
        self.assertFalse(dialog.upload.choose.isEnabled())
        route_for = dialog.upload.route_for
        dialog.upload.route_for = lambda _endpoint: object()
        dialog.update_actions()
        self.assertFalse(dialog.upload.retry.isEnabled())
        dialog.upload.resume()
        self.assertFalse(dialog.progress.busy)
        dialog.upload.route_for = route_for
        dialog.update_actions()
        dialog.upload.retry.click()
        self.wait_until(lambda: not dialog.progress.busy)
        self.assertIn('2 of 2 verified', dialog.progress.message.text())
        self.assertEqual(self.tablet.folder_calls, [folder])
        self.assertEqual([call.destination.identity for call in self.tablet.attempts], [folder.identity])
        self.assertIn(folder.identity, dialog.browser.snapshot.children[ROOT])
        self.assertTrue(dialog.upload.results.isEnabled())
        self.assertTrue(dialog.upload.choose.isEnabled())
        def results(details):
            row = details.tree.topLevelItem(0)
            self.assertEqual(row.child(0).text(2), 'Verified new copy')
            return qt.QDialog.DialogCode.Rejected
        with patch.object(remarkable_upload.UploadDetails, 'exec', results):
            dialog.upload.results.click()

    def test_browser_cancel_and_retry_after_notebook_publication(self):
        for name in ('one', 'two'):
            (self.root / f'{name}.rmdoc').write_bytes(self.original)
        dialog = self.dialog(qualified=True)
        dialog.browser.navigate(OTHER)
        published, release = Event(), Event()
        def await_cancel(cancelled):
            published.set()
            if release.wait(5) and cancelled():
                raise OperationCancelled()
            raise AssertionError('Folder upload did not observe cancellation.')
        self.tablet.after_publish = await_cancel
        def confirm(details):
            self.assertIn('My files / Projects / Projects', details.summary.text())
            details.choices.setCurrentIndex(2)
            return qt.QDialog.DialogCode.Accepted
        with patch.object(qt.QFileDialog, 'getExistingDirectory', return_value=str(self.root)), \
                patch.object(remarkable_upload.UploadDetails, 'exec', confirm):
            dialog.upload.choose.click()
            try:
                self.wait_until(published.is_set)
            finally:
                dialog.progress.cancel_button.click()
                release.set()
                self.wait_until(lambda: not dialog.progress.busy)
        self.assertIn('1 of 3 verified', dialog.progress.message.text())
        self.assertIn('cancelled', dialog.progress.message.text())
        def results(details):
            row = details.tree.topLevelItem(0)
            self.assertIn('awaiting verification', row.child(0).text(2))
            self.assertEqual(row.child(1).text(2), 'Unfinished')
            return qt.QDialog.DialogCode.Rejected
        with patch.object(remarkable_upload.UploadDetails, 'exec', results):
            dialog.upload.results.click()
        self.tablet.after_publish = lambda _cancelled: None
        dialog.upload.retry.click()
        self.wait_until(lambda: not dialog.progress.busy)
        self.assertIn('3 of 3 verified', dialog.progress.message.text())
        root = self.tablet.folder_calls[0]
        self.assertEqual(root.destination.identity, OTHER)
        self.assertEqual(len(self.tablet.folder_calls), 1)
        self.assertEqual(len(self.tablet.attempts), 2)
        self.assertEqual(len(set(dialog.browser.snapshot.children[root.identity])), 2)
