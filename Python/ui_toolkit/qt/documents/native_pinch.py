"""Route a Qt pinch to a document in local logical coordinates."""

import json

from commonUtils.ui import pyside as qt


class NativePinch(qt.QObject):
    def __init__(self, surface, magnify):
        super().__init__(surface)
        self.surface = surface
        self.magnify = magnify
        self.anchor = None
        self.watch(surface)

    def watch(self, widget):
        if widget is not None:
            widget.installEventFilter(self)

    def eventFilter(self, receiver, event):
        if event.type() == qt.QEvent.Type.Hide:
            self.anchor = None
        if event.type() != qt.QEvent.Type.NativeGesture:
            return False
        kind = event.gestureType()
        gestures = qt.Qt.NativeGestureType
        if kind == gestures.BeginNativeGesture:
            self.anchor = self.surface.mapFromGlobal(event.globalPosition())
        elif kind == gestures.EndNativeGesture:
            self.anchor = None
        elif kind == gestures.ZoomNativeGesture:
            point = self.anchor if self.anchor is not None else self.surface.mapFromGlobal(event.globalPosition())
            if not self.surface.rect().contains(point.toPoint()):
                return False
            factor = 1 + event.value()
            if factor > 0:
                self.magnify(factor, point)
        else:
            return False
        event.accept()
        return True


def web_native_pinch(view, function):
    """Keep Chromium's simulated wheel out of a document's native pinch."""
    def magnify(factor, point):
        zoom = view.zoomFactor() or 1
        args = json.dumps([factor, point.x() / zoom, point.y() / zoom])
        view.page().runJavaScript(f'window.{function}?.(...{args})')

    pinch = NativePinch(view, magnify)
    view.loadFinished.connect(lambda _: pinch.watch(view.focusProxy()))
    pinch.watch(view.focusProxy())
    return pinch
