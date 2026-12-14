"""Acquired provider readers retain cleanup ownership until view admission."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
from types import SimpleNamespace as NS
from tempfile import TemporaryDirectory
from pathlib import Path
from contextlib import ExitStack
from threading import Event
import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch

from commonUtils.runtime.resources.local import LocalFiles
from mobile.documents.providers.document import ProviderDocumentSession
from mobile.documents.providers.view import ProviderView
from services.documents.mobile_storage import open_provider_document


class ProviderOpeningTests(unittest.IsolatedAsyncioTestCase):
    async def test_feature_suffixes_still_allow_provider_text_fallback(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        provider = LocalFiles(root)

        async def open_text(*, copies, key, destination):
            self.assertEqual(destination, 'files')
            reader = copies.open(key)
            try:
                self.assertEqual(reader.text, 'Fixture text')
            finally:
                reader.source.close()
            return True

        app = NS(require_document_feature=Mock(return_value=True), open_crypt=open_text)
        for name in ('Fixture.CBR', 'Fixture.GIF', 'Fixture.data'):
            with self.subTest(name=name):
                (root / name).write_text('Fixture text')
                self.assertTrue(await open_provider_document(app, provider, name, destination='files'))

    async def test_cloud_notebooks_require_a_local_copy(self):
        provider = NS(remote_storage=True)
        app = NS(require_document_feature=Mock(return_value=True), open_crypt=AsyncMock())
        with self.assertRaisesRegex(ValueError, 'Create a local copy before opening'):
            await open_provider_document(app, provider, 'Sketch.RMDOC')
        app.open_crypt.assert_not_awaited()

    async def test_sibling_lock_and_reauthorization_during_preview_cannot_publish_old_bytes(self):
        from services.protection import ProtectionScope
        from services.session_auth import ResumePassword
        operation, owner, reader, copies = self.fixture()
        gate = owner.privacy_gate = ResumePassword('generated-fixture')
        scope = ProtectionScope(lambda: (gate,))
        origin, sibling = scope.window(), scope.window()
        started, release = asyncio.Event(), asyncio.Event()
        async def delayed(*args, **kwargs):
            started.set()
            await release.wait()
            return 'generated stale preview', None
        with patch.object(operation, '_prepare_initial_preview', side_effect=delayed):
            task = asyncio.create_task(operation.open(copies=copies, key='generated.md'))
            try:
                await asyncio.wait_for(started.wait(), 5)
                sibling.gates()[0].lock()
                self.assertTrue(origin.gates()[0].authorize(gate.revision))
            finally:
                release.set()
            self.assertFalse(await task)
        operation.view.build.assert_not_called()
        owner.show_view.assert_not_called()
        reader.source.close.assert_called_once_with()

    def fixture(self, *, remote=False):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        reader = NS(editable=True, read_only=False, kind='.md', name='Note.md', text='# Note', labels=['Page 1'], source=NS(check=Mock(),close=Mock(),expected=(1,)))
        copies = NS(remote_storage=remote, open=Mock(return_value=reader))
        owner = NS(document_access=Mock(), require_document_feature=Mock(return_value=True), cloud_busy=False, crypt_password=NS(value=''), _crypt_cancel=None,
                   private_dirty=Mock(return_value=False), set_document_busy=Mock(),
                   private_comic_mode=Mock(return_value='single'),
                   format_services=NS(comic_sharing=Mock(return_value=False)),
                   private_comic_seam=Mock(return_value=0),
                   main_window=NS(size=NS(width=400, height=800), dialog=AsyncMock()),
                   provider_page_content=Mock(return_value=('text', '# Note')),
                   preferences=NS(values={'markdown_font_size': 16}),
                   current=NS(private=False), crypt_reader=None, show_view=Mock(return_value=True),
                   clear_private_reader=Mock(), crypt_title=NS(text=''), cloud_status=NS(value=''),
                   toggle_private_preview=Mock(), show_private_markdown_editor=Mock(),
                   screen_privacy=NS(refresh=Mock()), watch_provider_layout=Mock(),
                   watch_provider_epub_width=Mock())
        owner.private_root = Path(root.name)
        owner.loop = asyncio.get_running_loop()
        owner.app = owner
        from mobile.reading.reader_host import ReaderHost
        owner.document_open_failed = lambda error, **options: ReaderHost.document_open_failed(owner, error, **options)
        owner.document_open_cancelled = lambda **options: ReaderHost.document_open_cancelled(owner, **options)
        operation = ProviderDocumentSession(owner).opening
        view = ProviderView()
        view.crypt_view, view.crypt_reader = NS(), reader
        view.crypt_page = NS(value='Page 1')
        view.crypt_bookmark_selector = NS(items=[])
        view.crypt_text, view.crypt_image = Mock(), Mock()
        operation.view.build = Mock(return_value=view)
        return operation, owner, reader, copies

    async def cancel_blocked_worker(self, stage, *, prepared=False, fails=False):
        operation, owner, reader, copies = self.fixture(remote=True)
        reader.password = 'synthetic-password'
        reader.pdf, reader._markdown_media = Mock(), Mock()
        started, finished, release = asyncio.Event(), asyncio.Event(), Event()
        loop = asyncio.get_running_loop()

        def blocked(*args, **kwargs):
            loop.call_soon_threadsafe(started.set)
            try:
                if not release.wait(5):
                    raise RuntimeError('Opening fixture was not released')
                if fails:
                    raise OSError('Synthetic worker failure after cancellation')
                return {'open': reader, 'progress': {}, 'page': ('text', '# Note'),
                        'preview': '<p>Note</p>'}[stage]
            finally:
                loop.call_soon_threadsafe(finished.set)

        with ExitStack() as patches:
            patches.enter_context(patch('mobile.ui.loading_progress.opening_options', return_value={}))
            patches.enter_context(patch('mobile.ui.markdown_preview.reader_image_source', return_value=None))
            progress = patches.enter_context(patch('mobile.documents.providers.progress.ProviderProgress.load', return_value={}))
            preview = patches.enter_context(patch('mobile.ui.markdown_preview.markdown_preview', return_value='<p>Note</p>'))
            workers = {'open': copies.open, 'progress': progress,
                       'page': owner.provider_page_content, 'preview': preview}
            workers[stage].side_effect = blocked
            supplied = (reader, 'text', '# Note') if prepared else None
            task = asyncio.create_task(operation.open(copies=copies, key='note', prepared=supplied))
            try:
                await asyncio.wait_for(started.wait(), 2)
                cancelled = operation.session.cancel
                task.cancel()
                await asyncio.sleep(0)
                first_cancel = cancelled.is_set()
                task.cancel()  # A second lifecycle signal must not abandon retirement.
                await asyncio.sleep(0)
                pending = not task.done()
                busy = operation.session.busy
                closed_while_working = reader.source.close.called
            finally:
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await task
                await asyncio.wait_for(finished.wait(), 2)

        self.assertTrue(first_cancel)
        self.assertTrue(pending)
        self.assertTrue(busy)
        self.assertFalse(closed_while_working)
        if prepared or (stage == 'open' and fails):
            reader.source.close.assert_not_called()
            self.assertEqual(reader.password, 'synthetic-password')
        else:
            reader.source.close.assert_called_once_with()
            reader.pdf.close.assert_called_once_with()
            reader._markdown_media.close.assert_called_once_with()
            self.assertEqual(reader.password, '')
        operation.view.build.assert_not_called()
        owner.show_view.assert_not_called()
        owner.main_window.dialog.assert_not_awaited()
        self.assertIsNone(operation.session.cancel)
        self.assertFalse(operation.session.busy)

    async def test_task_cancellation_reclaims_a_reader_returned_late(self):
        await self.cancel_blocked_worker('open')

    async def test_task_cancellation_waits_for_progress_before_closing_reader(self):
        await self.cancel_blocked_worker('progress')

    async def test_task_cancellation_waits_for_page_before_closing_reader(self):
        await self.cancel_blocked_worker('page')

    async def test_task_cancellation_waits_for_preview_before_closing_media(self):
        await self.cancel_blocked_worker('preview')

    async def test_task_cancellation_retires_prepared_preview_without_closing_borrowed_reader(self):
        await self.cancel_blocked_worker('preview', prepared=True)

    async def test_late_acquisition_failure_preserves_task_cancellation(self):
        await self.cancel_blocked_worker('open', fails=True)

    async def test_late_page_failure_preserves_task_cancellation_and_closes_reader(self):
        await self.cancel_blocked_worker('page', fails=True)

    async def test_preview_failure_keeps_source_fallback_and_publishes_before_watching(self):
        operation, owner, reader, copies = self.fixture(remote=True)
        order = []
        owner.clear_private_reader.side_effect = lambda **kwargs: order.append('clear')
        owner.watch_provider_layout.side_effect = lambda: order.append(('layout', owner.crypt_reader))
        owner.watch_provider_epub_width.side_effect = lambda: order.append(('width', owner.crypt_reader))
        with patch('mobile.ui.loading_progress.opening_options', return_value={}), \
                patch('mobile.ui.markdown_preview.reader_image_source', return_value=None), \
                patch('mobile.ui.markdown_preview.markdown_preview', side_effect=ValueError('Synthetic preview failure')):
            self.assertTrue(await operation.open(copies=copies, key='note'))
        self.assertEqual(order, ['clear', ('layout', reader), ('width', reader)])
        self.assertIn('Synthetic preview failure', owner.crypt_title.text)
        owner.toggle_private_preview.assert_not_called()
        owner.screen_privacy.refresh.assert_called_once()
        reader.source.close.assert_not_called()
        owner.crypt_text.dispose.assert_not_called()
        owner.crypt_image.dispose.assert_not_called()
        self.assertIsNone(operation.session.cancel)
        self.assertEqual(owner.set_document_busy.call_args_list, [unittest.mock.call(True), unittest.mock.call(False)])

    async def test_cancelled_preview_closes_acquired_remote_reader_before_publication(self):
        operation, owner, reader, copies = self.fixture(remote=True)
        def preview(*args, **kwargs):
            operation.session.cancel.set()
            return '<p>Late result</p>'
        with patch('mobile.ui.loading_progress.opening_options', return_value={}), \
                patch('mobile.ui.markdown_preview.reader_image_source', return_value=None), \
                patch('mobile.ui.markdown_preview.markdown_preview', side_effect=preview):
            self.assertFalse(await operation.open(copies=copies, key='note'))
        operation.view.build.assert_not_called()
        owner.show_view.assert_not_called()
        owner.clear_private_reader.assert_not_called()
        owner.main_window.dialog.assert_not_awaited()
        reader.source.close.assert_called_once()
        self.assertIn('cancelled', owner.cloud_status.value)
        self.assertIsNone(operation.session.cancel)
        owner.set_document_busy.assert_called_with(False)

    async def test_view_veto_closes_only_newly_acquired_remote_readers(self):
        for prepared in (False, True):
            with self.subTest(prepared=prepared):
                operation, owner, reader, copies = self.fixture(remote=True)
                owner.show_view.return_value = False
                supplied = (reader, 'text', '# Note') if prepared else None
                with patch('mobile.ui.loading_progress.opening_options', return_value={}):
                    self.assertFalse(await operation.open(copies=copies, key='note', prepared=supplied, edit=True))
                if prepared:
                    copies.open.assert_not_called()
                    reader.source.close.assert_not_called()
                else:
                    copies.open.assert_called_once()
                    reader.source.close.assert_called_once()
                owner.clear_private_reader.assert_not_called()
                view = operation.view.build.return_value
                view.crypt_text.dispose.assert_called_once()
                view.crypt_image.dispose.assert_called_once()
                owner.watch_provider_layout.assert_not_called()
                self.assertIsNone(operation.session.cancel)
                owner.set_document_busy.assert_called_with(False)

    async def test_page_preparation_failure_still_closes_the_acquired_remote_reader(self):
        operation, owner, reader, copies = self.fixture(remote=True)
        owner.provider_page_content.side_effect = OSError('Synthetic page failure')
        with patch('mobile.ui.loading_progress.opening_options', return_value={}):
            await operation.open(copies=copies, key='note')
        reader.source.close.assert_called_once()
        operation.view.build.assert_not_called()
        owner.clear_private_reader.assert_not_called()
        owner.main_window.dialog.assert_awaited_once()
        self.assertIn('Synthetic page failure', owner.cloud_status.value)
        self.assertIsNone(operation.session.cancel)
        owner.set_document_busy.assert_called_with(False)

    async def test_neighbor_failure_after_adoption_keeps_session_controls_and_reader_owned(self):
        operation, owner, reader, copies = self.fixture(remote=True)
        reader.kind, reader.editable = '.cbz', False
        owner.refresh_provider_comic_neighbors = AsyncMock(side_effect=ValueError('Synthetic neighbor failure'))
        with patch('mobile.ui.loading_progress.opening_options', return_value={}):
            await operation.open(copies=copies, key='comic')
        self.assertIs(owner.crypt_reader, reader)
        owner.crypt_text.dispose.assert_not_called()
        owner.crypt_image.dispose.assert_not_called()
        reader.source.close.assert_not_called()
        owner.main_window.dialog.assert_awaited_once()
        self.assertIn('Synthetic neighbor failure', owner.cloud_status.value)

    async def test_failed_build_preserves_current_reader_and_releases_only_acquired_source(self):
        operation, owner, reader, copies = self.fixture(remote=True)
        previous = owner.crypt_reader = NS(source=Mock())
        operation.view.build.side_effect = ValueError('Synthetic build failure')
        with patch('mobile.ui.loading_progress.opening_options', return_value={}):
            await operation.open(copies=copies, key='note', edit=True)
        self.assertIs(owner.crypt_reader, previous)
        previous.source.close.assert_not_called()
        reader.source.close.assert_called_once()
        owner.clear_private_reader.assert_not_called()
        owner.show_view.assert_not_called()
        owner.watch_provider_layout.assert_not_called()

    async def test_failed_private_open_releases_source_and_pdf_without_touching_previous_reader(self):
        operation, owner, reader, copies = self.fixture()
        reader.pdf = Mock()
        previous = owner.crypt_reader = NS(source=Mock())
        operation.session.reader = previous
        operation.view.build.side_effect = ValueError('Synthetic private build failure')
        with patch('mobile.ui.loading_progress.opening_options', return_value={}):
            await operation.open(copies=copies, key='note', edit=True)
        reader.source.close.assert_called_once_with()
        reader.pdf.close.assert_called_once_with()
        previous.source.close.assert_not_called()
        self.assertIs(operation.session.reader, previous)

    async def test_session_disposal_closes_adopted_source_once(self):
        operation, owner, reader, copies = self.fixture()
        with patch('mobile.ui.loading_progress.opening_options', return_value={}):
            self.assertTrue(await operation.open(copies=copies, key='note', edit=True))
        self.assertIs(operation.session.reader, reader)
        reader.source.close.assert_not_called()
        with patch('mobile.platform.ios.content_background.clear'), patch('mobile.system.external_display.sync'):
            operation.session.dispose()
            operation.session.dispose()
        reader.source.close.assert_called_once_with()
        self.assertIsNone(operation.session.reader)
