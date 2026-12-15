"""Synthetic native reader swaps, Folder Hub and shared chat lifecycle smoke."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.REGRESSION
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
import traceback
from mobile.app.application import LogisticsMobile


class Probe(LogisticsMobile):
    def startup(self):
        self.storage_root = Path(self.paths.cache) / 'content-refactor-fixtures'
        super().startup()

    def on_running(self):
        if not getattr(self, '_content_probe_started', False):
            self._content_probe_started = True
            self.loop.create_task(self.check())

    async def folders(self):
        (self.private_root / 'LocalFiles' / 'Synthetic').mkdir(parents=True, exist_ok=True)
        self.show_workspaces()
        await asyncio.sleep(.5)
        assert 'Synthetic' in self.folder_buttons, list(self.folder_buttons)
        self.change_folder_source('rclone')
        self.change_folder_source('Local')
        assert 'Synthetic' in self.folder_buttons
        return dict(local_listing=True, source_swap=True)

    async def chat(self):
        from features.lm.mobile.chat_fixture import fixture_server
        self.show_chat()
        with fixture_server() as (url, _, _, requests):
            self.chat_url.value, self.chat_model.value = url, 'fixture-model'
            self.chat_prompt.value = 'Synthetic native question'
            task = asyncio.create_task(self.chat_primary_action())
            await asyncio.sleep(.01)
            self.chat_prompt.value = 'Next unsent draft'
            await task
        assert self.chat_current['messages'][-1]['content'] == 'Native fixture reply'
        assert self.chat_prompt.value == 'Next unsent draft'
        assert self.chat_store.load(self.chat_current['id'])['draft'] == 'Next unsent draft'
        assert len(requests) == 1
        return dict(reply=True, draft_retained=True, requests=len(requests))

    async def reading(self):
        from tests.logisticsmobile.fixtures import make_books
        from commonUtils.runtime.resources.documents import LocalDocuments
        from commonUtils.runtime.resources.local import LocalFiles
        from features.text_editor.documents.text_sessions import LocalTextCopies
        from services.documents.readers import PrivateReader
        fixtures = self.private_root / 'synthetic-books'
        fixtures.mkdir(exist_ok=True)
        epub, comic = make_books(fixtures)
        store = self.reader_manager().catalog.library_store
        published = []
        for path in (epub, comic):
            record = await asyncio.to_thread(store.import_book, LocalDocuments(), path)
            await self.open_book(record['id'])
            owner = self.readers.active
            await asyncio.sleep(.3)
            assert len(owner.book_content.children) == 1
            assert owner.book_record['position'] == 0
            published.append(record['kind'])
            await owner.move_book_page(1)
            assert len(owner.book_content.children) == 1
        self.show_cloud(present=False)
        for path in (comic, epub):
            data = path.read_bytes()
            def open_copy(key, **kwargs):
                reader = PrivateReader(key, data)
                reader.key = key
                return reader
            files = LocalFiles(fixtures)
            copies = SimpleNamespace(root=fixtures, provider=files, encrypted=False, open=open_copy)
            assert await self.open_crypt(copies=copies, key=path.name), self.cloud_status.value
            owner = self.private_sessions.active
            await asyncio.sleep(.3)
            assert len(owner.crypt_content.children) == 1
            assert owner._provider_displayed_index == 0
            owner.crypt_page.value = owner.crypt_reader.labels[1]
            await owner.read_crypt_page()
            assert owner._provider_displayed_index == 1
            assert len(owner.crypt_content.children) == 1
            if path == epub:
                import features.reading.epub.reader.mobile.provider_reader as provider_reader
                before = tuple(owner.crypt_content.children)
                old_panel = owner.provider_epub_view
                kind, content = await asyncio.to_thread(owner.provider_page_content, owner.crypt_reader, 0)
                owner.crypt_page.value = owner.crypt_reader.labels[0]
                factory = provider_reader.provider_view
                def fail(*args, **kwargs):
                    raise RuntimeError('Synthetic native allocation failure')
                provider_reader.provider_view = fail
                try:
                    try:
                        owner._show_crypt_content(kind, content)
                    except RuntimeError:
                        pass
                    else:
                        raise AssertionError('Expected synthetic preparation failure')
                finally:
                    provider_reader.provider_view = factory
                assert tuple(owner.crypt_content.children) == before
                assert owner.provider_epub_view is old_panel
                assert getattr(owner.crypt_content._impl, '_ios_page_slide', None) is None
                await owner.read_crypt_page()
                assert owner._provider_displayed_index == 0
                assert len(owner.crypt_content.children) == 1
        (fixtures / 'Synthetic.txt').write_text('Editable synthetic text')
        assert await self.open_crypt(copies=LocalTextCopies(LocalFiles(fixtures)), key='Synthetic.txt')
        owner = self.private_sessions.active
        assert owner.crypt_text.value == 'Editable synthetic text'
        assert owner.crypt_content.children[0] is owner.crypt_text
        return dict(library=published, provider=['comic', 'epub', 'text'], position=1, failed_preparation_recovered=True)

    async def check(self):
        result = dict(success=False, backend=type(self._impl).__module__)
        for name in ('folders', 'chat', 'reading'):
            try:
                result[name] = await asyncio.wait_for(getattr(self, name)(), 45)
            except Exception:
                result[name] = dict(error=traceback.format_exc())
        result['success'] = all('error' not in result[name] for name in ('folders', 'chat', 'reading'))
        (Path(self.paths.cache) / 'refactor-content-result.json').write_text(json.dumps(result))


def main():
    return Probe('Content refactor QA', 'io.github.ispaure.logisticsrefactorqa')
