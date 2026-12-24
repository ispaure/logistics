"""Session-only names, paths and sizes never reach any log, while LocalCrypt's encrypted names may.

Each test drives a session-only path with a canary file, folder and size, including failures
that raise ``OSError`` or carry rclone's errors. It then captures every sink: diagnostics' console
sinks and debug file, the ``logging`` module, ``sys.stdout``/``sys.stderr`` (the system log on iOS
and Android), uncaught exceptions in threads and the event loop's error reports.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import asyncio
import io
import json
import logging
import sys
import threading
import traceback
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from commonUtils.runtime import diagnostics
from commonUtils.runtime.diagnostics import Severity, log, privacy
from commonUtils.testing.stages import TestStage
from services import log_privacy

TEST_STAGE = TestStage.REGRESSION

NAME = 'Zebra Canary Ledger'
FOLDER = 'Quokka Vault Folder'
SIZE = 987654321
REMOTE = 'canaryvault'
FILE = f'{FOLDER}/{NAME}.mkv'
ENCRYPTED = 'v0q8h1k2m3n4p5r6s7t8u9w0x1y2z3a4'
CANARIES = (NAME, FOLDER, str(SIZE), 'Zebra%20Canary', 'Quokka%20Vault')


class Sinks:
    """Every sink a log line can take, captured while the guard is installed."""

    def __init__(self, folder):
        self.stdout, self.stderr, self.logged = io.StringIO(), io.StringIO(), io.StringIO()
        self.events = []
        self.debug_file = Path(folder) / 'debug.log'

    @contextmanager
    def capture(self):
        logger = diagnostics.default_logger
        saved = (logger.sinks, logger.options, logger.file_sink, sys.stdout, sys.stderr)
        handler = logging.StreamHandler(self.logged)
        handler.setLevel(logging.DEBUG)
        root = logging.getLogger()
        level = root.level
        logger.sinks = (self.events.append,)
        logger.file_sink = diagnostics.FileSink(self.debug_file)
        logger.configure(write_to_log=True, verbose_debug=True)
        sys.stdout, sys.stderr = self.stdout, self.stderr
        root.addHandler(handler); root.setLevel(logging.DEBUG)
        log_privacy.install()
        try:
            yield self
        finally:
            privacy.uninstall()
            root.removeHandler(handler); root.setLevel(level)
            logger.sinks, logger.options, logger.file_sink, sys.stdout, sys.stderr = saved

    def text(self):
        events = '\n'.join(field for event in self.events for field in (event.title, event.message, event.text))
        debug = self.debug_file.read_text() if self.debug_file.exists() else ''
        return '\n'.join((events, debug, self.stdout.getvalue(), self.stderr.getvalue(), self.logged.getvalue()))


class SessionLogPrivacyTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.sinks = Sinks(self.folder)
        privacy.private_values.clear(); privacy.protect(False)
        log_privacy._seen[0] = False; log_privacy._hosts.clear()
        self.addCleanup(privacy.private_values.clear)
        self.addCleanup(privacy.protect, False)
        self.addCleanup(lambda: log_privacy._seen.__setitem__(0, False))
        self.addCleanup(log_privacy._hosts.clear)

    def assertNoCanary(self, *extra):
        text = self.sinks.text() + '\n'.join(extra)
        for canary in CANARIES:
            self.assertNotIn(canary, text)

    def log_everywhere(self, value):
        """A careless log of ``value`` through every sink."""
        log(Severity.ERROR, 'Diagnostics', f'Opened {value}')
        logging.getLogger('logistics.test').warning('opened %s', value)
        print('printed', value)
        print('stderr', value, file=sys.stderr)

    # ---- registration where session-only names enter --------------------------------------------

    def test_a_session_remote_listing_is_never_logged(self):
        from features.rclone.remote.resources import RemoteResources
        resource = RemoteResources.__new__(RemoteResources)
        resource.session_only = True
        resource.relative = lambda path: str(path)
        resource._check_active = lambda: None
        rows = [dict(Name=FOLDER, IsDir=True, Size=-1, ModTime=''), dict(Name=f'{NAME}.mkv', IsDir=False, Size=SIZE, ModTime='')]
        resource.command = lambda *arguments, **options: json.dumps(rows)
        with self.sinks.capture():
            listed = resource.list('')
            self.log_everywhere(f'{REMOTE}:{FILE}')
            self.log_everywhere(listed[1]['name'])
        self.assertEqual({row['name'] for row in listed}, {FOLDER, f'{NAME}.mkv'})
        self.assertNoCanary()

    def test_a_saved_remote_listing_is_left_alone(self):
        from features.rclone.remote.resources import RemoteResources
        resource = RemoteResources.__new__(RemoteResources)
        resource.session_only = False
        resource.relative = lambda path: str(path)
        resource._check_active = lambda: None
        resource.command = lambda *arguments, **options: json.dumps([dict(Name='Ordinary.mkv', IsDir=False, Size=1)])
        with self.sinks.capture():
            resource.list('')
            log(Severity.INFO, 'Diagnostics', 'Ordinary.mkv')
        self.assertIn('Ordinary.mkv', self.sinks.text())
        self.assertFalse(log_privacy.protected())

    def test_a_mobile_session_remote_listing_is_never_logged(self):
        from contextlib import nullcontext
        from features.rclone.remote.mobile.resources import NativeRemoteResources
        resource = NativeRemoteResources.__new__(NativeRemoteResources)
        resource.remote = REMOTE
        resource.client = SimpleNamespace(package_records=[dict(remotes=[REMOTE], saved=False)],
                                          entries=lambda remote, path: [dict(path=FILE, size=SIZE, directory=False)])
        resource.operation = lambda cancelled: nullcontext()
        resource.check = lambda: None
        resource.relative = lambda path: str(path)
        with self.sinks.capture():
            listed = resource.list('')
            self.log_everywhere(listed[0]['path'])
            self.log_everywhere(f'/remote/3/{REMOTE}/{FILE}')
        self.assertNoCanary()

    def test_decrypted_localcrypt_names_are_never_logged_but_encrypted_ones_may_be(self):
        from features.rclone.localcrypt.path_batches import map_path_entries
        from features.rclone.localcrypt.read_cache import PrivateReadCache
        with self.sinks.capture():
            decoded = map_path_entries([(f'{ENCRYPTED}/{ENCRYPTED}', False)], lambda batch: [FILE] * len(batch),
                                       check=lambda: None, plaintext='result')
            cache = PrivateReadCache(self.folder, lambda: None)
            cache.remember_path(f'{FOLDER}/{NAME} notes.md', self.folder / ENCRYPTED)
            self.log_everywhere(decoded[0])
            self.log_everywhere(f'{FOLDER}/{NAME} notes.md')
            log(Severity.INFO, 'LocalCrypt', f'physical {self.folder / ENCRYPTED}')
        self.assertNoCanary()
        self.assertIn(ENCRYPTED, self.sinks.text())

    def test_session_credentials_register_their_remotes_and_strip_rclone_logging(self):
        from features.rclone.credentials.sessions import CredentialSessions as SessionRegistry
        registry = SessionRegistry()
        config = self.folder / 'package.session'
        with patch.dict('os.environ', RCLONE_LOG_FILE=str(self.folder / 'rclone.log'), RCLONE_LOG_LEVEL='DEBUG',
                        RCLONE_DUMP='headers'):
            with self.sinks.capture():
                registry.remember(config, {REMOTE: dict(type='crypt', remote='base:x')},
                                  package_path=self.folder / f'{NAME} package.zip')
                environment, source, destination = registry.launch(config, f'{REMOTE}:{FILE}', '/tmp/x')
                self.log_everywhere(f'{REMOTE}:{FILE}')
                self.log_everywhere(f'{NAME} package.zip')
        self.assertTrue(log_privacy.protected())
        self.assertFalse([key for key in environment if key.startswith(('RCLONE_LOG', 'RCLONE_DUMP'))])
        self.assertNotIn(REMOTE, source)
        self.assertNoCanary()

    def test_mobile_session_packages_register_their_remotes(self):
        from features.rclone.credentials.mobile.state import NativeCredentialState
        state = NativeCredentialState()
        package = dict(package_name=f'{NAME} package', remotes=[REMOTE], aliases={REMOTE: REMOTE + '-a1'}, saved=False)
        with self.sinks.capture():
            state.commit('refresh', {}, dict(packages=[package]))
            self.log_everywhere(f'{REMOTE}:{FILE}')
            self.log_everywhere(f'{REMOTE}-a1:{FOLDER}')
        self.assertTrue(log_privacy.protected())
        self.assertNoCanary()

    # ---- protected processes: failures name nothing ---------------------------------------------

    def protect(self):
        log_privacy.mark_protected()

    def test_failures_in_a_protected_process_name_no_file(self):
        self.protect()
        missing = self.folder / FOLDER / f'{NAME}.cbz'
        with self.sinks.capture():
            try:
                open(missing)
            except OSError as error:
                # A UI toolkit's handler error report and a host's careless messages.
                print('Error in handler:', error, file=sys.stderr)
                traceback.print_exc()
                logging.getLogger('logistics.test').exception('Opening failed')
                logging.getLogger('logistics.test').error(f'Opening failed: {error}')
                log(Severity.ERROR, 'Reader', f'Cannot read page: {error!r}')
            # An unhandled failure in a worker thread.
            def worker():
                raise RuntimeError(f'Could not decode {NAME} ({SIZE} bytes)')
            thread = threading.Thread(target=worker); thread.start(); thread.join()
            # An event loop's report of a task exception nobody retrieved.
            loop = asyncio.new_event_loop()
            try:
                loop.default_exception_handler(dict(message='Task exception was never retrieved',
                                                    exception=FileNotFoundError(2, 'No such file', str(missing))))
                async def failing():
                    raise ValueError(f'{FOLDER}/{NAME}')
                task = loop.create_task(failing())
                loop.run_until_complete(asyncio.wait([task]))
                loop.default_exception_handler(dict(message='Task exception was never retrieved',
                                                    exception=task.exception(), future=task))
            finally:
                loop.close()
        text = self.sinks.text()
        self.assertIn('FileNotFoundError', text)  # Types and code locations stay useful.
        self.assertIn('Traceback', text)
        self.assertIn(privacy.WITHHELD, text)
        self.assertNoCanary()

    def test_an_unprotected_process_keeps_ordinary_errors(self):
        with self.sinks.capture():
            try:
                open(self.folder / 'Ordinary.txt')
            except OSError:
                logging.getLogger('logistics.test').exception('Opening failed')
        self.assertIn('Ordinary.txt', self.sinks.text())

    # ---- leaks fixed at their source --------------------------------------------------------------

    def test_a_failed_session_sync_logs_no_rclone_paths(self):
        from features.rclone.transfers import sync
        failure = SimpleNamespace(success=False, cancelled=False, returncode=3, lines=[],
                                  stderr=[f'ERROR : {FILE}: Failed to copy: object not found ({SIZE} bytes)'])
        launch = SimpleNamespace(launch=lambda config, source, destination: ({'RCLONE_CONFIG_X_TYPE': 'crypt'}, source, destination),
                                 revocation_check=lambda path: (lambda: False))
        with self.sinks.capture(), patch.object(sync, 'session', launch), \
                patch.object(sync.cmdShellWrapper, 'run_command', return_value=failure):
            outcome = sync._execute_sync(f'{REMOTE}:{FOLDER}', f'{REMOTE}-copy:{FOLDER}', config_path=self.folder / 'p.session',
                                         wait_for_output=True, integrated=False, executable_path='rclone')
            with self.assertRaises(RuntimeError) as preview:
                sync._execute_sync(f'{REMOTE}:{FOLDER}', f'{REMOTE}-copy:{FOLDER}', config_path=self.folder / 'p.session',
                                   query=True, integrated=False, executable_path='rclone')
        self.assertEqual(outcome.state, sync.SyncState.FAILED)
        self.assertNoCanary(str(preview.exception))

    def test_a_password_protected_archive_is_not_named(self):
        from services.documents.zip_passwords import is_password_error
        from commonUtils.archives.zip_access import ArchivePasswordError
        from commonUtils.archives import zip_access
        import pyzipper
        archive = self.folder / f'{NAME}.zip'
        with pyzipper.AESZipFile(archive, 'w', encryption=pyzipper.WZ_AES) as output:
            output.setpassword(b'secret'); output.writestr('page.txt', 'x')
        with self.assertRaises(ArchivePasswordError) as raised, zip_access.open_archive(archive):
            pass
        self.assertTrue(is_password_error(str(raised.exception)))
        self.assertNoCanary(str(raised.exception))

    def test_video_failures_report_only_the_error_kind(self):
        from features.video.playback.mobile.controls import PlaybackControls as VideoCommands
        from features.video.playback.transport import VideoHTTPServer
        reports = []
        loop = SimpleNamespace(call_exception_handler=reports.append)
        commands = VideoCommands.__new__(VideoCommands)
        commands.jobs = set()
        commands.owner = SimpleNamespace(app=SimpleNamespace(loop=loop))
        class Failed:
            def cancelled(self):
                return False

            def exception(self):
                return OSError(2, 'No such file', FILE)
        failed = Failed()
        with self.sinks.capture():
            commands.finished(failed)
            try:
                raise RuntimeError(f'remux failed for {FILE}')
            except RuntimeError:
                VideoHTTPServer.handle_error(None, None, ('127.0.0.1', 1))
        self.assertEqual(reports, [dict(message='Video control failed: FileNotFoundError')])
        self.assertIn('Video request failed: RuntimeError', self.sinks.stderr.getvalue())
        self.assertNoCanary()

    def test_the_comic_reader_logs_only_the_kind_of_an_unreadable_page(self):
        from features.reading.comics.reader.desktop.window import ComicReaderWindow
        shown = []
        canvas = SimpleNamespace(message='', setToolTip=shown.append, update=lambda: None)
        window = SimpleNamespace(closing=False, pages=object(), page=3, shown_page=2, canvas=canvas,
                                 keys=SimpleNamespace(stop=lambda: None), _update_controls=lambda: None,
                                 statusBar=lambda: SimpleNamespace(showMessage=shown.append))
        error = ValueError(f'Bad entry {FOLDER}/{NAME}/001.jpg in {NAME}.cbz: {SIZE} bytes, image/jpeg')
        with self.sinks.capture():
            ComicReaderWindow._loaded(window, window.pages, 3, None, error)
        self.assertIn('Cannot read page: ValueError', self.sinks.text())
        self.assertIn(NAME, shown[0])  # The reader still tells its own user what failed.
        self.assertNoCanary()

    def test_saved_data_notes_keep_no_error_text_and_no_file_once_protected(self):
        from services import location_data
        notes = self.folder / 'not-kept.log'
        with patch.object(location_data, 'diagnostic_log', notes), self.sinks.capture():
            location_data.note('Folders hub unavailable: OSError')
            self.assertIn('Folders hub unavailable: OSError', notes.read_text())
            self.protect()
            try:
                raise OSError(2, 'No such file', FILE)
            except OSError as error:
                location_data.note(f'Library cache: not kept: {error}')  # A careless caller.
        self.assertNotIn('not kept', notes.read_text())  # Protected: no note file is written.
        self.assertNoCanary()

    def test_a_session_remote_bridge_error_is_fixed_text(self):
        from features.rclone.remote.mobile import cloud_bridge
        client = cloud_bridge.CloudClient.__new__(cloud_bridge.CloudClient)
        client.credential_state = SimpleNamespace(package_records=[
            dict(saved=False, remotes=[REMOTE], aliases={}), dict(saved=True, remotes=['library'], aliases={})])
        client.call, client.free = (lambda action, data: 1), (lambda pointer: None)
        reply = json.dumps(dict(ok=False, error=f'directory not found: {FILE} ({SIZE} bytes)')).encode()
        with patch.object(cloud_bridge.ctypes, 'string_at', return_value=reply):
            with self.assertRaises(ValueError) as session:
                client._request('list', remote=REMOTE, path=FOLDER)
            with self.assertRaises(ValueError) as saved:
                client._request('list', remote='library', path=FOLDER)
        self.assertIn('remote folder was not found', str(session.exception))
        self.assertNoCanary(str(session.exception))
        self.assertIn(NAME, str(saved.exception))  # Saved remotes keep rclone's own detail.

    # ---- outside Python's streams ----------------------------------------------------------------

    def test_no_rclone_process_names_a_folder_or_file_in_its_arguments(self):
        # Every user of a computer can read a process's arguments (ps, process-creation audits).
        from features.rclone.remote import executable, resources
        binary = executable.get_rclone_path()
        if not Path(binary).is_file():
            self.skipTest('The pinned rclone is required')
        remote_root = self.folder / 'remote'; (remote_root / FOLDER).mkdir(parents=True)
        (remote_root / FOLDER / f'{NAME}.txt').write_bytes(b'canary payload')
        local = self.folder / 'outgoing' / f'{NAME} copy.txt'; local.parent.mkdir(); local.write_bytes(b'upload')
        config = self.folder / 'fixture.conf'
        config.write_text(f'[{REMOTE}]\ntype = alias\nremote = {remote_root}\n')
        launched, real = [], resources.run_bytes
        def recording(arguments, **options):
            launched.append(list(arguments))
            return real(arguments, **options)
        provider = resources.RemoteResources(config, REMOTE, binary=binary)
        self.addCleanup(provider.close)
        with patch.object(resources, 'run_bytes', recording):
            self.assertEqual([row['name'] for row in provider.list(FOLDER)], [f'{NAME}.txt'])
            self.assertFalse(provider.stat(f'{FOLDER}/{NAME}.txt')['IsDir'])
            self.assertTrue(provider.stat(FOLDER)['IsDir'])
            self.assertEqual(provider.read_bytes(f'{FOLDER}/{NAME}.txt'), b'canary payload')
            provider.upload(local, FOLDER)
        self.assertEqual((remote_root / FOLDER / local.name).read_bytes(), b'upload')
        self.assertGreater(len(launched), 4)
        for arguments in launched:
            for canary in (NAME, FOLDER, str(remote_root)):
                self.assertFalse(any(canary in argument for argument in arguments), arguments)

    def test_library_messages_and_warnings_keep_only_their_kind_once_protected(self):
        import warnings
        self.protect()
        with self.sinks.capture():
            # pypdf quoting an outline title it could not resolve, and zipfile naming a member.
            logging.getLogger('pypdf._doc_common').warning('Unknown destination: %r', f'{NAME} chapter')
            warnings.warn(f'Duplicate name: {NAME!r}', UserWarning)
            # Logistics' own fixed-text logs keep their text.
            logging.getLogger('features.reading').warning('Outline unavailable')
        self.assertIn('Outline unavailable', self.sinks.text())
        self.assertIn('UserWarning', self.sinks.stderr.getvalue())
        self.assertNoCanary()

    def test_the_folder_index_host_always_withholds_error_text_and_rotates_its_log(self):
        from services.folders import index_host
        with patch.object(index_host, 'run'), patch.object(log_privacy, 'install') as install, \
                patch.object(index_host.sys, 'stdin', SimpleNamespace(buffer=io.BytesIO())):
            self.assertEqual(index_host.main([str(self.folder / 'index.db')]), 0)
        self.assertTrue(install.call_args.args[0]())  # The host is always a protected process.
        from desktop.shell import folder_indexing
        log = self.folder / 'index.host.log'
        log.write_bytes(b'x' * (folder_indexing.HOST_LOG_LIMIT + 1))
        host = SimpleNamespace()
        with patch.object(folder_indexing.directory_cache, 'database', self.folder / 'index.db'), \
                patch.object(folder_indexing.subprocess, 'Popen', return_value=host):
            self.assertIs(folder_indexing.IndexService._start_host(None), host)
        self.assertTrue((self.folder / 'index.host.log.1').exists())
        self.assertEqual(log.stat().st_size, 0)

    def test_session_remotes_are_never_mounted_as_folders(self):
        from features.rclone.subfeatures.fuse.mounts import manager
        with self.sinks.capture(), patch.object(manager, 'is_mount_path_mounted', side_effect=AssertionError('no mount')):
            self.assertFalse(manager.mount_remote(REMOTE, self.folder / 'package.session', self.folder / 'mount'))


if __name__ == '__main__':
    unittest.main()
