"""Native system file drags shared by the Files panel and the open document."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
from pathlib import Path, PurePosixPath

from commonUtils.runtime.operations import OperationCancelled, check_cancelled, drain_worker
from services.documents.dropped_files import PastedFile, PASTE_LIMIT
from services.documents.storage import read_local_bytes
from ...files.drops import REFUSED_TITLE, local_link
from .drag import library_drag_source

_ios_delegate = None


class NativeFileDrop:
    """Keep one receiver per visible surface. Capture its target before reading files."""
    library_drags = False

    def __init__(self, owner):
        self.owner = owner
        self.binding = self.view = self.task = None

    def bind(self, view):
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
        return self.owner.valid() and (self.task is None or self.task.done())

    def can_report_error(self, target):
        return self.current(target)

    def start(self, read, x, y, *, release=None):
        try:
            target = self.target(x, y) if self.accepts() else None
            if target is None:
                return False

            async def deliver():
                try:
                    items = await read(target)
                    if self.current(target):
                        return await self.deliver(target, items, x, y)
                except OperationCancelled:
                    pass
                except (OSError, RuntimeError, ValueError) as error:
                    if self.can_report_error(target):
                        await self.owner.host.show_error(REFUSED_TITLE, str(error))
                return False

            self.task = self.owner.host.loop.create_task(deliver())
            if release is not None:
                # A cancelled task may never enter its coroutine.
                self.task.add_done_callback(lambda done, callback=release: callback())
                release = None
            return True
        finally:
            if release is not None:
                release()


class FilesDrop(NativeFileDrop):
    """Import into the folder under the pointer without opening or changing a note."""

    def accepts(self):
        owner = self.owner
        return (super().accepts() and not owner.file_command_busy and owner.panel_tab == 'Files'
                and owner.library.supports('create') and owner.library.supports('rename'))

    def target(self, x, y):
        rows = self.owner.rows
        if getattr(rows, 'native_list', None) is self.view and self.view is not None:
            folder = rows.drop_folder(x, y)
            if folder is not None:
                return self.owner.library, folder
        return None

    def current(self, target):
        library, _ = target
        owner = self.owner
        return (owner.valid() and owner.library is library and owner.panel_tab == 'Files'
                and library.supports('create') and library.supports('rename'))

    async def deliver(self, target, items, x, y):
        from ...files.attachments import save_in_folder
        from services.documents.storage import DocumentResource
        owner = self.owner
        library, folder = target
        if owner.file_command_busy or not self.current(target):
            return False

        def cancelled():
            return not self.current(target)

        def save(item):
            if isinstance(item, PastedFile):
                name, data = item.name, item.data
            else:
                path, directory = item
                if directory:
                    raise ValueError('Drop individual files into this folder.')
                if path.rpartition('/')[0] == folder:
                    return path
                name = PurePosixPath(path).name
                with DocumentResource(library.provider, path, max_bytes=PASTE_LIMIT, independent=False) as resource:
                    data = resource.read(cancelled=cancelled)
            return save_in_folder(library, folder, name, data, cancelled=cancelled)

        owner.file_command_busy = True
        saved = []
        try:
            for item in items:
                saved.append(await asyncio.to_thread(save, item))
        finally:
            owner.file_command_busy = False
            if saved and self.current(target):
                owner.expanded.add(folder)
                await owner.load_folder(folder)
                if self.current(target):
                    owner.refresh_library_indexes()
        return bool(saved)


def _bind(view, drop):
    """Make ``view`` a drop target for ``drop``; returns a function that undoes it."""
    # A recycled list (and some editors) supplies a custom implementation.
    # The widget factory still identifies the active platform.
    factory = getattr(view, 'factory', None)
    backend = getattr(factory, 'DetailedList', type(view._impl)).__module__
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
            token = str(description.getLabel())
            local = library_drag_source(token) is not None
            if local and not drop.library_drags:
                return False  # Local moves belong to the list's existing row handlers.
            if action != DragEvent.ACTION_DROP:
                return True
            x, y = float(event.getX()), float(event.getY())
            if drop.library_drags:
                x, y = x / density, y / density
            if local:
                return drop.drop(x, y, token)
            clip = event.getClipData()
            if clip is None:
                return False
            uris = [clip.getItemAt(index).getUri() for index in range(clip.getItemCount())]
            uris = [uri for uri in uris if uri is not None and str(uri.getScheme()) == 'content']
            if not uris:
                return False
            activity = view._impl._native_activity
            adapter = AndroidDocuments(activity.getContentResolver())
            permission = activity.requestDragAndDropPermissions(event)
            release = permission.release if permission is not None else None

            async def read(target):
                worker = asyncio.create_task(asyncio.to_thread(
                    _read_android, adapter, uris, cancelled=lambda: not drop.current(target)))
                try:
                    return await asyncio.shield(worker)
                except asyncio.CancelledError:
                    # The resolver stream must close before its drag permission is released.
                    await drain_worker(worker)
                    raise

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
        class LogisticsNotesFileDrop(ObjCClass('NSObject'), protocols=(ObjCProtocol('UIDropInteractionDelegate'),)):
            @objc_method
            def dropInteraction_canHandleSession_(self, interaction, session) -> bool:
                if self.drop is None or not self.drop.accepts():
                    return False
                if _ios_source(session) is not None:
                    return self.drop.library_drags
                return any(_ios_file_type(item.itemProvider) for item in session.items)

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
                        if self.drop.library_drags:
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
        _ios_delegate = LogisticsNotesFileDrop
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
