"""A session-pinned tablet source and create-only send route for mobile Workspaces."""

import base64
import os
from dataclasses import dataclass, field
from io import BufferedReader, BytesIO
from pathlib import PurePosixPath
import re
import socket
from threading import Event, Lock
from zipfile import ZipFile

from commonUtils.runtime.operations import check_cancelled
from commonUtils.runtime.resources.paths import resource_path
from services.documents.storage import DocumentResource, document_remote
from ..remarkable_archive import UUID, metadata_inventory, verify_notebook_archive, write_notebook_members
from ..notebook import MAX_EXPANDED, TABLET_MAX_ARCHIVE
from ..remarkable_store import TabletSnapshot

# Metadata listings return through JSON; notebooks stream through unnamed
# temporary files. Archives share the desktop send limit (128 MiB compressed,
# 256 MiB expanded), and STREAM_LIMIT bounds the uncompressed tar stream.
MOBILE_LIMIT = 16 * 1024 * 1024
ARCHIVE_LIMIT = TABLET_MAX_ARCHIVE
STREAM_LIMIT = 320 * 1024 * 1024


@dataclass(frozen=True)
class TabletMoveFolders:
    """Browse valid upload folders by UUID while displaying their titles."""

    session: object
    snapshot: TabletSnapshot
    root = PurePosixPath('/')
    private = False
    remote_storage = True
    relative = staticmethod(resource_path)

    def destination(self, path):
        from ..remarkable_send import SendDestination
        identity = self.relative(path).rpartition('/')[2]
        destination = SendDestination.from_snapshot(self.snapshot, identity)
        if destination is None or '/'.join(key for key, _ in destination.folders if key) != path:
            raise ValueError('Choose a folder on the connected tablet.')
        return destination

    def list(self, path='', *, cancelled=lambda: False):
        destination = self.destination(path)
        rows = []
        for key in self.snapshot.children[destination.identity]:
            check_cancelled(cancelled)
            entry = self.snapshot.entries[key]
            if entry.directory:
                child = '/'.join(p for p in (path, key) if p)
                try:
                    self.destination(child)
                except ValueError:
                    continue
                rows.append(dict(path=child, name=entry.title, directory=True, size=0, modified=''))
        return rows


def tablet_endpoint(host, port):
    host, port = host.strip(), str(port).strip()
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9.:-]{0,252}', host):
        raise ValueError('Enter the tablet IP address or hostname.')
    if not re.fullmatch(r'[0-9]{1,5}', port) or not 1 <= int(port) <= 65535:
        raise ValueError('Enter an SSH port between 1 and 65535.')
    return host, str(int(port))


@dataclass(eq=False)
class TabletSession:
    client: object
    endpoint: tuple
    fingerprint: str
    password: str = field(repr=False)
    retired: Event = field(default_factory=Event, init=False, repr=False)

    _lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _signals: set = field(default_factory=set, init=False, repr=False)

    def close(self):
        with self._lock:
            if self.retired.is_set():
                return
            self.retired.set()
            self.password = ''
            for signal in self._signals:
                signal.shutdown(socket.SHUT_WR)

    def request(self, action, **values):
        host, port = self.endpoint
        reader, signal = socket.socketpair()
        with reader, signal:
            with self._lock:
                check_cancelled(self.retired.is_set)
                self._signals.add(signal)
                if action != 'remarkable_probe':
                    values.update(password=self.password, expected=self.fingerprint)
            try:
                return self.client.request(action, host=host, port=port, fd=reader.fileno(), **values)
            finally:
                with self._lock:
                    self._signals.discard(signal)

    def probe(self):
        value = self.request('remarkable_probe')
        if not isinstance(value, str) or not re.fullmatch(r'SHA256:[A-Za-z0-9+/]{43}', value):
            raise ValueError('The SSH transport returned an invalid host fingerprint.')
        return value

    def read(self, action, *, cancelled, **values):
        check_cancelled(cancelled)
        encoded = self.request(action, **values)
        check_cancelled(cancelled)
        if not isinstance(encoded, str) or len(encoded) > 4 * ((MOBILE_LIMIT + 2) // 3):
            raise ValueError('The tablet response exceeds the mobile retrieval limit.')
        data = base64.b64decode(encoded, validate=True)
        if len(data) > MOBILE_LIMIT:
            raise ValueError('The tablet response exceeds the mobile retrieval limit.')
        return BytesIO(data)

    def receive(self, identity, consume, cancelled):
        """Stream one notebook's members as tar through a pipe into ``consume``.

        Nothing from the tablet is written to storage before the destination
        provider encrypts it. The reader drains after ``consume`` returns or
        fails, so the native writer never blocks on an abandoned pipe.
        """
        import os
        from threading import Thread
        check_cancelled(cancelled)
        read_fd, write_fd = os.pipe()
        result, failure = [], []

        def read():
            pipe = _PipeReader(read_fd)
            try:
                result.append(consume(pipe))
            except BaseException as error:
                failure.append(error)
            finally:
                try:
                    while pipe.read(1 << 16):
                        pass
                finally:
                    os.close(read_fd)
        reader = Thread(target=read, name='Logistics tablet retrieval')
        reader.start()
        try:
            written = self.request('remarkable_get', id=identity, output_fd=write_fd)
        finally:
            os.close(write_fd)
            reader.join()
        if failure:
            raise failure[0]
        check_cancelled(cancelled)
        if type(written) is not int or not 0 <= written <= STREAM_LIMIT:
            raise ValueError('The tablet response exceeds the mobile retrieval limit.')
        return result[0]

    def snapshot(self):
        cancelled = self.retired.is_set
        with BufferedReader(self.read('remarkable_list', cancelled=cancelled)) as stream:
            metadata, observations = metadata_inventory(stream, cancelled)
        return TabletSnapshot.from_metadata(metadata, observations=observations, cancelled=cancelled)

    def verify_moved_notebook(self, target, receipt, cancelled):
        """Read back the published content before the caller removes its source."""
        from hashlib import sha256
        import tarfile
        from commonUtils.runtime.streams import iter_chunks
        from ..remarkable_send import verified_target

        original = receipt.document_id
        expected = {target.identity + member.name[len(original):]: member for member in receipt.members
                    if member.name.startswith((original + '.', original + '/'))
                    and member.name != original + '.metadata'}

        def verify(stream):
            with tarfile.open(fileobj=stream, mode='r|') as archive:
                for entry in archive:
                    check_cancelled(cancelled)
                    member = expected.pop(entry.name, None)
                    if member is None:
                        continue
                    if not entry.isfile() or entry.size != member.size:
                        raise ValueError('The tablet returned a changed notebook member.')
                    digest = sha256()
                    with archive.extractfile(entry) as content:
                        for chunk in iter_chunks(content, cancelled=cancelled):
                            digest.update(chunk)
                    if digest.hexdigest() != member.sha256:
                        raise ValueError('The tablet returned a changed notebook member.')
            if expected:
                raise ValueError('The tablet copy is missing notebook members.')

        self.receive(target.identity, verify, cancelled)
        if not verified_target(self.snapshot(), target, directory=False):
            raise ValueError('The tablet copy changed after publication.')

    def retrieve(self, identity, destination, target, cancelled, progress):
        if not UUID.fullmatch(identity):
            raise ValueError('Reconnect and select the notebook again.')
        if not target.lower().endswith('.rmdoc'):
            raise ValueError('Choose a filename ending in .rmdoc.')
        if document_remote(destination):
            raise ValueError('Choose a writable device folder.')
        def stopped():
            return self.retired.is_set() or cancelled()
        def report(done, total, phase):
            progress(phase=phase, done=done, total=total, files=0, total_files=1)
        report(0, 0, 'Reading notebook from tablet…')
        output = BytesIO()

        def consume(stream):
            with ZipFile(output, 'w') as archive:
                write_notebook_members(stream, identity, archive, report, stopped, byte_limit=MAX_EXPANDED)
        with output:
            self.receive(identity, consume, stopped)
            if output.tell() > ARCHIVE_LIMIT:
                raise ValueError('This notebook exceeds the 128 MiB retrieval limit.')
            report(0, 0, 'Verifying notebook archive…')
            verify_notebook_archive(output, identity, stopped)
            report(0, 0, 'Saving and checking destination…')
            data = output.getvalue()
            DocumentResource.publish(destination, target, data, max_bytes=ARCHIVE_LIMIT, cancelled=stopped)
            progress(phase='Destination verified', done=len(data), total=len(data), files=1, total_files=1)


SETTINGS_HINT = 'Check Settings → reMarkable and fix the address, port or saved passwords there.'


class TabletSetupError(ValueError):
    """The saved settings cannot reach or sign in to the connected tablet."""


def login_failed(error):
    return 'login failed' in str(error).lower()


def connect_saved(client, settings, *, valid=lambda: True, on_session=lambda session: None):
    """Identify the tablet by host key, then try only passwords saved for that key.

    Returns ``(session, snapshot, saved_tablet)``. A password is never sent to a
    host whose fingerprint was not verified from Settings. ``on_session`` receives
    each session before it is used so its owner can retire it on disconnect.
    """
    from .tablet_credentials import TabletSettings
    if not isinstance(settings, TabletSettings):
        raise TypeError('Choose saved tablet settings.')
    try:
        endpoint = tablet_endpoint(settings.host, settings.port)
    except ValueError as error:
        raise TabletSetupError(f'{error} {SETTINGS_HINT}') from error
    if not settings.tablets:
        raise TabletSetupError('No tablet root passwords are saved. Add your tablet in Settings → reMarkable.')
    probe = TabletSession(client, endpoint, '', '')
    on_session(probe)
    try:
        fingerprint = probe.probe()
    except OSError as error:
        raise TabletSetupError(f'Could not reach a tablet at {endpoint[0]} (port {endpoint[1]}). '
                               f'Connect it by USB or Wi-Fi. {SETTINGS_HINT}') from error
    except ValueError as error:
        raise TabletSetupError(f'{error} {SETTINGS_HINT}') from error
    finally:
        probe.close()
    candidates = settings.candidates(fingerprint)
    if not candidates:
        raise TabletSetupError(
            f'The connected tablet ({fingerprint}) does not match any verified tablet. '
            'Open Settings → reMarkable, then add or verify this tablet while it is connected.')
    failure = None
    for saved in candidates:
        if not valid():
            return None
        session = TabletSession(client, endpoint, fingerprint, saved.password)
        on_session(session)
        try:
            return session, session.snapshot(), saved
        except (OSError, ValueError) as error:
            session.close()
            if not login_failed(error):
                raise
            failure = error
    raise TabletSetupError('The tablet rejected the saved root password'
                           + ('s' if len(candidates) > 1 else '') + '. ' + SETTINGS_HINT) from failure


def send_payload(candidate, target, output, *, now_ms=None):
    """Re-key a prepared RMDOC to the fresh target UUID as a bounded tar stream.

    Only the document's own members move; the source ID is never written. The
    metadata takes the confirmed title and folder, as the desktop route requires.
    """
    import json
    import tarfile
    import time
    original = candidate.receipt.document_id
    if not UUID.fullmatch(target.identity) or target.identity == original:
        raise ValueError('Choose the notebook again; the send ID is invalid.')
    start = output.tell()
    with ZipFile(BytesIO(candidate.archive)) as archive, tarfile.TarFile(fileobj=output, mode='w', format=tarfile.USTAR_FORMAT) as tar:
        seen = False
        for info in archive.infolist():
            name = info.filename
            if info.is_dir():
                continue
            parts = name.split('/')
            if name.startswith('/') or '\\' in name or any(part in ('', '.', '..') for part in parts):
                raise ValueError('The notebook archive has unsafe member paths.')
            root = parts[0]
            if root != original and not root.startswith(original + '.'):
                continue  # Root .template files are tablet assets, not notebook members.
            if info.file_size > STREAM_LIMIT:
                raise ValueError('The notebook exceeds the 128 MiB send limit.')
            data = archive.read(info)
            renamed = target.identity + name[len(original):]
            if name == original + '.metadata':
                metadata = json.loads(data)
                metadata.update(visibleName=target.title, parent=target.destination.identity,
                                lastModified=str(now_ms if now_ms is not None else int(time.time() * 1000)),
                                deleted=False, metadatamodified=True, modified=True, synced=False)
                data = json.dumps(metadata, ensure_ascii=False, indent=4).encode('utf-8')
                seen = True
            member = tarfile.TarInfo(renamed)
            member.size = len(data)
            member.mode = 0o644
            tar.addfile(member, BytesIO(data))
            if output.tell() - start > STREAM_LIMIT:
                raise ValueError('The notebook exceeds the 128 MiB send limit.')
        if not seen:
            raise ValueError('The notebook has no metadata record.')
        # Last member: the tablet refuses a stream that was cut before it.
        tar.addfile(tarfile.TarInfo(target.identity + '.sendcomplete'), BytesIO())
    size = output.tell() - start
    if size > STREAM_LIMIT:
        raise ValueError('The notebook exceeds the 128 MiB send limit.')
    return size


class TabletSendRoute:
    """The desktop QualifiedSendRoute contract over the session-pinned SSH bridge.

    The tablet rechecks the fresh ID and folder after Xochitl stops, publishes
    from a same-filesystem stage in a detached systemd job and rolls back on
    failure. A refusal is settled; anything else is resolved by Send Status.
    """

    def __init__(self, session):
        self.session = session

    def publish(self, target, candidate, *, keep_both, report, cancelled):
        from ..remarkable_send import SendDestination, SendRejected
        check_cancelled(cancelled)
        snapshot = self.session.snapshot()
        if (SendDestination.from_snapshot(snapshot, target.destination.identity) != target.destination
                or target.identity in snapshot.inventory or target.identity == candidate.receipt.document_id):
            raise SendRejected('The tablet folder changed. Refresh and choose the folder again.')
        if not keep_both and any(snapshot.entries[key].title.casefold() == target.title.casefold()
                                 for key in snapshot.children[target.destination.identity]):
            raise SendRejected('An item in this folder already has this name. Refresh and choose again.')
        check_cancelled(cancelled)
        report(0, 0, 'Sending notebook to the tablet…')
        self.submit(target, candidate)
        report(0, 0, 'Waiting for the tablet to reopen…')

    def submit(self, target, candidate):
        """Stream the payload through a pipe so decrypted bytes never reach storage.

        The reader end stays open and is drained after the request, so the
        writer can never block forever or write to a closed pipe.
        """
        import os
        from threading import Thread
        from ..remarkable_send import SendRejected
        read_fd, write_fd = os.pipe()
        failure = []

        def write():
            try:
                send_payload(candidate, target, _PipeWriter(write_fd))
            except Exception as error:  # Reported after the request settles.
                failure.append(error)
            finally:
                os.close(write_fd)
        writer = Thread(target=write, name='Logistics tablet send')
        writer.start()
        try:
            result = self.session.request('remarkable_send', id=target.identity,
                                          path=target.destination.identity, input_fd=read_fd)
        except (OSError, ValueError) as error:
            _drain(read_fd, writer)
            if failure:
                error = failure[0]
            # A tablet-side refusal removes its stage before replying; settle it.
            try:
                settled = self.status(target) == 'absent'
            except (OSError, ValueError):
                settled = False
            if settled:
                raise SendRejected(str(error)) from error
            raise
        except BaseException:
            _drain(read_fd, writer)
            raise
        _drain(read_fd, writer)
        if result != 'published':
            raise OSError('The tablet did not confirm the send.')

    def status(self, target):
        value = self.session.request('remarkable_send_status', id=target.identity)
        if value not in {'absent', 'busy', 'present'}:
            raise ValueError('The tablet returned an invalid send status.')
        return value

    def confirm_absent(self, target, *, cancelled):
        check_cancelled(cancelled)
        return self.status(target) == 'absent'


class _PipeWriter:
    """A write-only pipe end with the position tarfile expects."""

    def __init__(self, fd):
        self.fd, self.position = fd, 0

    def write(self, data):
        view = memoryview(data)
        while view:
            view = view[os.write(self.fd, view):]
        self.position += len(data)
        return len(data)

    def tell(self):
        return self.position


class _PipeReader:
    """A read-only pipe end for streaming tar extraction."""

    def __init__(self, fd):
        self.fd = fd

    def read(self, size=-1):
        if size is None or size < 0:
            chunks = []
            while chunk := os.read(self.fd, 1 << 16):
                chunks.append(chunk)
            return b''.join(chunks)
        return os.read(self.fd, size)


def _drain(read_fd, writer):
    import os
    try:
        while os.read(read_fd, 1 << 16):
            pass
    finally:
        writer.join()
        os.close(read_fd)
