"""Regression coverage for attachment publication and draft cleanup."""

from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import struct
import unittest
from unittest.mock import patch
import zlib

from commonUtils.runtime.operations import OperationCancelled
from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.testing.stages import TestStage
from commonUtils.ui.native.markdown_preview import markdown_body
from services.documents.authoring import media_attachments as media
from services.documents.markdown_media import MarkdownMedia

TEST_STAGE = TestStage.REGRESSION


def png():
    def chunk(kind, data):
        return (struct.pack('>I', len(data)) + kind + data
                + struct.pack('>I', zlib.crc32(kind + data)))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b'\x00\xf0\x44\x64'))
            + chunk(b'IEND', b''))


class Selected:
    def __init__(self, name, data, read=None):
        self.name, self.data, self.read = name, data, read

    @contextmanager
    def open(self, reference):
        file = BytesIO(self.data)
        if self.read is not None:
            original = file.read
            def read(size):
                self.read()
                return original(size)
            file.read = read
        with file:
            yield self.name, file


class MarkdownAttachments(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        (self.root / 'Nested').mkdir()
        self.note = 'Nested/Note.md'
        (self.root / self.note).write_text('Original')
        self.provider = LocalFiles(self.root)
        self.revision = self.provider.entry(self.note)['revision']

    def copy(self, name='Média [x] (v1)#.png', data=None, *, read=None, cancelled=lambda: False):
        return media.copy_attachment(self.provider, self.note, self.revision,
                                     (Selected(name, png() if data is None else data, read), None),
                                     cancelled=cancelled)

    def assert_no_stage(self):
        self.assertEqual(sorted((self.root / 'Nested').glob('.logistics-attachment-*')), [])

    def test_revision_collision_escaping_and_offline_image_reopen(self):
        original = self.root / 'Nested/Média [x] (v1)#.png'
        original.write_bytes(b'pre-existing file')
        asset = self.copy()
        self.assertEqual(original.read_bytes(), b'pre-existing file')
        self.assertEqual((self.root / asset.path).read_bytes(), png())
        self.assertEqual(asset.markdown, r'![Média \[x\] (v1)#.png](./M%C3%A9dia%20%5Bx%5D%20%28v1%29%23%20%282%29.png)')
        (self.root / self.note).write_text(asset.markdown)
        draft = media.AttachmentDraft()
        draft.pending.append(asset)
        draft.retire()  # A committed note on disk keeps its copy across reopen.
        source = MarkdownMedia(self.provider, self.note)
        self.addCleanup(source.close)
        page = markdown_body((self.root / self.note).read_text(), image_source=source.render_source())
        self.assertIn('data:image/png;base64,', page)
        self.assertIn('alt="Média x (v1)#.png"', page)
        self.assert_no_stage()

    def test_discard_removes_only_owned_unchanged_uncommitted_copy(self):
        first, second = self.copy('first.png'), self.copy('second.png')
        (self.root / second.path).write_bytes(b'user replacement')
        draft = media.AttachmentDraft()
        draft.pending.extend([first, second])
        draft.retire()
        self.assertFalse((self.root / first.path).exists())
        self.assertEqual((self.root / second.path).read_bytes(), b'user replacement')
        self.assert_no_stage()

    def test_truncated_unsupported_and_oversize_inputs_retire_private_stage(self):
        for name, data in [('x.png', b'not PNG'), ('x.jpg', png()), ('x.svg', b'<svg/>'),
                           ('x.mp4', png()), ('../x.png', png())]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.copy(name, data)
            self.assert_no_stage()
        with patch.object(media, 'IMAGE_LIMIT', 32), self.assertRaisesRegex(ValueError, 'size limit'):
            self.copy('large.png')
        self.assertEqual(sorted(p.name for p in (self.root / 'Nested').iterdir()), ['Note.md'])

    def test_draft_replacement_and_interruption_during_stream_leave_no_copy(self):
        def replace():
            (self.root / self.note).write_text('A different saved draft')
        with self.assertRaisesRegex(ValueError, 'document or editing position changed'):
            self.copy(read=replace)
        self.assert_no_stage()
        self.revision = self.provider.entry(self.note)['revision']
        cancelled = False
        def stop():
            nonlocal cancelled
            cancelled = True
        with self.assertRaises(OperationCancelled):
            self.copy(read=stop, cancelled=lambda: cancelled)
        self.assert_no_stage()
        self.assertEqual(sorted(p.name for p in (self.root / 'Nested').iterdir()), ['Note.md'])

    def test_protected_read_only_and_external_targets_are_ineligible(self):
        self.provider.private = True
        with self.assertRaises(PermissionError):
            self.copy()
        self.provider.private = False
        self.provider.read_only = True
        with self.assertRaises(PermissionError):
            self.copy()
        self.assert_no_stage()
        self.assertEqual(media.relative_video(self.note, './Test%20file.mov'), 'Nested/Test file.mov')
        self.assertEqual(media.preview_video_links('<a href="./Test%20file.mov">clip</a>', self.note),
                         '<a href="?attachment=.%2FTest%2520file.mov">clip</a>')
        for url in ('../outside.mov', './..%2Foutside.mov', 'https://site/x.mov', './local.mov?source=x'):
            self.assertIsNone(media.relative_video(self.note, url))


class PickerAttachmentAdmission(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from types import SimpleNamespace

        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.root = Path(home.name).resolve()
        self.note = 'New.md'
        (self.root / self.note).write_text('🎬 Before selected after')
        self.provider = LocalFiles(self.root)
        self.revision = self.provider.entry(self.note)['revision']
        native_backend = type('Window', (), {'__module__': 'toga_iOS.testing'})
        self.app = SimpleNamespace(main_window=SimpleNamespace(_impl=native_backend()), active_host=True)
        self.draft = media.AttachmentDraft()
        self.source = SimpleNamespace(value='🎬 Before selected after', composing=lambda: False)
        def insert(value):
            self.source.value = '🎬 Before ' + value + ' after'
            self.draft.generation += 1
        native = SimpleNamespace(selectedRange=SimpleNamespace(location=10, length=8), insertText=insert)
        self.source._impl = SimpleNamespace(native=native)

    async def add(self, pick, *, current=lambda: True):
        from sys import modules
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from mobile.pickers import add_markdown_media

        picker = SimpleNamespace(pick=pick)
        with (patch.dict(modules, {'mobile.native.media_picker_ios': picker}),
              patch('services.mobile_prompts.choose', AsyncMock(return_value='files')),
              patch('services.mobile_prompts.message', AsyncMock()) as notice):
            await add_markdown_media(self.app, self.draft, self.provider, self.note, self.revision,
                                     current=current, source=self.source)
            return notice

    async def test_source_replaces_the_captured_utf16_selection(self):
        async def pick(app, kind, *, valid):
            return Selected('Média (2).png', png()), None
        notice = await self.add(pick)
        self.assertFalse(notice.called)
        self.assertEqual(len(self.draft.pending), 1)
        asset = self.draft.pending[0]
        self.assertEqual(self.source.value, '🎬 Before ' + asset.markdown + ' after')
        self.assertEqual((self.root / asset.path).read_bytes(), png())
        self.draft.retire()
        self.assertEqual([p.name for p in self.root.iterdir()], [self.note])

    async def test_same_text_with_a_different_draft_generation_rejects_late_intake(self):
        async def pick(app, kind, *, valid):
            self.draft.generation += 2
            return Selected('Late.png', png()), None
        notice = await self.add(pick)
        self.assertTrue(notice.called)
        self.assertIn('editing position changed', notice.call_args.args[2])
        self.assertFalse(self.draft.pending)
        self.assertEqual([p.name for p in self.root.iterdir()], [self.note])

    async def test_owner_retirement_cancels_the_picker(self):
        import asyncio

        live = True
        async def pick(app, kind, *, valid):
            nonlocal live
            live = False
            await asyncio.Future()
        await self.add(pick, current=lambda: live)
        self.assertFalse(self.draft.busy)
        self.assertFalse(self.draft.pending)
        self.assertEqual([p.name for p in self.root.iterdir()], [self.note])
