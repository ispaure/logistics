"""Synthetic native-ink archives, recovery, preservation and editing contracts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage, stage

TEST_STAGE = TestStage.REGRESSION
import json
from copy import deepcopy
import re
from io import BytesIO
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from urllib.parse import quote
from zipfile import ZipFile, ZipInfo
from uuid import uuid4

from features.notebooks.ink._vendor.rmscene import scene_stream as ss
from features.notebooks.ink._vendor.rmscene.tagged_block_common import HEADER_V6
from features.notebooks.ink._vendor.rmscene.scene_tree import SceneTree
from features.notebooks.documents.notebook import Notebook, read_archive
from features.notebooks.ink.native_ink import InkPage, TOOLS
from features.notebooks.ink.brushes import BRUSHES, WIDTHS, native_color, native_scale
from features.notebooks.documents.recovery import Repository
from features.notebooks.ink.commands import Editor
from features.notebooks.ink.bridge import Bridge


def archive(members):
    out = BytesIO()
    with ZipFile(out, 'w') as z:
        for key, value in members.items():
            # ZipInfo normalizes backslashes on Windows; preserve adversarial
            # entry bytes so unsafe-name assertions exercise the actual reader.
            info = ZipInfo(key)
            info.filename = info.orig_filename = key
            z.writestr(info, value)
    return out.getvalue()


class NotebookTests(unittest.TestCase):
    def test_desktop_file_and_notes_library_open_the_same_guarded_draft(self):
        from commonUtils.runtime.resources.local import LocalFiles
        from features.notebooks.documents.desktop.storage import desktop_repository, open_draft_notebook, open_file_notebook
        from features.notebooks.documents.notebook import DESKTOP_MAX_ARCHIVE
        from features.notes_library.core.library import NotesLibrary
        from features.notes_library.core.preparation import prepare_document
        from services.documents.storage import local_document_resource

        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / 'notebooks'
            folder.mkdir()
            source = folder / 'source.rmdoc'
            original = Notebook.new('Original').to_bytes()
            source.write_bytes(original)
            recovery = desktop_repository(root / 'recovery')

            def open_source():
                resource = local_document_resource(source, max_bytes=DESKTOP_MAX_ARCHIVE)
                return open_file_notebook(resource, recovery=recovery)

            document = open_source()
            key = document.key
            Editor(document.book, document.checkpoint).apply(dict(op='stroke', points=[[120, 80, .5], [240, 80, .5]]))
            document.close()
            self.assertEqual(source.read_bytes(), original)

            library = NotesLibrary(LocalFiles(root), 'notebooks')
            with patch('features.notebooks.documents.desktop.storage.desktop_repository', return_value=recovery):
                result = prepare_document(library, 'notebooks/source.rmdoc', open_notebook=open_file_notebook)
            try:
                self.assertEqual(result.notebook.key, key)
                self.assertEqual(result.notebook.resource.max_bytes, DESKTOP_MAX_ARCHIVE)
                self.assertTrue(result.notebook.dirty)
                self.assertEqual(len(result.notebook.book.page(0).strokes), 1)
            finally:
                result.close()

            replacement = Notebook.new('External edit').to_bytes()
            source.write_bytes(replacement)
            document = open_source()
            self.assertEqual(document.key, key)
            self.assertTrue(document.source_unavailable)
            self.assertIsNone(document.resource)
            self.assertEqual(len(document.book.page(0).strokes), 1)
            document.close()
            self.assertEqual(source.read_bytes(), replacement)
            source.unlink()
            folder.rmdir()
            document = open_draft_notebook(recovery, key)
            self.assertTrue(document.source_unavailable)
            self.assertTrue(document.dirty)
            self.assertEqual(len(document.book.page(0).strokes), 1)
            document.close()

    def test_page_copy_marks_a_file_backed_draft_dirty_without_saving_either_file(self):
        from features.notebooks.documents.desktop.storage import desktop_repository, open_file_notebook
        from features.notebooks.documents.notebook import DESKTOP_MAX_ARCHIVE
        from features.notebooks.documents.source_binding import copy_page_to_draft
        from services.documents.storage import local_document_resource

        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / 'target.rmdoc'
            original = Notebook.new('Receiving notebook').to_bytes()
            source.write_bytes(original)
            recovery = desktop_repository(root / 'recovery')

            def open_target():
                resource = local_document_resource(source, max_bytes=DESKTOP_MAX_ARCHIVE)
                return open_file_notebook(resource, recovery=recovery)

            target = open_target()
            donor = Notebook.new('Donor')
            Editor(donor).apply(dict(op='stroke', points=[[120, 80, .5], [240, 80, .5]]))
            editor = Editor(target.book, target.checkpoint)
            editor.copy_page_from(donor, 0)
            self.assertEqual(len(target.book.pages), 2)
            editor.apply(dict(op='undo'))
            self.assertEqual(len(target.book.pages), 1)
            self.assertTrue(copy_page_to_draft(recovery, target.key, donor, 0))
            self.assertEqual(source.read_bytes(), original)
            with self.assertRaisesRegex(ValueError, 'another window'):
                target.save()
            target.close()

            reopened = open_target()
            self.assertTrue(reopened.dirty)
            self.assertEqual(len(donor.pages), 1)
            self.assertEqual(len(reopened.book.pages), 2)
            self.assertEqual(len(reopened.book.page(1).strokes), 1)
            with patch.object(reopened, 'changed', side_effect=OSError('Recovery metadata unavailable')):
                with self.assertRaisesRegex(OSError, 'Recovery metadata unavailable'):
                    reopened.save()
            self.assertTrue(reopened.dirty)
            self.assertEqual(len(Notebook.read(source.read_bytes()).pages), 2)
            reopened.save()
            reopened.close()
            self.assertEqual(len(Notebook.read(source.read_bytes()).pages), 2)

    def test_large_android_pdf_streams_edits_and_reopens_with_unchanged_pdf(self):
        import hashlib
        from pypdf import PdfWriter
        from features.notebooks.documents.storage import NotebookDocument
        from services.documents.pdf.backends.android import _pdf_source
        from services.documents.storage import local_document_resource

        writer = PdfWriter()
        writer.add_blank_page(300, 600)
        writer.add_metadata({'/LogisticsNativeUnits': '226'})
        pdf = BytesIO()
        writer.write(pdf)
        original = Notebook.new('Synthetic streamed PDF')
        original.content['fileType'] = 'pdf'
        original.pages[0].record['redir'] = {'value': 0}
        original.members[original.id + '.pdf'] = pdf.getvalue()
        with TemporaryDirectory() as directory:
            source = Path(directory) / 'source.rmdoc'
            source.write_bytes(original.to_bytes())
            baseline = hashlib.sha256(source.read_bytes()).digest()
            with source.open('rb') as stream:
                book = Notebook.read_large_pdf(stream, directory)
            resource = local_document_resource(source, max_bytes=book.max_bytes)
            resource.revision = resource.check()['revision']
            document = NotebookDocument(book, resource=resource)
            editor = Editor(book, document.checkpoint)
            background = editor.pdf_data()
            try:
                self.assertIsInstance(background, Path)
                self.assertIsNotNone(Editor(book).pdf_bounds())
                self.assertTrue(document.writable)
                with _pdf_source(background) as backing:
                    self.assertEqual(backing.read(), pdf.getvalue())
                editor.apply(dict(op='stroke', tool=17, width=3, points=[[150, 170, 1], [250, 170, 1]]))
                self.assertTrue(document.dirty)
                document.save()
                self.assertFalse(document.dirty)
                self.assertNotEqual(hashlib.sha256(source.read_bytes()).digest(), baseline)
                with source.open('rb') as stream:
                    reopened = Notebook.read_large_pdf(stream, directory)
                try:
                    self.assertEqual(len(reopened.page(0).strokes), 1)
                    self.assertEqual(reopened.members[book.id + '.pdf'].read_bytes(), pdf.getvalue())
                finally:
                    reopened.close_large_pdf()
                published = source.read_bytes()
                editor.apply(dict(op='stroke', tool=17, width=3, points=[[170, 200, 1], [250, 200, 1]]))
                source.write_bytes(published + b'synthetic competing write')
                with self.assertRaisesRegex(ValueError, 'original preserved'):
                    document.save()
                self.assertTrue(document.dirty)
                self.assertEqual(source.read_bytes(), published + b'synthetic competing write')
            finally:
                document.close()
            self.assertFalse(background.exists())

    def test_larger_archive_budget_is_preserved_in_desktop_recovery(self):
        book = Notebook.new()
        members = read_archive(book.to_bytes())
        members['opaque.bin'] = bytes(range(256)) * 8
        data = archive(members)
        with self.assertRaisesRegex(ValueError, 'compressed'):
            Notebook.read(data, max_bytes=len(data) - 1)
        with TemporaryDirectory() as directory:
            recovered = Repository(directory, max_bytes=len(data))
            source = Notebook.read(data, max_bytes=len(data))
            key = recovered.create(source)
            reopened = recovered.open(key)
            self.assertEqual(reopened.max_bytes, len(data))
            self.assertEqual(reopened.members['opaque.bin'], members['opaque.bin'])
            self.assertLessEqual(len(reopened.to_bytes()), len(data))

    def test_recovery_can_use_the_already_validated_source_archive(self):
        book = Notebook.new('Recovery source fixture')
        members = read_archive(book.to_bytes())
        members['opaque.bin'] = b'synthetic preserved member'
        data = archive(members)
        opened = Notebook.read(data)
        with TemporaryDirectory() as directory:
            repository = Repository(directory)
            with patch.object(opened, 'to_bytes', side_effect=AssertionError('source already encoded')):
                key = repository.create(opened, source_bytes=data)
            self.assertEqual((repository.root / key / 'base.rmdoc').read_bytes(), data)
            self.assertEqual(repository.open(key).members['opaque.bin'], members['opaque.bin'])

    def test_move_template_recovers_without_valid_display_settings(self):
        from features.notebooks.ink.templates import settings, background
        self.editor.apply(dict(op='template', name='Logistics Restaurant review', format='move', visible=True))
        page = self.book.pages[0]
        sidecar = f'{self.book.id}/{page.id}.logistics-template.json'
        for raw in (None, b'bad json', b'[]', b'{"format": []}', b'{"format": {}}', b'{"format": null}', b'{"format":"pro"}',
                    b'[' * 1100 + b'0' + b']' * 1100):
            with self.subTest(raw=raw):
                if raw is None:
                    self.book.members.pop(sidecar, None)
                else:
                    self.book.members[sidecar] = raw
                self.assertEqual(settings(self.book, page), dict(format='move', visible=True))
                state = self.editor.state()
                self.assertTrue(state['template_available'])
                self.assertEqual(state['background'], background('Logistics Restaurant review', 'move'))

    def test_imported_artwork_is_preserved_on_new_pages_without_substitution(self):
        from features.notebooks.ink.templates import select
        from features.notebooks.ink.previews import page_previews
        self.editor.apply(dict(op='template', name='Logistics Meeting notes', format='pro', visible=True))
        page = self.book.pages[0]
        asset = page.template + '.template'
        self.book.members[asset] = b'{"custom": "imported artwork"}'
        sidecar = f'{self.book.id}/{page.id}.logistics-template.json'
        self.book.members[sidecar] = b'{"format":"pro","visible":true,"extra":"preserve"}'
        members, reference = dict(self.book.members), page.template
        with self.assertRaisesRegex(ValueError, 'different artwork'):
            select(self.book, 0, 'Logistics Meeting notes', 'pro', True)
        self.assertEqual(self.book.members, members)
        self.assertEqual(page.template, reference)
        self.assertFalse(self.editor.state()['template_available'])
        self.assertIsNone(self.editor.state()['background'])
        self.assertIsNone(page_previews(self.book, 0)[0]['background'])
        self.editor.apply(dict(op='add-page'))
        target = self.book.pages[1]
        self.assertEqual(target.template, reference)
        self.assertEqual(self.book.members[f'{self.book.id}/{target.id}.logistics-template.json'], members[sidecar])
        self.assertEqual(self.book.members[asset], members[asset])
        recovered = self.repo.open(self.key)
        self.assertEqual(recovered.members[asset], members[asset])
        self.editor.apply(dict(op='undo'))
        self.assertEqual(len(self.book.pages), 1)
        self.assertEqual(self.book.members[asset], members[asset])

    def test_equivalent_template_json_transfers_without_overwriting_target_bytes(self):
        self.editor.apply(dict(op='template', name='Logistics Daily planner', format='move', visible=True))
        asset = self.book.pages[0].template + '.template'
        target = Notebook.new()
        pretty = json.dumps(json.loads(self.book.members[asset]), indent=2).encode()
        target.members[asset] = pretty
        target.copy_page(self.book, 0)
        self.assertEqual(target.members[asset], pretty)
        editor = Editor(target)
        editor.index = 1
        self.assertTrue(editor.state()['template_available'])
        sidecar = f'{target.id}/{target.pages[1].id}.logistics-template.json'
        saved = json.loads(target.members[sidecar])
        saved['future'] = {'preserve': [1, 2, 3]}
        target.members[sidecar] = json.dumps(saved).encode()
        editor.apply(dict(op='template', name='Logistics Daily planner', format='move', visible=False))
        self.assertEqual(target.members[asset], pretty)
        self.assertEqual(json.loads(target.members[sidecar])['future'], {'preserve': [1, 2, 3]})

    def test_malformed_template_references_are_rejected_before_canvas_rendering(self):
        members = read_archive(self.book.to_bytes())
        content = json.loads(members[self.book.id + '.content'])
        for value in (None, [], {}, 42, 'bad\nreference', 'bad\u2028reference', 'x' * 513):
            with self.subTest(value=value):
                content['cPages'] = dict(pages=[dict(id=self.book.pages[0].id, template=dict(value=value))])
                members[self.book.id + '.content'] = json.dumps(content).encode()
                with self.assertRaisesRegex(ValueError, 'template reference'):
                    Notebook.read(archive(members))

    def test_lined_templates_use_confirmed_counts_and_separate_adjusted_medium(self):
        from features.notebooks.ink.templates import svg
        from xml.etree import ElementTree as ET
        for name, count in [('P Lines large', 21), ('P Lines medium', 25),
                            ('P Lines small', 41), ('Logistics Lined medium', 31)]:
            artwork = ET.fromstring(svg(name))
            self.assertEqual(len(artwork.findall('.//{http://www.w3.org/2000/svg}path')), count)

    def test_page_templates_survive_export_recovery_history_and_transfer(self):
        from features.notebooks.ink.templates import settings
        self.draw()
        original_ink = self.book.page(0).to_bytes()
        self.editor.apply(dict(op='template', name='Logistics Restaurant review', format='move', visible=True))
        first_id = self.book.pages[0].id
        for book in (Notebook.read(self.book.to_bytes()), self.repo.open(self.key)):
            self.assertEqual(book.pages[0].template, 'Logistics Restaurant review Move')
            self.assertEqual(settings(book, book.pages[0]), dict(format='move', visible=True))
            self.assertEqual(book.page(0).to_bytes(), original_ink)
            self.assertIn('Logistics Restaurant review Move.template', book.members)
        self.editor.apply(dict(op='add-page'))
        self.assertEqual(self.book.pages[1].template, self.book.pages[0].template)
        self.editor.apply(dict(op='template', name='P Lines large', format='pro', visible=False))
        self.assertEqual(self.book.pages[0].id, first_id)
        self.assertEqual(self.book.pages[0].template, 'Logistics Restaurant review Move')
        self.editor.apply(dict(op='undo'))
        self.assertEqual(self.editor.state()['template_name'], 'Logistics Restaurant review')
        self.editor.apply(dict(op='redo'))
        self.assertFalse(self.editor.state()['template_settings']['visible'])
        target = Notebook.new()
        target.copy_page(self.book, 0)
        copied = Notebook.read(target.to_bytes())
        self.assertEqual(copied.pages[1].template, 'Logistics Restaurant review Move')
        self.assertEqual(settings(copied, copied.pages[1])['format'], 'move')
        self.assertIn('Logistics Restaurant review Move.template', copied.members)

    def test_template_only_change_serializes_modern_page_reference(self):
        self.book.content['cPages'] = dict(pages=[dict(id=self.book.pages[0].id,
            idx=dict(timestamp='1:1', value='ba'), opaque={'keep': True})])
        self.book.pages[0].record = deepcopy(self.book.content['cPages']['pages'][0])
        self.editor.apply(dict(op='template', name='P Lines small', format='pro', visible=True))
        restored = Notebook.read(self.book.to_bytes())
        self.assertEqual(restored.pages[0].template, 'P Lines small')
        self.assertTrue(restored.content['cPages']['pages'][0]['opaque']['keep'])
        self.assertIn(b'P Lines small', restored.members[restored.id + '.pagedata'])

    def test_template_copy_refuses_conflicting_artwork_without_changing_target(self):
        self.editor.apply(dict(op='template', name='Logistics Daily planner', format='move', visible=True))
        target = Notebook.new()
        asset = self.book.pages[0].template + '.template'
        target.members[asset] = b'original destination artwork'
        members, pages = dict(target.members), list(target.pages)
        with self.assertRaisesRegex(ValueError, 'different artwork'):
            target.copy_page(self.book, 0)
        self.assertEqual(target.members, members)
        self.assertEqual(target.pages, pages)

    def test_move_view_keeps_centered_top_origin_and_includes_edge_ink(self):
        from features.notebooks.ink.templates import view_bounds
        empty = view_bounds([], True)
        self.assertEqual(empty, dict(x=291.5, y=0, width=821, height=1460))
        self.editor.apply(dict(op='stroke', points=[[30, 1800, .5], [1380, 1810, .5]]))
        stroke = self.book.page(0).strokes[0]
        points = deepcopy(stroke.points)
        expanded = view_bounds([stroke], True)
        self.assertLess(expanded['x'], 30)
        self.assertGreater(expanded['x'] + expanded['width'], 1380)
        self.assertGreater(expanded['height'], 1810)
        self.assertEqual(view_bounds([stroke]), dict(x=0, y=0, width=1404, height=1872))
        self.assertEqual(stroke.points, points)

    def test_invalid_template_and_failed_checkpoint_leave_page_unchanged(self):
        for action in [dict(op='template', name='unknown', format='pro', visible=True),
                       dict(op='template', name='Blank', format='tablet', visible=True),
                       dict(op='template', name='Blank', format='pro', visible=1)]:
            with self.assertRaises(ValueError):
                self.editor.apply(action)
        original = self.book.to_bytes()
        with patch.object(self.editor, 'checkpoint', side_effect=OSError('disk full')):
            with self.assertRaises(OSError):
                self.editor.apply(dict(op='template', name='Logistics Daily planner', format='move', visible=True))
        self.assertEqual(self.book.pages[0].template, 'Blank')
        self.assertFalse(any(name.endswith('.template') for name in self.book.members))
        self.assertEqual(Notebook.read(original).pages[0].template, 'Blank')

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.repo = Repository(self.directory.name)
        self.book = Notebook.new('Synthetic notebook')
        self.key = self.repo.create(self.book)
        self.editor = Editor(self.book, lambda b: self.repo.save(self.key, b))

    def draw(self, tool=17, color=0):
        self.editor.apply(dict(op='stroke', points=[[10,20,.25],[50,60,.8]],tool=tool,color=color))

    def test_more_than_255_checkpoints_keep_saving_and_undoing(self):
        # Cross the historical one-byte author limit without extra full-page saves.
        checkpoints = 256
        for _ in range(checkpoints):
            self.draw()
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes), checkpoints)
        self.editor.apply(dict(op='undo'))
        self.editor.apply(dict(op='redo'))
        self.editor.apply(dict(op='add-layer', name='After author boundary'))
        self.draw()
        reopened = Notebook.read(self.book.to_bytes()).page(0)
        self.assertFalse(reopened.warning)
        self.assertEqual(len(reopened.strokes), checkpoints + 1)
        self.assertEqual(len({s.id for s in reopened.strokes}), checkpoints + 1)
        authors = [b for b in reopened._blocks if isinstance(b, ss.AuthorIdsBlock)]
        self.assertEqual(len(authors), 1)

    def test_saturated_legacy_author_table_can_draw_erase_and_add_layer(self):
        from features.notebooks.ink.native_ink import encode
        from features.notebooks.ink._vendor.rmscene.tagged_block_common import CrdtId
        from features.notebooks.ink._vendor.rmscene.crdt_sequence import CrdtSequenceItem
        ink = InkPage.blank()
        # Old releases consumed one author per save. Even an erased item's
        # right reference must reserve its counter when allocating new IDs.
        raw = ink.raw + encode([
            ss.AuthorIdsBlock({n: uuid4() for n in range(2, 256)}),
            ss.SceneLineItemBlock(CrdtId(0, 11), CrdtSequenceItem(
                CrdtId(255, 1000), CrdtId(0, 0), CrdtId(255, 9000), 1, None)),
        ])[len(HEADER_V6):]
        ink = InkPage.read(raw)
        self.assertFalse(ink.warning)
        before = list(ink._frames)
        ink.add([[10, 20, .5]])
        ink = InkPage.read(ink.to_bytes())
        self.assertFalse(ink.warning)
        identity = ink.strokes[0].id
        self.assertGreater(int(identity.split(':')[1]), 9000)
        self.assertEqual(ink._frames[:len(before)], before)
        ink.strokes.clear()
        ink = InkPage.read(ink.to_bytes())
        ink.add_layer('After exhaustion')
        ink.add([[30, 40, .5]])
        reopened = InkPage.read(ink.to_bytes())
        self.assertFalse(reopened.warning)
        self.assertEqual(len(reopened.strokes), 1)
        self.assertNotEqual(reopened.strokes[0].id, identity)
        self.assertEqual(len(reopened.layers), 2)

    def test_partial_eraser_splits_sparse_stroke_and_roundtrips_order_and_style(self):
        from features.notebooks.ink.native_ink import Stroke
        ink = self.book.page(0)
        layer = ink.layers[0][0]
        ink.strokes = [Stroke('long', layer, 23, 9, [[100, 200, .25, 4], [900, 200, .75, 12]],
                              3, (90, 120, 180, 80)),
                       Stroke('overlap', layer, 17, 0, [[800, 100, .5, 2], [800, 300, .5, 2]])]
        # Start with imported native identities, so fragments must remain below overlap.
        self.book.pages[0].ink = InkPage.read(ink.to_bytes())
        original = self.book.page(0).strokes[0].payload()
        self.editor.apply(dict(op='erase', points=[[500, 100, .5], [500, 300, .5]], radius=16))
        cut = self.book.page(0).strokes
        self.assertEqual(len(cut), 3)
        self.assertLess(cut[0].points[-1][0], 500)
        self.assertGreater(cut[1].points[0][0], 500)
        self.assertEqual(cut[0].points[0], original['points'][0])
        self.assertEqual(cut[1].points[-1], original['points'][-1])
        for fragment in cut[:2]:
            self.assertEqual((fragment.tool, fragment.color_rgba, fragment.scale), (23, (90, 120, 180, 80), 3))
        reopened = Notebook.read(self.book.to_bytes()).page(0)
        self.assertFalse(reopened.warning)
        self.assertEqual([s.tool for s in reopened.strokes], [23, 23, 17])
        self.assertAlmostEqual(reopened.strokes[0].points[-1][0], cut[0].points[-1][0], places=3)
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes), 3)
        self.editor.apply(dict(op='undo'))
        self.assertEqual(self.book.page(0).strokes[0].payload(), original)
        self.editor.apply(dict(op='redo'))
        self.assertEqual(len(self.book.page(0).strokes), 3)

    def test_eraser_sizes_whole_mode_hidden_layers_dots_and_repeated_cuts(self):
        from features.notebooks.ink.eraser import erase, SIZES
        from features.notebooks.ink.native_ink import Stroke
        line = Stroke('long', 'visible', 17, 0, [[100, 200, .5, 2], [900, 200, .5, 2]])
        hidden = Stroke('hidden', 'hidden', 17, 0, line.points)
        layers = [('visible', 'Visible', True), ('hidden', 'Hidden', False)]
        gaps = []
        for radius in SIZES.values():
            cut = erase([line, hidden], layers, [[500, 200, .5]], radius)
            self.assertEqual(len(cut), 3)
            self.assertIs(cut[-1], hidden)
            gaps.append(cut[1].points[0][0] - cut[0].points[-1][0])
        self.assertEqual(gaps, sorted(set(gaps)))
        self.assertEqual(erase([line, hidden], layers, [[500, 100, .5], [500, 300, .5]], 8, True), [hidden])
        cut = erase([line], layers, [[400, 200, .5]], 8)
        cut = erase(cut, layers, [[600, 200, .5]], 8)
        self.assertEqual(len(cut), 3)
        dot = Stroke('dot', 'visible', 17, 0, [[500, 200, .5, 2]])
        self.assertEqual(erase([dot], layers, [[500, 200, .5]], 8), [])
        self.assertEqual(erase([line], layers, [[500, 400, .5]], 8), [line])

    def test_invalid_eraser_paths_and_checkpoint_failure_leave_ink_unchanged(self):
        self.draw()
        self.book.pages[0].ink = InkPage.read(self.book.page(0).to_bytes())
        before = self.editor.state()
        for fields in ({'points': [], 'radius': 8}, {'points': [[1, 2, .5]], 'radius': 9},
                       {'points': [[float('nan'), 2, .5]], 'radius': 8},
                       {'points': [[1, 2, .5]], 'radius': 8, 'kind': 'other'}):
            with self.assertRaises(ValueError):
                self.editor.apply(dict(op='erase', **fields))
            self.assertEqual(self.editor.state(), before)
        with patch.object(self.editor, 'checkpoint', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                self.editor.apply(dict(op='erase', points=[[30, 40, .5]], radius=8))
        self.assertEqual(self.editor.state(), before)

    def test_add_page_inserts_after_current_page_and_undo_restores_order(self):
        self.book.add_page()
        self.book.add_page()
        original = [page.id for page in self.book.pages]
        self.editor.apply(dict(op='page', index=1))
        self.editor.apply(dict(op='add-page'))
        inserted = self.book.pages[2].id
        self.assertEqual(self.editor.index, 2)
        self.assertEqual([page.id for page in self.book.pages], original[:2] + [inserted] + original[2:])
        self.editor.apply(dict(op='undo'))
        self.assertEqual(self.editor.index, 1)
        self.assertEqual([page.id for page in self.book.pages], original)
        self.editor.apply(dict(op='redo'))
        self.assertEqual(self.editor.index, 2)
        self.assertEqual(self.book.pages[2].id, inserted)

    def test_layers_visibility_and_recovery_conflict(self):
        self.draw()
        self.editor.apply(dict(op='add-layer',name='Second layer'))
        ink = self.book.page(0)
        second = ink.layers[-1][0]
        self.assertEqual(len(ink.layers),2)
        self.editor.apply(dict(op='stroke',points=[[20,30,.5]],layer=second))
        self.editor.apply(dict(op='layer-visible',layer=second,visible=False))
        restored = self.repo.open(self.key)
        self.assertFalse(restored.page(0).layers[-1][2])
        self.assertEqual(len(restored.page(0).strokes),2)
        stale = self.repo.open(self.key)
        self.draw()
        with self.assertRaisesRegex(ValueError,'another window'):
            self.repo.save(self.key,stale)

    def test_layer_reorder_and_delete_round_trip_with_undo(self):
        from features.notebooks.ink.native_ink import CrdtId, LwwValue, encode
        self.draw()
        for name in ('Second', 'Third'):
            self.editor.apply(dict(op='add-layer', name=name))
            self.editor.apply(dict(op='stroke', points=[[20, 30, .5]], layer=self.book.page(0).layers[-1][0]))
        first, second, third = [key for key, _, _ in self.book.page(0).layers]
        first_node = CrdtId(*map(int, first.split(':')))
        scene_info = ss.SceneInfo(LwwValue(CrdtId(1, 1), first_node), None, None, None)
        raw = self.book.page(0).to_bytes() + encode([scene_info])[len(HEADER_V6):]
        self.book.pages[0].ink = InkPage.read(raw)

        def assert_layers(order, strokes):
            for book in (self.book, self.repo.open(self.key), Notebook.read(self.book.to_bytes())):
                ink = book.page(0)
                self.assertFalse(ink.warning)
                self.assertEqual([row[0] for row in ink.layers], order)
                self.assertCountEqual([stroke.layer for stroke in ink.strokes], strokes)

        self.editor.apply(dict(op='move-layer', layer=third, target=first, after=False))
        assert_layers([third, first, second], [first, second, third])
        self.editor.apply(dict(op='delete-layer', layer=first))
        assert_layers([third, second], [second, third])
        scene_info = next(block for block in self.repo.open(self.key).page(0)._blocks if isinstance(block, ss.SceneInfo))
        self.assertEqual(scene_info.current_layer.value, CrdtId(*map(int, second.split(':'))))
        self.editor.apply(dict(op='undo'))
        assert_layers([third, first, second], [first, second, third])
        self.editor.apply(dict(op='undo'))
        assert_layers([first, second, third], [first, second, third])
        self.editor.apply(dict(op='redo'))
        self.editor.apply(dict(op='redo'))
        assert_layers([third, second], [second, third])
        self.editor.apply(dict(op='delete-layer', layer=second))
        with self.assertRaisesRegex(ValueError, 'at least one layer'):
            self.editor.apply(dict(op='delete-layer', layer=third))
        assert_layers([third], [third])

    def test_long_cpages_order_keys_are_unique_sorted_and_bounded(self):
        from features.notebooks.documents.notebook import page_order_key
        keys = [page_order_key(i) for i in range(1000)]
        self.assertEqual(keys[:2],['ba','bb'])
        self.assertEqual(keys[25:28],['bz','caa','cab'])
        self.assertEqual(keys, sorted(set(keys)))
        self.assertLess(max(map(len,keys)),6)

    def test_native_scene_geometry_brush_pressure_and_independent_wire_fields(self):
        self.draw()
        data = self.book.to_bytes()
        members = read_archive(data)
        ink = members[f'{self.book.id}/{self.book.pages[0].id}.rm']
        tree = SceneTree()
        ss.build_tree(tree, ss.read_blocks(BytesIO(ink)))
        line = list(tree.walk())[0]
        self.assertAlmostEqual(line.points[0].x, -692)
        self.assertEqual(line.points[1].pressure, 204)
        self.assertEqual(int(line.tool), 17)
        # Independent wire inspection: locate the native float coordinate pair
        # and fixed point fields, without the application's decoder.
        point = struct.pack('<ffHHBB', -692.,20.,0,14,0,64)
        self.assertIn(point, ink)
        self.assertTrue(ink.startswith(HEADER_V6))

    def test_all_declared_brushes_and_colors_encode_as_native_ink(self):
        for tool in TOOLS.values():
            for color in BRUSHES[tool]['colors']:
                for width in WIDTHS.values():
                    self.book.page(0).add([[10,20,.25],[30,40,.9]],tool,color,width)
        ink = InkPage.read(self.book.page(0).to_bytes())
        self.assertFalse(ink.warning)
        self.assertEqual(len(ink.strokes), sum(len(b['colors']) * 3 for b in BRUSHES.values()))
        index = 0
        for tool in TOOLS.values():
            for color in BRUSHES[tool]['colors']:
                for width in WIDTHS.values():
                    stroke = ink.strokes[index]
                    self.assertEqual((stroke.tool, stroke.color, stroke.color_rgba, stroke.scale),
                                     (tool, *native_color(tool, color), native_scale(tool, width)))
                    index += 1

    def test_brush_restrictions_reject_commands_without_changing_recovery(self):
        self.draw()
        before = self.book.page(0).to_bytes()
        for tool, color, width in [(17, 5, 2), (17, -1, 2), (18, 0, 2), (18, 12, 2),
                                   (17, 0, .25), (17, 0, 4), (17, 0, True),
                                   (True, 0, 2), (23, False, 2)]:
            with self.subTest(tool=tool, color=color, width=width), self.assertRaises(ValueError):
                self.editor.apply(dict(op='stroke', points=[[20, 30, .5]], tool=tool, color=color, width=width))
            self.assertEqual(self.book.page(0).to_bytes(), before)
            self.assertEqual(self.repo.open(self.key).page(0).to_bytes(), before)

    def test_native_rgba_and_widths_survive_move_copy_undo_and_recovery(self):
        self.editor.apply(dict(op='stroke', points=[[20, 30, .5], [50, 60, .8]], tool=23, color=-1, width=3))
        original = self.book.page(0).strokes[0]
        self.assertEqual(original.color, 9)
        self.assertEqual(original.color_rgba, (254, 178, 0, 115))
        self.assertEqual([p[3] for p in original.points], [28, 28])
        self.editor.apply(dict(op='transform', ids=[original.id], dx=4, dy=5))
        moved = self.repo.open(self.key).page(0).strokes[0]
        self.assertEqual(moved.color_rgba, original.color_rgba)
        self.assertEqual(moved.points[0], [24, 35, 128 / 255, 28])
        self.editor.apply(dict(op='undo'))
        self.assertEqual(self.book.page(0).strokes[0].points, original.points)
        target = Notebook.new('Copy')
        target.copy_page(self.book, 0)
        copied = Notebook.read(target.to_bytes()).page(1).strokes[0]
        self.assertEqual(copied.color_rgba, original.color_rgba)
        self.assertEqual(copied.points, original.points)

    def test_native_width_dynamics_are_tool_specific(self):
        from features.notebooks.ink.brushes import stroke_points
        samples = [[20, 30, .1], [60, 30, .9], [60, 70, .9]]
        fine = stroke_points(samples, 17, 2)
        mechanical = stroke_points(samples, 13, 2)
        self.assertEqual({p[3] for p in fine}, {3.5})
        self.assertEqual({p[3] for p in mechanical}, {5.25})
        for tool in (12, 14, 15, 16, 23):
            widths = [p[3] for p in stroke_points(samples, tool, 2)]
            self.assertLess(widths[0], widths[1])
        diagonal = [[20, 20, .6], [40, 40, .6], [60, 20, .6]]
        calligraphy = stroke_points(diagonal, 21, 2)
        self.assertGreater(calligraphy[1][3], calligraphy[2][3])

    def test_shader_uses_its_native_palette_and_color_specific_alpha(self):
        # Independent native ARGB values from the color definitions, not
        # derived from the application's palette or native_color helper.
        native = {1: 0x40211E1C, 6: 0x4D304AE0, 7: 0x66C23132,
                  10: 0x8091DA71, 13: 0x73FAE719, 11: 0x6674D2E8,
                  12: 0x80C07FD2, -1: 0x73FEB200}
        self.assertEqual(set(BRUSHES[23]['colors']), set(native))
        for choice, argb in native.items():
            self.book.page(0).add([[20, 30, .5]], tool=23, color=choice)
            stroke = InkPage.read(self.book.page(0).to_bytes()).strokes[-1]
            self.assertEqual(stroke.color, 9)
            self.assertEqual(stroke.color_rgba,
                             ((argb >> 16) & 255, (argb >> 8) & 255, argb & 255, argb >> 24))
        for choice in (0, 2, 5):
            with self.assertRaises(ValueError):
                self.book.page(0).add([[20, 30, .5]], tool=23, color=choice)

    def test_imported_native_erasers_are_not_painted_as_black_fineliner_ink(self):
        from features.notebooks.ink.native_ink import encode
        from features.notebooks.ink._vendor.rmscene import scene_items as si
        ink = InkPage.blank()
        ink.add([[20, 30, .5], [50, 60, .8]])
        blocks = list(ss.read_blocks(BytesIO(ink.to_bytes())))
        line = next(b.item.value for b in blocks if isinstance(b, ss.SceneLineItemBlock))
        for tool in (si.Pen.ERASER, si.Pen.ERASER_AREA):
            line.tool = tool
            raw = encode(blocks)
            imported = InkPage.read(raw)
            self.assertIn('eraser objects', imported.warning)
            self.assertFalse(imported.strokes)
            self.assertEqual(imported.to_bytes(), raw)

    def test_imported_custom_rgba_and_widths_are_preserved_outside_creation_palette(self):
        from features.notebooks.ink.native_ink import encode
        ink = InkPage.blank()
        ink.add([[20, 30, .5], [50, 60, .8]])
        blocks = list(ss.read_blocks(BytesIO(ink.to_bytes())))
        line = next(b.item.value for b in blocks if isinstance(b, ss.SceneLineItemBlock))
        line.color_rgba = (12, 34, 56, 117)
        line.thickness_scale = 2.5
        for point in line.points:
            point.width = 37
        raw = encode(blocks)
        imported = InkPage.read(raw)
        self.assertEqual(imported.to_bytes(), raw)
        stroke = imported.strokes[0]
        self.assertEqual(stroke.payload()['color_rgba'], (12, 34, 56, 117))
        stroke.points = [[x + 4, y + 5, p, w] for x, y, p, w in stroke.points]
        moved = InkPage.read(imported.to_bytes()).strokes[0]
        self.assertEqual(moved.color_rgba, (12, 34, 56, 117))
        self.assertEqual(moved.scale, 2.5)
        self.assertEqual([p[3] for p in moved.points], [9.25, 9.25])

    @stage(TestStage.SMOKE)
    def test_save_reopen_erase_undo_redo_transform(self):
        self.draw()
        published = Notebook.read(self.book.to_bytes())
        self.assertEqual(published.name, self.book.name)
        self.assertEqual(published.page(0).to_bytes(), self.book.page(0).to_bytes())
        identity = self.book.page(0).strokes[0].id
        self.editor.apply(dict(op='transform',ids=[identity],dx=12,dy=3))
        self.assertEqual(self.repo.open(self.key).page(0).strokes[0].points[0][:2],[22,23])
        self.editor.apply(dict(op='erase',ids=[identity]))
        self.assertFalse(self.repo.open(self.key).page(0).strokes)
        self.editor.apply(dict(op='undo'))
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes),1)
        self.editor.apply(dict(op='redo'))
        self.assertFalse(self.book.page(0).strokes)

    def test_add_duplicate_reorder_delete_and_copy_opaque_sidecar(self):
        self.draw()
        page = self.book.pages[0]
        self.book.members[f'{self.book.id}/{page.id}-metadata.json'] = b'not-a-owned-extension'
        self.book.members[f'{self.book.id}/{page.id}.metadata'] = b'{"unknown": 5}'
        target = Notebook.new('Target')
        target.copy_page(self.book,0)
        self.assertEqual(len(target.pages),2)
        new_id = target.pages[1].id
        self.assertNotEqual(new_id,page.id)
        result = Notebook.read(target.to_bytes())
        self.assertEqual(len(result.page(1).strokes),1)
        self.assertEqual(result.members[f'{target.id}/{new_id}.metadata'],b'{"unknown": 5}')
        self.editor.apply(dict(op='duplicate-page'))
        self.editor.apply(dict(op='move-page',index=0))
        self.editor.apply(dict(op='delete-page'))
        self.assertEqual(len(self.repo.open(self.key).pages),1)

    def test_unmodified_unknown_members_and_scene_frames_are_exact(self):
        self.draw()
        data = self.book.to_bytes()
        members = read_archive(data)
        members['opaque/future.bin'] = b'\x01\xffunrecognized'
        imported = Notebook.read(archive(members))
        before = imported.page(0).raw
        imported.page(0).add([[100,100,.5],[120,120,.5]])
        after = imported.page(0).to_bytes()
        self.assertTrue(after.startswith(before))
        result = read_archive(imported.to_bytes())
        self.assertEqual(result['opaque/future.bin'],members['opaque/future.bin'])
        for name, value in members.items():
            if name.endswith('.rm') or name.endswith('.metadata'):
                continue
            self.assertEqual(result[name],value)

    def test_unsupported_page_bytes_are_preserved_and_not_editable(self):
        raw = HEADER_V6 + struct.pack('<IBBBB',3,0,1,1,255) + b'xyz'
        page = InkPage.read(raw)
        self.assertTrue(page.warning)
        self.assertEqual(page.to_bytes(), raw)
        with self.assertRaises(ValueError):
            page.add([[1,2,.5]])

    def test_recovery_uses_per_page_blobs_without_rewriting_base(self):
        base = next((Path(self.directory.name)/self.key).glob('*.rmdoc'))
        old = base.read_bytes()
        self.draw()
        self.draw(12,6)
        self.assertEqual(base.read_bytes(),old)
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes),2)
        self.assertEqual(len(list(base.parent.glob('*.rm'))),1)

    def test_large_notebook_recovery_keeps_unopened_scenes_lazy(self):
        book = Notebook.new()
        for _ in range(1000):
            book.add_page()
        book = Notebook.read(book.to_bytes())
        self.assertEqual(len(book.pages), 1001)
        key = self.repo.create(book)
        self.assertTrue(all(page.ink is None for page in book.pages))
        editor = Editor(book, lambda value: self.repo.save(key, value))
        editor.apply(dict(op='page', index=1000))
        editor.apply(dict(op='stroke', points=[[20, 30, .5], [40, 50, .5]]))
        reopened = self.repo.open(key)
        self.assertEqual(len(reopened.pages), 1001)
        self.assertTrue(all(page.ink is None for page in reopened.pages))
        self.assertEqual(len(Notebook.read(reopened.to_bytes()).page(1000).strokes), 1)
        self.assertEqual(len(reopened.page(1000).strokes), 1)
        reopened.copy_page(reopened, 1000)
        self.assertEqual(len(Notebook.read(reopened.to_bytes()).pages), 1002)

    def test_malformed_archives_and_unsafe_paths_are_rejected(self):
        for name in ('../bad', '/absolute', 'C:/bad', 'x\\bad'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_archive(archive({name:b'data'}))
        with self.assertRaises(ValueError):
            Notebook.read(b'not a zip')
        members = read_archive(self.book.to_bytes())
        content = json.loads(members[self.book.id+'.content'])
        content['pages'] = ['../escape']
        members[self.book.id+'.content'] = json.dumps(content).encode()
        with self.assertRaises(ValueError):
            Notebook.read(archive(members))

    def test_cpages_deleted_pages_order_and_opaque_fields_survive(self):
        members = read_archive(self.book.to_bytes())
        first, second, deleted = self.book.pages[0].id,'second','deleted'
        content = {'fileType':'notebook','unknown':{'keep':42},'cPages':{'uuids':[], 'pages':[
            {'id':second,'idx':{'value':'bb'},'extra':17},
            {'id':deleted,'idx':{'value':'bc'},'deleted':{'value':1}},
            {'id':first,'idx':{'value':'ba'}}]}}
        members[self.book.id+'.content'] = json.dumps(content).encode()
        book = Notebook.read(archive(members))
        self.assertEqual([p.id for p in book.pages],[first,second])
        book.move_page(1,0)
        book.delete_page(1)
        result=Notebook.read(book.to_bytes())
        self.assertEqual(result.pages[0].id,second)
        self.assertEqual(result.pages[0].record['extra'],17)
        self.assertEqual(result.content['unknown'],{'keep':42})

    def test_failed_checkpoint_restores_edit_and_preserves_recovery(self):
        self.draw()
        self.editor.checkpoint = lambda book: (_ for _ in ()).throw(OSError('disk full'))
        with self.assertRaises(OSError):
            self.draw()
        self.assertEqual(len(self.book.page(0).strokes),1)
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes),1)
        for operation in ('undo', 'redo'):
            before = self.editor.snapshot()
            histories = (len(self.editor.undo), len(self.editor.redo))
            with self.assertRaises(OSError):
                self.editor.apply(dict(op=operation))
            self.assertEqual(len(self.book.page(0).strokes), len(before[0][0].ink.strokes))
            self.assertEqual((len(self.editor.undo), len(self.editor.redo)), histories)
            self.editor.checkpoint = lambda book: self.repo.save(self.key, book)
            self.editor.apply(dict(op=operation))
            self.editor.checkpoint = lambda book: (_ for _ in ()).throw(OSError('disk full'))

    def test_bridge_requires_secret_origin_and_ordered_commands(self):
        bridge=Bridge()
        payload=quote(json.dumps(dict(sequence=1,action=dict(op='undo'))))
        self.assertIsNone(bridge.command('https://evil/?command='+payload))
        self.assertEqual(bridge.command(bridge.url+'?command='+payload),{'op':'undo'})
        self.assertIsNone(bridge.command(bridge.url+'?command='+payload))

    def test_empty_damaged_ink_is_not_replaced_with_a_blank_scene(self):
        members = read_archive(self.book.to_bytes())
        path = f'{self.book.id}/{self.book.pages[0].id}.rm'
        members[path] = b''
        imported = Notebook.read(archive(members))
        self.assertTrue(imported.page(0).warning)
        key = self.repo.create(imported)
        self.assertEqual(read_archive(self.repo.open(key).to_bytes())[path], b'')

    def test_invalid_scale_and_nested_groups_preserve_bytes_read_only(self):
        from features.notebooks.ink.native_ink import encode
        from features.notebooks.ink._vendor.rmscene import scene_items as si
        from features.notebooks.ink._vendor.rmscene.crdt_sequence import CrdtSequenceItem
        from features.notebooks.ink._vendor.rmscene.tagged_block_common import CrdtId, LwwValue
        ink = InkPage.blank()
        ink.add([[10, 20, .5]])
        blocks = list(ss.read_blocks(BytesIO(ink.to_bytes())))
        line = next(b for b in blocks if isinstance(b, ss.SceneLineItemBlock))
        line.item.value.thickness_scale = float('inf')
        invalid = encode(blocks)
        preserved = InkPage.read(invalid)
        self.assertIn('thickness scale', preserved.warning)
        self.assertEqual(preserved.to_bytes(), invalid)
        node, layer, end = CrdtId(2, 1), CrdtId(0, 11), CrdtId(0, 0)
        nested = InkPage.blank().raw + encode([
            ss.AuthorIdsBlock({2: uuid4()}),
            ss.SceneTreeBlock(node, end, True, layer),
            ss.TreeNodeBlock(si.Group(node, label=LwwValue(CrdtId(2, 3), 'Nested'))),
            ss.SceneGroupItemBlock(layer, CrdtSequenceItem(CrdtId(2, 2), end, end, 0, node)),
        ])[len(HEADER_V6):]
        preserved = InkPage.read(nested)
        self.assertIn('Nested ink groups', preserved.warning)
        self.assertEqual(preserved.to_bytes(), nested)

    def test_edit_limit_failure_keeps_previous_ink_editable_and_recoverable(self):
        self.draw()
        with patch('features.notebooks.ink.native_ink.MAX_PAGE_POINTS', 3):
            with self.assertRaisesRegex(ValueError, 'Too many ink points'):
                self.draw()
            restored = self.repo.open(self.key)
            self.assertFalse(restored.page(0).warning)
            self.assertEqual(len(restored.page(0).strokes), 1)
            self.assertFalse(self.book.page(0).warning)
            self.assertEqual(len(self.book.page(0).strokes), 1)
        self.draw()
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes), 2)

    def test_cleanup_failure_after_manifest_publication_is_not_a_failed_edit(self):
        with patch.object(Path, 'iterdir', side_effect=OSError('temporarily unavailable')):
            self.draw()
        self.assertEqual(len(self.book.page(0).strokes), 1)
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes), 1)
        self.editor.apply(dict(op='undo'))
        self.assertEqual(len(self.repo.open(self.key).page(0).strokes), 0)

    def test_modern_page_delete_undo_redo_and_reorder_keep_recoverable_order(self):
        self.book.add_page()
        members = read_archive(self.book.to_bytes())
        content = json.loads(members[self.book.id + '.content'])
        ids = content.pop('pages')
        content['cPages'] = dict(pages=[dict(id=key, idx=dict(value=chr(98+i))) for i,key in enumerate(ids)])
        members[self.book.id + '.content'] = json.dumps(content).encode()
        book = Notebook.read(archive(members))
        key = self.repo.create(book)
        editor = Editor(book, lambda current: self.repo.save(key, current))
        for op, expected in [('delete-page', ids[1:]), ('undo', ids), ('redo', ids[1:]), ('undo', ids)]:
            editor.apply(dict(op=op))
            self.assertEqual([p.id for p in self.repo.open(key).pages], expected)
            self.assertEqual([p.id for p in Notebook.read(book.to_bytes()).pages], expected)

    def test_notebook_titles_cannot_replace_canvas_template_instructions(self):
        from features.notebooks.ink.web_canvas import editor_html
        title = '__BRIDGE__ __MAX_COMMAND__ __SEND_COMMAND__ __STATE__ __STYLE__ __CHROME__ __ENGINE__ __PRESENTATION__ </script>'
        self.book.metadata['visibleName'] = title
        for desktop in (False, True):
            html = editor_html(self.editor.state(), 'logistics-notebook://fixture/', desktop=desktop)
            encoded = re.split(r'let state\s*=\s*', html, maxsplit=1)[1].split(',bridge=', 1)[0]
            self.assertEqual(json.loads(encoded)['name'], title)

    def test_notebook_page_carries_the_shared_smooth_zoom(self):
        from features.notebooks.ink.web_canvas import editor_html
        for desktop in (False, True):
            html = editor_html(self.editor.state(), 'logistics-notebook://fixture/', desktop=desktop)
            self.assertEqual(html.count('function createSmoothZoom'), 1)
            self.assertLess(html.index('function createSmoothZoom'), html.index('const pageZoom = createSmoothZoom'))

    def test_invalid_page_operations_do_not_partially_mutate_the_notebook(self):
        self.book.add_page()
        before = [p.id for p in self.book.pages]
        members = dict(self.book.members)
        for target in (-1, 999, 1.5, True, '1'):
            for operation in (lambda: self.book.move_page(0, target),
                              lambda: self.book.add_page(target),
                              lambda: self.book.copy_page(self.book, 0, target)):
                with self.subTest(target=target), self.assertRaises(ValueError):
                    operation()
                self.assertEqual([p.id for p in self.book.pages], before)
                self.assertEqual(self.book.members, members)


if __name__=='__main__':
    unittest.main()
