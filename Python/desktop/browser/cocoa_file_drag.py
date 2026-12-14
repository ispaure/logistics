"""Native AppKit drag of several local files, which Qt's Cocoa drag can hang on.

Qt publishes one pasteboard item per URL and waits in a nested event loop,
which can stall with several items. AppKit's own dragging session takes one
NSDraggingItem per file and returns immediately; the receiving app (Finder or
any other) performs the copy or move. Only messages with exact prototypes are
sent, and every precondition is checked first, because an Objective-C
exception here would end the process.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import ctypes
import sys

from commonUtils.ui import pyside as qt

NSEventTypeLeftMouseDown = 1
NSEventTypeLeftMouseDragged = 6
NSDragOperationCopy = 1
NSDragOperationMove = 16
NSDraggingFormationPile = 1
ICON_SIZE = 48

_bridge = None


class CGPoint(ctypes.Structure):
    _fields_ = [('x', ctypes.c_double), ('y', ctypes.c_double)]


class CGSize(ctypes.Structure):
    _fields_ = [('width', ctypes.c_double), ('height', ctypes.c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [('origin', CGPoint), ('size', CGSize)]


class _Bridge:
    def __init__(self):
        self.ended = lambda: None
        self.objc = objc = ctypes.CDLL('/usr/lib/libobjc.A.dylib')
        ctypes.CDLL('/System/Library/Frameworks/AppKit.framework/AppKit')
        objc.sel_registerName.argtypes = [ctypes.c_char_p]
        objc.sel_registerName.restype = ctypes.c_void_p
        objc.objc_getClass.argtypes = [ctypes.c_char_p]
        objc.objc_getClass.restype = ctypes.c_void_p
        objc.objc_allocateClassPair.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
        objc.objc_allocateClassPair.restype = ctypes.c_void_p
        objc.objc_registerClassPair.argtypes = [ctypes.c_void_p]
        objc.class_addMethod.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p]
        objc.class_addMethod.restype = ctypes.c_bool
        self.address = ctypes.cast(objc.objc_msgSend, ctypes.c_void_p).value
        self._messages = {}
        void, pointer, integer = None, ctypes.c_void_p, ctypes.c_ulong
        self.send_pointer = self.message(pointer, ())
        self.send_integer = self.message(integer, ())
        self.send_with_pointer = self.message(pointer, (pointer,))
        self.send_void = self.message(void, ())
        self.send_void_integer = self.message(void, (ctypes.c_long,))
        self.send_void_bool = self.message(void, (ctypes.c_bool,))
        self.location = self.message(CGPoint, ())
        self.convert = self.message(CGPoint, (CGPoint, pointer))
        self.file_url = self.message(pointer, (pointer, ctypes.c_bool))
        self.utf8 = self.message(pointer, (ctypes.c_char_p,))
        self.set_frame = self.message(void, (CGRect, pointer))
        self.array = self.message(pointer, (ctypes.POINTER(ctypes.c_void_p), ctypes.c_ulong))
        self.begin = self.message(pointer, (pointer, pointer, pointer))
        self.end = self.message(void, (pointer, CGPoint, integer))
        self.source = self._source()

    def message(self, restype, argtypes):
        key = (restype, argtypes)
        if key not in self._messages:
            prototype = ctypes.CFUNCTYPE(restype, ctypes.c_void_p, ctypes.c_void_p, *argtypes)
            self._messages[key] = prototype(self.address)
        return self._messages[key]

    def cls(self, name):
        value = self.objc.objc_getClass(name.encode())
        if not value:
            raise OSError(f'AppKit class {name} is unavailable')
        return value

    def sel(self, name):
        return self.objc.sel_registerName(name.encode())

    def _source(self):
        """One NSObject subclass whose instances answer the dragging-source query."""
        name = b'LogisticsFileDragSource'
        existing = self.objc.objc_getClass(name)
        mask = ctypes.CFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long)
        ended = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, CGPoint, ctypes.c_ulong)
        # Logistics' own views and Finder both honor Copy and Move; the
        # receiver chooses, exactly as for a single dragged file.
        self._mask_imp = mask(lambda this, selector, session, context: NSDragOperationCopy | NSDragOperationMove)
        self._ended_imp = ended(lambda this, selector, session, point, operation: self.ended())
        if existing:
            source_class = existing
        else:
            source_class = self.objc.objc_allocateClassPair(self.cls('NSObject'), name, 0)
            if not source_class:
                raise OSError('Cannot register the drag source')
            self.objc.class_addMethod(source_class,
                                      self.sel('draggingSession:sourceOperationMaskForDraggingContext:'),
                                      ctypes.cast(self._mask_imp, ctypes.c_void_p), b'Q@:@q')
            self.objc.class_addMethod(source_class, self.sel('draggingSession:endedAtPoint:operation:'),
                                      ctypes.cast(self._ended_imp, ctypes.c_void_p), b'v@:@{CGPoint=dd}Q')
            self.objc.objc_registerClassPair(source_class)
        instance = self.send_pointer(source_class, self.sel('alloc'))
        return self.send_pointer(instance, self.sel('init'))

    def nsstring(self, text):
        return self.utf8(self.cls('NSString'), self.sel('stringWithUTF8String:'), text.encode('utf-8'))

    def start(self, view, paths):
        application = self.send_pointer(self.cls('NSApplication'), self.sel('sharedApplication'))
        event = self.send_pointer(application, self.sel('currentEvent'))
        if not event or self.send_integer(event, self.sel('type')) not in (
                NSEventTypeLeftMouseDown, NSEventTypeLeftMouseDragged):
            return False
        window = self.send_pointer(view, self.sel('window'))
        if not window or self.send_pointer(event, self.sel('window')) != window:
            return False
        point = self.convert(view, self.sel('convertPoint:fromView:'),
                             self.location(event, self.sel('locationInWindow')), None)
        items = self.items(point, paths)
        try:
            if not items:
                return False
            values = (ctypes.c_void_p * len(items))(*items)
            array = self.array(self.cls('NSArray'), self.sel('arrayWithObjects:count:'), values, len(items))
            session = self.begin(view, self.sel('beginDraggingSessionWithItems:event:source:'),
                                 array, event, self.source)
            if not session:
                return False
            self.send_void_integer(session, self.sel('setDraggingFormation:'), NSDraggingFormationPile)
            self.send_void_bool(session, self.sel('setAnimatesToStartingPositionsOnCancelOrFail:'), True)
            return True
        finally:
            self.release(items)

    def items(self, point, paths):
        """Retained NSDraggingItems, one per file, stacked under ``point``; [] on failure."""
        workspace = self.send_pointer(self.cls('NSWorkspace'), self.sel('sharedWorkspace'))
        items = []
        for index, path in enumerate(paths):
            text = self.nsstring(str(path))
            url = self.file_url(self.cls('NSURL'), self.sel('fileURLWithPath:isDirectory:'), text, path.is_dir())
            item = self.send_with_pointer(self.send_pointer(self.cls('NSDraggingItem'), self.sel('alloc')),
                                          self.sel('initWithPasteboardWriter:'), url) if url else None
            if not item:
                self.release(items)
                return []
            items.append(item)
            icon = self.send_with_pointer(workspace, self.sel('iconForFile:'), text)
            offset = min(index, 4) * 6
            frame = CGRect(CGPoint(point.x - ICON_SIZE / 2 + offset, point.y - ICON_SIZE / 2 + offset),
                           CGSize(ICON_SIZE, ICON_SIZE))
            self.set_frame(item, self.sel('setDraggingFrame:contents:'), frame, icon)
        return items

    def release(self, objects):
        for value in objects:
            self.send_void(value, self.sel('release'))


def available():
    # QGuiApplication's own answer: only a real Cocoa window id is an NSView.
    return sys.platform == 'darwin' and qt.QGuiApplication.platformName() == 'cocoa'


def bridge():
    global _bridge
    if _bridge is None:
        _bridge = _Bridge()
    return _bridge


def start_native_file_drag(widget, paths, ended=lambda: None):
    """Begin an AppKit session for local paths; False leaves the caller's fallback.

    ``ended`` runs when the session finishes, whether dropped or cancelled.
    """
    host = widget.window() if widget is not None else None
    if not available() or not paths or host is None or not host.isVisible():
        return False
    view = int(host.winId())
    if not view:
        return False
    native = bridge()
    native.ended = ended
    return native.start(view, tuple(paths))
