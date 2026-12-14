"""Git cancellation and redaction policy around the shared result worker."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from threading import Event
from commonUtils.ui import pyside as qt
from commonUtils.ui.tasks.operations import ResultWorker
from ..repository.runner import GitRunner, GitCancelled, redact


class GitWorker(ResultWorker):
    progress = qt.Signal(str)

    def __init__(self, executable, action, parent=None):
        super().__init__(lambda: action(self.runner), parent,
                         error_formatter=lambda error: str(error) if isinstance(error, GitCancelled) else redact(str(error)),
                         cancellation_errors=(GitCancelled,))
        self.action = action
        self.cancel_event = Event()
        self.runner = GitRunner(executable, cancel=self.cancel_event, progress=self.progress.emit)

    def cancel(self):
        self.cancel_event.set()
        super().cancel()
