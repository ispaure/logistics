"""Application-owned optional baseline discovery and asynchronous gutter updates."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from concurrent.futures import ThreadPoolExecutor
from threading import Event
from commonUtils.ui import pyside as qt
from commonUtils.ui.code_editor.markers import line_changes

# Jobs contain only immutable Python snapshots, never Qt objects. Destruction may
# abandon a read result safely; each controller submits at most one job at a time.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='editor-diff')


_MAX_CHARACTERS = 250_000


def compare(snapshot, text, details=False, cancel=None, cache=None):
    if cancel is not None and cancel.is_set():
        return ((), '', '') if details else ((), '')
    before, label = snapshot.text, 'Last saved file (unsaved changes)'
    if max(len(before), len(text)) > _MAX_CHARACTERS:
        result = (), 'Change markers unavailable for large documents'
        return (*result, '') if details else result
    if snapshot.path:
        try:
            from features.git.changes.editor_baseline import index_baseline
            before, label = index_baseline(snapshot.path, snapshot.encoding, cancel=cancel, cache=cache)
        except (ImportError, OSError, ValueError, RuntimeError):
            pass
    if len(before) > _MAX_CHARACTERS:
        result = (), 'Change markers unavailable for large baselines'
        return (*result, '') if details else result
    if cancel is not None and cancel.is_set():
        return ((), '', '') if details else ((), '')
    result = line_changes(before, text), label
    return (*result, before) if details else result


class ChangeMarkers(qt.QObject):
    def __init__(self, owner, document, snapshot, views):
        super().__init__(owner)
        self.document, self.snapshot, self.views = document, snapshot, views
        self.future = None
        self.run = None
        self.baseline = ('', '')
        self.cancel = Event()
        self.pending = []
        cancel, pending = self.cancel, self.pending
        def stop():
            cancel.set()
            if pending:
                pending[0].cancel()
        self.destroyed.connect(stop)
        self.timer = qt.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.refresh)
        self.poll = qt.QTimer(self)
        self.poll.setInterval(100)
        self.poll.timeout.connect(self.finished)
        self.refresh_timer = qt.QTimer(self)
        self.refresh_timer.setInterval(2000)
        self.refresh_timer.timeout.connect(self.refresh)
        # One job per buffer can use this cache. It retires with the buffer.
        self._blob_cache = {}
        self._visible = set()
        document.contentsChanged.connect(self.changed)

    def watch(self, view):
        view.setProperty('marker_view', True)
        view.installEventFilter(self)
        if view.isVisible():
            self._shown(view)

    def unwatch(self, view):
        view.removeEventFilter(self)
        self._hidden(view)

    def _shown(self, view):
        self._visible.add(view)
        if not self.refresh_timer.isActive():
            self.refresh_timer.start()
        self.timer.start(0)

    def _hidden(self, view):
        self._visible.discard(view)
        if not self._visible:
            self.refresh_timer.stop()
            self.timer.stop()

    def changed(self):
        for view in self.views():
            if hasattr(view, 'set_line_changes'):
                view.set_line_changes(())
        if self._visible:
            self.timer.start(250)

    def refresh(self):
        if self.future is not None:
            return
        self.request = (self.snapshot(), self.document.revision())
        # characterCount includes the final paragraph separator.
        if self.document.characterCount() > _MAX_CHARACTERS + 1 or len(self.request[0].text) > _MAX_CHARACTERS:
            self._publish((), 'Change markers unavailable for large documents', '')
            return
        try:
            self.future = _executor.submit(compare, self.request[0], self.document.toPlainText(),
                                           True, self.cancel, self._blob_cache)
        except (OSError, RuntimeError):
            self._publish((), 'Change markers unavailable', '')
            return
        self.pending[:] = [self.future]
        self.poll.start()

    def finished(self):
        if self.future is None or not self.future.done():
            return
        future, self.future = self.future, None
        self.pending.clear()
        self.poll.stop()
        try:
            changes, label, before = future.result()
        except Exception:
            changes, label, before = (), 'Change markers unavailable', ''
        if self.request != (self.snapshot(), self.document.revision()):
            if self._visible:
                self.timer.start(250)
            return
        self._publish(changes, label, before)

    def _publish(self, changes, label, before):
        self.baseline = before, label
        for view in self.views():
            if hasattr(view, 'set_line_changes'):
                view.set_line_changes(changes, label + ('\nClick a colored marker to review the change.' if self.run else ''))
                view.gutter.installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == qt.QEvent.Type.Show and watched.property('marker_view'):
            self._shown(watched)
        elif event.type() == qt.QEvent.Type.Hide:
            self._hidden(watched)
        if (self.run is not None and event.type() == qt.QEvent.Type.MouseButtonPress
                and event.button() == qt.Qt.MouseButton.LeftButton and event.position().x() < 8
                and self.request == (self.snapshot(), self.document.revision())):
            view = next((v for v in self.views() if getattr(v, 'gutter', None) is watched), None)
            if view is not None:
                row = view.cursorForPosition(qt.QPoint(0, int(event.position().y()))).blockNumber()
                block = view.document().findBlockByNumber(row)
                top = round(view.blockBoundingGeometry(block).translated(view.contentOffset()).top())
                height = round(view.blockBoundingRect(block).height())
                # An EOF deletion can share a row with a modification. Match
                # the red boundary before the vertical added/modified band.
                change = next((c for c in view.line_changes if c.kind == 'delete'
                    and row == min(c.start, view.blockCount() - 1)
                    and (top if c.start < view.blockCount() else top + height - 3)
                        <= event.position().y()
                        < (top + 3 if c.start < view.blockCount() else top + height)), None)
                if change is None:
                    change = next((c for c in view.line_changes if c.start <= row < c.end), None)
                if change is not None:
                    from ui_toolkit.qt.code_editors.hunk_review import HunkReview
                    review = HunkReview(self, view, change)
                    review.show()
                    return True
        return super().eventFilter(watched, event)
