"""Download one desktop remote item and publish it to an ordinary local folder."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
from tempfile import TemporaryDirectory

from commonUtils.filesystem.local_access import check_local_path
from commonUtils.filesystem.transfers import validate_name
from commonUtils.integrations.wrappers.cmdShellWrapper.binary import BinaryCommandError
from commonUtils.integrations.wrappers.cmdShellWrapper.output import read_stream
from commonUtils.integrations.wrappers.cmdShellWrapper.process import ProcessSupervisor, get_process_group_kwargs
from commonUtils.persistence.publication import rename_exclusive
from commonUtils.runtime.platform.capabilities import Capability, require_capability
from commonUtils.runtime.operations import check_cancelled
from features.rclone.credentials import application_session as session
from features.rclone.remote.resources import remote_failure


def _copy(arguments, environment, check, progress, *, smb=False, observe=None):
    require_capability(Capability.SUBPROCESS, 'remote download')
    check()
    child = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, env=environment, **get_process_group_kwargs())
    events = Queue()
    pending = b''
    diagnostics = bytearray()
    reading = True
    with ProcessSupervisor(child) as supervisor:
        reader = supervisor.start(read_stream, args=(child.stderr, 'stderr', events))
        while reading or child.poll() is None:
            check()
            try:
                _, chunk = events.get(timeout=.05)
            except Empty:
                continue
            if chunk is None:
                reading = False
                continue
            if isinstance(chunk, Exception):
                raise chunk
            lines = (pending + chunk).split(b'\n')
            pending = lines.pop()[-1024 * 1024:]
            for line in lines:
                try:
                    record = json.loads(line)
                except (ValueError, UnicodeError):
                    record = None
                if observe is not None and isinstance(record, dict):
                    observe(record)
                stats = record.get('stats') if isinstance(record, dict) else None
                if isinstance(stats, dict):
                    # rclone errors can contain credentials and staging paths.
                    stats.pop('lastError', None)
                    progress(stats)
                else:
                    diagnostics.extend(line + b'\n')
                    diagnostics = diagnostics[-65536:]
        reader.join()
        check()
        if child.returncode:
            error = BinaryCommandError(child.returncode, (diagnostics + pending)[-65536:])
            raise OSError(remote_failure(error, smb=smb))


def download_remote_item(provider, path, destination, *, cancelled, progress=lambda _stats: None,
                         resume_key=None, from_zero=False, approved=None, recoverable=True,
                         expected_revision=None, listing=None, verify_progress=None):
    """Use the browser's credential generation throughout the staged transfer."""
    relative = provider.relative(path)
    smb = getattr(provider, 'smb', False)
    recoverable = recoverable and not smb
    if not relative:
        raise ValueError('Choose a file or folder in the remote browser.')
    destination = Path(destination)
    validate_name(destination.name)
    destination = destination.parent.resolve(strict=True) / destination.name
    check_local_path(destination, recursive=True)
    from .desktop_download_source import DesktopRanges, desktop_queue
    from .download_recovery import MINIMUM, RestartRequired, recover

    with provider.operation(cancelled), ExitStack() as work:
        def check():
            provider.check()
            check_local_path(destination, recursive=True)
            check_cancelled(cancelled)

        def selected_entry():
            if expected_revision is None:
                return provider.entry(relative)
            # A remote's --stat result for a folder can describe it as a
            # synthetic root. Compare like-for-like with the browser listing.
            for row in provider.list(relative.rpartition('/')[0], cancelled=cancelled):
                if row['path'] == relative and row['revision'] == expected_revision:
                    return row
            raise ValueError('The selected item changed. Select it again before downloading.')

        selection = dict(path=relative)
        queue = None
        if recoverable:
            try:
                queue = desktop_queue(provider)
            except RestartRequired:
                if resume_key:
                    raise
        queued = None if from_zero else resume_key
        if queue is not None and not queued and not from_zero:
            matched = queue.matching(selection, destination)
            if matched:
                queued = matched['id']
        entry = None if queued else selected_entry()
        if from_zero and entry['directory']:
            raise ValueError('The selected file became a directory. Select the source again.')
        if from_zero and queue is not None:
            work.enter_context(queue.restart(selection, destination, approved, entry['size']))
        if queued or (recoverable and not from_zero and not entry['directory'] and
                      (entry['size'] >= MINIMUM or entry['size'] < 0)):
            queue = queue or desktop_queue(provider)
            def report(done, total):
                progress(dict(bytes=done, totalBytes=total, transfers=0, totalTransfers=1))
            playback = None
            if listing is not None:
                size = queue.load(queued)['source']['size'] if queued else entry['size']
                playback = listing.member(relative, size, provider)
            return recover(queue, selection, destination, lambda: DesktopRanges(provider, relative),
                           check=check, progress=report, key=queued, playback=playback,
                           verify_progress=verify_progress)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError('An item with that name already exists. Choose another name.')
        directory = entry['directory']
        if from_zero and not directory:
            from shutil import disk_usage
            if entry['size'] > disk_usage(destination.parent).free:
                raise OSError('Insufficient free space to restart the download.')
        launched = session.launch(provider.context, f'{provider.remote}:{relative}', '')
        if launched is None:
            raise ValueError('The remote credential session has ended. Reopen this remote.')
        environment, source, _ = launched
        with TemporaryDirectory(prefix='.logistics-download-', dir=destination.parent) as temporary:
            staged = Path(temporary) / 'item'
            command = ['copy', '--create-empty-src-dirs'] if directory else ['copyto']
            limits = ['--retries', '1', '--low-level-retries', '1',
                      '--contimeout', '15s', '--timeout', '30s'] if smb else []
            arguments = [str(provider.binary), '--config', session.NULL_CONFIG,
                '--log-level', 'ERROR', '--use-json-log', '--stats', '1s', '--stats-log-level', 'ERROR',
                *limits, *command, '--', source, str(staged)]
            observer = None
            if listing is not None:
                from .desktop_playback import DesktopCopyFiles
                observer = DesktopCopyFiles(listing, provider, relative, staged,
                                            single=None if directory else relative, staged=True)
                arguments[arguments.index('--log-level') + 1] = 'INFO'
            try:
                _copy(arguments, environment, check, progress, **({'smb': True} if smb else {}),
                      **({'observe': observer.record} if observer else {}))
            finally:
                if observer:
                    observer.drain()
            provider.check()
            if not (staged.is_dir() if directory else staged.is_file()):
                raise OSError('The remote download did not produce the selected item.')
            if selected_entry()['directory'] != directory:
                raise ValueError('The selected item changed during the download. Select it again.')
            if observer and not directory:
                # A copyto may log the destination under a different name.
                # rclone has returned success and this is its exclusive stage.
                observer.finished(relative, entry['size'])
            check_local_path(destination, recursive=True)
            check_cancelled(cancelled)
            provider.check()
            try:
                from contextlib import nullcontext
                with listing.changed if listing is not None else nullcontext():
                    rename_exclusive(staged, destination)
                    if listing is not None:
                        listing.relocate(staged, destination)
            except FileExistsError:
                raise FileExistsError('An item with that name already exists. Choose another name.') from None
    return destination
