"""Where Logistics keeps toolchains, run state and checkout-local records.

Toolchains are re-downloadable and live in the per-user cache that Build
Deployment Manager assigns to this project ID, outside every checkout. Worktrees
share one copy and the operating system may clear it; the tooling action
reinstalls anything missing. Counters, settings and device catalogs stay in the
checkout's mobile_build/.tools records, and run state stays under tmp/.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import os
from pathlib import Path
import sys

PROJECT_ID = 'io.github.ispaure.logistics'
# The Manager passes its request tools_directory through this variable; tests set it too.
TOOLS_ENVIRONMENT = 'LOGISTICS_TOOLS_DIRECTORY'
LEGACY_TOOLS = Path('mobile_build/.tools')


def _cache_directory():
    # Mirrors build_manager.registry.cache_directory for pinned Managers that predate it.
    if sys.platform == 'darwin':
        base = Path.home() / 'Library/Caches'
    elif os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'Cache'
    else:
        base = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    return base / 'BuildDeploymentManager'


def tools_directory():
    explicit = os.environ.get(TOOLS_ENVIRONMENT)
    if explicit:
        return Path(explicit)
    try:
        from build_manager.registry import project_tools_directory
    except ImportError:
        return _cache_directory() / 'tools' / PROJECT_ID
    return project_tools_directory(PROJECT_ID)


def go_root():
    return tools_directory() / 'go'


def go_bin():
    return go_root() / 'bin'


def go_executable():
    return go_bin() / ('go.exe' if os.name == 'nt' else 'go')


def release_wheels():
    return tools_directory() / 'release-wheels'


def firebase_cli():
    return tools_directory() / 'firebase'


def cpython_cache(revision, *, ios=False):
    return tools_directory() / (('cpython-ios-' if ios else 'cpython-') + revision)


# Run state is checkout-local scratch under tmp/build. The legacy roots under
# mobile_build/.tools/build-manager stay readable so retention can retire them.
SNAPSHOTS = Path('tmp/build/snapshots')
LEGACY_SNAPSHOTS = Path('mobile_build/.tools/build-manager/snapshots')
RUN_WORKSPACES = Path('tmp/build/workspaces')
LEGACY_RUN_WORKSPACES = Path('mobile_build/.tools/build-manager/workspaces')
VERIFICATION = Path('tmp/build/verification')
SNAPSHOT_MARKER = '.manager-source.json'


def snapshot_parents(root):
    return Path(root) / SNAPSHOTS, Path(root) / LEGACY_SNAPSHOTS


def snapshot_path(root, fingerprint):
    """Reuse an existing snapshot from either root; new snapshots go under tmp/build."""
    for parent in snapshot_parents(root):
        candidate = parent / fingerprint
        if fingerprint and (candidate / SNAPSHOT_MARKER).is_file():
            return candidate
    return Path(root) / SNAPSHOTS / fingerprint


def run_workspace_parents(root, platform):
    return Path(root) / RUN_WORKSPACES / platform, Path(root) / LEGACY_RUN_WORKSPACES / platform
