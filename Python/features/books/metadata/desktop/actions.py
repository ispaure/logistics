"""One browser verb dispatches to EPUB and ComicInfo editors by selected type."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.books.epub.file_type import EPUBFile


def edit_metadata(context):
    from features.books.desktop.controller import BooksController
    epubs = [item.path for item in context.selection if isinstance(item, EPUBFile)]
    comics = [item.path for item in context.selection if not isinstance(item, EPUBFile)]
    controller = context.controller
    results = []
    if epubs:
        if isinstance(controller, BooksController):
            books = controller
        else:
            books = getattr(controller, '_books_metadata_controller', None)
            if books is None:
                books = BooksController(context.host)
                controller._books_metadata_controller = books
                books.idle.connect(controller._notify_idle)
        results.extend(books.open(path, edit=True) for path in epubs)
    if comics:
        if not hasattr(controller, '_open_editor'):
            # Reuse the host's existing comic controller, including its password,
            # batch edit and lifetime handling; no second comic editor service.
            from feature_registry.application import registry
            controller = registry.get_feature_definition('comics').install_browser(context.browser, host=context.host).controller
        results.append(controller._open_editor(tuple(comics)))
    return results
