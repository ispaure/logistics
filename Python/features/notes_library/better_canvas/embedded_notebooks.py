"""Notebooks stored inside a Better Canvas board, edited in the notebook editor.

The notebook editor gets a ``members.AttachmentResource`` for the board's
``assets/*.rmdoc`` member. Saving validates the notebook and rewrites only that
member of the package, whether or not the board is still open; open board
windows refresh the card. Nothing is written beside the board, and the notebook
never needs to be in the library to be edited.
"""


def open_embedded_notebook(resource, *, max_bytes):
    """Read the member into a notebook document that saves back into the board."""
    from features.notebooks.documents.notebook import Notebook
    from features.notebooks.documents.storage import NotebookDocument
    book = Notebook.read(resource.read(), max_bytes=max_bytes)
    return NotebookDocument(book, resource=resource)


def prepare_board_notebook(library, board, member, *, cancelled=lambda: False):
    """A notebook stored in a board, opened in a tab at ``Board.bettercanvas/<member>``.

    It saves into its own member of the board (``better_canvas/members.py``),
    and the breadcrumb shows the board as the notebook's folder.
    """
    from commonUtils.runtime.operations import check_cancelled
    from .members import AttachmentResource
    from ..core.breadcrumbs import breadcrumb_folders
    from ..core.preparation import PreparedDocument
    from features.notebooks.documents.notebook import DESKTOP_MAX_ARCHIVE
    board = library.contained(board)
    result = PreparedDocument(board + '/' + member, 'notebook')
    try:
        result.folder_pages = library.folder_pages(
            [{'path': folder, 'directory': True} for folder in breadcrumb_folders(library.root, board)],
            cancelled=cancelled)
        check_cancelled(cancelled)
        resource = AttachmentResource(library.provider, board, member, writable=library.writable)
        result.notebook = open_embedded_notebook(resource, max_bytes=DESKTOP_MAX_ARCHIVE)
        return result
    except BaseException:
        result.close()
        raise
