"""Desktop remote I/O through explicit rclone credentials; never a local mount."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from configparser import ConfigParser
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import threading
import weakref
from uuid import uuid4

from commonUtils.integrations.wrappers.cmdShellWrapper.binary import BinaryCommandError, run_bytes
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.range_reader import RangeReader
from commonUtils.runtime.resources.lifetime import ResourceLeases, WorkerCancellation
from commonUtils.runtime.resources.paths import resource_path
from commonUtils.runtime.resources.provider import ResourceCapabilities
from ..credentials import application_session as session
from .failures import remote_failure  # noqa: F401 - its callers import it from here too

UPLOAD_TIMEOUT = 24 * 60 * 60  # rclone's own --timeout ends stalled transfers.
_providers = weakref.WeakSet()
_providers_lock = threading.RLock()


def invalidate_config(config_path):
    """Credential-manager writes/removal immediately retire disk-config views."""
    with _providers_lock:
        providers = tuple(_providers)
    failure = None
    for provider in providers:
        if provider.config_path == Path(config_path):
            try:
                provider.close()
            except Exception as error:
                failure = failure or error
    if failure is not None:
        raise failure


class RemoteResources:
    private = True
    remote_storage = True
    capabilities = ResourceCapabilities()
    max_resource = 16 * 1024 * 1024
    max_read = max_resource

    def __init__(self, config_path, remote, *, binary):
        self.config_path, self.remote, self.binary = Path(config_path), remote, Path(binary)
        self.session_only = self.config_path.suffix == '.session'
        from ..composition.desktop_service import service
        self._credential_grant = service.credentials.capture(self.config_path)
        values = session.credentials(self.config_path)
        session_backed = values is not None
        if values is None:
            if self.config_path.suffix == '.session':
                raise ValueError('Unlock this credential package first.')
            parser = ConfigParser(interpolation=None)
            parser.read(self.config_path, encoding='utf-8')
            values = {name: dict(parser[name]) for name in parser.sections()}
        if remote not in values:
            raise ValueError('This remote is no longer available in the selected account.')
        self.encrypted = values[remote].get('type') == 'crypt'
        self.smb = values[remote].get('type') == 'smb'
        self.storage_label = ('Home Server' if self.config_path.stem.casefold()
                              in {'network shares', 'session network shares'} else 'Cloud')
        from features.rclone.localcrypt.storage_locations import install_local_storage_policy
        install_local_storage_policy()
        self.context = self.config_path.with_name('remote-' + uuid4().hex + '.session')
        session.remember(self.context, values, private=True,
                         parent=self.config_path if session_backed else None)
        self._revoked = session.revocation_check(self.context)
        try:
            self._credential_grant.check()
        except BaseException:
            session.forget(self.context)
            raise
        self.root = Path(Path.home().anchor) / '.logistics-remote' / sha256(str(self.config_path).encode()).hexdigest()[:16] / remote
        self.closed = False
        self._cancellation = WorkerCancellation()
        self._leases = ResourceLeases(validate=self._check_active, close=self.close)
        from ..credentials.document_protection import DesktopDocumentProtection
        self.document_protection = DesktopDocumentProtection(self)
        with _providers_lock:
            _providers.add(self)

    def relative(self, path):
        if isinstance(path, Path):
            path = (path.relative_to(self.root) if path.is_absolute() else path).as_posix()
        return resource_path(str(path))

    def _check_active(self):
        check_cancelled(self._cancellation.current)
        if self.closed or self._revoked():
            raise ValueError('Credentials changed or were locked. Reopen this remote.')
        try:
            self._credential_grant.check()
        except ValueError:
            self.close()
            raise

    @contextmanager
    def operation(self, cancelled):
        """Scope cancellation to this worker; validate before entering."""
        with self._cancellation.scope(cancelled):
            self._check_active()
            yield

    def acquire(self):
        return self._leases.acquire()

    def close(self):
        self.closed = True
        session.forget(self.context)

    def command(self, operation, path='', *flags, limit=8 * 1024 * 1024, cancelled=lambda: False, whole=False):
        """Run ``operation`` on ``path``. rclone's arguments keep only its last component, or with
        ``whole`` (a folder, never a file), no path at all. ``file_command`` hides a file's name."""
        return self._run(operation, (self.remote + ':' + self.relative(path),), flags, limit=limit,
                         cancelled=cancelled, whole=whole)

    def file_command(self, operation, path, *flags, limit=8 * 1024 * 1024, cancelled=lambda: False, missing=False):
        """Run ``operation`` on one file, named to rclone on standard input instead of its arguments.

        rclone selects the file in its folder with ``--files-from-raw -``. With ``missing``, a
        missing folder is reported as ``FileNotFoundError``.
        """
        folder, _, name = self.relative(path).rpartition('/')
        if not name or '\n' in name or '\r' in name:
            raise ValueError('Remote returned an invalid filename.')
        return self._run(operation, (self.remote + ':' + folder,), ('--files-from-raw', '-', *flags), limit=limit,
                         cancelled=cancelled, whole=True, input_data=(name + '\n').encode(), missing=missing)

    def _run(self, operation, locations, flags=(), *, limit=8 * 1024 * 1024, cancelled=lambda: False, timeout=60,
             whole=False, input_data=None, missing=False):
        """Run one rclone operation on one or two locations; remote ones are already ``remote:path``."""
        self._check_active()
        launched = session.launch(self.context, *locations, *(('',) if len(locations) == 1 else ()), whole=whole)
        if launched is None:
            raise ValueError('The remote credential session has ended.')
        environment, *translated = launched
        translated = translated[:len(locations)]
        try:
            result = run_bytes([str(self.binary), '--config', session.NULL_CONFIG,
                '--log-level', 'ERROR', '--retries', '1', '--low-level-retries', '1',
                '--contimeout', '15s', '--timeout', '30s', operation, *flags, '--', *translated],
                environment=environment, input_data=input_data, max_output=limit, max_stderr=64 * 1024, timeout=timeout,
                cancelled=lambda: cancelled() or self.closed or session.credentials(self.context) is None
                or self._cancellation.current())
        except BinaryCommandError as error:
            self._check_active()
            if (missing or operation == 'lsjson' and '--stat' in flags) and error.returncode in {3, 4}:
                message = remote_failure(error, smb=True) if self.smb else 'The remote file was not found.'
                raise FileNotFoundError(message) from None
            raise OSError(remote_failure(error, smb=self.smb)) from None
        except TimeoutError:
            self._check_active()
            if self.smb:
                raise TimeoutError('The SMB server did not respond in time. Check the connection and retry.') from None
            raise
        self._check_active()
        return result

    def list(self, path='', *, cancelled=lambda: False):
        prefix = self.relative(path)
        rows = json.loads(self.command('lsjson', prefix, '--max-depth', '1', '--no-mimetype', cancelled=cancelled,
                                       whole=True))
        if not isinstance(rows, list) or len(rows) > 10000:
            raise ValueError('Folder listing exceeds 10,000 entries.')
        result = []
        for row in rows:
            name = resource_path(row['Name'])
            if not name or '/' in name:
                raise ValueError('Remote returned an invalid filename.')
            result.append(dict(name=name, path='/'.join(p for p in (prefix, name) if p),
                directory=row['IsDir'], size=row['Size'], modified=row.get('ModTime', ''),
                revision=self._revision(row)))
        self._check_active()
        if self.session_only:
            from services.log_privacy import register_entries
            register_entries(result)
        return sorted(result, key=lambda row: (not row['directory'], row['name'].casefold()))

    @staticmethod
    def _revision(row):
        return row.get('ID'), row['Size'], row.get('ModTime'), tuple(sorted((row.get('Hashes') or {}).items()))

    def stat(self, path):
        key = self.relative(path)
        if not key:
            row = json.loads(self.command('lsjson', '', '--stat', '--no-mimetype'))
        else:
            # A file is selected by name on standard input; a folder, from its parent's folders.
            rows = json.loads(self.file_command('lsjson', key, '--no-mimetype', missing=True))
            if not rows:
                folder, _, name = key.rpartition('/')
                rows = [row for row in json.loads(self._run('lsjson', (self.remote + ':' + folder,),
                        ('--max-depth', '1', '--dirs-only', '--no-mimetype'), whole=True, missing=True))
                        if row.get('Name') == name]
            row = rows[0] if rows else None
        if row is None:
            raise FileNotFoundError('The remote file was not found.')
        return row

    def entry(self, path):
        key = self.relative(path)
        if self.session_only:
            from services.log_privacy import register_paths
            register_paths(key)
        row = self.stat(key)
        return dict(name=Path(key).name, path=key, directory=row['IsDir'],
                    size=row['Size'], modified=row.get('ModTime', ''), revision=self._revision(row))

    def existing(self, path):
        """The remote entry at path, or None. Other failures still raise."""
        try:
            return self.stat(path)
        except FileNotFoundError:
            return None

    def upload(self, local, folder='', *, replace=False, cancelled=lambda: False):
        """Publish a local file or folder as folder/name with rclone's own semantics.

        A file uses ``copyto``: the remote object is overwritten only by a
        completed upload. A folder uses ``sync``: the destination becomes an
        exact copy, and extra old entries are deleted only after every transfer
        succeeded (rclone skips deletions after errors), so it is never merged.
        """
        local = Path(local)
        if local.is_symlink() or not (local.is_file() or local.is_dir()):
            raise ValueError('Only ordinary local files and folders can be uploaded.')
        folder = self.relative(folder)
        name = resource_path(local.name)
        if not name or '/' in name:
            raise ValueError('The dropped item has an invalid name.')
        target = '/'.join(part for part in (folder, name) if part)
        directory = local.is_dir()
        current = self.existing(target)
        if current is not None:
            if not replace:
                raise FileExistsError('An item with this name already exists.')
            if current['IsDir'] != directory:
                raise IsADirectoryError('A folder with this name already exists. Rename or remove it first.'
                                        if current['IsDir'] else
                                        'A file with this name already exists. Rename or remove it first.')
        check_cancelled(cancelled)
        operation = ('sync' if replace else 'copy') if directory else 'copyto'
        options = ('--create-empty-src-dirs',) if directory else ()
        if replace and current is not None:
            # A confirmed replace always transfers: rclone would otherwise skip
            # files whose size and modification time happen to match.
            options += ('--ignore-times',)
        if directory:
            self._run(operation, (str(local), self.remote + ':' + target), options, limit=1024 * 1024,
                      cancelled=cancelled, timeout=UPLOAD_TIMEOUT, whole=True)
        elif local.name != name or '\n' in name or '\r' in name:
            # A name rclone spells differently: ``copyto``, whose arguments keep only the names.
            self._run(operation, (str(local), self.remote + ':' + target), options, limit=1024 * 1024,
                      cancelled=cancelled, timeout=UPLOAD_TIMEOUT)
        else:
            # ``copy`` of the one file named on standard input is ``copyto`` under the same name,
            # with neither name nor folder in rclone's arguments.
            self._run('copy', (str(local.parent), self.remote + ':' + folder), ('--files-from-raw', '-', *options),
                      limit=1024 * 1024, cancelled=cancelled, timeout=UPLOAD_TIMEOUT, whole=True,
                      input_data=(name + '\n').encode())
        return target

    def version(self, path):
        return self._revision(self.stat(path))

    @contextmanager
    def open(self, path):
        row = self.stat(path)
        expected = self._revision(row)
        if row['IsDir'] or row['Size'] < 0:
            raise ValueError('This remote file cannot be read directly.')
        def validate():
            self._check_active()
        def read(offset, count):
            if self.version(path) != expected:
                raise ValueError('The remote file changed. Reopen it.')
            data = self.file_command('cat', path, '--offset', str(offset), '--count', str(count), limit=count)
            if self.version(path) != expected:
                raise ValueError('The remote file changed while reading. Reopen it.')
            return data
        with RangeReader(row['Size'], read, cache_blocks=2, max_read=self.max_resource, validate=validate) as stream:
            yield stream

    def read_bytes(self, path, *, limit=None):
        limit = self.max_resource if limit is None else limit
        with self.open(path) as stream:
            if stream.size > limit:
                from .policy import LocalCopyRequired
                raise LocalCopyRequired()
            return stream.read()

    def archive_password(self, path):
        from commonUtils.archives.zip_access import is_encrypted
        from services.documents.zip_passwords import inherited_remote_password
        with self.open(path) as stream:
            if not is_encrypted(stream):
                return None
        return inherited_remote_password(self.relative(path), self.read_bytes)

    def check(self):
        self._check_active()

    @contextmanager
    def open_archive(self, path, password=None):
        from commonUtils.archives.zip_access import open_archive, validate_members
        from commonUtils.runtime.resources.archives import BoundedArchive
        from .policy import LocalCopyRequired
        provider = self
        class RemoteArchive(BoundedArchive):
            @contextmanager
            def open(self, member):
                info = member if hasattr(member, 'file_size') else self.getinfo(member)
                if info.file_size > provider.max_resource:
                    raise LocalCopyRequired()
                with super().open(info) as stream:
                    yield stream
        expected = self.version(path)
        with self.open(path) as stream, open_archive(stream, password=password) as archive:
            validate_members(archive)
            if len(archive.infolist()) > 10000:
                raise LocalCopyRequired()
            yield RemoteArchive(archive, self)
        if self.version(path) != expected:
            raise ValueError('The remote archive changed. Reopen it.')

