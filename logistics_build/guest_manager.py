"""Explicit exact-pin manager transfer for isolated Logistics guest environments."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys


def focused_command(python, pattern, manager):
    """Route explicit diagnostic patterns; complete platform gates stay unchanged."""
    if pattern in ('native_file_drag_windows.py', 'native_workspace_tabs.py'):
        return (python, f'Python/tests/platform/{pattern}')
    if pattern == 'native_ide_close.py':
        return (python, 'Python/tests/platform/native_ide_close.py')
    if pattern == 'ide_pending_disk_close.py':
        return (python, 'Python/tests/platform/native_ide_close.py', '--offscreen', '--pending-only')
    if pattern == 'native_workspace_persistence.py':
        return (python, 'Python/tests/platform/native_workspace_tabs.py', '--persistence-only')
    if pattern == 'native_workspace_narrow.py':
        return (python, 'Python/tests/platform/native_workspace_tabs.py', '--narrow-only')
    if pattern == 'native_workspace_commands.py':
        return (python, 'Python/tests/platform/native_workspace_tabs.py', '--commands-only')
    if pattern.startswith('notebooks:'):
        selected = pattern.removeprefix('notebooks:')
        if not selected or not selected.endswith('.py') or any(value in selected for value in ('/', '\\', '..')):
            raise ValueError('Notebook focus requires a test filename pattern.')
        return (python, 'Python/tests/run_regressions.py', 'Python/features/notebooks/tests/desktop',
                '--pattern', selected, '--isolate-modules')
    if pattern.startswith('manager:'):
        selected = pattern.removeprefix('manager:')
        if not selected or any(value in selected for value in ('/', '\\', '..')):
            raise ValueError('Manager focus requires a test filename pattern.')
        # Use the exact project-pinned checkout already installed in this guest; its tests sit in tests/.
        return (python, '-m', 'unittest', 'discover', '-s',
                str(manager).rstrip('/\\') + '/tests', '-p', selected, '-v')
    suite, selected = ('shared', pattern[7:]) if pattern.startswith('shared:') else ('desktop', pattern)
    return (python, 'dev.py', 'test', suite, selected, '--python', python)


def dependency_pin(project):
    return json.loads((Path(project) / 'build-manager-dependency.json').read_text())['revision']


def verify(checkout, project, *, pinned_source=False):
    try:
        from build_manager.dependency_sources import verify as verify_source
    except ModuleNotFoundError as error:
        if error.name != 'build_manager':
            raise
        # Exact dependency synchronization removes the editable manager. Its
        # explicitly transferred checkout supplies the bootstrap verifier before
        # installation; never search neighbouring checkouts or skip pin checks.
        from logistics_build.tooling_bootstrap import manager_source
        sys.path.insert(0, str(manager_source(checkout)))
        try:
            from build_manager.dependency_sources import verify as verify_source
        finally:
            sys.path.pop(0)
    local_identity = os.environ.get('LOGISTICS_MANAGER_LOCAL_TEST_SOURCE', '')
    if local_identity:
        from build_manager.dependency_sources import verify_local_test_source
        return verify_local_test_source(checkout, dependency_pin(project), local_identity)
    return verify_source(checkout, dependency_pin(project), pinned_source=pinned_source)


def archive(checkout, project, kind, *, working_tree=None):
    from build_manager.dependency_sources import archive as source_archive
    from logistics_build.build_retention import scratch
    from logistics_build.guest_source_readiness import before_transfer
    before_transfer(project, checkout, working_tree=working_tree)
    with scratch(Path(project)) as workspace:
        return source_archive(checkout, dependency_pin(project), kind, workspace, **({"working_tree": working_tree} if working_tree else {}))


def stage_linux(client, vm, workspace, token, uid, gid, checkout, project, *, working_tree=None):
    from build_manager.parallels import OWNED
    payload = archive(checkout, project, 'tar', working_tree=working_tree)
    script = OWNED + """
import base64,io,os,tarfile
manager=path/'manager'
with tarfile.open(fileobj=io.BytesIO(base64.b64decode(sys.stdin.buffer.read(),validate=True)),mode='r:gz') as archive:
 archive.extractall(manager,filter='data')
for folder,dirs,files in os.walk(manager):
 os.chown(folder,int(sys.argv[3]),int(sys.argv[4]))
 for name in files: os.chown(os.path.join(folder,name),int(sys.argv[3]),int(sys.argv[4]),follow_symlinks=False)
"""
    client.execute_idempotent(vm, ['python3','-c',script,workspace,token,str(uid),str(gid)], data=base64.b64encode(payload), timeout=180)
    return workspace+'/manager'


def install(checkout, project):
    verify(checkout, project)
    subprocess.run([sys.executable, str(Path(project)/'logistics_build/install_build_manager.py'), str(checkout)], check=True, timeout=180)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkout', type=Path, required=True)
    parser.add_argument('--project', type=Path, required=True)
    args = parser.parse_args()
    install(args.checkout, args.project)
