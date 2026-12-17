"""Opt-in window-system Qt workspace qualification for the managed desktop targets."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


def main(*, commands_only=False, persistence_only=False, narrow_only=False):
    root = Path(__file__).resolve().parents[3]
    backend = {'win32': 'windows', 'linux': 'xcb', 'darwin': 'cocoa'}[sys.platform]
    env = dict(os.environ, QT_QPA_PLATFORM=backend, PYTHONUNBUFFERED='1',
               PYTHONPATH=os.pathsep.join((str(root / 'Python'), str(root))))
    prefix = []
    if backend == 'xcb' and not env.get('DISPLAY'):
        if not shutil.which('xvfb-run'):
            raise SystemExit('Native X11 workspace checks require DISPLAY or xvfb-run in the Fedora guest.')
        prefix = ['xvfb-run', '-a', '--server-args=-screen 0 1440x1000x24']
    print(f'Qt backend: {backend}. Display: {"owned virtual X11" if prefix else "session"}.', flush=True)
    regression = ['Python/tests/run_regressions.py']
    workspace_checks = (
        [*regression, 'Python/commonUtils/tests', '--pattern', 'test_workspace*.py', '--isolate-modules'],
        [*regression, 'Python/commonUtils/tests', '--pattern', 'test_scoped_tabs.py', '--isolate-modules'],
        [*regression, 'Python/tests', '--exact-file', 'desktop_shell/test_document_hosting.py',
         '--exact-file', 'desktop_shell/test_scoped_group_adapters.py',
         '--exact-file', 'desktop_shell/test_notes_library_hosting.py', '--isolate-modules'],
        [*regression, 'Python/features/ide/tests/desktop', '--exact-file', 'test_ide_layout.py', '--isolate-modules'],
        [*regression, 'Python/features/git/tests/desktop', '--exact-file', 'test_git_repository_tabs.py', '--isolate-modules'],
    )
    command_cases = [
        'tests.desktop_shell.test_document_workspace.DocumentWorkspaceTests.'
        'test_detached_chooser_owns_its_close_shortcut',
        'features.notes_library.subfeatures.obsidian_compat.tests.desktop.test_notes_library_tabs.'
        'NotesLibraryTabTests.test_history_shortcuts_follow_document_controls_across_markdown_and_text',
    ]
    if commands_only:
        command_cases.extend((
            'commonUtils.tests.workspaces.test_workspace.WorkspaceTests.'
            'test_primary_cycling_and_close_others_keep_the_other_split',
            'features.ide.tests.desktop.test_ide_layout.IDELayoutTests.'
            'test_detached_keyboard_commands_target_file_project_and_origin_window',
            'features.ide.tests.desktop.test_ide_layout.IDELayoutTests.test_splitter_menus_and_project_close_veto',
            'features.git.tests.desktop.test_git_repository_tabs.GitRepositoryTabsTests.'
            'test_detached_repository_choices_create_in_that_window',
            'features.git.tests.desktop.test_git_repository_tabs.GitRepositoryTabsTests.'
            'test_detached_window_publishes_active_repository_menus',
        ))
    command_checks = [['-m', 'unittest', '-v', case] for case in command_cases]
    checks = command_checks if commands_only else (*workspace_checks, *command_checks)
    if persistence_only:
        # Each case owns its QApplication and fixture directory. A close failure
        # in one interpreter cannot strand a later checkpoint test.
        checks = [['-m', 'unittest', '-v', case] for case in (
            'commonUtils.tests.workspaces.test_workspace_checkpoint',
            'features.ide.tests.desktop.test_ide_persistence',
            'features.ide.tests.desktop.test_ide.ProjectTests',
            'features.ide.tests.desktop.test_ide.RestoreTests',
            'features.ide.tests.desktop.test_ide.WorkspaceTests.test_same_file_views_restore_independent_positions',
            'features.ide.tests.desktop.test_ide_layout.IDELayoutTests.test_delayed_restore_uses_decoded_checkpoint',
            'features.ide.tests.desktop.test_ide_layout.IDELayoutTests.test_restore_sizes_written_with_old_hidden_preview_panes',
            'features.ide.tests.desktop.test_ide_layout.IDELayoutTests.test_splitter_menus_and_project_close_veto',
        )]
    if narrow_only:
        fixture = 'tests.desktop_shell.browser.test_file_browser_window.BrowserWindowTests'
        checks = [['-m', 'unittest', '-v', f'{fixture}.{case}'] for case in (
            'test_narrow_file_browser_preserves_split_intent',
            'test_narrow_file_browser_tab_edits_and_toolbar_overflow',
        )]
    status = 0
    for check in checks:
        command = [*prefix, sys.executable, *check]
        print(repr(command), flush=True)
        code = subprocess.run(command, cwd=root, env=env, timeout=180, check=False).returncode
        if code:
            status = 1
    return status


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--commands-only', action='store_true')
    parser.add_argument('--narrow-only', action='store_true')
    parser.add_argument('--persistence-only', action='store_true')
    sys.exit(main(**vars(parser.parse_args())))
