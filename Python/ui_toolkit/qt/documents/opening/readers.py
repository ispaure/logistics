"""Shared Local/LocalCrypt picker and provider-owned reader presentation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import nullcontext
from pathlib import Path
from ui_toolkit.qt.prompts import show_error
from commonUtils.ui.resources.picker import ResourceTaskDialog
from ui_toolkit.qt.documents.opening.editors import choose_editor_resource, retain


def choose_reader_document(parent, kind, *, current=None, open_local=None):
    source = getattr(current, 'source', None)
    if current is not None and source is None:
        from commonUtils.runtime.resources.local import LocalFiles
        source = LocalFiles(Path(current.path).anchor)
    directory = source.relative(current.path.parent) if current is not None else None
    choice = choose_editor_resource(parent, 'open', source, directory=directory,
        extensions=('.pdf',) if kind == 'pdf' else ('.epub',) if kind == 'epub' else ('.cbz',))
    if choice is None:
        return None
    if not getattr(choice.provider, 'private', False):
        path = choice.provider.root / choice.path
        choice.close()
        if open_local is not None:
            return open_local(path)
        if kind == 'pdf':
            from features.reading.pdf.reader.desktop.window import open_pdf
            return open_pdf(path)
        if kind == 'epub':
            from features.reading.desktop.books_controller import BooksController
            owner = getattr(parent, 'document_service_owner', parent)
            controller = getattr(owner, '_books_controller', None)
            if controller is None:
                controller = owner._books_controller = BooksController(owner)
            return controller.open(path)
        from features.reading.comics.reader.desktop.opening import open_reader
        return open_reader(path)
    return open_reader_choice(choice, parent, kind)


def open_reader_choice(choice, parent, kind, *, password=None):
    """Retain the selected provider until loading or the resulting reader retires."""
    path = choice.provider.root / choice.path
    from commonUtils.ui.document_host import document_creation_scope
    origin = document_creation_scope(parent)
    host = getattr(parent, 'document_service_owner', None)
    dialog = ResourceTaskDialog(host.window() if host is not None else parent, 'Opening private document')
    operation = dialog.operation
    opened = []
    def read(report, cancelled):
        scope = getattr(choice.provider, 'operation', None)
        with scope(cancelled) if scope else nullcontext():
            if kind == 'pdf':
                from services.documents.pdf.document import read_pdf
                from commonUtils.runtime.operations import check_cancelled
                from commonUtils.runtime.streams.progress import reading_stream
                from services.operation_status import OperationStatus

                def reading(done, total):
                    check_cancelled(cancelled)
                    status = OperationStatus.reading(done, total)
                    report(done or 0, total if status.measured else 0, status.reading_label)

                with choice.provider.open(path) as stream, reading_stream(
                        stream, total=getattr(stream, 'size', None), progress=reading) as measured:
                    return read_pdf(measured)
            if kind == 'epub':
                from features.reading.epub.package import EPUBBook
                return EPUBBook(path, source=choice.provider, password=password)
            from features.reading.comics.metadata.comic_document import ComicDocument
            from features.reading.comics.reader.pages import ComicPages
            return ComicPages(path, ComicDocument(path, source=choice.provider, password=password))
    def done(document, error):
        with origin as available:
            finish(document, error, available)

    def finish(document, error, available):
        transferred = False
        window = None
        try:
            owner = getattr(parent, 'document_service_owner', None)
            if available is False or operation.cancelled.is_set() or getattr(owner, 'closing', False):
                return
            if error:
                from services.documents.zip_passwords import is_password_error
                if is_password_error(error):
                    from ui_toolkit.qt.documents.archive_password import ask_password
                    retry = ask_password(path, error, dialog, source=choice.provider)
                    if retry is not None:
                        window = open_reader_choice(choice, parent, kind, password=retry)
                        if window is not None:
                            opened.append(window)
                        transferred = True
                else:
                    if getattr(choice.provider, 'remote_storage', False):
                        from features.rclone.remote.policy import LOCAL_COPY_MESSAGE
                        error = error + '\n\n' + LOCAL_COPY_MESSAGE
                    show_error(dialog, 'Open', error)
                return
            def bind_choice(reader):
                nonlocal transferred
                from ui_toolkit.qt.documents.protection.private_views import protect_private_view
                reader.destroyed.connect(lambda: choice.close())
                transferred = True
                protect_private_view(reader, choice.provider)

            if kind == 'comic':
                from features.reading.comics.reader.desktop.opening import open_reader
                window = open_reader(document, prepare_window=bind_choice)
            else:
                if kind == 'pdf':
                    from features.reading.pdf.reader.desktop.window import PDFWindow
                    window = PDFWindow(str(path), document, annotation_provider=choice.provider, annotation_path=choice.path)
                else:
                    from features.reading.epub.reader.desktop.reader import BookWindow
                    window = BookWindow(document)
                bind_choice(window)
                window = retain(window)
            if window is not None:
                opened.append(window)
        except Exception as error:
            if window is not None:
                window.close()
            show_error(dialog, 'Open', str(error))
        finally:
            if not transferred:
                choice.close()
            dialog.accept()
            dialog.deleteLater()
            from shiboken6 import isValid
            if parent is not None and isValid(parent):
                if getattr(parent, 'closing', False) or getattr(owner, 'closing', False):
                    from commonUtils.ui.document_host import close_document
                    close_document(parent)
                elif hasattr(parent, 'idle'):
                    parent.idle.emit()
    operation.completed.connect(done)
    operation.start(read, message='Opening private document…')
    dialog.exec()
    return opened[0] if opened else None
