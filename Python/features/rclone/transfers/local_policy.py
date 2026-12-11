"""Local transfer policy shared by the CLI and embedded hosts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import stat

from features.rclone.transfers.transfer_options import CLEANUP_NAMES


def check_cancelled(cancelled):
    if cancelled():
        raise ValueError('Transfer cancelled; completed destination changes remain.')


def inventory(root, cancelled=lambda: False):
    records = {}
    def failed(error):
        raise error
    for folder, directories, files in os.walk(root, followlinks=False, onerror=failed):
        for name in (*directories, *files):
            check_cancelled(cancelled)
            path = Path(folder) / name
            info = path.lstat()
            if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
                raise ValueError('LocalCrypt push refused: linked entry ' + str(path.relative_to(root)))
            if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                raise ValueError('LocalCrypt push refused: unsupported entry ' + str(path.relative_to(root)))
            records[path.relative_to(root).as_posix()] = stamp(info)
    return records


def stamp(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def cleanup_candidates(root, decode, cancelled=lambda: False, *, decode_many=None):
    result = {}
    rows = inventory(root, cancelled)
    names = [name for name, version in rows.items()
             if stat.S_ISREG(version[2]) and Path(name).name.casefold() not in CLEANUP_NAMES]
    labels = {}
    if decode_many is not None:
        decoded = decode_many(names, cancelled)
        if (not isinstance(decoded, (list, tuple)) or len(decoded) != len(names)
                or not all(isinstance(label, str) for label in decoded)):
            raise ValueError('Incomplete cleanup filename mapping.')
        labels = dict(zip(names, decoded))
    for name, version in rows.items():
        check_cancelled(cancelled)
        if stat.S_ISREG(version[2]):
            label = (name if Path(name).name.casefold() in CLEANUP_NAMES else
                     labels[name] if decode_many is not None else decode(name, cancelled))
            if Path(label).name.casefold() in CLEANUP_NAMES:
                result[name] = (label, version)
    return result


def remove_generated(root, name, version):
    path = Path(root) / name
    if stamp(path.lstat()) != tuple(version) or not stat.S_ISREG(version[2]):
        raise ValueError('LocalCrypt changed during cleanup. Review the push again.')
    path.unlink()


def transfer_inventory(root, cancelled=lambda: False, *, copy_links=False, allow_missing=False):
    """Validate entries; Pull may omit destination entries removed during a scan.

    Push and revision snapshots remain strict. Missing roots, links and errors
    other than ENOENT must still fail rather than hide unavailable storage.
    """
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Transfer root must be an unlinked directory.')
    # One lstat per entry: for unlinked entries stat() and lstat() are the same
    # record, and DirEntry supplies names without extra Path probes.
    result, pending = {}, [root]
    while pending:
        directory = pending.pop()
        check_cancelled(cancelled)
        try:
            with os.scandir(directory) as entries:
                children = sorted(entries, key=lambda entry: entry.name)
        except FileNotFoundError:
            if not allow_missing or directory == root:
                raise
            continue
        for entry in children:
            check_cancelled(cancelled)
            key = Path(entry.path).relative_to(root).as_posix()
            try:
                link = os.lstat(entry.path)
            except FileNotFoundError:
                if not allow_missing:
                    raise
                continue
            if stat.S_ISLNK(link.st_mode) or getattr(entry, 'is_junction', lambda: False)():
                try:
                    target = os.stat(entry.path)
                except FileNotFoundError:
                    target = None
                if not copy_links or target is None or not stat.S_ISREG(target.st_mode):
                    raise ValueError('Linked directories and LocalCrypt links cannot be transferred.')
                result[key] = stamp(target), stamp(link)
            elif stat.S_ISDIR(link.st_mode):
                result[key] = stamp(link), stamp(link)
                pending.append(Path(entry.path))
            elif stat.S_ISREG(link.st_mode) and (copy_links or link.st_nlink == 1):
                result[key] = stamp(link), stamp(link)
            else:
                raise ValueError('Choose regular transfer files.')
    return result
