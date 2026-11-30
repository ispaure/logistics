"""Pinned ordinary-local directories and bounded file reads for desktop transfers."""

from contextlib import ExitStack, contextmanager
import os
import stat

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.streams import read_up_to


def is_filesystem_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def directory_identity(info):
    if not stat.S_ISDIR(info.st_mode) or is_filesystem_link(info):
        raise NotADirectoryError('A transfer folder was replaced or is a filesystem link.')
    return info.st_dev, info.st_ino


@contextmanager
def _windows_directory(path):
    # With no delete sharing the open directory cannot be renamed or replaced
    # underneath the pathname-based Windows export.
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    open_directory = kernel.CreateFileW
    open_directory.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                               wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_directory.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    flags = 0x02000000 | 0x00200000  # Backup semantics and open the reparse point itself.
    handle = open_directory(str(path), 0, 3, None, 3, flags, None)
    if handle == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def pin_local_directory(path, *, parent_fd=None, identity=None):
    """Hold the directory for relative POSIX I/O or exclude Windows rename."""
    check_local_path(path)
    with ExitStack() as stack:
        if os.name == 'nt':
            stack.enter_context(_windows_directory(path))
            fd = None
            info = path.lstat()
        else:
            fd = os.open(path if parent_fd is None else path.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                         dir_fd=parent_fd)
            stack.callback(os.close, fd)
            info = os.fstat(fd)
        observed = directory_identity(info)
        if identity is not None and observed != identity:
            raise ValueError('The selected local folder changed.')
        yield fd


def read_local_transfer_file(path, *, limit, cancelled, parent_fd=None, identity=None, size=None):
    """Check the selected regular file before reading from its bounded, stable handle."""
    check_cancelled(cancelled)
    check_local_path(path)
    name = path if parent_fd is None else path.name
    selected = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if not stat.S_ISREG(selected.st_mode) or is_filesystem_link(selected):
        raise ValueError('Choose a regular local file.')
    if (identity is not None and (selected.st_dev, selected.st_ino) != identity
            or size is not None and selected.st_size != size):
        raise ValueError('The selected local file changed since the preview.')
    if selected.st_size > limit:
        raise ValueError(f'The local file exceeds the {limit // (1024 * 1024)} MiB transfer limit.')
    flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(name, flags, dir_fd=parent_fd)
    with os.fdopen(fd, 'rb') as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or not os.path.samestat(selected, info) or info.st_size != selected.st_size:
            raise ValueError('The selected local file changed while opening.')
        data = read_up_to(source, selected.st_size + 1, cancelled=cancelled)
        if len(data) != selected.st_size:
            raise ValueError('The selected local file changed during reading.')
    return data
