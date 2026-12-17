"""Repeat the two IDE close cases under the selected Qt backend."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


CASES = (
    'features.ide.tests.desktop.test_ide_layout.IDELayoutTests.test_splitter_menus_and_project_close_veto',
    'features.ide.tests.desktop.test_ide.RestoreTests.test_stale_analysis_result_does_not_navigate',
)
PENDING_CASE = ('features.ide.tests.desktop.test_ide_layout.IDELayoutTests.'
                'test_disk_check_vetoes_close_until_idle_then_preserves_the_save_decision')


def trace_case(case):
    """Record close decisions and worker retirement inside the test interpreter."""
    import json
    import unittest
    from functools import wraps
    from unittest.mock import patch

    from commonUtils.ui import pyside as qt
    from features.ide.desktop.workspace import ProjectWorkspace
    from features.ide.desktop.page import IDEPage

    def snapshot(view):
        panel = view.search
        project_find = getattr(view, 'project_find', None)
        dock = view.host_page.dock_for(view) if view.host_page is not None else None
        worker = view.worker
        return dict(worker=worker is not None, worker_callback=worker.callback.__qualname__ if worker else None,
                    queued=len(view.queue), disk_pending=len(view.disk_pending), disk_timer=view.disk_timer.isActive(),
                    search_busy=panel.task.busy,
                    search_timer=panel.timer.isActive(), search_visible=panel.isVisible(),
                    project_find_busy=bool(project_find and (project_find.search_future or project_find.preview_future)),
                    modified=[doc.document().isModified() for doc in view.documents.values()],
                    dock_phase=dock._close_phase.name if dock is not None else None, closing=view.closing)

    def report(view, event, result=None):
        print('IDE-close ' + json.dumps(dict(event=event, result=result, **snapshot(view))), flush=True)

    def trace(action):
        @wraps(action)
        def invoke(view, *args, **kwargs):
            report(view, action.__name__ + ':enter')
            result = action(view, *args, **kwargs)
            report(view, action.__name__ + ':return', getattr(result, 'name', result))
            return result
        return invoke

    original_init = ProjectWorkspace.__init__
    original_close = IDEPage.close_project

    def watch(view, *args, **kwargs):
        original_init(view, *args, **kwargs)
        view.idle.connect(lambda: report(view, 'workspace-idle'))
        view.search.idle.connect(lambda: report(view, 'editor-search-idle'))

    def close_project(page, view=None):
        view = view or page.workspace.active_view
        question = qt.QMessageBox.question
        prompt_calls = getattr(question, 'call_count', 0)
        result = original_close(page, view)
        if view is not None:
            reached = getattr(question, 'call_count', 0) - prompt_calls
            button = getattr(question, 'return_value', None)
            answer = button.name if reached and isinstance(button, qt.QMessageBox.StandardButton) else None
            report(view, 'project-close', dict(accepted=result, prompts=reached, answer=answer))
        return result

    suite = unittest.defaultTestLoader.loadTestsFromName(case)
    with patch.object(ProjectWorkspace, '__init__', watch), patch.object(ProjectWorkspace, 'can_close',
            trace(ProjectWorkspace.can_close)), patch.object(ProjectWorkspace, 'prepare_close',
            trace(ProjectWorkspace.prepare_close)), patch.object(IDEPage, 'close_project', close_project):
        return int(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())


def main(*, offscreen=False, repeat=3, pending_only=False):
    root = Path(__file__).resolve().parents[3]
    script = Path(__file__).resolve()
    backend = 'offscreen' if offscreen else {'win32': 'windows', 'linux': 'xcb', 'darwin': 'cocoa'}[sys.platform]
    env = dict(os.environ, QT_QPA_PLATFORM=backend, PYTHONUNBUFFERED='1',
               PYTHONPATH=os.pathsep.join((str(root / 'Python'), str(root))))
    prefix = []
    if backend == 'xcb' and not env.get('DISPLAY'):
        if not shutil.which('xvfb-run'):
            raise SystemExit('Native X11 checks require DISPLAY or xvfb-run.')
        prefix = ['xvfb-run', '-a', '--server-args=-screen 0 1440x1000x24']
    print(f'Qt backend: {backend}. Display: {"owned virtual X11" if prefix else "session"}.', flush=True)
    cases = (PENDING_CASE,) if pending_only else CASES
    failures = 0
    for attempt in range(1, repeat + 1):
        for case in cases:
            print(f'Attempt {attempt}: {case}', flush=True)
            command = [*prefix, sys.executable, str(script), '--case', case]
            failures += bool(subprocess.run(command, cwd=root, env=env, timeout=50, check=False).returncode)
    print(f'IDE close cases: {repeat * len(cases) - failures} passed, {failures} failed.', flush=True)
    return int(bool(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--offscreen', action='store_true')
    parser.add_argument('--repeat', type=int, choices=range(1, 6), default=3)
    parser.add_argument('--pending-only', action='store_true')
    parser.add_argument('--case', choices=(*CASES, PENDING_CASE))
    args = parser.parse_args()
    if args.case:
        sys.exit(trace_case(args.case))
    sys.exit(main(offscreen=args.offscreen, repeat=args.repeat, pending_only=args.pending_only))
