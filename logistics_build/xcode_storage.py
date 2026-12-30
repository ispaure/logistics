"""Identify project-owned Xcode caches from Xcode's recorded workspace paths."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import datetime, timezone
from pathlib import Path
import plistlib
import re
import subprocess
import time

from build_manager.retention import linked, explicitly_pinned

GIB = 1024 ** 3
TEMP_ALIAS = Path('/tmp')


def temporary_path_aliases(path, temp_root):
    """Return the canonical spelling first, without resolving generated subpaths."""
    if TEMP_ALIAS == temp_root:
        return (path,)
    for prefix in (TEMP_ALIAS, temp_root):
        if path.parts[:len(prefix.parts)] == prefix.parts:
            relative = Path(*path.parts[len(prefix.parts):])
            return temp_root / relative, TEMP_ALIAS / relative
    return (path,)


def workspace(path):
    """Missing/corrupt metadata is not evidence of cache ownership."""
    try:
        metadata = path / 'info.plist'
        if linked(metadata) or metadata.stat().st_size > 262144:
            return None
        data = plistlib.loads(metadata.read_bytes())
        source = Path(data['WorkspacePath'])
        if not source.is_absolute() or '..' in source.parts:
            return None
        accessed = data.get('LastAccessedDate')
        stamp = accessed.replace(tzinfo=timezone.utc).timestamp() if isinstance(accessed, datetime) else 0
        return source, max(path.stat().st_mtime, stamp)
    except (OSError, ValueError, KeyError, TypeError, plistlib.InvalidFileException):
        return None


def source_snapshot(project, source):
    from logistics_build.locations import snapshot_parents
    for parent in snapshot_parents(project):
        try:
            name = source.relative_to(parent).parts[0]
        except (ValueError, IndexError):
            continue
        return parent / name if re.fullmatch('[0-9a-f]{64}', name) else None
    return None


def owned_workspace(project, source):
    """Only this checkout's generated projects, never another checkout by name."""
    # DerivedData is shared with unrelated projects. Reject those before
    # constructing snapshot paths or walking every ancestor via relative_to.
    if source.parts[:len(project.parts)] != project.parts or source.suffix != '.xcodeproj':
        return False
    snapshot = source_snapshot(project, source)
    # Snapshot builds generate their Xcode project inside the snapshot's own copy.
    bases = (snapshot / 'mobile_build',) if snapshot else ()
    for base in (*bases, project / 'mobile_build', project / 'Mobile'):
        try:
            relative = source.relative_to(base)
        except ValueError:
            continue
        return 'build' in relative.parts
    return False


def storage_group(project, *, cache_root=None, processes=None, now=None, pinned=explicitly_pinned):
    temp_root = TEMP_ALIAS.resolve()
    project = temporary_path_aliases(Path(project).absolute(), temp_root)[0]
    cache_root = Path(cache_root) if cache_root is not None else Path.home() / 'Library/Developer/Xcode/DerivedData'
    now = time.time() if now is None else now
    dynamic_processes = processes is None
    if processes is None:
        # A failed process inventory is a failed safety check, not an idle host.
        processes = subprocess.check_output(['/bin/ps', '-Ao', 'command='], text=True, timeout=15)
    lines = processes.splitlines()

    def workspace_info(path):
        info = workspace(path)
        if info:
            source, accessed = info
            return temporary_path_aliases(source, temp_root)[0], accessed

    def eligible(path):
        # Ownership and age come from the folder itself. Check them first so the
        # fresh process inventory runs only for Logistics candidates, not for
        # every unrelated DerivedData folder on this Mac.
        info = workspace_info(path)
        if not info:
            return False
        source, accessed = info
        if not owned_workspace(project, source) or now - accessed < 3600:
            return False
        current = lines
        if dynamic_processes:
            try:
                current = subprocess.check_output(['/bin/ps', '-Ao', 'command='], text=True, timeout=15).splitlines()
            except (OSError, subprocess.SubprocessError):
                return False
        # Xcode cannot have a deleted project open, so its caches stay eligible.
        if source.exists() and any('/Xcode.app/Contents/MacOS/Xcode' in line or
               re.search(r'/Xcode[^/]*\.app/Contents/MacOS/Xcode(?:\s|$)', line) for line in current):
            return False
        snapshot = source_snapshot(project, source)
        # A workflow retains its source and signed packages, not rebuildable
        # compiler caches. Explicit user pins still protect both.
        if snapshot and snapshot.exists() and pinned(snapshot):
            return False
        scopes = tuple(map(str, temporary_path_aliases(snapshot or source, temp_root)))
        if any(('xcodebuild' in line or 'briefcase' in line) and
               (any(scope in line for scope in scopes) or str(path) in line) for line in current):
            return False
        return True

    def lock_path(path):
        info = workspace_info(path)
        snapshot = source_snapshot(project, info[0]) if info else None
        return snapshot.with_suffix('.lock') if snapshot else cache_root / ('.' + path.name + '.retention.lock')

    return dict(root=cache_root, eligible=eligible, lock_path=lock_path, ownership_files=('info.plist',))


def access_order(path):
    info = workspace(path)
    return (info[1] if info else path.stat().st_mtime, path.name)
