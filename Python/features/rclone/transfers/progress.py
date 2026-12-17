"""Structured rclone JSON statistics mapped to shared process updates.

Stats follow https://rclone.org/docs/#use-json-log and the core/stats schema.
Terminal text is retained as diagnostics; transfer counters never parse that text.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import math
import re
from commonUtils.ui.tasks.process_runner import ProcessUpdate
from services.operation_status import OperationStatus


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0 else None


class RcloneProgressParser:
    def __init__(self, observe=None):
        self.observe = observe
        self.reset()

    def reset(self):
        self.attempt = 1
        self.metrics = {}
        self.error_records = 0
        self.warning_records = 0

    def _update(self, message, state='running'):
        done, total = self.metrics.get('bytes'), self.metrics.get('total_bytes')
        basis = 'bytes'
        if not total:
            pairs = [(self.metrics.get(key), self.metrics.get('total_' + key)) for key in ('checks', 'files')]
            reported = [(n, maximum) for n, maximum in pairs if n is not None or maximum is not None]
            if reported and all(n is not None and maximum is not None and n <= maximum for n, maximum in reported):
                done, total = map(sum, zip(*reported))
            else:
                done = total = 0
            basis = 'items'
        if not OperationStatus('transfer', done, total).measured:
            total = 0
        self.metrics['progress_basis'] = basis
        return ProcessUpdate(done or 0, total or 0, message, state, self.attempt, dict(self.metrics))

    def __call__(self, line):
        try:
            record = json.loads(line)
        except ValueError:
            record = {'msg': line}
        return self.parse_record(record)

    def parse_record(self, record):
        if not isinstance(record, dict):
            return None
        if self.observe is not None:
            self.observe(record)
        message = str(record.get('msg', ''))
        stats = record.get('stats')
        level = str(record.get('level', '')).casefold()
        if not isinstance(stats, dict):
            if level in ('error', 'critical', 'alert', 'emergency'):
                self.error_records += 1
                self.metrics['last_error'] = message
                if self.metrics.get('errors') is None:
                    self.metrics['reported_errors'] = self.error_records
            elif level in ('warning', 'warn'):
                self.warning_records += 1
            self.metrics['warnings'] = self.warning_records
        match = re.search(r'Attempt (\d+)/(\d+) (failed|succeeded)', message)
        if match:
            attempt, maximum = int(match[1]), int(match[2])
            retrying = match[3] == 'failed' and attempt < maximum
            self.attempt = attempt + 1 if retrying else attempt
            if retrying:
                self.metrics.update(active_transfers=(), speed=None, eta=None)
            return self._update(message, 'retrying' if retrying else 'running')
        if isinstance(stats, dict):
            mapping = {'bytes': 'bytes', 'total_bytes': 'totalBytes', 'speed': 'speed', 'eta': 'eta',
                       'files': 'transfers', 'total_files': 'totalTransfers', 'checks': 'checks',
                       'total_checks': 'totalChecks', 'errors': 'errors', 'elapsed': 'elapsedTime',
                       'deleted': 'deletes', 'deleted_dirs': 'deletedDirs', 'renamed': 'renames', 'listed': 'listed'}
            self.metrics.update({target: _number(stats.get(source)) for target, source in mapping.items()})
            self.metrics['warnings'] = self.warning_records
            if stats.get('lastError'):
                self.metrics['last_error'] = str(stats['lastError'])
            transfers = stats.get('transferring')
            self.metrics['active_transfers'] = tuple({
                'name': str(item.get('name', '')),
                'bytes': _number(item.get('bytes')), 'total_bytes': _number(item.get('size')),
                'speed': _number(item.get('speedAvg')) if _number(item.get('speedAvg')) is not None else _number(item.get('speed')),
                'eta': _number(item.get('eta')), 'percentage': _number(item.get('percentage')),
            } for item in transfers if isinstance(item, dict)) if isinstance(transfers, list) else None
            message = 'Transferring…' if self.metrics.get('total_bytes') else 'Checking / discovering files…'
            return self._update(message)
        if message:
            return self._update(message)
        return None


def add_removal_statistics(window, *, dry_run):
    """Compatibility for the former Qt statistics owner.

    Before: features.rclone.transfers.progress.add_removal_statistics(window, dry_run=False)
    After: features.rclone.transfers.desktop.progress.add_removal_statistics(window, dry_run=False)
    Arguments and progress connections are unchanged.
    """
    import warnings
    from .desktop.progress import add_removal_statistics as add_statistics
    warnings.warn(
        'features.rclone.transfers.progress.add_removal_statistics is deprecated; use '
        'features.rclone.transfers.desktop.progress.add_removal_statistics with the same arguments.',
        FutureWarning, stacklevel=2)
    return add_statistics(window, dry_run=dry_run)
