"""Desktop notebook host selection; the notebook editor receives only storage."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from services.documents.storage import DocumentResource
from commonUtils.ui.resources.picker import ResourceTaskDialog
from ui_toolkit.qt.prompts import show_error


def open_notebook_choice(choice, parent=None, *, create=False):
    from features.notebooks.documents.notebook import Notebook, DESKTOP_MAX_ARCHIVE
    from features.notebooks.remarkable.export import save_rmdoc
    from features.notebooks.documents.desktop.storage import open_file_notebook
    from features.notebooks.desktop.workspace import open_workspace
    created_book = None
    if create:
        from features.notebooks.creation.desktop.setup import choose_new_notebook
        created_book = choose_new_notebook(parent, name=Path(choice.path).stem, fixed_name=True)
        if created_book is None:
            choice.close()
            return None
    dialog = ResourceTaskDialog(parent, 'Creating notebook' if create else 'Opening notebook')
    opened = []
    def work(report, cancelled):
        resource = DocumentResource(choice.provider, choice.path, max_bytes=DESKTOP_MAX_ARCHIVE)
        try:
            if create:
                DocumentResource.publish(choice.provider, choice.path, save_rmdoc(created_book, cancelled=cancelled),
                    max_bytes=DESKTOP_MAX_ARCHIVE, validate=lambda data: Notebook.read(data, max_bytes=DESKTOP_MAX_ARCHIVE), cancelled=cancelled)
        except Exception:
            resource.close()
            raise
        return open_file_notebook(resource, cancelled=cancelled)
    def completed(document, error):
        try:
            if error:
                show_error(parent, 'Notebook', error)
            elif dialog.operation.cancelled.is_set():
                document.close()
            else:
                window = open_workspace(parent, document=document)
                opened.append(window)
        except Exception as failure:
            if document is not None:
                document.close()
            show_error(parent, 'Notebook', str(failure))
        finally:
            choice.close()
            dialog.accept()
            dialog.deleteLater()
    dialog.operation.completed.connect(completed)
    dialog.operation.start(work, message='Preparing notebook…')
    dialog.exec()
    return opened[0] if opened else None


def new_notebook_document(parent=None):
    from features.notebooks.documents.storage import NotebookDocument
    from features.notebooks.desktop.workspace import open_workspace
    from features.notebooks.creation.desktop.setup import choose_new_notebook
    book = choose_new_notebook(parent)
    if book is None:
        return None
    return open_workspace(parent, document=NotebookDocument(book))


def choose_notebook_document(parent=None):
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
    choice = choose_editor_resource(parent, 'open', extensions=('.rmdoc',))
    if choice is not None:
        return open_notebook_choice(choice, parent)
