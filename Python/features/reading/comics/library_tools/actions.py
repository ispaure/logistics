"""
Actions for the Logistics Comics feature.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# ----------------------------------------------------------------------------------------------------------------------
# IMPORTS

import os
from pathlib import Path
from typing import List

import config

from commonUtils.filesystem import directories, files, links
from commonUtils.formats.zipType import ZIPFile
from commonUtils.runtime.diagnostics import Severity, log
from commonUtils.integrations.wrappers import cmdShellWrapper

from features.reading.comics.library_tools import detection
from commonUtils.runtime.operations import run_batch
from services.folders.managed_folders import LocalFolder


# ----------------------------------------------------------------------------------------------------------------------
# COMICRACK ACTIONS

def open_comic_rack(folder: LocalFolder) -> bool:
    """Configure and open ComicRack for a LocalFolder."""

    comic_rack_local = detection.get_comic_rack_local_path(folder)
    comic_rack_roaming = detection.get_comic_rack_roaming_path(folder)

    if comic_rack_local is None or comic_rack_roaming is None:
        return False

    cyo_appdata_local_dir_path = Path(os.environ['USERPROFILE'], 'AppData', 'Local', 'cYo')
    cyo_appdata_roaming_dir_path = Path(os.environ['USERPROFILE'], 'AppData', 'Roaming', 'cYo')

    links.update_symbolic_link(comic_rack_local, cyo_appdata_local_dir_path)
    links.update_symbolic_link(comic_rack_roaming, cyo_appdata_roaming_dir_path)

    exec_path = Path(config.LogisticsConfig().path_logistics_software_win, 'ComicRack', 'ComicRack.exe')
    cmdShellWrapper.exec_cmd(f'start "" "{exec_path}"', wait_for_output=False)

    return True


# ----------------------------------------------------------------------------------------------------------------------
# YACREADER ACTIONS

def open_yac_reader_library(folder: LocalFolder) -> bool:
    """Configure and open YACReaderLibrary for a LocalFolder."""

    yac_reader_library_ini = detection.get_yac_reader_library_ini_path(folder)

    if yac_reader_library_ini is None:
        return False

    install_path = Path('/Applications', 'YACReader.app')
    if not install_path.exists():
        zip_path = Path(config.LogisticsConfig().path_logistics_software_mac, 'YACReader.app.zip')
        if not ZIPFile(zip_path).extract(install_path):
            return False

    install_path = Path('/Applications', 'YACReaderLibrary.app')
    if not install_path.exists():
        zip_path = Path(config.LogisticsConfig().path_logistics_software_mac, 'YACReaderLibrary.app.zip')
        if not ZIPFile(zip_path).extract(install_path):
            return False

    yac_prefs_dir_path = detection.get_yac_reader_library_prefs_path()

    if yac_prefs_dir_path is None:
        log(
            Severity.CRITICAL,
            'open_yac_reader_library',
            'YACReaderLibrary preferences directory is not configured for this platform'
        )
        return False

    yac_prefs_dir = directories.Directory(yac_prefs_dir_path)
    yac_prefs_dir.make_dir()

    try:
        files.File(yac_reader_library_ini).copy_file(Path(yac_prefs_dir_path, 'YACReaderLibrary.ini'))
    except OSError as error:
        log(Severity.ERROR, 'open_yac_reader_library', f'Could not copy preferences: {error}')  # log-privacy: reader preferences, not content
        return False

    exec_path = Path('/Applications', 'YACReaderLibrary.app', 'Contents', 'MacOS', 'YACReaderLibrary')
    cmdShellWrapper.exec_cmd(str(exec_path), wait_for_output=False)

    return True


# ----------------------------------------------------------------------------------------------------------------------
# CBZ ACTIONS

def move_cbz_to_individual_folders(target_dir, *, progress=lambda done, total, message: None,
                                   cancelled=lambda: False, report=False):
    """
    Put each top-level CBZ file in a folder with the same name as the CBZ.

    Useful for one-shots in Komga.
    """

    tool_name = 'Move CBZ to Individual Folders'
    log(
        Severity.INFO,
        tool_name,
        'Starting the batch creation of individual folders and moving each .CBZ file into its new folder.'
    )

    batch_target_folder = directories.Directory(Path(target_dir))
    log(Severity.INFO, tool_name, f'Target Folder: "{batch_target_folder.path}"')

    file_lst: List[files.File] = batch_target_folder.list_files(
        recursive=False,
        filter_extension='cbz'
    )

    def move(path):
        file = files.File(path)
        dir_path = file.path.parent / file.name_without_ext
        new_path = dir_path / file.file_name
        if new_path.exists() or new_path.is_symlink():
            raise FileExistsError(f'Destination already exists: {new_path}. Original kept.')
        dir_path.mkdir(parents=True, exist_ok=True)
        file.copy_file(new_path)
        if not file.delete_file():
            raise OSError(f'Copied {file.path}, but failed to delete the original.')
        return True

    result = run_batch([file.path for file in file_lst], move, progress=progress,
                       cancelled=cancelled, stop_on_error=True)
    for path, message in result.failed.items():
        log(Severity.ERROR, tool_name, f'{path}: {message}')
    return result if report else bool(result)
