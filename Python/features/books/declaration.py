"""What the Books feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui.features import BrowserExtension, FileActivation, FileType, SelectionAction
from feature_registry.contributions import Feature, SettingsContribution, DocumentLauncherContribution


def create_settings(parent=None):
    from commonUtils.ui import pyside as qt
    label = qt.QLabel('Reader settings apply to every book. Markdown and EPUB share the Reading font in Appearance & shared controls. Reading positions and bookmarks remain per book.', parent)
    label.setWordWrap(True)
    return label


def create_controller(binding):
    from features.books.desktop.controller import BooksController
    return BooksController(binding)


def read(context):
    return context.controller.open(context.path)


def edit(context):
    from features.books.metadata.desktop.actions import edit_metadata
    return edit_metadata(context)


def single(context):
    return len(context.selection) == 1


def declare():
    kind = 'features.books.epub.file_type:EPUBFile'
    return Feature(id='books', label='Books & Comics',
                   document_launchers=[DocumentLauncherContribution('epub', 'EPUB Reader', launch, 'epub', 30, description='Read EPUB books and resume your progress.')], file_types=(FileType(kind, extensions='epub'),),
                   browser=BrowserExtension(
                       actions=(SelectionAction('read', 'Open in EPUB Reader', kind, read, is_available=single, category='open', order=5),
                                SelectionAction('metadata', 'Edit Metadata…',
                                    (kind, 'features.comics.archive.cbz:CBZFile', 'commonUtils.filesystem.directories:Directory'),
                                    edit, order=10, shared_key='books.edit_metadata')),
                       activation=(FileActivation(kind, read),), create_controller=create_controller),
                   settings=[SettingsContribution('Reader defaults', 'books_reader', create_settings,
                                                  config_files=(Path(__file__).with_name('config') / 'config.ini',))])


def launch(parent):
    from ui_toolkit.qt.documents.opening.readers import choose_reader_document
    return choose_reader_document(parent, 'epub')
