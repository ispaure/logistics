"""
CBR to CBZ conversion helpers for the Logistics Comics feature.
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

from pathlib import Path
from typing import List
from commonUtils.filesystem.storage import temporary_workspace

import config

from commonUtils.filesystem import directories, files
from commonUtils.runtime.diagnostics import Severity, log
from .transactions import replace_archive, archive_unchanged
from commonUtils.runtime.operations import run_batch


show_verbose = True


# ----------------------------------------------------------------------------------------------------------------------
# CONVERSION HELPERS

def get_temp_convert_path(convert_name) -> Path:
    """Return the temporary conversion directory used by a Comics conversion."""

    temp_convert_path = Path(config.LogisticsConfig().temp_path, convert_name)
    print('Convert path is: ' + str(temp_convert_path))
    return temp_convert_path


def _extract_rar(source: Path, destination: Path):
    """Extract a RAR with the optional patool package, which picks an installed extractor."""
    import patoolib
    return patoolib.extract_archive(str(source), outdir=str(destination))


def convert_cbr_to_cbz(target_file_path: Path) -> bool:
    """Delete a CBR only after its CBZ has been built and verified successfully."""
    source = Path(target_file_path)
    destination = source.with_suffix('.cbz')
    if destination.exists() or destination.is_symlink():
        log(Severity.ERROR, 'CBR conversion', f'Destination already exists: {destination}')
        return False
    try:
        original_stat = source.stat()
        with temporary_workspace(prefix='logistics-cbr-', ignore_cleanup_errors=True) as workspace:
            extracted = Path(workspace)
            # Let patool discover an installed extractor on the current platform.
            # The old Windows software path was also passed on macOS/Linux.
            result = _extract_rar(source, extracted)
            # patool returns None or the output folder on success; an explicit False is a failure.
            if result is False:
                raise OSError(f'Could not extract {source}')
            if not archive_unchanged(source, original_stat):
                raise RuntimeError(f'CBR changed while extracting: {source}')
            replace_archive(extracted, destination, overwrite=False)
        if not archive_unchanged(source, original_stat):
            raise RuntimeError(f'CBR changed while creating CBZ: {source}')
        if not files.File(source).delete_file():
            raise OSError(f'CBZ created, but original CBR could not be deleted: {source}')
        return True
    except Exception as error:
        log(Severity.ERROR, 'CBR conversion', f'Could not convert "{source}": {error}')  # log-privacy: a folder the user chose, never session-only content; protected processes withhold error text
        return False


def dir_batch_convert_cbr_to_cbz(target_dir, recursive, *, progress=lambda done, total, message: None,
                                cancelled=lambda: False, report=False):
    """Convert all CBR files in a directory to CBZ."""

    print('Batch Convert .CBR to .CBZ in directory "{}" [Recursive]...'.format(target_dir))

    target_directory = directories.Directory(target_dir)
    cbr_file_lst: List[files.File] = target_directory.list_files(
        recursive=recursive,
        filter_extension='cbr'
    )

    if len(cbr_file_lst) == 0:
        print('Did not find a .CBR file to convert')
        return run_batch([], convert_cbr_to_cbz) if report else False

    print('Found {} files to convert:'.format(str(len(cbr_file_lst))))
    for file in cbr_file_lst:
        print(f' - {file.path}')

    result = run_batch([file.path for file in cbr_file_lst], convert_cbr_to_cbz,
                       progress=progress, cancelled=cancelled)
    return result if report else bool(result)
