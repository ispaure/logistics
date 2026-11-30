"""A read-only, session-pinned tablet source for mobile Workspaces and Transfers."""

import base64
from dataclasses import dataclass, field
from io import BufferedReader, BytesIO
import re
import socket
from threading import Event, Lock
from zipfile import ZipFile

from commonUtils.runtime.operations import check_cancelled
from services.documents.storage import DocumentResource, document_remote
from ..remarkable_archive import UUID, metadata_inventory, verify_notebook_archive, write_notebook_members
from ..remarkable_store import TabletSnapshot

MOBILE_LIMIT = 16 * 1024 * 1024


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

    def snapshot(self):
        cancelled = self.retired.is_set
        with BufferedReader(self.read('remarkable_list', cancelled=cancelled)) as stream:
            metadata, observations = metadata_inventory(stream, cancelled)
        return TabletSnapshot.from_metadata(metadata, observations=observations, cancelled=cancelled)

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
        with output, self.read('remarkable_get', cancelled=stopped, id=identity) as stream:
            with ZipFile(output, 'w') as archive:
                write_notebook_members(stream, identity, archive, report, stopped, byte_limit=MOBILE_LIMIT)
            report(0, 0, 'Verifying notebook archive…')
            verify_notebook_archive(output, identity, stopped)
            report(0, 0, 'Saving and checking destination…')
            data = output.getvalue()
            DocumentResource.publish(destination, target, data, max_bytes=MOBILE_LIMIT, cancelled=stopped)
            progress(phase='Destination verified', done=len(data), total=len(data), files=1, total_files=1)
