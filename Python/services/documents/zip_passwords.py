"""Logistics ZIP configuration and per-archive, memory-only unlocked passwords."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from collections import OrderedDict
from configparser import ConfigParser, Error as ConfigError
from hashlib import sha256
from pathlib import Path, PurePosixPath
from threading import Lock, RLock

from commonUtils.archives.zip_access import ArchivePasswordError, authenticate, is_encrypted, password_bytes
from commonUtils.runtime.operations import check_cancelled

MAX_CONFIG_BYTES = 64 * 1024

_cache = OrderedDict()
_lock = RLock()


class _FolderPassword:
    def __init__(self):
        self.lock = Lock()
        self.resolved = False
        self.password = None


class FolderArchivePasswords:
    """Reuse the result of a folder lookup across concurrent thumbnail jobs."""

    def __init__(self):
        self._folders = OrderedDict()
        self._lock = Lock()

    def resolve(self, path, lookup, *, cancelled=lambda: False):
        folder = Path(path).parent
        with self._lock:
            entry = self._folders.get(folder)
            if entry is None:
                entry = self._folders[folder] = _FolderPassword()
            self._folders.move_to_end(folder)
            if len(self._folders) > 128:
                self._folders.popitem(last=False)
        with entry.lock:
            check_cancelled(cancelled)
            if not entry.resolved:
                password = lookup(path)
                check_cancelled(cancelled)
                entry.password = password
                entry.resolved = True
            return entry.password

    def discard(self, folder):
        with self._lock:
            self._folders.pop(Path(folder), None)

    def clear(self):
        with self._lock:
            self._folders.clear()


def _configured_section(path):
    """Nearest LogisticsZIP section wins; an empty/missing key stops inheritance."""
    path = Path(path).absolute()
    start = path if path.is_dir() else path.parent
    for folder in (start, *start.parents):
        config_path = folder / 'remoteConfig.ini'
        if not config_path.exists():
            continue
        parser = ConfigParser(interpolation=None)
        try:
            with config_path.open(encoding='utf-8-sig') as stream:
                parser.read_file(stream)
        except (OSError, ConfigError, UnicodeError) as error:
            # Parser errors may include lines containing a secret; do not echo them.
            raise ValueError(f'Cannot read ZIP password configuration: {config_path} ({type(error).__name__})') from None
        if parser.has_section('LogisticsZIP'):
            # DEFAULT belongs to other INI consumers, not archive inheritance.
            parser.defaults().clear()
            return parser
    return None


def has_password_configuration(path):
    try:
        return _configured_section(path) is not None
    except ValueError:
        return False


def configured_password(path):
    parser = _configured_section(path)
    return (parser.get('LogisticsZIP', 'archive_password', fallback='') or None) if parser is not None else None


def _key(path, configured):
    path = Path(path).absolute()
    stat = path.stat()
    fingerprint = sha256(password_bytes(configured) or b'').digest()
    return (str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, fingerprint)


def clear_passwords():
    with _lock:
        _cache.clear()


def remember_verified_password(path, password):
    """Keep an already verified replacement unlocked under its new file identity."""
    if password is None:
        return
    try:
        key = _key(path, configured_password(path))
    except (OSError, ValueError):
        # A cache update must never turn a completed archive save into a failure.
        return
    with _lock:
        _cache[key] = password_bytes(password)
        _cache.move_to_end(key)
        while len(_cache) > 128:
            _cache.popitem(last=False)


def resolve_password(path, *, password=None, configured_only=False, cancelled=lambda: False,
                     password_lookup=None):
    """No prompts. Return a tested password, or raise a sanitized password error.

    Compression uses configured_only so an invalid/missing INI is a per-file
    error even if an interactive reader previously unlocked that archive.
    """
    if not is_encrypted(path):
        return None
    configured = (password_lookup or configured_password)(path)
    key = _key(path, configured)
    if password is not None:
        candidates = [password_bytes(password)]
    else:
        candidates = [password_bytes(configured)] if configured else []
        if not configured_only:
            with _lock:
                cached = _cache.get(key)
            if cached and cached not in candidates:
                candidates.append(cached)
    last_error = None
    for candidate in candidates:
        try:
            authenticate(path, candidate, cancelled=cancelled)
        except ArchivePasswordError as error:
            last_error = error
            continue
        with _lock:
            _cache[key] = candidate
            _cache.move_to_end(key)
            while len(_cache) > 128:
                _cache.popitem(last=False)
        return candidate
    if last_error:
        raise last_error
    # The archive can be session-only; its name never travels in the error (or a log of it).
    raise ArchivePasswordError('Archive password required: this archive is encrypted.')


def is_password_error(message):
    return 'Archive password required:' in message or 'Archive password incorrect' in message


def password_from_ini(data):
    """Parse a bounded virtual INI using the same LogisticsZIP inheritance rule."""
    if len(data) > MAX_CONFIG_BYTES:
        raise ValueError('ZIP password configuration exceeds its size limit.')
    parser = ConfigParser(interpolation=None)
    try:
        parser.read_string(data.decode('utf-8-sig'))
    except (ConfigError, UnicodeError):
        raise ValueError('Cannot read ZIP password configuration.') from None
    parser.defaults().clear()
    found = parser.has_section('LogisticsZIP')
    return ((parser.get('LogisticsZIP', 'archive_password', fallback='') or None) if found else None, found)


def inherited_remote_password(path, read_bytes):
    """Read the nearest LogisticsZIP section within the storage provider's root."""
    parent = PurePosixPath(path).parent
    for folder in (parent, *parent.parents):
        try:
            data = read_bytes((folder / 'remoteConfig.ini').as_posix(), limit=MAX_CONFIG_BYTES)
        except FileNotFoundError:
            continue
        password, found = password_from_ini(data)
        if found:
            return password
    return None
