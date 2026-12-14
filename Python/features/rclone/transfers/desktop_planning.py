"""Desktop transfer planning; toolkit presentation stays in workflow.py."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from configparser import ConfigParser
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping
from uuid import uuid4

from commonUtils.integrations.wrappers.cmdShellWrapper.binary import BinaryCommandError
from commonUtils.runtime.operations import check_cancelled
from features.rclone.credentials import application_session as session
from . import sync
from .review import ReviewRequest
from .review_cli import scanner
from .service import TransferPlan
from .transfer_options import TransferOptions


@dataclass(frozen=True)
class DesktopTransferRequest:
    source: str
    destination: str
    operation: str
    config: Path
    binary: Path
    options: TransferOptions = TransferOptions()
    crypt_item: object | None = None
    before_start: Callable = field(default=lambda: None, repr=False)
    launch: Mapping = field(default_factory=dict, repr=False)

    def __post_init__(self):
        allowed = {'query', 'wait_for_output', 'dry_run', 'integrated'}
        if set(self.launch) - allowed or any(type(value) is not bool for value in self.launch.values()):
            raise ValueError('Use explicit boolean desktop transfer launch options.')
        object.__setattr__(self, 'source', str(self.source))
        object.__setattr__(self, 'destination', str(self.destination))
        object.__setattr__(self, 'config', Path(self.config))
        object.__setattr__(self, 'binary', Path(self.binary))
        object.__setattr__(self, 'launch', MappingProxyType(dict(self.launch)))


def _snapshot_config(path):
    """Saved credentials use a private child so rclone cannot rewrite the file.

    This also keeps OAuth refreshes during comparison/execution from invalidating
    the original file binding. Session-backed requests already have that boundary.
    """
    if path.suffix == '.session':
        return path, lambda: None
    parser = ConfigParser(interpolation=None)
    with path.open(encoding='utf-8') as stream:
        parser.read_file(stream)
    values = {name: dict(parser[name]) for name in parser.sections()}
    context = path.with_name('transfer-' + uuid4().hex + '.session')
    session.remember(context, values, private=True)
    return context, lambda: session.forget(context)


def _compare(transfer, config_path, emit, cancelled):
    from features.rclone.localcrypt.backend import CryptResources
    binary, item = transfer.binary, transfer.crypt_item
    provider = CryptResources(item, binary=binary) if item is not None and item.data.exists() else None
    decoded = {}
    directory_probe = '.logistics-review-directory'
    encoded_probe = None
    if provider is not None:
        commands = provider._commands
    elif item is not None:
        from commonUtils.runtime.resources.lifetime import WorkerCancellation
        from features.rclone.localcrypt.transport import CryptCommand
        commands = CryptCommand(binary, config_path, WorkerCancellation(), lambda: check_cancelled(cancelled),
                                closed=cancelled, remote=item.remote)
    def display_many(paths, stopping, *, directory=False):
        nonlocal encoded_probe
        check_cancelled(stopping)
        if item is None:
            return list(paths)
        missing = list(dict.fromkeys(path for path in paths if (path, directory) not in decoded))
        if missing:
            values = missing
            if directory:
                if encoded_probe is None:
                    encoded_probe = commands.encode(directory_probe)
                values = [path + '/' + encoded_probe for path in missing]
            values = commands.decode_many(values)
            check_cancelled(stopping)
            for path, plain in zip(missing, values):
                if directory:
                    suffix = '/' + directory_probe
                    if not plain.endswith(suffix):
                        raise ValueError('Invalid encrypted directory review name.')
                    plain = plain[:-len(suffix)]
                decoded[path, directory] = plain
        check_cancelled(stopping)
        return [decoded[path, directory] for path in paths]
    def display(path, stopping, *, directory=False):
        return display_many([path], stopping, directory=directory)[0]
    def cleanup_plan(cancelled):
        if item is None or transfer.operation != 'Push':
            return {}
        from features.rclone.transfers.local_policy import cleanup_candidates
        return cleanup_candidates(item.data, display, cancelled, decode_many=display_many)
    delete_excluded = transfer.operation == 'Push' and bool(transfer.options.excludes)
    def review_labels(paths, stopping, *, directory=False):
        try:
            return display_many(paths, stopping, directory=directory)
        except BinaryCommandError:
            if not delete_excluded:
                raise
            check_cancelled(stopping)
            # A raw destination entry such as .DS_Store has no decoded crypt name.
            # Isolate it so neighboring entries still get their decoded names.
            if len(paths) == 1:
                decoded[paths[0], directory] = paths[0]
                return paths
            mid = len(paths) // 2
            return (review_labels(paths[:mid], stopping, directory=directory)
                    + review_labels(paths[mid:], stopping, directory=directory))
    try:
        return scanner(binary, transfer.source, transfer.destination, config_path, transfer.options,
            display_paths=review_labels,
            display_directories=lambda paths, cancelled: review_labels(paths, cancelled, directory=True),
            cleanup_plan=cleanup_plan, delete_excluded=delete_excluded)(emit, cancelled)
    finally:
        if provider is not None:
            provider.close()


def build_plan(transfer, credentials):
    if not isinstance(transfer, DesktopTransferRequest):
        raise TypeError('Choose a desktop transfer request.')
    from features.rclone.localcrypt.mapping import for_path
    item = transfer.crypt_item or for_path(transfer.source if transfer.operation == 'Push' else transfer.destination)
    transfer = replace(transfer, crypt_item=item,
        options=replace(transfer.options, copy_links=False) if item is not None else transfer.options)
    request = ReviewRequest(transfer.operation, transfer.source, transfer.destination,
                            str(transfer.config), transfer.options)
    path = transfer.config
    grant = credentials.capture(path)
    def active():
        try:
            grant.check()
            return True
        except (OSError, ValueError):
            return False
    def compare(emit, cancelled):
        stopping = lambda: cancelled() or not active()
        check_cancelled(stopping)
        config, release = _snapshot_config(path)
        try:
            check_cancelled(stopping)
            return _compare(transfer, config, emit, stopping)
        finally:
            release()
    def execute(approved, context):
        check_cancelled(context.cancelled)
        transfer.before_start()
        # Publishing a copy association may call arbitrary host hooks. Never
        # let that gap bind the approved transfer to replacement credentials.
        check_cancelled(context.cancelled)
        config, release = _snapshot_config(path)
        retained = False
        def launched(window):
            nonlocal retained
            window.runner.completed.connect(lambda *_: release())
            window.destroyed.connect(lambda *_: release())
            retained = True
            if not window.busy:
                release()
        try:
            check_cancelled(context.cancelled)
            preview = {}
            if transfer.operation == 'Pull' and item is None and ':' in approved.source and not Path(approved.source).is_absolute():
                preview['playback_config'] = path
            return sync.rclone_sync(approved.source, approved.destination, config_path=config,
                executable_path=transfer.binary, track_renames=approved.options.track_renames,
                bw_limit=approved.options.bw_limit, copy_links=approved.options.copy_links,
                excludes=approved.options.excludes, cancelled=context.cancelled,
                skip_localcrypt_integrity=context.skip_localcrypt_integrity,
                on_launch=launched, **preview, **transfer.launch)
        finally:
            if not retained:
                release()
    return TransferPlan(request, compare, active, execute, active=active)
