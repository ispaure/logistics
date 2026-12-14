"""Logistics document naming and export bounds over native system pickers."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui.native.documents import export_stream, pick_document as select_document


async def pick_document(app):
    return await select_document(app, title='Import text document')


async def export_document(app, name, content, *, max_bytes=None, mime_type=None):
    """Export a copy through an explicit system destination selection."""
    from .private_text_documents import document_name, MAX_BYTES
    name = document_name(name)
    limit = MAX_BYTES if max_bytes is None else max_bytes
    if not isinstance(limit, int) or not 0 < limit <= 32 * MAX_BYTES or len(content) > limit:
        raise ValueError(f'Export is limited to {limit // MAX_BYTES if isinstance(limit, int) else 1} MiB.')
    from io import BytesIO
    return await export_stream(app, name, lambda: BytesIO(content), mime_type=mime_type or ('text/markdown' if name.lower().endswith('.md') else 'text/plain'))


async def export_file(app, path, *, mime_type='application/octet-stream'):
    """Stream an existing private download to an explicitly chosen destination."""
    from .private_text_documents import document_name
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError('The private download is no longer available.')
    return await export_stream(app, document_name(path.name), lambda: path.open('rb'), mime_type=mime_type)


def cancel_media_picker(window):
    if type(window._impl).__module__.startswith('toga_iOS.'):
        from .native.media_picker_ios import cancel
        cancel(window)


async def add_markdown_media(app, draft, provider, note, revision, *, current, source=None, formatted=None,
                             folder=None):
    """Coordinate one picker result with the editing surface that invoked it."""
    import asyncio
    from threading import Event
    from uuid import uuid4

    from commonUtils.runtime.operations import OperationCancelled
    from services.documents.authoring.media_attachments import LABEL, STALE, copy_attachment, writable_destination
    from services.mobile_prompts import Action, ChoicePrompt, Role, choose, message
    from commonUtils.runtime.operations import drain_worker

    window = app.main_window
    if not type(window._impl).__module__.startswith('toga_iOS.'):
        await message(window, LABEL, 'The Files and Photos attachment pickers are available on iOS.', valid=current)
        return
    if not writable_destination(provider):
        await message(window, LABEL, 'Choose a Markdown file in a writable ordinary local folder.', valid=current)
        return
    if not current() or draft.busy:
        return

    draft.busy = True
    generation = None
    content = None
    asset = selected = error_message = None
    stopped = Event()

    def valid():
        return (current() and (generation is None or draft.generation == generation)
                and (source is None or content is None or (source.value == content and not source.composing())))

    async def wait(work, *, cancel=False):
        try:
            while not work.done():
                await asyncio.wait({work}, timeout=.08)
                if not valid():
                    stopped.set()
                    if cancel:
                        work.cancel()
            return work.result()
        except asyncio.CancelledError:
            stopped.set()
            if cancel:
                work.cancel()
            await drain_worker(work)
            # A worker may have published just before retirement.
            if not cancel and not work.cancelled() and work.exception() is None:
                work.result().remove()
            elif cancel and not work.cancelled() and work.exception() is None:
                result = work.result()
                if result is not None and hasattr(result[0], 'close'):
                    result[0].close()
            raise

    try:
        token = uuid4().hex
        if formatted is not None:
            if not await formatted.capture_attachment(token):
                raise ValueError('Place the caret in a formatted text block, or use Source editing.')
        elif source is not None and not source.composing():
            from commonUtils.ui.native.keyboard import native_value
            native = source._impl.native
            selection = native_value(native.selectedRange)
            content = source.value
            before, _, after = _source_selection(content, selection.location, selection.length)
        else:
            raise ValueError('Finish editing the current text before adding an attachment.')
        generation = draft.generation
        if not valid():
            raise ValueError(STALE)
        kind = await choose(window, ChoicePrompt(LABEL, 'Choose a local image or video to copy beside this document.',
            [Action('files', 'Files'), Action('photos', 'Photos'), Action('cancel', 'Cancel', Role.CANCEL)],
            valid=valid))
        if kind not in ('files', 'photos'):
            return
        from .native.media_picker_ios import pick
        task = asyncio.create_task(pick(app, kind, valid=valid))
        try:
            selected = await wait(task, cancel=True)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling() or not app.active_host:
                raise
            if not valid():
                raise ValueError(STALE) from None
            return
        if selected is None:
            return
        if not valid():
            raise ValueError(STALE)
        asset = await wait(asyncio.create_task(asyncio.to_thread(
            copy_attachment, provider, note, revision, selected, cancelled=stopped.is_set, folder=folder)))
        if not valid() or provider.entry(note)['revision'] != revision:
            raise ValueError(STALE)
        if formatted is not None:
            draft.pending.append(asset)
            inserted = await formatted.insert_attachment(token, asset)
            if not inserted:
                if asset in draft.pending:
                    draft.pending.remove(asset)
                raise ValueError(STALE)
        else:
            from services.documents.storage import DocumentSizeExceeded
            if len((before + asset.markdown + after).encode('utf-8')) > 1024 * 1024:
                raise DocumentSizeExceeded('Markdown editing is limited to 1 MiB.')
            draft.pending.append(asset)
            native.selectedRange = selection
            native.insertText(asset.markdown)
            if source.value != before + asset.markdown + after:
                draft.pending.remove(asset)
                raise ValueError(STALE)
        asset = None
    except OperationCancelled:
        error_message = STALE
    except (OSError, RuntimeError, ValueError) as error:
        error_message = str(error)
    finally:
        try:
            if selected is not None and hasattr(selected[0], 'close'):
                selected[0].close()
            if asset is not None and asset not in draft.pending:
                await asyncio.to_thread(asset.remove)
        except (OSError, ValueError):
            error_message = 'Could not retire the attachment copy. Review the document folder before trying again.'
        finally:
            draft.busy = False
    if error_message and app.active_host and current():
        await message(window, LABEL, error_message, severity='error', valid=current)


def _source_selection(text, start, length):
    """Translate UIKit's UTF-16 selection without splitting a Unicode codepoint."""
    raw = text.encode('utf-16-le')
    if start < 0 or length < 0 or 2 * (start + length) > len(raw):
        raise ValueError('Place the caret in the Markdown document and try again.')
    return tuple(part.decode('utf-16-le') for part in
                 (raw[:start * 2], raw[start * 2:(start + length) * 2], raw[(start + length) * 2:]))


async def attachment_edit_prompt(app, current, edit, *, read_only=False, save_as=False):
    from inspect import isawaitable
    from services.documents.authoring.media_attachments import LABEL
    from services.mobile_prompts import Action, ChoicePrompt, Role, choose, message

    window = app.main_window
    if read_only:
        await message(window, LABEL, 'This Markdown document is read-only.', valid=current)
        return
    title = 'Save As…' if save_as else 'Edit Markdown'
    detail = ('Save this Markdown as a file in a writable local folder, then add the attachment there.'
              if save_as else 'Open editing, place the caret, then choose Add image or video again.')
    selected = await choose(window, ChoicePrompt(LABEL, detail,
        [Action('edit', title), Action('cancel', 'Cancel', Role.CANCEL)], valid=current))
    if selected == 'edit' and current():
        result = edit()
        if isawaitable(result):
            await result
