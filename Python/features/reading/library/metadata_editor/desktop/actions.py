"""One browser verb dispatches to EPUB and ComicInfo editors by selected type."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from features.reading.epub.file_type import EPUBFile


def edit_metadata(context):
    """Edit the metadata of the selected books, comics and comic folders."""
    from features.reading.desktop.books_controller import books_controller
    epubs = [item.path for item in context.selection if isinstance(item, EPUBFile)]
    comics = [item.path for item in context.selection if not isinstance(item, EPUBFile)]
    controller = context.controller
    results = []
    if epubs:
        books = books_controller(context)
        results.extend(books.open(path, edit=True) for path in epubs)
    if comics:
        if not hasattr(controller, '_open_editor'):
            # Reuse the host's existing reading controller, including its password,
            # batch edit and lifetime handling; no second comic editor service.
            from feature_registry.application import registry
            controller = registry.get_feature_definition('reading').install_browser(context.browser, host=context.host).controller
        results.append(controller._open_editor(tuple(comics)))
    return results
