"""Run a generated Find in Files workload with native and offscreen Qt."""

from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import current_thread
from time import monotonic, sleep
from traceback import print_stack
import unittest

from commonUtils.testing.stages import TestStage

TEST_STAGE = TestStage.EXTENDED
ROOT = Path(__file__).resolve().parents[5]
MODULE = 'features.ide.tests.desktop.test_ide_search_load'
NATIVE_BACKEND = {'win32': 'windows', 'darwin': 'cocoa', 'linux': 'xcb'}[sys.platform]


class DesktopSearchLoadTests(unittest.TestCase):
    def test_generated_workload(self):
        for backend in (NATIVE_BACKEND, 'offscreen'):
            with self.subTest(backend=backend):
                env = dict(os.environ, QT_QPA_PLATFORM=backend, PYTHONUNBUFFERED='1',
                           PYTHONPATH=os.pathsep.join((str(ROOT / 'Python'), str(ROOT))))
                prefix = []
                if backend == 'xcb' and not env.get('DISPLAY'):
                    if not shutil.which('xvfb-run'):
                        self.skipTest('Native XCB needs DISPLAY or xvfb-run')
                    prefix = ['xvfb-run', '-a', '--server-args=-screen 0 1440x1000x24']
                command = [*prefix, sys.executable, '-m', MODULE, '--measure', '--gate']
                print(f'Desktop search workload: {command}', flush=True)
                with TemporaryDirectory() as profile:
                    env.update(HOME=profile, USERPROFILE=profile, APPDATA=profile,
                               LOCALAPPDATA=profile, XDG_CONFIG_HOME=profile, XDG_CACHE_HOME=profile)
                    # About 30 s per backend locally; a 3-core hosted runner needs ~150 s.
                    # Each trial still enforces its own responsiveness gate.
                    subprocess.run(command, env=env, cwd=ROOT, timeout=360, check=True)


def generate(root, folders=60, files=128):
    root.mkdir()
    text = 'ordinary = 42\n' * 582
    for row in range(folders):
        folder = root / f'dir{row:03}'
        folder.mkdir()
        for col in range(files):
            marker = 'load_fixture_token\n' if (row * files + col) % 20 == 0 else ''
            (folder / f'file{col:03}.py').write_text(marker + text, encoding='utf-8', newline='\n')


def approved_copy(source, dest, executor):
    """Run the production approval path with a bounded local transport."""
    from features.rclone.transfers.review import ReviewRequest
    from features.rclone.transfers.service import TransferPlan, TransferService

    def copy(request, context):
        result = Path(request.destination)
        partial = result.with_suffix('.partial')
        try:
            with Path(request.source).open('rb') as reader, partial.open('wb') as writer:
                while chunk := reader.read(128 * 1024):
                    if context.cancelled():
                        raise RuntimeError('Fixture transfer lost its approval')
                    writer.write(chunk)
                    sleep(.012)
            partial.replace(result)
        finally:
            partial.unlink(missing_ok=True)
        return result.stat().st_size

    request = ReviewRequest('Push', str(source), str(dest), 'generated local transport')
    service = TransferService()
    prepared = service.prepare(TransferPlan(request, lambda emit, cancelled: 'fixture-v1', lambda: True, copy))
    assert prepared.review.scan.retired.wait(5)
    assert prepared.review.approve()
    assert prepared.review.scan.retired.wait(5)
    return executor.submit(service.execute, prepared)


def measure():
    from concurrent.futures import ThreadPoolExecutor
    from unittest.mock import patch

    from PySide6.QtTest import QTest
    from commonUtils.filesystem.index import DirectoryCache
    from commonUtils.filesystem.index.coordinator import _retry_sql
    from commonUtils.tests.qt_test_case import QtTestCase
    from commonUtils.ui import pyside as qt
    from desktop.shell import folder_indexing
    from features.ide.desktop.workspace import ProjectWorkspace
    from features.ide.projects.registrations import Project
    from features.ide.search.desktop import find_files
    from features.ide.search import text_search
    from feature_registry.contributions import PageContribution, RegisteredContribution
    from tests.desktop_shell._main_window_fixture import MainWindowFixture

    class Probe(MainWindowFixture, QtTestCase):
        def runTest(self):
            app = qt.QApplication.instance()
            app.setQuitOnLastWindowClosed(False)
            base = Path(self.temporary_directory().name).resolve()
            project = base / 'project'
            generate(project)
            other = base / 'index-load'
            generate(other, folders=80)
            source = base / 'transfer.bin'
            source.write_bytes(b'load' * (8 * 1024 * 1024))
            with DirectoryCache(database=base / 'warm.sqlite') as cache:
                cache.get(project).close()
            def make_project(parent):
                workspace = ProjectWorkspace(Project('Generated', str(project), autosave='off'))
                workspace.setParent(parent)
                return workspace

            contribution = RegisteredContribution(
                'ide', 'IDE', PageContribution('IDE', 'ide.fixture', make_project, 50))
            hub = self.window((contribution,))
            shell = hub.dlg
            workspace = hub._feature_pages[('ide', 'ide.fixture')]
            hub.tabs.setCurrentWidget(workspace)
            shell.resize(1250, 850)
            shell.show()
            shell.activateWindow()
            try:
                self.wait_until(shell.isActiveWindow)
            except self.failureException:
                # macOS activation is cooperative: while another app is frontmost a process
                # cannot take focus, so the native popup checks cannot run. Offscreen still gates.
                inactive = (qt.QGuiApplication.applicationState()
                            != qt.Qt.ApplicationState.ApplicationActive)
                if qt.QApplication.platformName() == 'cocoa' and inactive:
                    self.skipTest('macOS kept another app frontmost; the native window could not activate')
                raise
            self.addCleanup(shell.close)
            print('SEARCH fixture ' + json.dumps(dict(
                qt=qt.QApplication.platformName(), python=sys.version.split()[0], project_files=7680,
                project_bytes=sum(path.stat().st_size for path in project.glob('*/*.py')),
                index_files=10240, transfer_bytes=source.stat().st_size)), flush=True)
            # Alternate a finished search and Escape after the first openable hit.
            # "Cold" refers to the application directory cache, not the OS page cache.
            for mode in ('idle', 'combined', 'index', 'transfer'):
                for warm in (False, True):
                    for cancel in (False, True):
                        with self.subTest(mode=mode, warm=warm, cancel=cancel):
                            self.foreground_trial(base, project, other, source, workspace, mode, warm, cancel)
            if self.foreground_skips:
                print(f'SEARCH native trials skipped after losing the foreground: {self.foreground_skips}; '
                      'the offscreen run still gates every trial', flush=True)

        foreground_skips = 0

        def foreground_trial(self, *trial):
            """Run one trial; on cocoa, a failure after macOS gave the foreground away is a skip.

            macOS activation is cooperative: while the person uses another app, this process
            cannot take the foreground back, its window cannot activate and the native popup
            closes. That says nothing about search, and the offscreen run (which needs no
            foreground) still runs and gates every trial. A failure while the app stayed in
            front is still a failure.
            """
            app = qt.QGuiApplication.instance()
            active = qt.Qt.ApplicationState.ApplicationActive
            lost = [app.applicationState() != active]

            def changed(state):
                if state != active:
                    lost[0] = True

            app.applicationStateChanged.connect(changed)
            try:
                self.exercise(*trial)
            except self.failureException:
                if qt.QApplication.platformName() == 'cocoa' and (lost[0] or app.applicationState() != active):
                    type(self).foreground_skips += 1
                    self.skipTest('macOS gave the foreground to another app during this trial')
                raise
            finally:
                app.applicationStateChanged.disconnect(changed)

        def exercise(self, base, project, other, source, workspace, mode, warm, cancel):
            db = base / f'{mode}-{warm}-{cancel}.sqlite'
            mask = '' if cancel or '--full-completion' in sys.argv else 'dir000/*.py'
            expected_matches = 7 if mask else 384
            record = dict(mode=mode, warm=warm, cancel=cancel, mask=mask)
            spans = {}
            search_thread = None
            search = find_files.search_files
            submit = find_files._executor.submit

            def watched_search(*args, on_first_hit, **kwargs):
                nonlocal search_thread
                search_thread = current_thread().ident
                spans['worker_start'] = monotonic()
                def first(hit):
                    spans['worker_hit'] = monotonic()
                    on_first_hit(hit)
                try:
                    return search(*args, on_first_hit=first, **kwargs)
                finally:
                    spans['worker_return'] = monotonic()

            def watched_submit(fn, *args, **kwargs):
                if fn is watched_search:
                    spans['submit'] = monotonic()
                return submit(fn, *args, **kwargs)

            if warm:
                with closing(sqlite3.connect(base / 'warm.sqlite')) as source_db, \
                        closing(sqlite3.connect(db)) as trial_db:
                    source_db.backup(trial_db)
            with DirectoryCache(database=db) as cache, ThreadPoolExecutor(max_workers=1) as worker:
                with patch.object(folder_indexing, 'directory_cache', cache), \
                        patch.object(text_search, 'cache_for', lambda: DirectoryCache(database=db)), \
                        patch.object(find_files, 'search_files', watched_search), \
                        patch.object(find_files._executor, 'submit', watched_submit):
                    index = folder_indexing.IndexService(separate_process=True) if mode in ('index', 'combined') else None
                    phases = set()
                    transfer = None
                    def index_active():
                        # Receipt reads can briefly collide with the separate
                        # worker's SQL transaction on Windows.
                        return bool(index and _retry_sql(index.coordinator.active_jobs))
                    if index:
                        index.activity.connect(lambda job: phases.add(job['state']))
                        index.start()
                    try:
                        window = workspace.window()
                        window.activateWindow()
                        self.wait_until(window.isActiveWindow)
                        workspace.find_project()
                        dialog = workspace.project_find
                        self.wait_until(lambda: dialog.isVisible() and dialog.query.hasFocus())
                        dialog.masks.setText(mask)
                        if mode in ('transfer', 'combined'):
                            transfer = approved_copy(source, base / 'transferred.bin', worker)
                        if index:
                            index.coordinator.submit(other, full=True)
                        record['background_at_input'] = dict(
                            index=index_active(),
                            transfer=bool(transfer and not transfer.done()))
                        self.assertEqual(record['background_at_input'],
                                         dict(index=index is not None, transfer=transfer is not None))
                        spans['input'] = monotonic()
                        QTest.keyClicks(dialog.query, 'load_fixture_token')
                        self.assertEqual(dialog.query.text(), 'load_fixture_token')
                        spans['input_echo'] = monotonic()
                        self.wait_until(lambda: dialog.open_button.isEnabled() or not dialog.isVisible()
                                        or dialog.summary.text() != 'Searching…',
                                        timeout=40, message='First result exceeded 40 seconds')
                        self.assertTrue(dialog.isVisible(), 'Native popup lost activation during search')
                        self.assertTrue(dialog.open_button.isEnabled(), dialog.summary.text())
                        spans['openable'] = monotonic()
                        record['summary_at_openable'] = dialog.summary.text()
                        record['worker_done_at_openable'] = not dialog.search_future or dialog.search_future.done()
                        record['transfer_active_at_openable'] = bool(transfer and not transfer.done())
                        if cancel:
                            self.assertFalse(record['worker_done_at_openable'])
                            spans['cancel'] = monotonic()
                            QTest.keyClick(dialog.query, qt.Qt.Key.Key_Escape)
                            self.assertFalse(dialog.isVisible())
                            self.assertTrue(dialog.search_cancel.is_set())
                            spans['cancel_ack'] = monotonic()
                        else:
                            self.wait_until(lambda: dialog.summary.text() != 'Searching…'
                                            or not dialog.isVisible(), timeout=85,
                                            message='Worker delivery stalled')
                            self.assertTrue(dialog.isVisible(), 'Native popup lost activation before completion')
                            spans['settled'] = monotonic()
                            self.assertEqual(dialog.summary.text(), f'{expected_matches} matches in {expected_matches} files')
                        self.wait_until(lambda: not dialog.jobs and not dialog.poll.isActive()
                                        and not dialog.debounce.isActive(), timeout=15)
                        spans['quiet'] = monotonic()
                        record['final'] = dialog.summary.text() if dialog.isVisible() else 'closed'
                        record['background_at_quiet'] = dict(
                            transfer=bool(transfer and not transfer.done()),
                            index=index_active())
                        if not cancel:
                            dialog.open_button.click()
                            self.wait_until(lambda: not workspace.worker and not workspace.queue, timeout=10)
                            self.assertIn('load_fixture_token', workspace.current.toPlainText())
                        if '--gate' in sys.argv:
                            self.assertLess(spans['input_echo'] - spans['input'], .5)
                            self.assertLess(spans['openable'] - spans['input'], 2.5)
                            if cancel:
                                self.assertLess(spans['cancel_ack'] - spans['cancel'], .5)
                                self.assertLess(spans['quiet'] - spans['cancel'], 2.0)
                            else:
                                self.assertLess(spans['settled'] - spans['worker_return'], 1.5)
                        if transfer:
                            # Background load, not a latency gate: a cancelled search finishes
                            # early, and a slow hosted disk can still be copying 32 MB.
                            self.assertEqual(transfer.result(45), source.stat().st_size)
                        if index:
                            self.wait_until(lambda: not index_active(), timeout=45)
                    finally:
                        if workspace.project_find:
                            popup = workspace.project_find
                            record['popup_at_cleanup'] = dict(visible=popup.isVisible(),
                                                              summary=popup.summary.text(),
                                                              polling=popup.poll.isActive(),
                                                              cancelled=popup.search_cancel.is_set())
                            if popup.search_future and not popup.search_future.done():
                                frame = sys._current_frames().get(search_thread)
                                if frame is not None:
                                    print_stack(frame, limit=12)
                            popup.prepare_close()
                        if index:
                            index.stop()
                        origin = spans.get('input', monotonic())
                        record['ms'] = {key: round((value - origin) * 1000, 2)
                                        for key, value in spans.copy().items()}
                        record['index_events'] = sorted(phases)
                        print('SEARCH trial ' + json.dumps(record), flush=True)

    result = unittest.TextTestRunner(verbosity=2).run(Probe())
    return int(not result.wasSuccessful())


if __name__ == '__main__':
    if '--measure' in sys.argv:
        sys.exit(measure())
    unittest.main()
