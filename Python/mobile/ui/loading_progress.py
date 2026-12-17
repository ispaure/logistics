"""Logistics loading-panel policy over explicit shared read progress."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import contextmanager
from contextvars import ContextVar
from services.operation_status import OperationStatus
from commonUtils.runtime.progress import CoalescedProgress
from commonUtils.runtime.streams.progress import reading_stream as measured_stream, ReadingProvider

current_progress = ContextVar('file_opening_progress', default=None)


class OpeningProgress(CoalescedProgress):
    def __init__(self, app, state, bar, label):
        from mobile.documents.sources import opening_visible
        self.visible = lambda: opening_visible(app, state)
        self.bar, self.label = bar, label
        self.cancel_event = self.cancel_button = None
        super().__init__(app.loop, self.update,
                         active=lambda: getattr(app, '_file_loading', None) is state)

    def update(self, completed, total):
        if self.cancel_event is not None and self.cancel_event.is_set():
            return
        status = OperationStatus.reading(completed, total)
        if status.measured:
            self.bar.stop()
            self.bar.max = total
            self.bar.value = completed
        else:
            if self.bar.max is not None:
                self.bar.max = None
                self.bar.start()
        self.label.text = status.reading_label

    def bind_cancel(self, event):
        """Offer cancellation only while this specific provider request owns the panel."""
        if not self.active():
            return
        import toga
        self.cancel_event = event

        def cancel(widget, **kwargs):
            if self.active() and self.cancel_event is event and not event.is_set():
                event.set()
                widget.enabled = False
                self.bar.stop()
                self.bar.max = None
                self.bar.start()
                self.label.text = 'Cancelling…'

        self.cancel_button = toga.Button('Cancel', on_press=cancel)
        self.label.parent.add(self.cancel_button)

    def unbind_cancel(self, event):
        if self.cancel_event is event:
            self.cancel_event = None
            self.label.parent.remove(self.cancel_button)
            self.cancel_button = None


@contextmanager
def reading_stream(stream, *, total=None):
    reporter = current_progress.get()
    with measured_stream(stream, total=total,
                         progress=reporter.publish if reporter is not None else None) as incoming:
        yield incoming


def file_sha256(path):
    from pathlib import Path
    from commonUtils.runtime.streams import stream_signature
    with Path(path).open('rb') as stream, reading_stream(stream) as incoming:
        return stream_signature(incoming)[1]


def opening_options(copies):
    from features.text_editor.documents.text_sessions import LocalTextCopies
    if current_progress.get() is not None and type(copies) is LocalTextCopies:
        return dict(read_provider=ReadingProvider(copies.provider, progress=current_progress.get().publish))
    return {}
