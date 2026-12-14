"""What the Comics feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.runtime.platform import OS, get_os

from features.comics.library_tools import actions, detection
from features.comics.config.library_folders import has_library_configuration
from commonUtils.filesystem.directories import Directory
from commonUtils.ui.features import FileType, BrowserExtension, SelectionAction, FileActivation
from feature_registry.contributions import DocumentLauncherContribution, Feature, FolderFeatureContribution, UIAction, WorkflowContribution
from services.folders.managed_folders import FolderEntry


def _is_available(entry: FolderEntry) -> bool:
    if entry.local is None:
        return False

    return (
        has_library_configuration(entry.local.path)
        or detection.has_comic_rack(entry.local)
        or detection.has_yac_reader_library(entry.local)
    )


def _get_actions(entry: FolderEntry) -> list[UIAction]:
    if entry.local is None:
        return []

    folder = entry.local
    folder_path = folder.path

    ui_actions = [UIAction(
        name='Open Comics Library...',
        workflow_id='comics_library',
        workflow_data=folder_path,
        description='Browse folders and edit CBZ ComicInfo metadata.'
    )]

    if get_os() == OS.WIN and detection.has_comic_rack(folder):
        ui_actions.append(
            UIAction(
                name='Open ComicRack',
                callback=lambda folder=folder: actions.open_comic_rack(folder),
                description='Open ComicRack using this folder’s configured ComicRack links.'
            )
        )

    if detection.has_yac_reader_library(folder):
        ui_actions.append(
            UIAction(
                name='Open YACReaderLibrary',
                callback=lambda folder=folder: actions.open_yac_reader_library(folder),
                description='Open YACReaderLibrary using this folder’s configured YACReaderLibrary INI.'
            )
        )

    ui_actions.extend([
        UIAction(
            name='Convert CBR to CBZ...',
            workflow_id='debug_comics_convert_cbr',
            description='Open the batch conversion dialog.'
        ),
        UIAction(
            name='Set ComicInfo Author...',
            workflow_id='debug_comics_author',
            description='Open the author replacement dialog.'
        ),
        UIAction(
            name='Set ComicInfo Series...',
            workflow_id='debug_comics_series',
            description='Open the series replacement dialog.'
        ),
        UIAction(
            name='Move CBZ into Individual Folders...',
            workflow_id='debug_comics_individual_folders',
            description='Open the CBZ organization dialog.'
        ),
        UIAction(
            name='Compress CBZ...',
            workflow_id='debug_comics_compress_cbz',
            workflow_data=folder_path,
            description='Open the CBZ compression dialog with this folder pre-selected.'
        ),
    ])

    return ui_actions

def _open_dialog(dialog_name: str, data=None, parent=None):
    from features.comics.desktop import dialogs

    dialog_type = getattr(dialogs, dialog_name)
    dialog = dialog_type(initial_path=data, parent=parent)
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
    return _open_dialog('CompressCbzDialog', data, parent)


def _open_library(data=None, parent=None):
    from features.comics.desktop.library import ComicLibraryWindow
    window = ComicLibraryWindow(data, parent)
    # Keep a Python reference for the lifetime of this independent window.
    _library_windows.append(window)
    window.destroyed.connect(lambda: _library_windows.remove(window))
    window.show()
    return window


_library_windows = []


def _create_browser_controller(host):
    from features.comics.desktop.browser_extension import ComicBrowserExtension
    return ComicBrowserExtension(host)


def _edit_metadata(context):
    return context.controller._open_editor(context.paths)


def _compress(context):
    return context.controller._compress(context.paths)


def _can_encrypt(context):
    from services.documents.zip_passwords import has_password_configuration
    return all(has_password_configuration(path) for path in context.paths)


def _encrypt(context):
    from features.comics.archive.desktop.encryption import EncryptComicsDialog
    dialog = EncryptComicsDialog(context.paths, parent=context.host or context.browser)
    try:
        return dialog.exec()
    finally:
        dialog.deleteLater()
        context.browser.refresh()


def _read(context):
    return context.controller._read(context.path)


def declare() -> Feature:
    # Deferred class references keep discovery independent of Images/UI imports.
    comic_type = 'features.comics.archive.cbz:CBZFile'
    from features.comics.archive.browser_support import folder_fields
    return Feature(
        id='comics', label='Books & Comics', requires=('images',),
        document_launchers=[DocumentLauncherContribution('comic', 'Comic Reader', launch, 'comic', 40, description='Read comics and image archives.')],
        file_types=[FileType(comic_type, extensions=('cbz',))],
        browser=BrowserExtension(
            actions=[SelectionAction('edit_metadata', 'Edit Metadata…',
                         (comic_type, 'features.books.epub.file_type:EPUBFile', Directory),
                         _edit_shared_metadata, order=10, shared_key='books.edit_metadata'),
                     SelectionAction('compress', 'Compress Comics…', (comic_type, Directory), _compress, order=20),
                     SelectionAction('encrypt', 'Encrypt Unencrypted Comics…', (comic_type, Directory), _encrypt, is_available=_can_encrypt, order=30)],
            activation=[FileActivation(comic_type, _read)],
            folder_fields=folder_fields, create_controller=_create_browser_controller),
        folder_features=[
            FolderFeatureContribution(
                name='Comics',
                is_available=_is_available,
                get_actions=_get_actions,
                order=20
            )
        ],
        workflows=[
            WorkflowContribution('comics_library', _open_library),
            WorkflowContribution('debug_comics_convert_cbr', _open_convert_cbr),
            WorkflowContribution('debug_comics_author', _open_author),
            WorkflowContribution('debug_comics_series', _open_series),
            WorkflowContribution('debug_comics_individual_folders', _open_individual_folders),
            WorkflowContribution('debug_comics_compress_cbz', _open_compress_cbz),
        ]
    )


def _edit_shared_metadata(context):
    from features.books.metadata.desktop.actions import edit_metadata
    return edit_metadata(context)


def launch(parent):
    from ui_toolkit.qt.documents.opening.readers import choose_reader_document
    return choose_reader_document(parent, 'comic')
