"""Checkpoint history retains immutable native ink once, not once per edit."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from features.notebooks.ink.commands import Editor
from features.notebooks.documents.notebook import Notebook
from features.notebooks.documents.recovery import Repository, STROKES_PER_CHECKPOINT
from features.notebooks.ink._vendor.rmscene import scene_stream as ss


class RecoverySharingTests(unittest.TestCase):
    def test_discard_keeps_exact_legacy_source_base_and_retries_after_fsync_failure(self):
        import json
        from io import BytesIO
        from zipfile import ZipFile
        from unittest.mock import patch
        from commonUtils.persistence import atomic_write_json
        from features.notebooks.documents.notebook import MAX_ARCHIVE, MAX_MEMBERS, read_archive
        from features.notebooks.documents.recovery import RecoveryIncomplete
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import local_document_resource

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.rmdoc'
            source.write_bytes(Notebook.new('Original').to_bytes())
            repository = Repository(root / 'recovery')
            with local_document_resource(source, max_bytes=MAX_ARCHIVE) as resource:
                document = NotebookDocument(Notebook.read(resource.read()), resource=resource, recovery=repository)
                editor = Editor(document.book, document.checkpoint)
                editor.apply(dict(op='rename', name='Draft'))
                members = read_archive(Notebook.new('Legacy replacement').to_bytes())
                members = {name: data for name, data in members.items() if not name.endswith('.rm')}
                for index in range(MAX_MEMBERS - len(members)):
                    members[f'opaque/{index}.bin'] = b'\xfffuture'
                stream = BytesIO()
                with ZipFile(stream, 'w') as archive:
                    for name, data in members.items():
                        archive.writestr(name, data)
                original_bytes = stream.getvalue()
                source.write_bytes(original_bytes)
                def write_manifest(*args, **kwargs):
                    # Inject the failure after publication on every platform.
                    atomic_write_json(*args, **kwargs)
                    raise OSError('Directory sync unavailable')
                with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=write_manifest):
                    with self.assertRaises(RecoveryIncomplete) as failure:
                        document.discard()
                self.assertTrue(failure.exception.published)
                self.assertTrue(document.dirty)
                self.assertEqual(document.book.name, 'Draft')
                state = json.loads((repository.root / document.key / 'state.json').read_bytes())
                self.assertEqual((repository.root / document.key / state['base']).read_bytes(), original_bytes)
                self.assertEqual(repository.open(document.key).members, members)
                editor.apply(dict(op='rename', name='Retry draft'))
                self.assertEqual(repository.open(document.key).name, 'Retry draft')
                document.discard()
                state = json.loads((repository.root / document.key / 'state.json').read_bytes())
                self.assertEqual((repository.root / document.key / state['base']).read_bytes(), original_bytes)
                self.assertEqual(source.read_bytes(), original_bytes)
                self.assertFalse(document.dirty)

    def test_checkpoint_publication_receipts_preserve_edit_undo_redo_and_revision(self):
        import json
        from unittest.mock import patch
        from commonUtils.persistence import atomic_write_json
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        from features.notebooks.documents.recovery import RecoveryIncomplete
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import local_document_resource
        from features.notebooks.documents.source_binding import binding_path, remember_source

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.rmdoc'
            source.write_bytes(Notebook.new('Saved').to_bytes())
            original = source.read_bytes()
            repository = Repository(root / 'recovery')
            with local_document_resource(source, max_bytes=MAX_ARCHIVE) as resource:
                document = NotebookDocument(Notebook.read(resource.read()), resource=resource,
                    recovery=repository, changed=remember_source)
                remember_source(document)
                editor = Editor(document.book, document.checkpoint)
                def write_manifest(*args, **kwargs):
                    # Inject the failure after publication on every platform.
                    atomic_write_json(*args, **kwargs)
                    raise OSError('Directory sync unavailable')
                for action, strokes, history in [(dict(op='stroke', points=[[20, 30, .5]]), 1, (1, 0)),
                                                 (dict(op='undo'), 0, (0, 1)), (dict(op='redo'), 1, (1, 0))]:
                    directory = repository.root / document.key
                    previous = json.loads((directory / 'state.json').read_bytes())
                    prior_objects = [directory / previous['base']] + [directory / (page['ink'] + '.rm')
                                                                     for page in previous['pages']]
                    with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=write_manifest):
                        with self.assertRaises(RecoveryIncomplete) as failure:
                            editor.apply(action)
                    self.assertTrue(failure.exception.published)
                    self.assertEqual(len(document.book.page(0).strokes), strokes)
                    self.assertEqual(len(repository.open(document.key).page(0).strokes), strokes)
                    self.assertEqual((len(editor.undo), len(editor.redo)), history)
                    self.assertTrue(document.dirty)
                    self.assertTrue(json.loads(binding_path(repository, document.key).read_bytes())['dirty'])
                    self.assertTrue(all(path.exists() for path in prior_objects),
                                    'Unconfirmed directory durability must retain the prior manifest objects')
                with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=OSError('Before publication')):
                    with self.assertRaisesRegex(OSError, 'Before publication'):
                        editor.apply(dict(op='undo'))
                self.assertEqual(len(document.book.page(0).strokes), 1)
                self.assertEqual((len(editor.undo), len(editor.redo)), (1, 0))
                previous = json.loads((directory / 'state.json').read_bytes())
                old_ink = directory / (previous['pages'][0]['ink'] + '.rm')
                editor.apply(dict(op='undo'))
                self.assertEqual(len(repository.open(document.key).page(0).strokes), 0)
                self.assertFalse(old_ink.exists(), 'A confirmed checkpoint may prune the old ink snapshot')
                self.assertEqual(source.read_bytes(), original)

    def test_stale_checkpoint_and_failed_rollback_preserve_newer_source_binding(self):
        from unittest.mock import patch
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        from features.notebooks.documents.recovery import RecoveryIncomplete
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import local_document_resource
        from features.notebooks.documents.source_binding import binding_path, remember_source

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.rmdoc'
            source.write_bytes(Notebook.new('Saved').to_bytes())
            repository = Repository(root / 'recovery')
            with local_document_resource(source, max_bytes=MAX_ARCHIVE) as resource:
                document = NotebookDocument(Notebook.read(resource.read()), resource=resource,
                    recovery=repository, changed=remember_source)
                remember_source(document)
                binding = binding_path(repository, document.key)
                other = NotebookDocument(repository.open(document.key), resource=resource,
                    recovery=repository, key=document.key, changed=remember_source)
                Editor(other.book, other.checkpoint).apply(dict(op='rename', name='Other window'))
                before = binding.read_bytes()
                editor = Editor(document.book, document.checkpoint)
                with self.assertRaisesRegex(ValueError, 'another window'):
                    editor.apply(dict(op='rename', name='Stale window'))
                self.assertEqual(binding.read_bytes(), before)
                self.assertEqual(document.book.name, 'Saved')
                self.assertFalse(document.dirty)
                newer_binding = b'{"future": "another writer"}'
                def reject(*args):
                    binding.write_bytes(newer_binding)
                    raise OSError('Recovery unavailable')
                with patch.object(repository, 'save', side_effect=reject):
                    with self.assertRaisesRegex(RecoveryIncomplete, 'binding could not be restored'):
                        Editor(other.book, other.checkpoint).apply(dict(op='rename', name='Keep in RAM'))
                self.assertEqual(binding.read_bytes(), newer_binding)
                self.assertEqual(other.book.name, 'Keep in RAM')
                self.assertTrue(other.dirty)

    def test_binding_publication_and_rollback_write_failures_report_the_retained_state(self):
        import json
        from unittest.mock import patch
        from commonUtils.persistence import atomic_write_json
        from commonUtils.persistence.atomic import atomic_write_bytes
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        from features.notebooks.documents.recovery import RecoveryIncomplete
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import local_document_resource
        from features.notebooks.documents.source_binding import binding_path, remember_source

        for rollback_fails in (False, True):
            with self.subTest(rollback_fails=rollback_fails), TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / 'source.rmdoc'
                source.write_bytes(Notebook.new('Saved').to_bytes())
                repository = Repository(root / 'recovery')
                with local_document_resource(source, max_bytes=MAX_ARCHIVE) as resource:
                    document = NotebookDocument(Notebook.read(resource.read()), resource=resource,
                        recovery=repository, changed=remember_source)
                    remember_source(document)
                    binding = binding_path(repository, document.key)
                    before = binding.read_bytes()
                    editor = Editor(document.book, document.checkpoint)
                    def write_binding(*args, **kwargs):
                        atomic_write_json(*args, **kwargs)
                        raise OSError('Binding durability unavailable')
                    def reject_rollback(path, data, **kwargs):
                        if Path(path) == binding and data == before:
                            raise OSError('Rollback unavailable')
                        return atomic_write_bytes(path, data, **kwargs)
                    with patch('commonUtils.persistence.atomic_write_json', side_effect=write_binding):
                        if rollback_fails:
                            with patch('commonUtils.persistence.atomic.atomic_write_bytes', side_effect=reject_rollback):
                                with self.assertRaisesRegex(RecoveryIncomplete, 'binding could not be restored'):
                                    editor.apply(dict(op='stroke', points=[[20, 30, .5]]))
                        else:
                            with self.assertRaisesRegex(OSError, 'Binding durability unavailable'):
                                editor.apply(dict(op='stroke', points=[[20, 30, .5]]))
                    self.assertEqual(len(document.book.page(0).strokes), int(rollback_fails))
                    self.assertEqual(len(editor.undo), int(rollback_fails))
                    self.assertEqual(document.dirty, rollback_fails)
                    self.assertEqual(json.loads(binding.read_bytes())['dirty'], rollback_fails)
                    self.assertEqual(len(repository.open(document.key).page(0).strokes), 0)
                    if not rollback_fails:
                        self.assertEqual(binding.read_bytes(), before)

    def test_discard_replaces_recovery_base_with_complete_saved_archive(self):
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import local_document_resource

        for replaced in (False, True):
            with self.subTest(replaced=replaced), TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / 'source.rmdoc'
                original = Notebook.new('Saved', template='Logistics Daily planner')
                original.members['opaque/future.bin'] = b'\x01\xffsaved member'
                source.write_bytes(original.to_bytes())
                repository = Repository(root / 'recovery')
                with local_document_resource(source, max_bytes=MAX_ARCHIVE) as resource:
                    document = NotebookDocument(Notebook.read(resource.read()), resource=resource,
                                                recovery=repository)
                    Editor(document.book, document.checkpoint).apply(dict(op='template',
                        name='Logistics Meeting notes', format='pro', visible=True))
                    if replaced:
                        replacement = Notebook.new('Replacement', template='Logistics Restaurant review')
                        replacement.content['fileType'] = 'pdf'
                        replacement.members[replacement.id + '.pdf'] = b'%PDF-opaque embedded source'
                        replacement.members['opaque/future.bin'] = b'\x02\xfereplacement member'
                        replacement.members[f'{replacement.id}/{replacement.pages[0].id}.future'] = b'page sidecar'
                        source.write_bytes(replacement.to_bytes())
                    saved_bytes = source.read_bytes()
                    expected = Notebook.read(saved_bytes)
                    document.discard()
                    recovered = repository.open(document.key)
                    self.assertEqual(recovered.id, expected.id)
                    self.assertEqual(recovered.members, expected.members)
                    self.assertEqual([page.template for page in recovered.pages],
                                     [page.template for page in expected.pages])
                    self.assertEqual(source.read_bytes(), saved_bytes)
                    self.assertFalse(document.dirty)

    def test_discard_base_publication_failures_keep_source_and_draft_retryable(self):
        from unittest.mock import Mock, patch
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import local_document_resource

        for failure in ('base', 'manifest', 'binding'):
            with self.subTest(failure=failure), TemporaryDirectory() as directory:
                root = Path(directory)
                source = root / 'source.rmdoc'
                original = Notebook.new('Original', template='Logistics Daily planner')
                original.members['opaque/future.bin'] = b'original opaque member'
                source.write_bytes(original.to_bytes())
                repository = Repository(root / 'recovery')
                changed = Mock()
                with local_document_resource(source, max_bytes=MAX_ARCHIVE) as resource:
                    document = NotebookDocument(Notebook.read(resource.read()), resource=resource,
                                                recovery=repository, changed=changed)
                    editor = Editor(document.book, document.checkpoint)
                    editor.apply(dict(op='template', name='Logistics Meeting notes', format='pro', visible=True))
                    draft = document.book
                    draft_members = dict(draft.members)
                    revision = resource.revision
                    replacement = Notebook.new('Replacement', template='Logistics Restaurant review')
                    replacement.members['opaque/future.bin'] = b'replacement opaque member'
                    source.write_bytes(replacement.to_bytes())
                    saved_bytes = source.read_bytes()
                    manifest = repository.root / document.key / 'state.json'
                    before = manifest.read_bytes()
                    target = {'base': 'features.notebooks.documents.recovery.atomic_write_bytes',
                              'manifest': 'features.notebooks.documents.recovery.atomic_write_json'}
                    failing = (patch(target[failure], side_effect=OSError('Publication unavailable'))
                               if failure != 'binding' else
                               patch.object(document, 'changed', side_effect=OSError('Publication unavailable')))
                    with failing:
                        with self.assertRaisesRegex(OSError, 'Publication unavailable'):
                            document.discard()
                    self.assertTrue(document.dirty)
                    self.assertIs(document.book, draft)
                    self.assertEqual(resource.revision, revision)
                    self.assertEqual(source.read_bytes(), saved_bytes)
                    if failure != 'binding':
                        self.assertEqual(manifest.read_bytes(), before)
                    # Any still-open draft can checkpoint its own complete base
                    # after failure, even if discard already published recovery.
                    editor.apply(dict(op='stroke', points=[[20, 30, .5]]))
                    recovered = repository.open(document.key)
                    self.assertEqual(recovered.id, draft.id)
                    self.assertEqual(recovered.members['opaque/future.bin'], b'original opaque member')
                    for name, data in draft_members.items():
                        if name.endswith(('.template', '.logistics-template.json')):
                            self.assertEqual(recovered.members[name], data)
                    self.assertEqual(len(recovered.page(0).strokes), 1)
                    document.discard()
                    self.assertEqual(repository.open(document.key).members, Notebook.read(saved_bytes).members)
                    self.assertEqual(source.read_bytes(), saved_bytes)
                    self.assertFalse(document.dirty)

    def test_rejected_binding_checkpoint_keeps_recovery_and_editor_aligned(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from features.notebooks.documents.storage import NotebookDocument

        with TemporaryDirectory() as directory:
            book = Notebook.new('Binding failure')
            repository = Repository(Path(directory))
            resource = SimpleNamespace(policy=SimpleNamespace(writable=True), check=Mock())
            changed = Mock(side_effect=OSError('Source binding unavailable'))
            document = NotebookDocument(book, resource=resource, recovery=repository, changed=changed)
            editor = Editor(book, document.checkpoint)
            before = (repository.root / document.key / 'state.json').read_bytes()
            with self.assertRaisesRegex(OSError, 'Source binding unavailable'):
                editor.apply(dict(op='stroke', points=[[20, 30, .5]]))
            self.assertEqual(len(book.page(0).strokes), 0)
            self.assertEqual(len(repository.open(document.key).page(0).strokes), 0)
            self.assertEqual((repository.root / document.key / 'state.json').read_bytes(), before)
            self.assertEqual((editor.undo, editor.redo), ([], []))
            self.assertFalse(document.dirty)
            changed.side_effect = None
            editor.apply(dict(op='stroke', points=[[40, 50, .5]]))
            self.assertEqual(len(book.page(0).strokes), 1)
            self.assertEqual(len(repository.open(document.key).page(0).strokes), 1)
            self.assertEqual(len(editor.undo), 1)
            self.assertTrue(document.dirty)

    def test_source_binding_precedes_recovery_and_failed_recovery_is_retryable(self):
        import json
        from unittest.mock import patch
        from commonUtils.runtime.resources.local import LocalFiles
        from features.notebooks.documents.notebook import MAX_ARCHIVE
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.storage import DocumentResource
        from features.notebooks.documents.source_binding import binding_path, remember_source

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'source.rmdoc'
            source.write_bytes(Notebook.new('Ordinary source').to_bytes())
            original = source.read_bytes()
            provider = LocalFiles(root)
            resource = DocumentResource(provider, source.name, max_bytes=MAX_ARCHIVE)
            self.addCleanup(resource.close)
            book = Notebook.read(resource.read())
            repository = Repository(root / 'recovery')
            document = NotebookDocument(book, resource=resource, recovery=repository,
                                        changed=remember_source)
            remember_source(document)
            binding = binding_path(repository, document.key)
            binding_before = binding.read_bytes()
            manifest = repository.root / document.key / 'state.json'
            manifest_before = manifest.read_bytes()
            editor = Editor(book, document.checkpoint)
            action = dict(op='stroke', points=[[20, 30, .5]])
            with patch('commonUtils.persistence.atomic_write_json', side_effect=OSError('Binding unavailable')):
                with self.assertRaisesRegex(OSError, 'Binding unavailable'):
                    editor.apply(action)
            self.assertEqual(binding.read_bytes(), binding_before)
            self.assertEqual(manifest.read_bytes(), manifest_before)
            self.assertFalse(document.dirty)

            def reject_recovery(*args):
                self.assertTrue(json.loads(binding.read_bytes())['dirty'])
                raise OSError('Recovery unavailable')

            with patch.object(repository, 'save', side_effect=reject_recovery):
                with self.assertRaisesRegex(OSError, 'Recovery unavailable'):
                    editor.apply(action)
            self.assertEqual(manifest.read_bytes(), manifest_before)
            self.assertEqual(len(repository.open(document.key).page(0).strokes), 0)
            self.assertEqual(len(book.page(0).strokes), 0)
            self.assertFalse(document.dirty)
            self.assertEqual((editor.undo, editor.redo), ([], []))
            self.assertEqual(source.read_bytes(), original)
            # No edit published: preserve the observed clean binding so a
            # newer source remains authoritative after a restart.
            self.assertFalse(json.loads(binding.read_bytes())['dirty'])
            self.assertEqual(binding.read_bytes(), binding_before)
            editor.apply(action)
            self.assertEqual(len(repository.open(document.key).page(0).strokes), 1)
            self.assertEqual(len(editor.undo), 1)
            editor.apply(dict(op='undo'))
            self.assertEqual(len(repository.open(document.key).page(0).strokes), 0)
            editor.apply(dict(op='redo'))
            self.assertEqual(len(repository.open(document.key).page(0).strokes), 1)
            self.assertEqual(source.read_bytes(), original)

    def test_long_history_shares_points_and_survives_undo_redo_and_reopen(self):
        with TemporaryDirectory() as directory:
            book = Notebook.new('Checkpoint sharing')
            for _ in range(3):
                book.add_page()
            repository = Repository(Path(directory))
            key = repository.create(book)
            editor = Editor(book, lambda value: repository.save(key, value))
            for index in range(60):
                editor.apply(dict(op='page', index=index % 4))
                editor.apply(dict(op='stroke', tool=15, color=6, width=2,
                    points=[[100 + j, 200 + index, .2 + .7 * j / 31] for j in range(32)]))
            pages = book.pages + [page for snapshot in editor.undo for page in snapshot[0]]
            strokes = {id(stroke) for page in pages for stroke in page.ink.strokes}
            blocks = {id(block) for page in pages for block in page.ink._blocks
                      if isinstance(block, ss.SceneLineItemBlock) and not block.item.deleted_length}
            self.assertEqual(len(strokes), 60)
            self.assertEqual(len(blocks), 60)
            expected = [book.page(i).to_bytes() for i in range(4)]
            for _ in range(51):
                editor.apply(dict(op='undo'))
            self.assertEqual(sum(len(book.page(i).strokes) for i in range(4)), 10)
            for _ in range(50):
                editor.apply(dict(op='redo'))
            self.assertEqual([book.page(i).to_bytes() for i in range(4)], expected)
            reopened = repository.open(key)
            self.assertEqual([reopened.page(i).to_bytes() for i in range(4)], expected)
            # Moving a shared native stroke must leave the Undo version intact.
            editor.apply(dict(op='page', index=0))
            original = book.page(0).strokes[0]
            original_payload = deepcopy(original.payload())
            editor.apply(dict(op='transform', ids=[original.id], dx=5, dy=7))
            self.assertEqual(original.payload(), original_payload)
            self.assertIsNot(book.page(0).strokes[0], original)
            editor.apply(dict(op='undo'))
            self.assertEqual(book.page(0).strokes[0].payload(), original_payload)


class StrokeJournalTests(unittest.TestCase):
    def setUp(self):
        from features.notebooks.documents.storage import NotebookDocument
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repository = Repository(temp.name)
        self.book = Notebook.new()
        self.book.add_page()
        self.document = NotebookDocument(self.book, recovery=self.repository)
        self.directory = self.repository.root / self.document.key
        self.editor = Editor(self.book, self.document.checkpoint,
                             checkpoint_stroke=self.document.checkpoint_stroke)

    def add_stroke(self, x):
        self.editor.apply(dict(op='stroke', points=[[x, 30, .5], [x + 8, 45, .8]],
                               tool=14, color=0, width=2))

    def recover(self):
        return Repository(self.repository.root).open(self.document.key)

    def test_journal_survives_reopen_and_compacts_without_reidentifying_live_ink(self):
        manifest = self.directory / 'state.json'
        before = manifest.read_bytes()
        for i in range(STROKES_PER_CHECKPOINT - 1):
            self.add_stroke(30 + 3 * i)
        live_ids = [stroke.id for stroke in self.book.page(0).strokes]
        self.assertEqual(manifest.read_bytes(), before)
        self.assertEqual(len(list(self.directory.glob('stroke-*.json'))), STROKES_PER_CHECKPOINT - 1)
        self.assertEqual([stroke.id for stroke in self.recover().page(0).strokes], live_ids)
        self.add_stroke(100)
        self.assertNotEqual(manifest.read_bytes(), before)
        self.assertFalse(list(self.directory.glob('stroke-*.json')))
        self.assertEqual([stroke.id for stroke in self.book.page(0).strokes[:-1]], live_ids)
        self.add_stroke(110)
        expected = [stroke.points for stroke in self.book.page(0).strokes]
        self.assertEqual([stroke.points for stroke in self.recover().page(0).strokes], expected)
        self.editor.apply(dict(op='undo'))
        self.assertEqual([stroke.points for stroke in self.recover().page(0).strokes], expected[:-1])
        self.editor.apply(dict(op='undo'))
        self.assertEqual([stroke.points for stroke in self.recover().page(0).strokes], expected[:-2])
        self.editor.apply(dict(op='redo'))
        self.assertEqual([stroke.points for stroke in self.recover().page(0).strokes], expected[:-1])

    def test_page_switch_replay_and_stale_window_rejection(self):
        other = Repository(self.repository.root)
        stale = other.open(self.document.key)
        self.add_stroke(30)
        with self.assertRaisesRegex(ValueError, 'changed in another window'):
            other.save(self.document.key, stale)
        self.editor.apply(dict(op='page', index=1))
        self.add_stroke(60)
        self.editor.apply(dict(op='page', index=0))
        self.add_stroke(90)
        result = self.recover()
        self.assertEqual([stroke.points[0][0] for stroke in result.page(0).strokes], [30, 90])
        self.assertEqual([stroke.points[0][0] for stroke in result.page(1).strokes], [60])
        with self.assertRaisesRegex(ValueError, 'changed in another window'):
            other.delete(self.document.key, expected=stale)

    def test_failed_publication_rolls_back_and_uncertain_publication_can_be_recovered(self):
        from unittest.mock import patch
        from commonUtils.persistence import atomic_write_json
        from features.notebooks.ink.protocol import RecoveryIncomplete

        with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=OSError('write failed')):
            with self.assertRaisesRegex(OSError, 'write failed'):
                self.add_stroke(30)
        self.assertFalse(self.editor.undo)
        self.assertFalse(self.recover().page(0).strokes)

        def publish_without_confirmation(*args, **kwargs):
            atomic_write_json(*args, **kwargs)
            raise OSError('directory fsync failed')

        with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=publish_without_confirmation):
            with self.assertRaises(RecoveryIncomplete) as caught:
                self.add_stroke(60)
        self.assertTrue(caught.exception.published)
        self.add_stroke(90)
        result = self.recover()
        self.assertEqual([stroke.points[0][0] for stroke in result.page(0).strokes], [60, 90])
        latest = max(self.directory.glob('stroke-*.json'))
        latest.write_text(latest.read_text().replace('90.0', '91.0'))
        with self.assertRaisesRegex(ValueError, 'integrity'):
            self.recover()

    def test_interrupted_compaction_keeps_the_previous_stroke_journal(self):
        from unittest.mock import patch

        for i in range(STROKES_PER_CHECKPOINT - 1):
            self.add_stroke(30 + i)
        with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=OSError('interrupted fold')):
            with self.assertRaisesRegex(OSError, 'interrupted fold'):
                self.add_stroke(130)
        self.assertEqual(len(self.recover().page(0).strokes), STROKES_PER_CHECKPOINT - 1)
        self.add_stroke(130)
        self.assertEqual(len(self.recover().page(0).strokes), STROKES_PER_CHECKPOINT)
        self.assertFalse(list(self.directory.glob('stroke-*.json')))

    def test_retry_recognizes_previously_unreadable_published_stroke(self):
        from unittest.mock import patch
        from commonUtils.persistence import atomic_write_json
        from features.notebooks.ink.protocol import RecoveryIncomplete

        read_bytes = Path.read_bytes
        attempted = None

        def unreadable_publication(path, *args, **kwargs):
            nonlocal attempted
            atomic_write_json(path, *args, **kwargs)
            attempted = path
            raise OSError('interrupted confirmation')

        def read(path):
            if path == attempted:
                raise OSError('interrupted readback')
            return read_bytes(path)

        with patch('features.notebooks.documents.recovery.atomic_write_json', side_effect=unreadable_publication), \
                patch.object(Path, 'read_bytes', read):
            with self.assertRaises(RecoveryIncomplete) as caught:
                self.add_stroke(30)
        self.assertIsNone(caught.exception.published)
        self.assertTrue(self.editor.checkpoint_unconfirmed)
        self.add_stroke(60)
        self.assertFalse(self.editor.checkpoint_unconfirmed)
        self.assertFalse(list(self.directory.glob('stroke-*.json')))
        self.assertEqual([stroke.points[0][0] for stroke in self.recover().page(0).strokes], [30, 60])


if __name__ == '__main__':
    unittest.main()
