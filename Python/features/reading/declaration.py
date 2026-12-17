"""What the Reading feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

from commonUtils.filesystem.directories import Directory
from commonUtils.runtime.platform import OS, get_os
from commonUtils.ui.features import BrowserExtension, FileActivation, FileType, SelectionAction
from feature_registry.contributions import (DocumentLauncherContribution, Feature, FolderFeatureContribution,
                                            SettingsContribution, UIAction, WorkflowContribution)
from services.folders.managed_folders import FolderEntry


LABEL = 'Reading'
# Deferred class references keep discovery independent of Images/UI imports.
EPUB = 'features.reading.epub.file_type:EPUBFile'
COMIC = 'features.reading.comics.archive.cbz:CBZFile'
PDF = 'features.reading.pdf.reader.file_type:PDFFile'


# Settings

def create_settings(parent=None):
    from .desktop.settings_page import reader_defaults_note
    return reader_defaults_note(parent)


# File browser

def create_controller(host):
    from .desktop.browser_controller import ReadingBrowserController
    return ReadingBrowserController(host)


def single(context):
    return len(context.selection) == 1


def read_book(context):
    from .desktop.books_controller import books_controller
    return books_controller(context).open(context.path)


def read_comic(context):
    return context.controller._read(context.path)


def read_pdf(context):
    from .pdf.reader.desktop.window import open_pdf
    return open_pdf(context.path)


def edit_metadata(context):
    from .library.metadata_editor.desktop.actions import edit_metadata
    return edit_metadata(context)


def comic_compression_available(context=None):
    from commonUtils.formats.image_conversion import webp_available
    from feature_registry.application import registry
    return registry.is_feature_enabled('images') and webp_available()


def compress_comics(context):
    if comic_compression_available():
        return context.controller._compress(context.paths)


def can_encrypt(context):
    from services.documents.zip_passwords import has_password_configuration
    return all(has_password_configuration(path) for path in context.paths)


def encrypt_comics(context):
    from .comics.archive.desktop.encryption import EncryptComicsDialog
    dialog = EncryptComicsDialog(context.paths, parent=context.host or context.browser)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()
        context.browser.refresh()


# Comic library folders (Workspaces)

def _is_comic_library(entry: FolderEntry) -> bool:
    from .comics.library_tools import detection
    from .config.comic_library_folders import has_library_configuration
    if entry.local is None:
        return False
    return (has_library_configuration(entry.local.path)
            or detection.has_comic_rack(entry.local)
            or detection.has_yac_reader_library(entry.local))


def _comic_library_actions(entry: FolderEntry) -> list[UIAction]:
    from .comics.library_tools import actions, detection
    if entry.local is None:
        return []
    folder = entry.local
    folder_path = folder.path
    ui_actions = [UIAction(name='Open Comics Library', workflow_id='comics_library', workflow_data=folder_path,
                           description='Browse folders and edit CBZ ComicInfo metadata.')]
    if get_os() == OS.WIN and detection.has_comic_rack(folder):
        ui_actions.append(UIAction(
            name='Open ComicRack', callback=lambda folder=folder: actions.open_comic_rack(folder),
            description='Open ComicRack using this folder’s configured ComicRack links.'))
    if detection.has_yac_reader_library(folder):
        ui_actions.append(UIAction(
            name='Open YACReaderLibrary', callback=lambda folder=folder: actions.open_yac_reader_library(folder),
            description='Open YACReaderLibrary using this folder’s configured YACReaderLibrary INI.'))
    ui_actions.extend([
        UIAction(name='Convert CBR to CBZ…', workflow_id='debug_comics_convert_cbr',
                 description='Open the batch conversion dialog.'),
        UIAction(name='Set ComicInfo Author…', workflow_id='debug_comics_author',
                 description='Open the author replacement dialog.'),
        UIAction(name='Set ComicInfo Series…', workflow_id='debug_comics_series',
                 description='Open the series replacement dialog.'),
        UIAction(name='Move CBZ into Individual Folders…', workflow_id='debug_comics_individual_folders',
                 description='Open the CBZ organization dialog.'),
    ])
    if comic_compression_available():
        ui_actions.append(UIAction(name='Compress CBZ…', workflow_id='debug_comics_compress_cbz',
                                   workflow_data=folder_path,
                                   description='Open the CBZ compression dialog with this folder pre-selected.'))
    return ui_actions


def _open_dialog(dialog_name: str, data=None, parent=None):
    from .comics.desktop import dialogs
    dialog = getattr(dialogs, dialog_name)(initial_path=data, parent=parent)
    return dialog.exec()


def _open_convert_cbr(data=None, parent=None):
    return _open_dialog('ConvertCbrDialog', data, parent)


def _open_author(data=None, parent=None):
    return _open_dialog('ComicAuthorDialog', data, parent)


def _open_series(data=None, parent=None):
    return _open_dialog('ComicSeriesDialog', data, parent)


def _open_individual_folders(data=None, parent=None):
    return _open_dialog('CbzIndividualFoldersDialog', data, parent)


def _open_compress_cbz(data=None, parent=None):
    if comic_compression_available():
        return _open_dialog('CompressCbzDialog', data, parent)


_library_windows = []


def _open_comic_library(data=None, parent=None):
    from .comics.desktop.library import ComicLibraryWindow
    window = ComicLibraryWindow(data, parent)
    # Keep a Python reference for the lifetime of this independent window.
    _library_windows.append(window)
    window.destroyed.connect(lambda: _library_windows.remove(window))
    window.show()
    return window


# Documents

def launch_epub(parent):
    from ui_toolkit.qt.documents.opening.readers import choose_reader_document
    return choose_reader_document(parent, 'epub')


def launch_comic(parent):
    from ui_toolkit.qt.documents.opening.readers import choose_reader_document
    return choose_reader_document(parent, 'comic')


def launch_pdf(parent):
    from ui_toolkit.qt.documents.opening.readers import choose_reader_document
    return choose_reader_document(parent, 'pdf')


def initialize():
    """Lend the PDF reader to other features' previews through the shared document layer."""
    from .pdf.embedding import install
    install()


def declare() -> Feature:
    from .comics.archive.browser_support import folder_fields
    return Feature(
        id='reading', label=LABEL, optional_requires=('images',), initialize=initialize,
        document_launchers=[
            DocumentLauncherContribution('epub', 'EPUB Reader', launch_epub, 'epub', 30,
                                         description='Read EPUB books and resume your progress.'),
            DocumentLauncherContribution('comic', 'Comic Reader', launch_comic, 'comic', 40,
                                         description='Read comics and image archives.'),
            DocumentLauncherContribution('pdf', 'PDF Reader', launch_pdf, 'book', 45,
                                         description='Read PDF documents, jump to pages, and swipe vertically.'),
        ],
        file_types=(FileType(EPUB, extensions='epub'), FileType(COMIC, extensions=('cbz',)),
                    FileType(PDF, extensions=('pdf',))),
        browser=BrowserExtension(
            actions=(SelectionAction('read', 'Open in EPUB Reader', EPUB, read_book, is_available=single,
                                     category='open', order=5),
                     SelectionAction('metadata', 'Edit Metadata…', (EPUB, COMIC, Directory), edit_metadata, order=10),
                     SelectionAction('compress', 'Compress Comics…', (COMIC, Directory), compress_comics, order=20),
                     SelectionAction('encrypt', 'Encrypt Unencrypted Comics…', (COMIC, Directory), encrypt_comics,
                                     is_available=can_encrypt, order=30)),
            activation=(FileActivation(EPUB, read_book), FileActivation(COMIC, read_comic),
                        FileActivation(PDF, read_pdf)),
            folder_fields=folder_fields, create_controller=create_controller),
        folder_features=[FolderFeatureContribution(name='Comics', is_available=_is_comic_library,
                                                   get_actions=_comic_library_actions, order=20)],
        workflows=[
            WorkflowContribution('comics_library', _open_comic_library),
            WorkflowContribution('debug_comics_convert_cbr', _open_convert_cbr),
            WorkflowContribution('debug_comics_author', _open_author),
            WorkflowContribution('debug_comics_series', _open_series),
            WorkflowContribution('debug_comics_individual_folders', _open_individual_folders),
            WorkflowContribution('debug_comics_compress_cbz', _open_compress_cbz),
        ],
        settings=[SettingsContribution('Reader defaults', 'books_reader', create_settings,
                                       config_files=(Path(__file__).with_name('config') / 'config.ini',))])
