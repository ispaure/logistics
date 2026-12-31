"""Transport for one desktop paste using the same tablet script as the mobile bridge."""

from contextlib import contextmanager, nullcontext
import os
from pathlib import Path

from commonUtils.filesystem.pinned import read_pinned_file
from commonUtils.runtime.operations import check_cancelled
from ..archive import UUID
from ..batch import send_payload, verify_members
from ..ssh import list_snapshot, ssh_connection, ssh_stream


def transfer_command(action, batch, *, identity=None, parent='', ids=()):
    """Only canonical UUIDs and fixed actions may enter the shell command."""
    identity = identity or batch
    ids = ids or (identity,)
    if (action not in ('stage', 'publish', 'status') or len(ids) > 1024 or len(set(ids)) != len(ids)
            or (action == 'publish' and ids[0] != batch)
            or not all(UUID.fullmatch(value) for value in (identity, batch, *ids))
            or (parent and not UUID.fullmatch(parent))):
        raise ValueError('Invalid notebook transfer or destination.')
    script = Path(__file__).resolve().parents[5] / 'mobile_build/rclone_bridge/tablet_transfer.sh'
    return (f"action='{action}'\nbatch='{batch}'\nid='{identity}'\nparent='{parent}'\nids='{' '.join(ids)}'\n"
            + read_pinned_file(script, limit=65536, cancelled=lambda: False).decode('utf-8').replace('\r\n', '\n'))


class PayloadStream:
    """Tar needs a position even when writing to a non-seekable SSH pipe."""
    def __init__(self, output, cancelled):
        self.output, self.cancelled, self.position = output, cancelled, 0

    def tell(self):
        return self.position

    def write(self, data):
        check_cancelled(self.cancelled)
        written = self.output.write(data)
        if written != len(data):
            raise OSError('Incomplete SSH write.')
        self.position += written
        return written


@contextmanager
def open_route(endpoint, cancelled):
    host, port = endpoint
    session = ssh_connection(host, cancelled, port=port) if os.name == 'posix' else nullcontext()
    with session as connection:
        yield DesktopRoute(host, port, connection, cancelled)


class DesktopRoute:
    def __init__(self, host, port, connection, cancelled):
        self.host, self.cancelled = host, cancelled
        self.options = dict(port=port, connection=connection)

    def snapshot(self):
        return list_snapshot(self.host, self.cancelled, **self.options)

    def _request(self, command, writer=None):
        with ssh_stream(self.host, command, self.cancelled, input_writer=writer, **self.options) as stream:
            reply = stream.read(256)
        return reply.decode('ascii').strip()

    def stage(self, batch, target, candidate):
        command = transfer_command('stage', batch, identity=target.identity, parent=target.destination.identity)
        def write(stream):
            send_payload(candidate, target, PayloadStream(stream, self.cancelled))
        if self._request(command, write) != 'staged':
            raise OSError('The tablet did not confirm the staged notebook.')

    def publish(self, targets):
        command = transfer_command('publish', targets[0].identity, parent=targets[0].destination.identity,
                                   ids=tuple(t.identity for t in targets))
        if self._request(command) != 'published':
            raise OSError('The tablet did not confirm publication.')

    def status(self, batch):
        return self._request(transfer_command('status', batch))

    def verify(self, target, receipt, cancelled):
        if not UUID.fullmatch(target.identity):
            raise ValueError('Invalid notebook ID.')
        command = f"identity='{target.identity}'\n" + """set --
for item in "$identity" "$identity".*; do
    if [ -e "$item" ]; then set -- "$@" "$item"; fi
done
[ "$#" -gt 0 ] || exit 1
exec tar -cf - "$@"
"""
        with ssh_stream(self.host, command, cancelled, **self.options) as stream:
            verify_members(stream, target, receipt, cancelled)
