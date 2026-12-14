"""Resolve a user-owned delegation grant and constrain model tool dispatch."""

from copy import deepcopy
from hashlib import sha256
from ipaddress import ip_address
import json
import os
from pathlib import Path
import stat
from urllib.parse import urlsplit

from PySide6.QtCore import QUrl
from features.ide.projects.registrations import Project, ProjectStore
from ..agent.changes import file_change
from ..conversations.records import base_url
from ..agent.project_tools import EDIT_TOOL, MAX_FILE_BYTES, TOOLS, ProjectTools, project_snapshot
from ..conversations.screenshots import MAX_IMAGE_INPUT, MAX_IMAGES, decode_image_file, encode_screenshot
from .files import Denied, ScopedFiles, relative_path


def destination(url):
    """Use the same strict URL interpretation as the HTTP transport."""
    url = base_url(url)
    parsed = QUrl(url, QUrl.ParsingMode.StrictMode)
    parts = urlsplit(url)
    if (not parsed.isValid() or not parts.netloc.isascii() or '@' in parts.netloc
            or '%' in parts.netloc or '\\' in url or parsed.host().lower() != parts.hostname
            or parsed.hasQuery() or parsed.hasFragment()):
        raise Denied('Invalid saved server destination.')
    host = parsed.host().lower()
    if host == 'localhost':
        return url, True
    try:
        local = ip_address(host).is_loopback
    except ValueError:
        local = False
    return url, local


def load_policy(store):
    path = store.root / 'delegation.json'
    if not path.exists():
        return {}
    if store.root.is_symlink() or path.is_symlink() or not path.is_file():
        raise Denied('Invalid delegation approval file.')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    with os.fdopen(os.open(path, flags), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or os.name == 'posix' and (info.st_uid != os.getuid() or info.st_mode & 0o022)):
            raise Denied('Use a user-owned approval file writable only by its owner.')
        content = stream.read(65537)
    if len(content) > 65536:
        raise Denied('Delegation approvals exceed 64 KiB.')
    policy = json.loads(content)
    if not isinstance(policy, dict) or any(not isinstance(v, dict) for v in policy.values()):
        raise Denied('Invalid delegation approvals.')
    return policy


def resolve_scope(store, profile, grant, policy, *, check_targets=True):
    url, local = destination(profile['base_url'])
    if grant is None:
        entry = {}
    else:
        entry = policy.get('grants', {}).get(grant)
        if (not isinstance(entry, dict) or entry.get('profile_id') != profile['id']
                or entry.get('base_url') != url):
            raise Denied('No grant matches this profile and destination.')
    if not local and entry.get('remote') is not True:
        raise Denied('The selected remote destination requires an exact grant.')
    if set(entry) - {'profile_id', 'base_url', 'remote', 'root', 'project_id', 'read', 'edit', 'text', 'images'}:
        raise Denied('Unknown field in the delegation grant.')
    if any(type(entry.get(key, False)) is not bool for key in ('read', 'remote')):
        raise Denied('Invalid boolean in delegation grant.')
    names = {}
    for key in ('edit', 'text', 'images'):
        values = entry.get(key, [])
        if not isinstance(values, list) or len(values) > (MAX_IMAGES if key == 'images' else 24):
            raise Denied('Invalid named files in delegation grant.')
        names[key] = [relative_path(name).as_posix() for name in values]
        if len(names[key]) != len(set(names[key])):
            raise Denied('Duplicate named file in delegation grant.')
    scope = dict(profile_id=profile['id'], destination=url, remote=not local, root=None, project_id=None,
                 read=entry.get('read', False), **names)
    if not (scope['read'] or any(names.values())):
        return scope, None
    scope.update(root=entry.get('root'), project_id=entry.get('project_id'))
    tools = bind_files(store, scope, check_targets=check_targets)
    scope['root_identity'] = list(tools.filesystem.identity)
    return scope, tools


def bind_files(store, scope, *, check_targets):
    root = scope['root']
    if not isinstance(root, str) or not Path(root).is_absolute():
        raise Denied('File permissions require an approved absolute root.')
    project = Project(Path(root).name, root)
    if scope['project_id'] is not None:
        project = ProjectStore(store.root.parent / 'IDE' / 'workspace.json').projects.get(scope['project_id'])
        if project is None or Path(project.root_path).expanduser() != Path(root):
            raise Denied('The registered project does not match the approved root.')
    try:
        files = ScopedFiles(project, store.root.parent)
        if check_targets:
            for key in ('text', 'images', 'edit'):
                for name in scope[key]:
                    files.check(name, regular=True)
    except OSError as error:
        raise Denied('The approved folder or named file is unavailable or linked.') from error
    return ScopedTools(project, scope, files)


PROPOSAL = deepcopy(EDIT_TOOL)
PROPOSAL['function'].update(name='propose_edit', description=(
    'Preview one unique exact replacement in a named edit target. Read its version first. '
    'Use LF newlines. Applying the proposed diff requires separate user approval.'))


class ScopedTools(ProjectTools):
    def __init__(self, project, scope, files):
        super().__init__(project, allow_edits=bool(scope['edit']), edit_dispatch=self.propose)
        self.scope = scope
        self.filesystem = files
        self.proposals = {}
        self.conflicts = set()
        self.denied = False

    @property
    def specs(self):
        if self.scope['read']:
            specs = list(TOOLS)
        elif self.allow_edits:
            specs = [TOOLS[2]]
        else:
            specs = []
        if self.allow_edits:
            specs.append(PROPOSAL)
        return specs

    def path(self, relative):
        return self.filesystem.check(relative)

    def walk(self):
        return self.filesystem.walk()

    def disk_snapshot(self, relative):
        content = self.filesystem.read(relative, MAX_FILE_BYTES)
        plan = self.proposals.get(relative)
        snapshot = project_snapshot(content, self.root / relative)
        if plan:
            if snapshot.digest.hex() != plan['revision']:
                raise ValueError('The preview baseline changed.')
            snapshot = project_snapshot(snapshot.encode(plan['after']), snapshot.path)
        return snapshot

    def propose(self, tools, args, cancelled):
        path = args['path']
        try:
            snapshot, changed, _ = self.replacement(args)
        except (OSError, ValueError):
            self.conflicts.add(path)
            raise
        self.conflicts.discard(path)
        if cancelled():
            raise ValueError('Proposal cancelled.')
        prior = self.proposals.get(path)
        before = prior['before'] if prior else snapshot.text
        revision = prior['revision'] if prior else snapshot.digest.hex()
        change = file_change(path, before, changed)
        if change['patch']:
            self.proposals[path] = dict(**change, before=before, after=changed, revision=revision)
        else:
            self.proposals.pop(path, None)
        self.reads.pop(path, None)
        return dict(path=path, proposed=True)

    def execute(self, name, arguments, cancelled=lambda: False):
        # Check the actual dispatch as well as the schema sent to the server.
        if self.denied:
            return '{"error":"Access denied."}'
        try:
            if name not in {spec['function']['name'] for spec in self.specs}:
                raise Denied('Tool unavailable.')
            args = json.loads(arguments)
            if name in ('read_file', 'propose_edit') and isinstance(args, dict):
                path = args.get('path')
                if (name == 'propose_edit' or not self.scope['read']) and path not in self.scope['edit']:
                    raise Denied('File is outside the named edit targets.')
                self.path(path)
        except (OSError, ValueError, TypeError):
            self.denied = True
            return '{"error":"Access denied."}'
        return super().execute('edit_file' if name == 'propose_edit' else name, arguments, cancelled)

    def attachments(self, prompt):
        for name in self.scope['text']:
            text = self.filesystem.read(name, 65536).decode('utf-8-sig')
            if '\0' in text:
                raise Denied('Text attachments must contain UTF-8 text.')
            prompt += f'\n\nAttached file: {name}\n{text}'
            if len(prompt.encode()) > 65536:
                raise Denied('Draft and text attachments exceed 64 KiB.')
        images = [encode_screenshot(decode_image_file(self.filesystem.read(name, MAX_IMAGE_INPUT)))
                  for name in self.scope['images']]
        return prompt, images


def preview_id(run_id, scope, changes):
    data = json.dumps([run_id, scope, changes], ensure_ascii=True, sort_keys=True).encode()
    return sha256(data).hexdigest()
