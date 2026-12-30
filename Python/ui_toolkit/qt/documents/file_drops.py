"""Files dropped on open desktop documents: one app-wide filter, one flow.

How a drop travels
------------------

1. A library's Files tree adds its dragged paths to the drag
   (``add_library_paths``); the system file manager sends local file URLs;
   a picture copied from a web page has only image data. ``read_drop`` turns
   any of them into ``DroppedFiles`` (``services.documents.dropped_files``).
2. ``enable_file_drops()`` installs one application event filter. For each
   drag event it walks up from the widget under the pointer to the first
   object whose ``file_drop_surface(widget)`` returns a surface: that is the
   open document taking the drop. Nothing is installed per widget.
3. The surface decides while the drag moves (``accepts``). A drag it declines
   goes on to the widget's own handling, as if no filter existed.
4. On drop, after the drag has finished: ``usable`` splits the files into
   ones the document can use and refusals (shown with the shared OK dialog);
   ``anchor(widget, position)`` records where the drop landed;
   ``prepare(anchor, dropped, paths, cancelled)`` runs off the GUI thread
   (copies, lookups, reads); ``deliver(anchor, result)`` puts the result in
   place if the same document is still open there. A surface may also
   ``choose(anchor, dropped, paths)`` first, on the GUI thread, to ask where
   a copy goes.
5. Pastes take the same flow (``paste_files``): commonUtils' Markdown editors
   hand every paste to it first, and a surface that accepts the clipboard's
   files gets them at the text cursor (``position`` is None).

A surface implements those four methods plus ``widget``; see
``features.notes_library.document.desktop.drops`` for the Notes Library surfaces and
``ui_toolkit.qt.documents.markdown.drops`` for Markdown files outside a library.
"""

import json
from pathlib import Path

from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operation_progress import OperationProgress
from services.documents.dropped_files import PASTE_LIMIT, DroppedFiles, PastedFile  # noqa: F401 - shared names

LIBRARY_PATHS = 'application/x-logistics-library-paths'
REFUSED_TITLE = 'File Not Added'
_DRAG_EVENTS = {qt.QEvent.Type.DragEnter, qt.QEvent.Type.DragMove, qt.QEvent.Type.Drop}


def library_token(owner):
    """One token per library window, shared by its document tabs: drops from
    another window's tree are that library's files, not this one's."""
    window = getattr(owner, 'workspace', None) or owner
    token = getattr(window, '_library_drop_token', None)
    if token is None:
        from uuid import uuid4
        token = window._library_drop_token = uuid4().hex
    return token


def add_library_paths(mime, token, entries):
    """Add the ``(path, directory)`` entries a library tree is dragging."""
    payload = dict(library=token, entries=[[str(path), bool(directory)] for path, directory in entries])
    mime.setData(LIBRARY_PATHS, qt.QByteArray(json.dumps(payload).encode('utf-8')))
    return mime


def read_drop(mime, *, encode=True):
    """The files a drag or paste carries, or None for anything else (text, other apps' data).

    A picture with no file (copied from a web page or a screenshot tool)
    becomes a ``PastedFile``; one that comes with text (a copied spreadsheet
    range, a word processor selection) is left to the text it carries.
    ``encode=False`` skips converting the picture (its bytes are a placeholder), for
    checks that only ask whether a paste would be taken.
    """
    if mime is None:
        return None
    if mime.hasFormat(LIBRARY_PATHS):
        try:
            payload = json.loads(bytes(mime.data(LIBRARY_PATHS)).decode('utf-8'))
            entries = [(str(path), bool(directory)) for path, directory in payload['entries']]
            token = str(payload['library'])
        except (ValueError, KeyError, TypeError):
            return None
        return DroppedFiles.of(entries, token) if entries else None
    if mime.hasUrls():
        urls = mime.urls()
        if urls and all(url.isLocalFile() for url in urls):
            paths = [Path(url.toLocalFile()) for url in urls]
            return DroppedFiles.of([(path, path.is_dir()) for path in paths])
    if mime.hasImage() and not (mime.hasText() and mime.text().strip()):
        data = png_bytes(mime.imageData()) if encode else b'unread'
        if data:
            return DroppedFiles.of((), pasted=[PastedFile.picture(data)])
    return None


def png_bytes(image):
    """A clipboard picture as PNG bytes (empty when there is none or it is too large)."""
    image = qt.QImage(image) if image is not None else qt.QImage()
    if image.isNull():
        return b''
    buffer = qt.QBuffer()
    buffer.open(qt.QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, 'PNG')
    data = bytes(buffer.data())
    return data if len(data) <= PASTE_LIMIT else b''


def drop_surface(widget):
    """The open document under ``widget``: the nearest ancestor whose
    ``file_drop_surface(widget)`` offers a surface for it."""
    owner = widget
    while owner is not None:
        offer = getattr(owner, 'file_drop_surface', None)
        surface = offer(widget) if callable(offer) else None
        if surface is not None:
            return surface
        owner = owner.parentWidget()
    return None


def web_point(view, widget, position):
    """A position on a web view (or the widget it draws into) in page CSS pixels."""
    point = widget.mapTo(view, position.toPoint()) if widget is not view else position.toPoint()
    zoom = view.zoomFactor() or 1
    return point.x() / zoom, point.y() / zoom


def refuse_drop(text, title=REFUSED_TITLE):
    """Tell the user a drop was refused, with the shared OK dialog, after the drag ends."""
    def show():
        from commonUtils import ui
        ui.display_msg_box_ok(title, str(text))
    qt.QTimer.singleShot(0, show)


class _FileDrops(qt.QObject):
    """The application filter: routes drags to surfaces and runs each drop's flow."""

    def eventFilter(self, watched, event):
        if event.type() not in _DRAG_EVENTS or not isinstance(watched, qt.QWidget):
            return False
        surface = drop_surface(watched)
        if surface is None:
            return False
        dropped = read_drop(event.mimeData(), encode=event.type() == qt.QEvent.Type.Drop)
        if dropped is None or not surface.accepts(dropped):
            return False
        if not event.possibleActions() & qt.Qt.DropAction.CopyAction:
            event.ignore()
            return True
        event.setDropAction(qt.Qt.DropAction.CopyAction)
        event.accept()
        if event.type() == qt.QEvent.Type.Drop:
            position = qt.QPointF(event.position())
            # Dialogs and editor changes wait until the drag has finished.
            qt.QTimer.singleShot(0, surface.widget, lambda: run_drop(surface, dropped, watched, position))
        return True


def paste_files(widget, mime, check=False):
    """A paste into a text editor: the same flow as a drop, at the text cursor.

    commonUtils' Markdown editors ask this first (see ``enable_file_drops``);
    True means the open document took the files (or, with ``check``, would).
    """
    dropped = read_drop(mime, encode=not check)
    surface = drop_surface(widget) if dropped is not None else None
    if surface is None or not surface.accepts(dropped):
        return False
    if not check:
        run_drop(surface, dropped, widget, None)
    return True


def run_drop(surface, dropped, widget, position):
    """Step 4 of the module flow, for one drop on ``widget`` at ``position``
    (None for a paste)."""
    if not surface.accepts(dropped):
        return
    paths, refused = surface.usable(dropped)
    if refused:
        refuse_drop('\n\n'.join(refused))
    if not paths:
        return
    anchor = surface.anchor(widget, position)
    if anchor is None:
        return
    choose = getattr(surface, 'choose', None)
    if choose is not None:
        # Questions (where to save a copy) are asked here, on the GUI thread.
        paths = choose(anchor, dropped, paths)
        if not paths:
            return
    work = _work(surface)
    if work.busy:
        refuse_drop('The last dropped file is still being added. Drop again when it is done.')
        return

    def done(result, error):
        if error:
            refuse_drop(error)
            return
        recover = getattr(surface, 'recover', None)
        if recover is not None and result.interruption:
            decision = recover(anchor, result)
            if decision == 'retry':
                start(resume=result)
                return
            if decision != 'insert':
                return
        surface.deliver(anchor, result)

    def start(**options):
        work.done = done
        work.start(lambda report, cancelled: surface.prepare(anchor, dropped, paths, cancelled, **options),
                   show_progress=False)

    start()


def _work(surface):
    """One hidden background lane per surface; a drop waits for the one before."""
    work = getattr(surface, '_drop_work', None)
    if work is None:
        work = surface._drop_work = OperationProgress(surface.widget)
        work.hide()
        work.done = None

        def completed(result, error):
            done, work.done = work.done, None
            if done is not None:
                done(result, error)
        work.completed.connect(completed)
    return work


def enable_file_drops():
    """Install the drop filter and the paste handler once for this application (idempotent)."""
    app = qt.QApplication.instance()
    if app is not None and getattr(app, '_logistics_file_drops', None) is None:
        from commonUtils.ui.markdown.images import set_mime_handler
        app._logistics_file_drops = _FileDrops(app)
        app.installEventFilter(app._logistics_file_drops)
        set_mime_handler(paste_files)
