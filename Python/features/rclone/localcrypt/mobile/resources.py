"""Local mobile folder providers; crypt naming/bytes stay in the native bridge."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.folders.labels import encrypted_copy_label
from services.documents.locations import collection_path, _modified_time
from services.documents.mobile_locations import ENCRYPTED_ALIAS
from contextlib import contextmanager
import base64
import os
import re
import stat
from threading import Event, Thread
from pathlib import Path, PurePosixPath
from uuid import uuid4

from commonUtils.runtime.resources.local import LocalFiles
from commonUtils.runtime.resources.range_reader import RangeReader
from commonUtils.runtime.resources.provider import ResourceCapabilities
from commonUtils.persistence.publication import mutation_lock, rename_exclusive
from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.streams import read_up_to
from .content import CryptContentProvider
from features.rclone.localcrypt.note_lookup import CryptNoteLookup
from features.rclone.access import ResourceAccess
from features.rclone.localcrypt.mobile.locations import LocalCryptLocation, OfflineCryptLocation
from features.rclone.mobile.service import native_service


_PARTIAL_NAME = re.compile(r'.+\.[0-9a-f]{8}\.partial')


@contextmanager
def write_progress(client, output, stream, cancelled):
    """Observe native fd writes without buffering plaintext or touching widgets."""
    report = getattr(stream, 'transfer_progress', None)
    stopped = Event()
    def watch():
        cancelling = False
        while not stopped.wait(.25):
            if cancelled() and not cancelling:
                cancelling = True
                try:
                    client.cancel()
                except (OSError, ValueError):
                    pass  # Access checks still reject publication after cancellation.
            if report is not None:
                report(os.fstat(output.fileno()).st_size)
    watcher = Thread(target=watch, name='localcrypt-write-progress', daemon=True)
    watcher.start()
    try:
        yield
    finally:
        stopped.set()
        watcher.join()


class CryptTransferStream(RangeReader):
    """Logical bytes plus a scoped native rewrap source, owned by Logistics.

    The provider keeps the encrypted file open for this stream's context. No
    descriptor is retained after closure and generic consumers only read bytes.
    """
    def __init__(self, data, record, encrypted, *, validate=lambda: None):
        super().__init__(len(data), lambda offset, count: data[offset:offset + count],
                         cache_blocks=1, validate=validate)
        self._validate_access = validate
        self._record = dict(record)
        self._encrypted = encrypted

    def close(self):
        super().close()
        self.read_range = lambda offset, count: b''

    def transfer_source(self):
        self._validate_access()
        if self.closed or self._encrypted.closed:
            raise ValueError('The encrypted transfer source is closed.')
        if self.tell() != 0:
            raise ValueError('An encrypted transfer must start at the beginning.')
        record = self._record
        return self._encrypted.fileno(), dict(source_remote=record['remote'],
            source_path=record['encrypted_path'], source_identity=record['identity'])


@contextmanager
def native_transfer(client, record, path, encrypted):
    from features.rclone.localcrypt.mobile.archive_source import NativeSource
    source = NativeSource(client, record, path)
    with source.open(path) as stream:
        def transfer_source():
            source.version(path)
            if stream.closed or encrypted.closed or stream.tell() != 0:
                raise ValueError('Encrypted transfer source is closed or already consumed.')
            return encrypted.fileno(), dict(source_remote=record['remote'],
                source_path=record['encrypted_path'], source_identity=record['identity'])
        stream.transfer_source = transfer_source
        stream.crypt_transfer = True
        yield stream


class CryptFiles(CryptNoteLookup, CryptContentProvider, LocalFiles):
    private = True
    supports_metadata_collections = True
    reader_storage_alias = ENCRYPTED_ALIAS

    def _ciphertext_temporary(self, path):
        path = self.relative(path)
        staged = '/'.join(p for p in (path.rpartition('/')[0], '.save-' + uuid4().hex + Path(path).suffix) if p)
        return self._guard(self._physical(staged))

    def __init__(self, root, client, remote, *, namespace=None, storage_root=None, create=True, cipher_identity=None):
        self.collection_storage_root = storage_root
        self.client, self.remote = client, remote
        self._access = ResourceAccess(native_service(client).credentials.capture(remote), on_last_release=self.close)
        self.identity = client.request('crypt_path', remote=remote, path='', directory=True)['identity']
        self._access.check()
        if cipher_identity is not None and self.identity != cipher_identity:
            raise ValueError('Load the matching cipher to open this local copy.')
        if namespace is not None and (not isinstance(namespace, str) or len(namespace) != 64
                                      or any(c not in '0123456789abcdef' for c in namespace)):
            raise ValueError('Invalid encrypted storage namespace.')
        namespace = namespace or self.identity
        root = Path(root) / namespace
        if root.is_symlink() or root.parent.is_symlink():
            raise ValueError('Managed encrypted storage cannot use linked folders.')
        if create:
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
        super().__init__(root)
        self.storage_namespace = namespace
        self.location = LocalCryptLocation(Path(root).parent, remote, namespace,
                                           storage_root, create=False, cipher_identity=self.identity)
        from services.documents.credential_state import MobileCredentialCipher
        from ..directory_index import DirectoryIndex
        index_root = getattr(client, 'directory_index_root', None)
        credential_state = getattr(client, 'credential_state', None)
        if credential_state is not None:
            with credential_state.lock:
                self._access.check()
                scope = (credential_state.generation, self.root, remote, self.identity, namespace)
                self._directory_index = DirectoryIndex(
                    self, index_root, MobileCredentialCipher(self, client=client),
                    memory=credential_state.directory_names, scope=scope)
                credential_state.document_observers.add(self._directory_index)
        else:
            self._directory_index = DirectoryIndex(self, index_root, MobileCredentialCipher(self, client=client))

    @property
    def closed(self):
        return self._access.closed

    def reopen(self):
        """Create a separate view in the same generation, never revive revoked access."""
        self._access.grant.check()
        provider = native_service(self.client).localcrypt.open(self.location)
        try:
            self._access.grant.check()
        except BaseException:
            provider.close()
            raise
        return provider

    def acquire(self):
        return self._access.acquire()

    def close(self):
        self._access.close()
        index = getattr(self, '_directory_index', None)
        if index is not None:
            index.close()

    @contextmanager
    def operation(self, cancelled):
        with self._access.operation(cancelled), self._directory_index.cache_operation(cancelled):
            yield

    def _guard(self, path):
        self._access.check()
        if self.collection_storage_root is not None:
            expected = collection_path(self.collection_storage_root, True) / self.storage_namespace
            if expected != self.root:
                raise ValueError('Collection location changed. Restart Logistics.')
        return super()._guard(path)

    def mapping(self, path, directory=False, decode=False):
        self._access.check()
        result = self.client.request('crypt_path', remote=self.remote, identity=self.identity,
                                     path=self.relative(path), directory=directory, decode=decode)['path']
        self._access.check()
        return result

    def _physical(self, path, directory=False):
        path = self.relative(path)
        encoded = self.mapping(path, directory)
        return self.root / encoded if path else self.root

    def record(self, path):
        return dict(remote=self.remote, identity=self.identity, encrypted_path=self.mapping(path))

    def _note_check(self):
        self._guard(self.root)

    def _note_encode(self, name):
        return self.mapping(name)

    def _note_decode(self, entries):
        from ..path_batches import native_path_entries
        return native_path_entries(self.client, self.remote, self.identity,
            ((entry['path'], entry['directory']) for entry in entries), check=self._access.check)

    def _note_guard(self, path):
        return LocalFiles._guard(self, path)

    def note_file_entries(self, root='', *, cancelled=lambda: False):
        """Convert distinct ciphertext lengths in bounded native batches."""
        with self.operation(cancelled):
            rows = super().note_file_entries(root, cancelled=cancelled)
            sizes = list(dict.fromkeys(row['size'] for row in rows))
            decoded = {}
            for offset in range(0, len(sizes), 256):
                check_cancelled(cancelled)
                self._access.check()
                batch = sizes[offset:offset + 256]
                values = self.client.request('crypt_sizes', remote=self.remote, identity=self.identity, sizes=batch)
                self._access.check()
                check_cancelled(cancelled)
                if (not isinstance(values, list) or len(values) != len(batch)
                        or any(type(size) is not int or size < 0 for size in values)):
                    raise ValueError('Invalid encrypted note sizes.')
                decoded.update(zip(batch, values))
            return [dict(row, size=decoded[row['size']]) for row in rows]

    def existing_files(self, paths, *, cancelled=lambda: False):
        """Bounded path encoding for Notes Library landing-note probes."""
        paths = [self.relative(path) for path in paths]
        found = set()
        with self.operation(cancelled):
            from ..path_batches import native_path_entries
            def check():
                check_cancelled(cancelled)
                self._access.check()
            encoded = native_path_entries(self.client, self.remote, self.identity,
                ((path, False) for path in paths), check=check, encode=True)
            self._guard(self.root)
            for path, name in zip(paths, encoded):
                check()
                target = self._note_guard(self.root / self.relative(name))
                if target.is_file():
                    found.add(path)
            self._guard(self.root)
            self._access.check()
        return found

    def _locate_listing_folder(self, path):
        if not path:
            return self._guard(self.root)
        from ..path_batches import native_path_entries

        encoded_file, encoded_folder = native_path_entries(
            self.client, self.remote, self.identity, ((path, False), (path, True)),
            check=self._access.check, encode=True)
        file = self._guard(self.root / self.relative(encoded_file))
        folder = self.root / self.relative(encoded_folder)
        if file == folder:
            return file
        folder = self._guard(folder)
        if file.exists():
            if folder.exists():
                raise ValueError('Ambiguous file and folder names.')
            return file
        return folder

    def search_listing(self, path='', *, cancelled=lambda: False, cache_status=lambda phase: None,
                       names_only=False):
        """Reuse the ciphertext inventory and batch the two path encodings."""
        return self._directory_index.listing(
            self.relative(path), cancelled=cancelled, from_inventory=self._list_inventory,
            locate=self._locate_listing_folder, cache_status=cache_status, names_only=names_only)

    def cached_search_listing(self, path, *, cancelled, on_current=None):
        return self._directory_index.cached_listing(
            self.relative(path), cancelled=cancelled, locate=self._locate_listing_folder, on_current=on_current)

    def list(self, path='', *, cancelled=lambda: False):
        path = self.relative(path)
        # Bound native requests while sharing the credential lookup and JSON
        # boundary across filenames. Keep plaintext names only in this snapshot.
        folder = self._locate(path)
        children = []
        with os.scandir(folder) as entries:
            for entry in entries:
                check_cancelled(cancelled)
                child = Path(entry.path)
                # _locate and the final guard validate the parent chain and
                # collection boundary. Direct children still reject links and
                # special/shared files without rewalking every ancestor.
                if entry.is_symlink() or (hasattr(Path, 'is_junction') and child.is_junction()):
                    raise ValueError('Linked storage is not supported.')
                try:
                    info = entry.stat(follow_symlinks=False)
                    directory = stat.S_ISDIR(info.st_mode)
                    if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                        raise ValueError('Choose an independent regular file or folder.')
                    children.append((entry.name, info, directory))
                except FileNotFoundError:
                    continue
        rows, _ = self._list_inventory(folder, path, children, cancelled)
        return rows

    def _list_inventory(self, folder, path, children, cancelled):
        rows, unchanged = [], True
        # Listing timestamps have second precision. Share offset and format
        # work only within this listing, where mirrored files often share it.
        modified_times = {}
        for offset in range(0, len(children), 256):
            check_cancelled(cancelled)
            batch = [(name, info, directory) for name, info, directory in children[offset:offset + 256]
                     if not _PARTIAL_NAME.fullmatch(name)]
            if not batch:
                continue
            names = self._note_decode(
                # The parent path was already located and validated. Decode
                # each basename once, rather than its ancestors for every row.
                [dict(path=name, directory=directory) for name, _, directory in batch])
            if len(names) != len(batch):
                raise ValueError('Incomplete encrypted folder listing.')
            for plain, (name, info, directory) in zip(names, batch):
                check_cancelled(cancelled)
                plain = self.relative(plain)
                if not plain or '/' in plain:
                    raise ValueError('Invalid encrypted folder entry.')
                plain = '/'.join(part for part in (path, plain) if part)
                try:
                    current = (folder / name).stat(follow_symlinks=False)
                except FileNotFoundError:
                    unchanged = False
                    continue  # A concurrent Pull retired this entry during decode.
                if (current.st_dev, current.st_ino, current.st_mode) != (info.st_dev, info.st_ino, info.st_mode):
                    unchanged = False
                    continue
                if not directory and current.st_nlink != 1:
                    unchanged = False
                    continue
                if (current.st_size, current.st_mtime_ns, current.st_ctime_ns) != (
                        info.st_size, info.st_mtime_ns, info.st_ctime_ns):
                    unchanged = False
                info = current
                revision = ((info.st_dev, info.st_ino) if directory else
                    (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
                rows.append(dict(name=PurePosixPath(plain).name, path=plain, directory=directory,
                    size=info.st_size, revision=revision,
                    modified=_modified_time(info.st_mtime, by_second=modified_times)))
        check_cancelled(cancelled)
        self._guard(folder)
        rows.sort(key=lambda row: (not row['directory'], row['name'].casefold()))
        return rows, unchanged

    @contextmanager
    def open(self, path):
        record = self.record(path)
        with self._locate(path).open('rb') as encrypted:
            if getattr(self.client, 'supports_streaming', False):
                with native_transfer(self.client, record, self._locate(path), encrypted) as stream:
                    self._access.check()
                    yield stream
                return
            result = self.client.request('crypt_raw_read', remote=self.remote, identity=self.identity,
                                         path=record['encrypted_path'], fd=encrypted.fileno())
            with CryptTransferStream(base64.b64decode(result['data'], validate=True), record, encrypted,
                                     validate=self._access.check) as stream:
                yield stream

    def archive_password(self, path, *, cancelled=lambda: False):
        from services.documents.zip_passwords import password_from_ini
        relative = PurePosixPath(self.relative(path))
        for folder in (relative.parent, *relative.parent.parents):
            check_cancelled(cancelled)
            candidate = str(folder / 'remoteConfig.ini')
            try:
                with self.open(candidate) as stream:
                    data = stream.read(65537)
            except FileNotFoundError:
                continue
            password, found = password_from_ini(data)
            if found:
                return password
        return None

    def create_file(self, path, stream, *, cancelled=lambda: False):
        with mutation_lock:
            check_cancelled(cancelled)
            path = self.relative(path)
            if not path or self._locate(path).exists():
                raise FileExistsError('Destination already exists.')
            target = self._guard(self._physical(path))
            staged = '/'.join(p for p in (path.rpartition('/')[0], '.create-' + uuid4().hex + Path(path).suffix) if p)
            temporary = self._guard(self._physical(staged))
            values = {}
            if isinstance(stream, CryptTransferStream) or getattr(stream, 'crypt_transfer', False):
                if stream.closed or stream.tell() != 0:
                    raise ValueError('Encrypted transfers require an unconsumed open stream.')
                fd, values = stream.transfer_source()
            else:
                try:
                    fd = stream.fileno()
                except (OSError, AttributeError):
                    fd = None
            owned = False
            try:
                with temporary.open('xb') as output:
                    owned = True
                    if fd is None:
                        legacy_text = Path(path).suffix.lower() in {'.txt', '.md', '.markdown', '.ini'}
                        limit = 1024 * 1024 if legacy_text else 32 * 1024 * 1024
                        data = read_up_to(stream, limit + 1, cancelled=cancelled)
                        if len(data) > limit:
                            raise ValueError('Document exceeds its buffer size limit.')
                        self.client.request('crypt_encode' if legacy_text else 'crypt_write_buffer', remote=self.remote, identity=self.identity,
                                            path=self.mapping(path), fd=output.fileno(), data=base64.b64encode(data).decode())
                    else:
                        with write_progress(self.client, output, stream, cancelled):
                            self.client.request('crypt_raw_write', remote=self.remote, identity=self.identity,
                                                path=self.mapping(path), fd=fd, output_fd=output.fileno(), **values)
                check_cancelled(cancelled)
                self.mapping(path)  # Revalidate the credential session before publication.
                rename_exclusive(temporary, target)
            finally:
                if owned:
                    temporary.unlink(missing_ok=True)


from services.documents.provider_documents import ProviderDocuments


class ManagedCopies(ProviderDocuments):
    """Compatibility adapter; all reads and writes use the resource provider."""


class DownloadedCryptFile(CryptContentProvider, LocalFiles):
    """One existing offline copy exposed as a movable resource, without migration."""
    private = True
    capabilities = ResourceCapabilities(rename=True, delete=True, replace=True)

    def document_readers(self):
        return self.copies

    def document_key(self, path):
        self.relative(path)
        return self.key

    def _ciphertext_temporary(self, path):
        self._physical(path)
        return self.copies._temporary(self.key)

    def __init__(self, copies, key):
        self.copies, self.key = copies, key
        record = copies.record(key)
        self.client, self.remote, self.identity = copies.client, record['remote'], record['identity']
        self._access = ResourceAccess(native_service(copies.client).credentials.capture(record['remote']))
        name = copies.client.request('crypt_describe', remote=record['remote'], identity=record['identity'], path=record['encrypted_path'])
        self._access.check()
        self.decoded_path = name
        self.name = Path(name).name
        super().__init__(copies._folder(key))

    @property
    def closed(self):
        return self._access.closed

    def acquire(self):
        return self._access.acquire()

    def close(self):
        self._access.close()

    def operation(self, cancelled):
        return self._access.operation(cancelled)

    def reopen(self):
        self._access.grant.check()
        provider = native_service(self.copies.client).localcrypt.open(OfflineCryptLocation(self.copies, self.key))
        try:
            self._access.grant.check()
        except BaseException:
            provider.close()
            raise
        return provider

    def _physical(self, path, directory=False):
        self._access.check()
        if self.relative(path) != self.name:
            raise ValueError('Choose the downloaded file.')
        return self.copies._data(self.key)

    def record(self, path):
        self._physical(path)
        return self.copies.record(self.key)

    @contextmanager
    def open(self, path):
        with self.operation(lambda: False):
            self._physical(path)
            if getattr(self.client, 'supports_streaming', False):
                physical = self.copies._data(self.key)
                with physical.open('rb') as encrypted, native_transfer(self.client, self.record(path), physical, encrypted) as stream:
                    yield stream
                return
            from contextlib import closing
            with closing(self.content_source(path)) as content, content.open(path) as stream:
                yield stream

    def rename(self, source, destination):
        from commonUtils.persistence import atomic_write_json
        with mutation_lock:
            self._physical(source)
            destination = self.relative(destination)
            if not destination:
                raise ValueError('A file name is required.')
            record = self.copies.record(self.key)
            result = self.copies.client.request('crypt_path', remote=record['remote'], identity=record['identity'], path=destination)
            record['encrypted_path'] = result['path']
            self._access.check()
            atomic_write_json(self.copies._folder(self.key) / 'record.json', record)
            self.decoded_path = destination
            self.name = Path(destination).name

    def remove_empty(self, path, revision):
        # Snapshot the record too: swapping its mapping invalidates the operation.
        super().remove_empty(path, revision)
        self.copies._folder(self.key).joinpath('record.json').unlink()
        self.copies._folder(self.key).rmdir()

    def entry(self, path):
        row = super().entry(path)
        row['revision'] = (row['revision'], self.copies._snapshot(self.key))
        return row


def encrypted_storage(root, client, remote, *, create=True):
    """Resolve an unscoped encrypted location without leaking its layout to hosts."""
    return native_service(client).localcrypt.open(LocalCryptLocation(
        collection_path(Path(root), True), remote, storage_root=root, create=create))


def encrypted_copies(provider):
    # Reader/editor access outlives the browser independently. Both remain bound
    # to the original generation and are revoked together by package locking.
    return ManagedCopies(provider)


def encrypted_document(provider, path):
    """Compatibility entry; host selection uses the provider's declared hook."""
    if isinstance(provider, (DownloadedCryptFile, CryptFiles)):
        return provider.document_readers(), path
    return None


def encrypted_library_sources(root, jobs, client, remotes):
    """Contribute unlocked encrypted collection roots to the generic catalogue."""
    from features.rclone.transfers.mobile.jobs import copy_target, loaded_copy_cipher, resolved_job
    sources, failures = [], 0
    if client is None:
        return sources, failures
    root = Path(root)
    for remote in remotes:
        try:
            identity = client.request('crypt_path', remote=remote, path='', directory=True)['identity']
            if (collection_path(root, True) / identity).is_dir():
                sources.append((encrypted_storage(root, client, remote), '', encrypted_copy_label(remote)))
            for job in jobs:
                job = resolved_job(client, job)
                cipher = loaded_copy_cipher(client, job)
                if (not job['crypt'] or (cipher or job['remote']) != remote
                        or (not cipher and client.connection_identity(remote) != job['identity'])):
                    continue
                physical = copy_target(root, job)
                if not physical.is_dir() or physical.is_symlink():
                    continue
                provider = native_service(client).localcrypt.open(LocalCryptLocation(
                    collection_path(root, True), remote, namespace=job['identity'], storage_root=root, create=False, cipher_identity=job['cipher_identity']))
                folder = provider.mapping(job['prefix'], directory=True, decode=True)
                sources.append((provider, folder, encrypted_copy_label(remote)))
        except (OSError, ValueError):
            failures += 1
    return sources, failures
