"""Pinned third-party native-ink codec; see rmscene/LICENSE.py.

The codec logs through :mod:`logging`; ``ink_log`` forwards its warnings to the
app's diagnostics logger with the notebook being read, instead of letting
Python print them bare. Blocks from a newer reMarkable format are kept and
written back unchanged, so that notice is shown once per notebook.
"""

from contextlib import contextmanager
from contextvars import ContextVar
import logging
import threading

reading = ContextVar('reading_notebook', default=None)
_noted = set()
_noted_lock = threading.Lock()
NEWER_FORMAT = 'Some data has not been read'


class _InkLog(logging.Handler):
    def emit(self, record):
        if record.levelno < logging.WARNING:
            return
        try:
            from commonUtils.runtime.diagnostics import Severity, log
            name = reading.get() or 'a notebook'
            message = record.getMessage()
            if message.startswith(NEWER_FORMAT):
                with _noted_lock:
                    if name in _noted:
                        return
                    _noted.add(name)
                log(Severity.INFO, 'Notebooks',
                    f'{name} has pages from a newer reMarkable format. Logistics shows what it can '
                    'and keeps the rest unchanged when saving.')
                return
            log(Severity.ERROR if record.levelno >= logging.ERROR else Severity.WARNING,
                'Notebooks', f'{name}: {message}')
        except Exception:
            self.handleError(record)


@contextmanager
def ink_log(name):
    token = reading.set(name)
    try:
        yield
    finally:
        reading.reset(token)


_logger = logging.getLogger(__name__ + '.rmscene')
if not any(isinstance(handler, _InkLog) for handler in _logger.handlers):
    _logger.addHandler(_InkLog())
_logger.propagate = False
