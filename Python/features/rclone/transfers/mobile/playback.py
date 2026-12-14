"""Consume the native Pull writer's private, attempt-scoped receipt pipe."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
import base64
import json
import os
from threading import Thread
from types import SimpleNamespace

from commonUtils.runtime.resources.paths import resource_path
from features.rclone.credentials.mobile.session_privacy import remote_privacy_gate


@contextmanager
def native_receipts(listing, root, client, job, *, staged):
    gate = remote_privacy_gate(client, job['remote'], job['identity'])
    saved = any(r.get('saved') and r.get('identities', {}).get(job['remote']) == job['identity']
                for r in client.package_records)
    authority = SimpleNamespace(private=True, session_only=not saved, privacy_gate=gate)
    read_fd, write_fd = os.pipe()

    def receive():
        active = {}
        with os.fdopen(read_fd, 'rb') as reader:
            for line in reader:
                try:
                    row = json.loads(line)
                    event = row['event']
                    with listing.changed:
                        if event == 'block':
                            member = active[row['id']]
                            member.hashes.append(bytes.fromhex(row['digest']))
                            member.prefix += member.block_size
                            if member.local.is_file() and member.local.parent.resolve() == member.local.parent:
                                stat = member.local.lstat()
                                if member.inode is None:
                                    member.inode = [stat.st_dev, stat.st_ino]
                                member.inspect_header()
                                # The native backend may still be flushing its first block.
                                if not member.playable and member.box_offset < 0:
                                    member.box_offset = 0
                            listing.changed.notify_all()
                            continue
                        if event == 'failed':
                            member = active.pop(row['id'], None)
                            if member and listing.files.get(member.name) is member:
                                listing.discard(member)
                            continue
                        name = resource_path(row['name'])
                        if event == 'start':
                            member = listing.member(name, row['size'], authority)
                            member.block_size = 1024 * 1024
                            member.native_stage = True
                            def fetch(start, count, key=row.get('key')):
                                data = client.request('mirror_playback_range', key=key, offset=start, count=count)
                                return base64.b64decode(data, validate=True)
                            member.begin(root / resource_path(row['stage']), None, fetch if row.get('key') else None)
                            active[row['id']] = member
                        elif event == 'finished':
                            local = root / name
                            info = local.lstat()
                            if (local.resolve(strict=True) != local or (row['dev'], row['ino'], row['size'], row['mtime']) !=
                                    (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)):
                                continue
                            member = listing.files.get(name) or listing.member(name, info.st_size, authority)
                            member.ready(local, info, published=not staged)
                except (KeyError, OSError, ValueError):
                    # Optional observation never changes the transfer outcome.
                    continue

    worker = Thread(target=receive, name='Logistics transfer video receipts')
    worker.start()
    try:
        yield {'output_fd': write_fd}
    finally:
        os.close(write_fd)
        worker.join()
