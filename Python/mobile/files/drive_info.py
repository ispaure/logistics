"""Drive metadata and write constraints. Access always comes from the live provider."""

from pathlib import Path
import re
import shutil


def mounted_format(path, uuid, lines):
    # Android's /storage path can be a FUSE view. Prefer the matching backing
    # volume when visible. A UUID's shape alone does not distinguish FAT from exFAT.
    aliases = {str(path)}
    if uuid:
        aliases.add('/mnt/media_rw/' + uuid)
    for line in lines:
        left, sep, right = line.partition(' - ')
        parts = left.split()
        if sep and len(parts) > 4 and parts[4].replace(r'\040', ' ') in aliases and right.split():
            kind = right.split()[0].lower()
            if kind not in {'fuse', 'sdcardfs', 'fuseblk', 'esdfs'}:
                return kind
    return ''


def filesystem(volume):
    if volume.filesystem or not volume.android:
        return volume.filesystem
    try:
        with Path('/proc/self/mountinfo').open(errors='replace') as mounts:
            return mounted_format(volume.path, volume.uuid, mounts)
    except OSError:
        return ''


def space(provider):
    provider.require_connected()
    try:
        usage = shutil.disk_usage(provider.root)
    except OSError:
        return 'Space unavailable'
    return f'{usage.free / 1e9:,.2f} GB free of {usage.total / 1e9:,.2f} GB'


def description(provider):
    kind = filesystem(provider.volume) or 'Format unavailable'
    access = 'Read-only' if provider.read_only else 'Read and write'
    return f'{access} · {kind}\n{space(provider)}'


def preflight(destination, target, rows):
    """Check logical bytes before creating anything. Actual writes remain authoritative."""
    volume = getattr(destination, 'volume', None)
    if volume is not None:
        destination._writable()
    if destination.private:
        return
    kind = filesystem(volume).casefold() if volume else ''
    fat = kind in {'fat', 'fat32', 'vfat', 'msdos', 'ms-dos (fat32)'}
    required = 0
    for path, row in rows.items():
        name = (path or target).rpartition('/')[2]
        if fat or kind in {'exfat', 'ntfs', 'ntfs3'}:
            if (re.search(r'[<>:"/\\|?*\x00-\x1f]', name) or name.endswith((' ', '.'))
                    or len(name.encode('utf-16-le')) > 510):
                raise ValueError(f'Rename “{name}” before copying to {kind}.')
        if not row['directory']:
            size = row.get('size') or 0
            if fat and size >= 2**32:
                raise ValueError(f'“{name}” exceeds the FAT file limit. Choose another drive.')
            required += size
    try:
        free = shutil.disk_usage(destination.root).free
    except OSError:
        return
    if required > free:
        raise OSError(f'Not enough space. Need {required:,} bytes, {free:,} available.')
