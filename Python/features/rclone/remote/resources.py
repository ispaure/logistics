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

UPLOAD_TIMEOUT = 24 * 60 * 60  # rclone's own --timeout ends stalled transfers.
_providers = weakref.WeakSet()
_providers_lock = threading.RLock()


def remote_failure(error, *, smb=False):
    """Translate provider diagnostics to fixed text; never echo secrets or paths."""
    detail = error.stderr.decode('utf-8', errors='replace').casefold()
    if smb:
        if any(value in detail for value in ('logon_failure', 'logon failure', 'attempted logon is invalid', 'wrong_password',
                                             'account_disabled', 'account_restriction', 'password_expired',
                                             'authentication failed', 'login failure', 'current password is not correct',
                                             'account is currently disabled', 'invalid logon attempts')):
            return 'The SMB server declined sign-in. Check the username, password, domain, or guest access.'
        if any(value in detail for value in ('bad_network_name', 'bad network name', 'network name not found',
                                             'network_name_deleted', 'network name was deleted', 'directory not found',
                                             'object_path_not_found', 'path not found', 'share not found')):
            return 'The SMB share or folder was not found. Refresh the server’s shares and check the share name.'
        if any(value in detail for value in ('object not found', 'file not found', 'object name is not found')):
            return 'The SMB file was not found. Refresh the folder and choose the file again.'
        if any(value in detail for value in ('access_denied', 'access denied', 'permission denied')):
            return 'The SMB server denied access. Check your account and share permissions.'
        if any(value in detail for value in ('dial tcp', 'no such host', 'timed out', 'timeout',
                                             'connection refused', 'network is unreachable', 'connection reset')):
            return 'Could not reach the SMB server. Check its address, port, and network connection, then retry.'
        if 'couldn\'t connect smb:' in detail:
            return 'The SMB server did not complete sign-in. Check the credentials and the server’s SMB settings.'
        return 'The SMB operation failed. Check server availability, sign-in, and share permissions.'
    if any(value in detail for value in ('invalid_grant', 'invalid_client', 'unauthorized_client',
                                         'token has been expired or revoked',
                                         'empty token found', 'invalid authentication credentials')):
        return ('The storage service rejected the account authorization. For Google Drive, '
                'renew the underlying Drive remote authorization, update the credential ZIP, '
                'then lock and unlock the account with the updated ZIP.')
    if "didn't find section in config file" in detail or 'could not find config section' in detail:
        return ('A backing remote is missing from this credential package. Include the crypt '
                'remote and every remote it references, including the underlying Google Drive '
                'account, in the same ZIP, then unlock it again.')
    if 'failed to decrypt password' in detail:
        return ('The crypt password setting could not be decoded. Restore the original rclone '
                'crypt settings in the credential ZIP, then unlock it again.')
    if any(value in detail for value in ('ratelimitexceeded', 'rate limit exceeded', 'quota exceeded',
                                         'userratelimitexceeded', 'too many requests')):
        return 'The storage service rate limit was reached. Wait a moment and retry.'
    if any(value in detail for value in ('directory not found', 'folder not found', 'filenotfound')):
        return ('The remote folder was not found or is inaccessible to this account. '
                'Check the crypt remote path, Drive root folder and shared-folder access.')
    if any(value in detail for value in ('permission denied', 'insufficientpermissions',
                                         'insufficient authentication scopes', 'access denied')):
        return ('The storage service denied access. Check the account permissions and '
                'the underlying remote authorization scope.')
    if any(value in detail for value in ('no such host', 'dial tcp', 'i/o timeout',
                                         'tls handshake timeout', 'x509:', 'network is unreachable')):
        return 'Could not connect securely to the storage service. Check the network connection and retry.'
    return (f'rclone could not read this remote (exit status {error.returncode}). '
            'Check the credential package, underlying account authorization and remote folder access.')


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

    def command(self, operation, path='', *flags, limit=8 * 1024 * 1024, cancelled=lambda: False):
        return self._run(operation, (self.remote + ':' + self.relative(path),), flags, limit=limit, cancelled=cancelled)

    def _run(self, operation, locations, flags=(), *, limit=8 * 1024 * 1024, cancelled=lambda: False, timeout=60):
        """Run one rclone operation on one or two locations; remote ones are already ``remote:path``."""
        self._check_active()
        launched = session.launch(self.context, *locations, *(('',) if len(locations) == 1 else ()))
        if launched is None:
            raise ValueError('The remote credential session has ended.')
        environment, *translated = launched
        translated = translated[:len(locations)]
        try:
            result = run_bytes([str(self.binary), '--config', session.NULL_CONFIG,
                '--log-level', 'ERROR', '--retries', '1', '--low-level-retries', '1',
                '--contimeout', '15s', '--timeout', '30s', operation, *flags, '--', *translated],
                environment=environment, max_output=limit, max_stderr=64 * 1024, timeout=timeout,
                cancelled=lambda: cancelled() or self.closed or session.credentials(self.context) is None
                or self._cancellation.current())
        except BinaryCommandError as error:
            self._check_active()
            if operation == 'lsjson' and '--stat' in flags and error.returncode in {3, 4}:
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
        rows = json.loads(self.command('lsjson', prefix, '--max-depth', '1', '--no-mimetype', cancelled=cancelled))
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
        return sorted(result, key=lambda row: (not row['directory'], row['name'].casefold()))

    @staticmethod
    def _revision(row):
        return row.get('ID'), row['Size'], row.get('ModTime'), tuple(sorted((row.get('Hashes') or {}).items()))

    def stat(self, path):
        row = json.loads(self.command('lsjson', path, '--stat', '--no-mimetype'))
        if row is None:
            raise FileNotFoundError('The remote file was not found.')
        return row

    def entry(self, path):
        key = self.relative(path)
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
        self._run(operation, (str(local), self.remote + ':' + target), options, limit=1024 * 1024,
                  cancelled=cancelled, timeout=UPLOAD_TIMEOUT)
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
            data = self.command('cat', path, '--offset', str(offset), '--count', str(count), limit=count)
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

