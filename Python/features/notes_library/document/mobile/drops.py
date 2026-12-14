"""Mobile: a file dragged from Files and dropped on the open document.

Long-pressing a file in Files starts a drag (``file_commands/mobile/drag.py:LibraryDrag``).
While it lasts, the view the open document draws in is a drop target too.
The rules are the desktop ones (``features.notes_library.files.drops``):

1. ``usable_files``: refused files are reported with the host's OK dialog;
2. ``prepare_drop`` runs off the main thread;
3. ``place`` puts the result where the file was dropped: a link in a note
   (the reading view switches to editing first), a file card on a board, a
   picture on a notebook page.

Drops come from this library's own Files, so nothing is copied in.
"""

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

from ...files.drops import REFUSED_TITLE, drop_target, link_label, prepare_drop, usable_files

_ios_delegate = None


@dataclass(frozen=True)
class OpenDocument:
    """The open document a drop goes to, and the view it draws in."""
    target: str      # a drops.drop_target kind
    path: str
    view: object
    editor: object   # None while a note is shown in the reading view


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
    """Makes the open document a drop target for one Files drag at a time."""

    def __init__(self, owner, drag):
        self.owner, self.drag = owner, drag
        self.binding = None
        self.task = None

    # -- drag lifetime (called by LibraryDrag) ------------------------------

    def attach(self):
        self.detach()
        document = open_document(self.owner)
        if document is not None and getattr(document.view, '_impl', None) is not None:
            self.binding = _bind(document.view, self)

    def detach(self):
        binding, self.binding = self.binding, None
        if binding is not None:
            binding()

    def dispose(self):
        self.detach()
        if self.task is not None and not self.task.done():
            self.task.cancel()

    # -- native callbacks: positions are page CSS pixels in the document view --

    def accepts(self):
        return self.drag.source is not None and self.owner.valid() and open_document(self.owner) is not None

    def drop(self, x, y):
        source = self.drag.source
        if source is None or not self.accepts():
            return False
        self.task = self.owner.host.loop.create_task(self.run(source, x, y))
        return True

    # -- the flow -----------------------------------------------------------

    async def run(self, source, x, y):
        owner = self.owner
        document = open_document(owner)
        if document is None:
            return False
        library = owner.library
        try:
            directory = (await asyncio.to_thread(library.entry, source))['directory']
            paths, refused = usable_files(document.target, [(source, directory)])
            if refused:
                await owner.host.show_error(REFUSED_TITLE, '\n\n'.join(refused))
            if not paths:
                return False
            prepared = await asyncio.to_thread(prepare_drop, library, document.target, document.path, paths)
            if open_document(owner) != document:
                return False
            return await self.place(document, prepared.content, x, y)
        except (OSError, ValueError) as error:
            if owner.valid():
                await owner.host.show_error(REFUSED_TITLE, str(error))
            return False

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
    native = view._impl.native
    density = float(native.getResources().getDisplayMetrics().density) or 1.0

    class Drop(dynamic_proxy(View.OnDragListener)):
        def onDrag(self, target, event):
            action = event.getAction()
            if action == DragEvent.ACTION_DRAG_ENDED:
                return True
            description = event.getClipDescription()
            if description is None or str(description.getLabel()) != drop.drag.token:
                return False
            if action == DragEvent.ACTION_DROP:
                return drop.drop(float(event.getX()) / density, float(event.getY()) / density)
            return drop.accepts()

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
                return self.drop is not None and session.localDragSession is not None and self.drop.accepts()

            @objc_method
            def dropInteraction_sessionDidUpdate_(self, interaction, session) -> objc_id:
                allowed = self.drop is not None and self.drop.accepts()
                return ObjCClass('UIDropProposal').alloc().initWithDropOperation(2 if allowed else 1)

            @objc_method
            def dropInteraction_performDrop_(self, interaction, session) -> None:
                if self.drop is not None:
                    point = session.locationInView(interaction.view)
                    self.drop.drop(float(point.x), float(point.y))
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
