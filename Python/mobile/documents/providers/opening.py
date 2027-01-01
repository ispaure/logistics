"""Open and publish one provider document; session selection stays with the manager."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import threading
from pathlib import Path
from commonUtils.archives.zip_access import ArchivePasswordError
from commonUtils.runtime.operations import check_cancelled
from services.documents.mobile_reading import reading_capabilities, close_document_reader
from .provider_ui.labels import private_label
from services.documents import status_text
from .view import ProviderDocumentView
from commonUtils.runtime.operations import drain_worker


async def _await_opening_worker(worker, cancelled):
    """Keep reader ownership and busy guards until the thread has stopped."""
    worker = asyncio.ensure_future(worker)
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancelled.set()
        await drain_worker(worker)
        raise


class ProviderDocumentOpening:
    def __init__(self, owner, session):
        self.owner, self.session = owner, session
        self.view = ProviderDocumentView(owner)

    async def open(self, *, copies, key, password='', prepared=None, edit=False, prompt_archive=False):
        owner = self.owner
        session = self.session
        capabilities = reading_capabilities(copies)
        gate = getattr(owner, 'privacy_gate', None)
        revision = getattr(gate, 'revision', None)
        if session.busy or key is None:
            return
        if session.cancel is not None:
            return
        if prepared is None and owner.private_dirty():
            owner.crypt_title.text = private_label(status_text.SAVE_OR_DISCARD)
            owner.resume_crypt()
            return
        cancelled = session.cancel = threading.Event()
        session.set_busy(True)
        reader = None
        acquisition = None
        view = None
        progress = None
        from ...ui.loading_progress import current_progress
        reporter = current_progress.get()
        try:
            if reporter is not None:
                reporter.bind_cancel(cancelled)
            if prepared is None:
                from ...ui.loading_progress import opening_options
                acquisition = asyncio.create_task(asyncio.to_thread(copies.open, key,
                    password=password, cancelled=cancelled.is_set, **opening_options(copies)))
                reader = await _await_opening_worker(acquisition, cancelled)
                check_cancelled(cancelled.is_set)
                owner._provider_comic_mode = owner.private_comic_mode()
                owner._provider_comic_sharing = owner.format_services.comic_sharing()
                owner._provider_comic_seam = owner.private_comic_seam()
                owner._provider_viewport = (max(1, owner.main_window.size.width), max(1, owner.main_window.size.height))
                from .progress import ProviderProgress
                def load_progress():
                    progress = ProviderProgress(owner, copies, reader, key)
                    progress.load()
                    return progress
                progress = await _await_opening_worker(asyncio.to_thread(load_progress), cancelled)
                check_cancelled(cancelled.is_set)
                index = progress.page()
                navigation = getattr(reader, 'comic_navigation', None)
                if navigation is not None:
                    navigation.requested_half = 1 if progress.restored.get('half') == 1 else 0
                kind, content = await _await_opening_worker(
                    asyncio.to_thread(owner.provider_page_content, reader, index), cancelled)
            else:
                reader, kind, content = prepared
                from .progress import ProviderProgress
                progress = await _await_opening_worker(
                    asyncio.to_thread(ProviderProgress, owner, copies, reader, key), cancelled)
                await _await_opening_worker(asyncio.to_thread(progress.load), cancelled)
            check_cancelled(cancelled.is_set)
            if not owner.app.require_document_feature(reader.name):
                return False
            from services.documents.storage import document_writable
            reader.read_only = not capabilities.writable or not document_writable(copies, reader)
            initial_preview, initial_preview_error = await self._prepare_initial_preview(
                owner, reader, copies, content, edit=edit, cancelled=cancelled)
            check_cancelled(cancelled.is_set)
            owner.document_access()
            if (gate is not getattr(owner, 'privacy_gate', None)
                    or (gate is not None and (gate.locked or gate.revision != revision))):
                return False
            view = self.view.build(reader, copies, kind, content, progress=progress)
            if getattr(owner, 'privacy_gate', None) is not None:
                view.privacy_gate = owner.privacy_gate
            handoff = (prepared is not None and getattr(owner, 'save_as_source_document', None) is owner.current
                       and getattr(owner.current, 'private', False))
            if not owner.show_view(view.crypt_view, checkpoint=not handoff, title=Path(reader.name).name):
                return False
            session.cancel = None
            if reporter is not None:
                reporter.unbind_cancel(cancelled)
            return await self._publish_view(owner, view, reader, edit=edit,
                                            initial_preview=initial_preview,
                                            initial_preview_error=initial_preview_error)
        except Exception as error:
            if session.cancel is cancelled and reporter is not None and not reporter.visible():
                return False
            if gate is not getattr(owner, 'privacy_gate', None) or (gate and (gate.locked or gate.revision != revision)):
                return False
            try:
                owner.document_access()
            except (OSError, ValueError):
                return False
            if cancelled.is_set():
                owner.document_open_cancelled(remote=capabilities.remote)
                return False
            if prompt_archive and not capabilities.remote and isinstance(error, ArchivePasswordError):
                raise
            await owner.document_open_failed(error, remote=capabilities.remote, key=key)
        finally:
            try:
                if (reader is None and acquisition is not None and acquisition.done()
                        and not acquisition.cancelled() and acquisition.exception() is None):
                    # Cancellation can win the await even though open returned a reader.
                    reader = acquisition.result()
                if view is not None:
                    view.discard()
                if progress is not None and session.reader is not reader:
                    progress.close()
                if prepared is None and session.reader is not reader:
                    close_document_reader(reader)
            finally:
                if reporter is not None:
                    reporter.unbind_cancel(cancelled)
                password = None
                session.cancel = None
                session.set_busy(False)

    async def _prepare_initial_preview(self, owner, reader, copies, content, *, edit, cancelled):
        initial_preview = None
        initial_preview_error = None
        if ((not edit or getattr(reader, 'read_only', False)) and reader.editable
                and reader.kind in {'.md', '.markdown'}):
            from ...ui.markdown_preview import provider_markdown_preview, reader_image_source
            from ...files.manager.read_availability import ordinary_local_copies
            try:
                initial_preview = await _await_opening_worker(asyncio.to_thread(provider_markdown_preview, content,
                    int(owner.preferences.values['markdown_font_size']), image_source=reader_image_source(copies, reader, video_links=True),
                    local_links=ordinary_local_copies(copies)),
                    cancelled)
            except ValueError as error:
                # Keep the established source fallback and error feedback.
                initial_preview_error = str(error)
        return initial_preview, initial_preview_error

    async def _publish_view(self, owner, view, reader, *, edit, initial_preview, initial_preview_error):
        owner.clear_private_reader(discard=True)
        view.adopt(owner)
        self.session.reader = reader
        # The editable view is now available for pairing. Its menu was built
        # while the session was still opening and the route may already be laid out.
        menu = getattr(owner, 'crypt_actions_menu', None)
        if menu is not None:
            menu.refresh()
        progress = getattr(owner, "_provider_progress", None)
        if progress is not None:
            progress.live = True
            progress.report_load()
        if reader.editable and reader.kind in {'.md', '.markdown'}:
            mode = progress.restored.get('mode') if progress is not None else None
            if (edit or mode in {'source', 'formatted'}) and not getattr(reader, 'read_only', False):
                if mode == 'source' and not edit:
                    owner.crypt_edit_mode.value = 'Source'
                owner.show_private_markdown_editor()
            elif mode == 'source':
                pass  # Source text is already mounted for read-only readers.
            elif initial_preview_error is not None:
                owner.crypt_title.text = private_label(initial_preview_error)
            else:
                owner.toggle_private_preview(initial=True, rendered=initial_preview)
        if progress is not None:
            progress.capture(initial=True)
        privacy = getattr(getattr(owner, 'app', owner), 'screen_privacy', None)
        if privacy is not None:
            privacy.refresh()
        owner.watch_provider_layout()
        owner.watch_provider_epub_width()
        if getattr(reader, 'image_document', False):
            from mobile.documents.providers.image_navigation import refresh
            await refresh(owner)
        if view.crypt_reader.kind in {'.cbz', '.zip'}:
            await owner.refresh_provider_comic_neighbors()
        return True
