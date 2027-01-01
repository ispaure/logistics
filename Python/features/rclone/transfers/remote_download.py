"""Download one desktop remote item and publish it to an ordinary local folder."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack, contextmanager
from hashlib import new as hash_new
import json
from pathlib import Path
from queue import Empty, Queue
import subprocess
from tempfile import TemporaryDirectory
from unicodedata import normalize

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
from .desktop_download_stream import write_selection
from .launch import transfer_concurrency


LARGE_SELECTION_DOWNLOAD = 256 * 1024 * 1024


def _copy(arguments, environment, check, progress, *, smb=False, observe=None, input_data=None):
    require_capability(Capability.SUBPROCESS, 'remote download')
    check()
    child = subprocess.Popen(arguments, stdin=subprocess.PIPE if input_data is not None else subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL,
                             stderr=subprocess.PIPE, env=environment, **get_process_group_kwargs())
    events = Queue()
    pending = b''
    diagnostics = bytearray()
    reading = True
    with ProcessSupervisor(child) as supervisor:
        reader = supervisor.start(read_stream, args=(child.stderr, 'stderr', events))
        input_failures = []
        writer = (supervisor.start(write_selection, args=(child.stdin, input_data, input_failures))
                  if input_data is not None else None)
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
        if writer is not None:
            writer.join(timeout=1)
        check()
        if child.returncode:
            error = BinaryCommandError(child.returncode, (diagnostics + pending)[-65536:])
            raise OSError(remote_failure(error, smb=smb))
        if input_failures or writer is not None and writer.is_alive():
            raise OSError('The remote download did not receive its complete file selection.')


def _arguments(provider, command, source, stage, *, batch=False):
    smb = getattr(provider, 'smb', False)
    limits = ['--retries', '1'] if smb or batch else []
    if smb:
        limits += ['--low-level-retries', '1', '--contimeout', '15s', '--timeout', '30s']
    return [str(provider.binary), '--config', session.NULL_CONFIG, '--log-level', 'ERROR',
            '--use-json-log', '--stats', '1s', '--stats-log-level', 'ERROR',
            *limits, *command, '--', source, str(stage)]


def _verify_staged_file(path, version, check):
    digest = hash_new(version['algorithm'])
    with path.open('rb') as stream:
        while block := stream.read(4 * 1024 * 1024):
            check()
            digest.update(block)
    if digest.hexdigest() != version['checksum']:
        raise OSError('Downloaded content does not match the selected file checksum.')


@contextmanager
def stage_remote_files(provider, folder, revisions, destination, *, cancelled, progress):
    """Stage exact sibling files together. Fall back to individual copies before publication."""
    with ExitStack() as work:
        def check():
            check_cancelled(cancelled)
            provider.check()
            check_local_path(destination)

        def entries():
            return {row['path']: row for row in provider.list(folder, cancelled=cancelled)
                    if row['path'] in revisions}

        names = {path: Path(path).name for path in revisions}
        try:
            work.enter_context(provider.operation(cancelled))
            # Keep names distinct on case-insensitive or Unicode-normalizing disks.
            if len({normalize('NFC', name).casefold() for name in names.values()}) != len(names):
                raise ValueError('The selected filenames need separate copies.')
            destination = destination.resolve(strict=True)
            parent = destination.stat()
            check()
            for name in names.values():
                validate_name(name)
                target = destination / name
                check_local_path(target, recursive=True)
                if target.exists() or target.is_symlink():
                    raise FileExistsError(name)
            original = entries()
            if set(original) != set(revisions) or any(row['directory'] or row['revision'] != revisions[path]
                                                     for path, row in original.items()):
                raise ValueError('The selected files changed.')
            launched = session.launch(provider.context, f'{provider.remote}:{folder}', '', whole=True)
            if launched is None:
                raise ValueError('The remote credential session has ended.')
            environment, source, _ = launched
            temporary = Path(work.enter_context(TemporaryDirectory(prefix='.logistics-download-', dir=destination)))
            staged = temporary / 'items'
            arguments = _arguments(provider, ['copy', '--files-from-raw', '-', '--no-traverse',
                                              f'--transfers={transfer_concurrency(folder)}'], source, staged,
                                   batch=True)
            selection = ('\n'.join(names.values()) + '\n').encode('utf-8')
            _copy(arguments, environment, check, progress, smb=getattr(provider, 'smb', False), input_data=selection)
            check()
            current = entries()
        except (OSError, ValueError):
            work.close()
            yield None
            return

        def publish(path):
            name = names[path]
            item = staged / name
            before, after = original[path], current.get(path)
            if after is None or after['directory'] or after['revision'] != before['revision']:
                raise ValueError('The selected item changed during the download. Select it again.')
            if item.is_symlink() or not item.is_file() or (before['size'] >= 0 and item.stat().st_size != before['size']):
                raise OSError('The remote download did not produce the complete selected file.')
            check()
            current_parent = destination.stat()
            if ((current_parent.st_dev, current_parent.st_ino) != (parent.st_dev, parent.st_ino)
                    or destination.resolve(strict=True) != destination):
                raise ValueError('The download folder was moved or replaced.')
            target = destination / name
            check_local_path(target, recursive=True)
            try:
                rename_exclusive(item, target)
            except FileExistsError:
                raise FileExistsError('An item with that name already exists. Choose another name.') from None

        yield publish


def download_remote_item(provider, path, destination, *, cancelled, progress=lambda _stats: None,
                         resume_key=None, from_zero=False, approved=None, recoverable=True,
                         expected_revision=None, expected_directory=None, listing=None, verify_progress=None,
                         retry_progress=lambda *_: None, prefer_resume=False):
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
    from .desktop_download_source import DesktopRanges, desktop_queue, retry_download
    from .download_recovery import MINIMUM, RestartRequired, recover

    with provider.operation(cancelled), ExitStack() as work:
        def check():
            provider.check()
            check_local_path(destination, recursive=True)
            check_cancelled(cancelled)

        def selected_entry():
            if expected_revision is None:
                return provider.entry(relative)
            if expected_directory is False:
                row = provider.entry(relative)
                if not row['directory'] and row['revision'] == expected_revision:
                    return row
                raise ValueError('The selected item changed. Select it again before downloading.')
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
        entry = None
        if not queued:
            entry = (retry_download(selected_entry, check, retry_progress, 0, None)
                     if recoverable and not from_zero else selected_entry())
        if from_zero and entry['directory']:
            raise ValueError('The selected file became a directory. Select the source again.')
        if from_zero and queue is not None:
            work.enter_context(queue.restart(selection, destination, approved, entry['size']))
        if queued or (recoverable and not from_zero and not entry['directory'] and
                      (entry['size'] >= MINIMUM or entry['size'] < 0)):
            def report(done, total):
                progress(dict(bytes=done, totalBytes=total, transfers=0, totalTransfers=1))

            try:
                queue = queue or desktop_queue(provider)
                playback = None
                if listing is not None:
                    size = queue.load(queued)['source']['size'] if queued else entry['size']
                    playback = listing.member(relative, size, provider)
                return recover(queue, selection, destination,
                               lambda: DesktopRanges(provider, relative, retrying=retry_progress,
                                                     selection_check=selected_entry if expected_revision is not None else None),
                               check=check, progress=report, key=queued, playback=playback,
                               verify_progress=verify_progress)
            except RestartRequired as error:
                if not prefer_resume or queued or error.checkpoint is not None:
                    raise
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
        version = None
        if (listing is None and not directory and entry['size'] >= 64 * 1024 * 1024
                and not smb and not getattr(provider, 'encrypted', False) and transfer_concurrency(relative) > 1):
            ranges = DesktopRanges(provider, relative)
            if ranges.cloud_hash:
                try:
                    candidate = ranges.stat()
                    if candidate.get('checksum') and candidate['size'] == entry['size']:
                        version = candidate
                except (OSError, RestartRequired):
                    pass
        with TemporaryDirectory(prefix='.logistics-download-', dir=destination.parent) as temporary:
            staged = Path(temporary) / 'item'
            if directory:
                command = ['copy', '--create-empty-src-dirs', f'--transfers={transfer_concurrency(relative)}']
            else:
                command = ['copyto']
            arguments = _arguments(provider, command, source, staged)
            observer = None
            if listing is not None:
                from .desktop_playback import DesktopCopyFiles
                observer = DesktopCopyFiles(listing, provider, relative, staged,
                                            single=None if directory else relative, staged=True)
                arguments[arguments.index('--log-level') + 1] = 'INFO'

            def run(argv):
                _copy(argv, environment, check, progress, **({'smb': True} if smb else {}),
                      **({'observe': observer.record} if observer else {}))

            try:
                if version is None:
                    run(arguments)
                else:
                    tuned = ['--retries', '1', '--multi-thread-cutoff=64Mi', '--multi-thread-chunk-size=16Mi']
                    try:
                        run([*arguments[:-3], *tuned, *arguments[-3:]])
                        _verify_staged_file(staged, version, check)
                    except OSError:
                        check()
                        staged.unlink(missing_ok=True)
                        run([*arguments[:-3], '--multi-thread-streams=0', *arguments[-3:]])
                        _verify_staged_file(staged, version, check)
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
