"""Receive library and system file drags on the visible mobile document."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import json
from dataclasses import dataclass
from pathlib import PurePosixPath
from types import SimpleNamespace

from commonUtils.runtime.operations import check_cancelled
from services.documents.dropped_files import PastedFile, PASTE_LIMIT
from services.documents.storage import DocumentResource
from ...files.drops import REFUSED_TITLE, drop_target, link_label, local_link, prepare_drop, usable_files
from ...file_commands.mobile.drag import library_drag_source
from ...file_commands.mobile.native_drops import NativeFileDrop


@dataclass(frozen=True)
class OpenDocument:
    """The open document a drop goes to, and the view it draws in."""
    target: str      # a drops.drop_target kind
    path: str
    view: object
    editor: object   # None while a note is shown in the reading view


def library_item(destination, source, *, cancelled):
    source, path, source_valid = source
    valid = cancelled
    cancelled = lambda: valid() or not source_valid()
    check_cancelled(cancelled)
    entry = source.entry(path)
    if entry['directory']:
        return path, True
    origin, target = source.provider, destination.provider
    if (origin.storage_id, origin.storage_namespace) == (target.storage_id, target.storage_namespace):
        try:
            candidate = destination.contained(path)
            if destination.entry(candidate)['revision'] == entry['revision']:
                return candidate, False
        except (OSError, ValueError):
            pass
    if origin.storage_namespace == 'local' and not getattr(origin, 'private', False):
        physical = origin.transfer_location(path)
        if linked := local_link(destination, physical):
            return linked, False
    with DocumentResource(origin, path, max_bytes=PASTE_LIMIT, independent=False) as resource:
        data = resource.read(cancelled=cancelled)
    return PastedFile(PurePosixPath(path).name, data)


def open_document(owner):
    """The open document that can take a drop, or None."""
    path, editor = owner.path, owner.embedded
    if not path or not owner.library.writable:
        return None
    target, kind = drop_target(path), getattr(editor, 'kind', None)
    if target == 'markdown' and editor is None:
        return OpenDocument(target, path, owner.web, None)
    if target == 'markdown' and kind == 'markdown':
        formatted = editor.formatted.view in editor.view.children
        return OpenDocument(target, path, editor.formatted.view if formatted else editor.source, editor)
    if target in ('canvas', 'board') and kind == 'canvas':
        return OpenDocument(target, path, editor.web, editor)
    if target == 'notebook' and kind == 'notebook' and editor.writable:
        return OpenDocument(target, path, editor.panel.web, editor)
    return None


class DocumentDrop(NativeFileDrop):
    """Bind each open document once, including when the drag begins elsewhere."""
    library_drags = True

    def __init__(self, owner, drag):
        super().__init__(owner)
        self.drag = drag

    def attach(self):
        document = open_document(self.owner)
        self.bind(document.view if document is not None else None)

    def accepts(self):
        return super().accepts() and open_document(self.owner) is not None

    def target(self, x, y):
        return open_document(self.owner)

    def drop(self, x, y, token=None):
        source = library_drag_source(token or self.drag.token)
        if source is None:
            return False

        async def read(document):
            item = await asyncio.to_thread(library_item, self.owner.library, source,
                                           cancelled=lambda: not self.current(document))
            return (item,)

        return self.start(read, x, y)

    def current(self, document):
        return self.owner.valid() and open_document(self.owner) == document

    def can_report_error(self, document):
        # A drop can switch the same note from reading to editing.
        return self.owner.valid() and self.owner.path == document.path

    async def deliver(self, document, items, x, y):
        if not self.current(document):
            return False
        paths, refused = usable_files(document.target, items)
        if refused:
            await self.owner.host.show_error(REFUSED_TITLE, '\n\n'.join(refused))
        if not paths or not self.current(document):
            return False
        token = None
        if document.target == 'markdown':
            if document.editor is None:
                if not await self.owner.open_editor():
                    return False
                opened = open_document(self.owner)
                if opened is None or opened.path != document.path or opened.editor is None:
                    return False
                document = opened
            editor = document.editor
            if document.view is editor.formatted.view:
                token = await editor.formatted.capture_link_at(x, y)
                if not self.current(document):
                    return False
                if token is None:
                    await self.owner.host.show_error(REFUSED_TITLE, 'Drop the file in ordinary text, outside links and code.')
                    return False
        args = self.owner.library, document.target, document.path, paths
        cancelled = lambda: not self.current(document)
        if document.target == 'board':
            editor = document.editor
            while editor.busy and self.current(document):
                await asyncio.sleep(.05)
            async with editor.serial:
                if not self.current(document):
                    return False
                prepared = prepare_drop(*args, embed=editor.snapshot.embed, cancelled=cancelled)
                return await self.place(document, prepared.content, x, y)
        prepared = None
        while self.current(document):
            prepared = await asyncio.to_thread(prepare_drop, *args, cancelled=cancelled, resume=prepared)
            if not prepared.interruption:
                break
            if prepared.copied and self.owner.valid():
                await self.owner.refresh_imports(prepared.copied)
            if not self.current(document):
                return False
            choice = await self.recover(document, prepared)
            if choice == 'insert' and prepared.content:
                break
            if choice != 'retry':
                return False
        if not self.current(document):
            return False
        if document.target == 'markdown':
            result = await self.place_links(document, prepared.content.split('\n'), token)
        else:
            result = await self.place(document, prepared.content, x, y)
        if prepared.copied and not prepared.interruption and self.owner.valid():
            await self.owner.refresh_imports(prepared.copied)
        return result

    async def recover(self, document, prepared):
        from services.mobile_prompts import Action, ChoicePrompt, Role, choose
        actions = [Action('retry', 'Retry')]
        if prepared.content:
            actions.append(Action('insert', 'Insert available links'))
        actions.append(Action('cancel', 'Cancel', Role.CANCEL))
        return await choose(self.owner.view.window, ChoicePrompt(
            'Attachment import interrupted', prepared.interruption.message, actions,
            valid=lambda: self.current(document)))

    async def place(self, document, content, x, y):
        if document.target in ('canvas', 'board'):
            await document.editor.call('dropFiles', content, x, y)
            return True
        for offset, source in enumerate(content):
            arguments = ','.join(json.dumps(value) for value in (source, x + offset * 30, y + offset * 30))
            await document.view.evaluate_javascript(f'window.notebookDropImage?.({arguments})')
        return True

    async def place_links(self, document, links, token):
        editor = document.editor
        if token is not None:
            for index, link in enumerate(links):
                if not self.current(document):
                    return False
                if index:
                    token = await editor.formatted.capture_link_at(None, None)
                asset = SimpleNamespace(markdown=link, label=link_label(link), image=link.startswith('!'), url='#')
                if token is None or not await editor.formatted.insert_attachment(token, asset):
                    if self.current(document):
                        await self.owner.host.show_error(REFUSED_TITLE,
                            'The insertion point changed. Check Files for any copies before trying again.')
                    return False
            return True
        # Source editing has no caret to aim at: add the links on their own line.
        source = editor.source
        text = source.value or ''
        source.value = text + ('' if not text or text.endswith('\n') else '\n') + '\n'.join(links) + '\n'
        # Programmatic input does not fire on_change on every native backend.
        if editor.text != source.value:
            editor.changed(source.value)
        return True
