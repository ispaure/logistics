"""Private run evidence and separately authorized, checkpointed publication."""

from contextlib import contextmanager
from hashlib import sha256

from commonUtils.persistence import atomic_write_bytes, atomic_write_json
from ..conversations.qt_lock_files import lock_file
from ..conversations.records import identity
from ..agent.project_tools import MAX_FILE_BYTES
from ..agent.undo import reverse_patch
from .files import Denied
from .scope import bind_files, preview_id, resolve_scope


class Conflict(ValueError):
    pass


class Run:
    def __init__(self, store, key):
        self.store = store
        self.key = identity(key)
        self.folder = store.root / 'cli-runs' / key

    def check_folder(self):
        if self.folder.parent.is_symlink() or self.folder.is_symlink() or self.store.root.is_symlink():
            raise Denied('Invalid private run folder.')

    def create(self):
        self.check_folder()
        self.folder.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.folder.mkdir(mode=0o700)

    def save(self, name, value):
        atomic_write_json(self.folder / name, value, max_bytes=32 * 1024 * 1024)

    def record(self):
        self.check_folder()
        path = self.folder / 'record.json'
        if path.is_symlink():
            raise Denied('Invalid run record.')
        return self.store._read(path)

    @contextmanager
    def write_lock(self):
        self.check_folder()
        lock = lock_file(self.folder.parent / 'publication.lock')
        lock.setStaleLockTime(0)
        if not lock.tryLock(0):
            raise Conflict('Another delegation write is in progress.')
        try:
            yield
        finally:
            lock.unlock()

    def finish(self, grant, scope, changes):
        if not changes:
            return {}
        digest = preview_id(self.key, scope, changes)
        record = dict(grant=grant, scope=scope, changes=changes, digest=digest,
                      states={change['path']: 'preview' for change in changes})
        diff = self.folder / 'preview.diff'
        atomic_write_bytes(diff, ''.join(change['patch'] for change in changes).encode(), file_mode=0o600)
        self.save('record.json', record)
        return dict(diff_ref=str(diff), preview_digest=digest, proposed_paths=list(record['states']))

    def publish(self, action, policy, result, cancelled):
        with self.write_lock():
            record = self.record()
            approved = policy.get(action, {}).get(self.key)
            digest = preview_id(self.key, record['scope'], record['changes'])
            if approved != digest or record['digest'] != digest:
                raise Denied(f'The user must authorize this run and preview digest for {action}.')
            diff = self.folder / 'preview.diff'
            expected = ''.join(change['patch'] for change in record['changes']).encode()
            if diff.is_symlink() or not diff.is_file():
                raise Conflict('The saved preview is unavailable.')
            with diff.open('rb') as stream:
                if stream.read(len(expected) + 1) != expected:
                    raise Conflict('The saved diff no longer matches the preview.')
            scope = record['scope']
            if action == 'undo':
                # A separate approval binds the original targets. Revoking model
                # access or removing a server must not strand an applied change.
                tools = bind_files(self.store, scope, check_targets=False)
                if list(tools.filesystem.identity) != scope['root_identity']:
                    raise Denied('The original folder has changed.')
            else:
                profile = next((item for item in self.store.profiles() if item['id'] == scope['profile_id']), None)
                if profile is None:
                    raise Denied('The approved profile is unavailable.')
                current, tools = resolve_scope(self.store, profile, record['grant'], policy, check_targets=False)
                if scope != current or not tools:
                    raise Denied('The destination or file grant changed since preview.')
            result.update(diff_ref=str(self.folder / 'preview.diff'), preview_digest=digest)
            states = record['states']
            old_state, done = ('preview', 'applied') if action == 'apply' else ('applied', 'undone')
            # An uncertain checkpoint can only be settled by matching the exact
            # before/after bytes of the operation that was underway.
            pending = record.get('pending')
            if pending:
                path = pending['path']
                snapshot = tools.disk_snapshot(path)
                if snapshot.digest.hex() == pending['after']:
                    states[path] = pending['done']
                elif snapshot.digest.hex() != pending['before']:
                    raise Conflict('An interrupted write conflicts with subsequent changes.')
                del record['pending']
                self.save('record.json', record)
            if action == 'apply' and 'undone' in states.values():
                raise Conflict('This run has already been undone.')
            plans = []
            for change in record['changes']:
                path = change['path']
                if states[path] != old_state:
                    continue
                if path not in scope['edit']:
                    raise Denied('Change is outside the approved edit targets.')
                try:
                    snapshot = tools.disk_snapshot(path)
                    if action == 'undo':
                        text = reverse_patch(snapshot.text, change['patch'])
                    else:
                        if snapshot.digest.hex() != change['revision']:
                            raise Conflict('Preview revision changed.')
                        text = change['after']
                    content = snapshot.encode(text)
                    if len(content) > MAX_FILE_BYTES or not tools.path(path).stat().st_mode & 0o222:
                        raise Conflict('Target exceeds the edit limit or is read-only.')
                except (ValueError, OSError) as error:
                    raise Conflict(f'Conflict in {path}.') from error
                plans.append((path, snapshot, content))
            if not plans:
                if done not in states.values():
                    raise Conflict('There are no applied changes to undo.')
                result.update(status=done, result='Already ' + done + '.')
                return
            for path, snapshot, content in plans:
                if cancelled():
                    result.update(status='partial_write' if result['changed_paths'] else 'cancelled',
                                  result='Publication cancelled.')
                    return
                record['pending'] = dict(path=path, before=snapshot.digest.hex(),
                                         after=sha256(content).hexdigest(), done=done)
                self.save('record.json', record)
                try:
                    tools.filesystem.replace(path, snapshot.original, content)
                except (OSError, ValueError) as error:
                    raise Conflict(f'Could not publish {path}.') from error
                result['changed_paths'].append(path)
                states[path] = done
                del record['pending']
                self.save('record.json', record)
            result.update(status=done, result=f'{len(plans)} file(s) {done}.')
