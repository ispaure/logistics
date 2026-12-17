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
from pathlib import Path, PurePosixPath

from commonUtils.runtime.operations import OperationCancelled, check_cancelled
from services.documents.dropped_files import PastedFile, PASTE_LIMIT
from services.documents.storage import DocumentResource, read_local_bytes
from ...files.drops import REFUSED_TITLE, drop_target, link_label, prepare_drop, usable_files
from ...file_commands.mobile.drag import library_drag_source

_ios_delegate = None


@dataclass(frozen=True)
class OpenDocument:
    """The open document a drop goes to, and the view it draws in."""
    target: str      # a drops.drop_target kind
    path: str
    view: object
    editor: object   # None while a note is shown in the reading view


def local_link(library, physical):
    """Admit an exact ordinary filesystem location already under this library."""
    provider = library.provider
    if getattr(provider, 'private', False) or provider.storage_namespace != 'local':
        return None
    try:
        target = library.contained(Path(physical))
        if provider.transfer_location(target) == physical and not library.entry(target)['directory']:
            return target
    except (OSError, ValueError):
        pass
    return None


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


class DocumentDrop:
    """Bind each open document once, including when the drag begins elsewhere."""

    def __init__(self, owner, drag):
        self.owner, self.drag = owner, drag
        self.binding = None
        self.view = None
        self.task = None

    def attach(self):
        document = open_document(self.owner)
        view = document.view if document is not None else None
        if view is not self.view:
            self.detach()
            if view is not None and getattr(view, '_impl', None) is not None:
                self.binding = _bind(view, self)
                self.view = view

    def detach(self):
        binding, self.binding = self.binding, None
        self.view = None
        if binding is not None:
            binding()

    def dispose(self):
        self.detach()
        if self.task is not None and not self.task.done():
            self.task.cancel()

    def accepts(self):
        return self.owner.valid() and open_document(self.owner) is not None and (self.task is None or self.task.done())

    def start(self, read, x, y, *, release=lambda: None):
        if not self.accepts():
            release()
            return False
        document = open_document(self.owner)

        async def deliver():
            try:
                return await self.deliver(document, await read(document), x, y)
            except OperationCancelled:
                return False
            except (OSError, RuntimeError, ValueError) as error:
                if self.current(document):
                    await self.owner.host.show_error(REFUSED_TITLE, str(error))
                return False
            finally:
                release()

        self.task = self.owner.host.loop.create_task(deliver())
        return True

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

    async def deliver(self, document, items, x, y):
        if not self.current(document):
            return False
        paths, refused = usable_files(document.target, items)
        if refused:
            await self.owner.host.show_error(REFUSED_TITLE, '\n\n'.join(refused))
        if not paths or not self.current(document):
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
        prepared = await asyncio.to_thread(prepare_drop, *args, cancelled=cancelled)
        if not self.current(document):
            return False
        result = await self.place(document, prepared.content, x, y)
        for path in prepared.copied:
            self.owner.refresh_library_indexes(path)
        return result

    async def place(self, document, content, x, y):
        if document.target == 'markdown':
            return await self.place_links(document, content.split('\n'), x, y)
        if document.target in ('canvas', 'board'):
            await document.editor.call('dropFiles', content, x, y)
            return True
        for offset, source in enumerate(content):
            arguments = ','.join(json.dumps(value) for value in (source, x + offset * 30, y + offset * 30))
            await document.view.evaluate_javascript(f'window.notebookDropImage?.({arguments})')
        return True

    async def place_links(self, document, links, x, y):
        owner, editor = self.owner, document.editor
        if editor is None:
            # The reading view: edit the note, then insert where it was dropped.
            if not await owner.open_editor() or getattr(owner.embedded, 'kind', None) != 'markdown':
                return False
            editor = owner.embedded
        if editor.formatted.view in editor.view.children:
            point = (x, y)
            for link in links:
                if not await editor.formatted.insert_link_at(*point, link, link_label(link), link.startswith('!')):
                    return False
                point = (None, None)  # the next link follows the one just inserted
            return True
        # Source editing has no caret to aim at: add the links on their own line.
        source = editor.source
        text = source.value or ''
        source.value = text + ('' if not text or text.endswith('\n') else '\n') + '\n'.join(links) + '\n'
        return True


def _bind(view, drop):
    """Make ``view`` a drop target for ``drop``; returns a function that undoes it."""
    backend = type(view._impl).__module__
    if backend.startswith('toga_android.'):
        return _bind_android(view, drop)
    if backend.startswith('toga_iOS.'):
        return _bind_ios(view, drop)
    return None


def _bind_android(view, drop):
    from android.view import View, DragEvent
    from java import dynamic_proxy
    from commonUtils.runtime.resources.documents import AndroidDocuments
    native = view._impl.native
    density = float(native.getResources().getDisplayMetrics().density) or 1.0

    class Drop(dynamic_proxy(View.OnDragListener)):
        def onDrag(self, target, event):
            action = event.getAction()
            if action == DragEvent.ACTION_DRAG_ENDED:
                return True
            description = event.getClipDescription()
            if description is None or not drop.accepts():
                return False
            if action != DragEvent.ACTION_DROP:
                return True
            x, y = float(event.getX()) / density, float(event.getY()) / density
            token = str(description.getLabel())
            if library_drag_source(token) is not None:
                return drop.drop(x, y, token)
            clip = event.getClipData()
            if clip is None:
                return False
            uris = [clip.getItemAt(index).getUri() for index in range(clip.getItemCount())]
            uris = [uri for uri in uris if uri is not None and str(uri.getScheme()) == 'content']
            if not uris:
                return False
            activity = view._impl._native_activity
            permission = activity.requestDragAndDropPermissions(event)
            release = permission.release if permission is not None else lambda: None
            adapter = AndroidDocuments(activity.getContentResolver())

            async def read(document):
                return await asyncio.to_thread(_read_android, adapter, uris,
                    cancelled=lambda: not drop.current(document))

            return drop.start(read, x, y, release=release)

    listener = Drop()
    native.setOnDragListener(listener)

    def unbind():
        native.setOnDragListener(None)
        listener.__dict__.clear()
    return unbind


def _bind_ios(view, drop):
    global _ios_delegate
    from rubicon.objc import ObjCClass, ObjCProtocol, objc_method, objc_id
    if _ios_delegate is None:
        class LogisticsNotesDocumentDrop(ObjCClass('NSObject'), protocols=(ObjCProtocol('UIDropInteractionDelegate'),)):
            @objc_method
            def dropInteraction_canHandleSession_(self, interaction, session) -> bool:
                if self.drop is None or not self.drop.accepts():
                    return False
                return _ios_source(session) is not None or any(_ios_file_type(item.itemProvider) for item in session.items)

            @objc_method
            def dropInteraction_sessionDidUpdate_(self, interaction, session) -> objc_id:
                allowed = self.drop is not None and self.drop.accepts()
                return ObjCClass('UIDropProposal').alloc().initWithDropOperation(2 if allowed else 1)

            @objc_method
            def dropInteraction_performDrop_(self, interaction, session) -> None:
                if self.drop is not None:
                    point = session.locationInView(interaction.view)
                    x, y = float(point.x), float(point.y)
                    token = _ios_source(session)
                    if token is not None:
                        self.drop.drop(x, y, token)
                        return
                    drop = self.drop
                    providers = [item.itemProvider for item in session.items]

                    async def read(document):
                        items, remaining = [], PASTE_LIMIT
                        for provider in providers:
                            if not drop.current(document):
                                raise OperationCancelled()
                            if identifier := _ios_file_type(provider):
                                item = await _read_ios(provider, identifier, drop.owner.library, remaining)
                                if isinstance(item, PastedFile):
                                    remaining -= len(item.data)
                                items.append(item)
                        return items

                    drop.start(read, x, y)
        _ios_delegate = LogisticsNotesDocumentDrop
    native = view._impl.native
    delegate = _ios_delegate.alloc().init()
    delegate.drop = drop
    interaction = ObjCClass('UIDropInteraction').alloc().initWithDelegate(delegate)
    native.addInteraction(interaction)

    def unbind():
        native.removeInteraction(interaction)
        delegate.drop = None
    return unbind


def _read_payload(name, stream, limit, *, cancelled=lambda: False):
    from commonUtils.runtime.streams import read_up_to
    data = read_up_to(stream, limit + 1, cancelled=cancelled)
    if len(data) > limit:
        raise ValueError('The files being dropped exceed the 64 MiB import limit.')
    return PastedFile(name, data)


def _read_android(adapter, uris, *, cancelled):
    items, remaining = [], PASTE_LIMIT
    for uri in uris:
        check_cancelled(cancelled)
        with adapter.open(uri) as (name, stream):
            item = _read_payload(name, stream, remaining, cancelled=cancelled)
        items.append(item)
        remaining -= len(item.data)
    return items


def _ios_source(session):
    local = session.localDragSession
    token = str(local.localContext) if local is not None and local.localContext is not None else ''
    return token if library_drag_source(token) is not None else None


def _ios_file_type(provider):
    # Prefer a concrete file or media representation to Photos metadata and URL strings.
    from rubicon.objc import ObjCClass
    types = [str(identifier) for identifier in provider.registeredTypeIdentifiers]
    if 'public.file-url' in types:
        return 'public.file-url'
    UTType = ObjCClass('UTType')
    data, text = UTType.typeWithIdentifier('public.data'), UTType.typeWithIdentifier('public.text')
    for identifier in types:
        value = UTType.typeWithIdentifier(identifier)
        if value is not None and value.conformsToType(data) and not value.conformsToType(text):
            return identifier
    if provider.suggestedName is not None and types:
        return next((identifier for identifier in types if identifier.startswith('public.')
                     and provider.hasItemConformingToTypeIdentifier('public.data')), None)
    return None


async def _read_ios(provider, identifier, library, limit):
    from threading import Event
    from rubicon.objc import Block, ObjCClass, ObjCInstance, objc_id
    from commonUtils.ui.native.keyboard import native_value

    loop = asyncio.get_running_loop()
    future = loop.create_future()
    stopped = Event()
    suggested = provider.suggestedName
    suggestion = PurePosixPath(str(suggested)).name if suggested is not None else ''
    NSURL = ObjCClass('NSURL')

    def deliver(item, error):
        if not future.done():
            if error is None:
                future.set_result(item)
            else:
                future.set_exception(error)

    def loaded(url, error):
        if stopped.is_set():
            return
        try:
            if error or not url:
                raise ValueError('The source app could not provide the dropped file.')
            file_url = ObjCInstance(url)
            if not file_url.isKindOfClass(NSURL) or not native_value(file_url.isFileURL):
                raise ValueError('The dropped item did not provide a file URL.')
            grant = bool(file_url.startAccessingSecurityScopedResource())
            try:
                path = Path(str(file_url.path)).resolve()
                if path.is_dir():
                    item = (suggestion or path.name, True)
                elif (linked := local_link(library, path)):
                    item = (linked, False)
                else:
                    name = suggestion or path.name
                    if path.suffix and PurePosixPath(name).suffix.lower() != path.suffix.lower():
                        name = PurePosixPath(name).stem + path.suffix
                    item = PastedFile(name, read_local_bytes(path, max_bytes=limit, cancelled=stopped.is_set))
            finally:
                if grant:
                    file_url.stopAccessingSecurityScopedResource()
            loop.call_soon_threadsafe(deliver, item, None)
        except (OSError, RuntimeError, ValueError, OperationCancelled) as failure:
            loop.call_soon_threadsafe(deliver, None, failure)

    callback = Block(loaded, None, objc_id, objc_id)
    if identifier == 'public.file-url' and provider.canLoadObjectOfClass(NSURL):
        progress = provider.loadObjectOfClass(NSURL, completionHandler=callback)
    elif identifier == 'public.file-url':
        # Loading this representation as a file produces a serialized URL,
        # so ask for the URL object before opening the represented file.
        provider.loadItemForTypeIdentifier(identifier, options=None, completionHandler=callback)
        progress = None
    else:
        progress = provider.loadFileRepresentationForTypeIdentifier(identifier, completionHandler=callback)
    try:
        return await asyncio.wait_for(future, 60)
    finally:
        stopped.set()
        if future.cancelled() and progress is not None:
            progress.cancel()
