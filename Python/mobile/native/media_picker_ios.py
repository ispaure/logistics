"""Window-owned typed Files and Photos intake for ordinary Markdown."""

import asyncio
from contextlib import contextmanager
from ctypes import CDLL
from pathlib import Path
from tempfile import TemporaryFile
from threading import Event

from rubicon.objc import Block, ObjCClass, ObjCInstance, ObjCProtocol, objc_id, objc_method

from commonUtils.runtime.resources.documents import IOSDocuments
from commonUtils.ui.native.keyboard import native_value
from services.documents.authoring.media_attachments import IMAGE_LIMIT, VIDEO_LIMIT, bounded_copy

_pickers = {}
_photos_delegate = None


def cancel(window):
    picker = _pickers.get(window.id)
    if picker is not None:
        picker.future.cancel()


class MediaFilesDelegate(ObjCClass('NSObject'), protocols=(ObjCProtocol('UIDocumentPickerDelegate'),)):
    @objc_method
    def documentPicker_didPickDocumentsAtURLs_(self, picker, urls) -> None:
        future = self.future
        if not future.done():
            future.set_result((IOSDocuments(), urls[0]) if len(urls) else None)

    @objc_method
    def documentPickerWasCancelled_(self, picker) -> None:
        if not self.future.done():
            self.future.set_result(None)


class _Photo:
    def __init__(self, name, stream):
        self.name, self.stream = name, stream

    @contextmanager
    def open(self, reference):
        yield self.name, self.stream

    def close(self):
        self.stream.close()


def _photo_picker(cache, future):
    global _photos_delegate
    # Load the system frameworks before Rubicon looks up their classes.
    for name in ('Photos', 'PhotosUI'):
        CDLL(f'/System/Library/Frameworks/{name}.framework/{name}')
    if _photos_delegate is None:
        class MediaPhotosDelegate(ObjCClass('NSObject'), protocols=(ObjCProtocol('PHPickerViewControllerDelegate'),)):
            @objc_method
            def picker_didFinishPicking_(self, picker, results) -> None:
                picker.dismissViewControllerAnimated(True, completion=None)
                self.select(results[0].itemProvider if len(results) else None)

        _photos_delegate = MediaPhotosDelegate

    stopped = Event()
    loop = asyncio.get_running_loop()
    progress = callback = None

    def deliver(photo=None, error=None):
        if future.done():
            if photo is not None:
                photo.close()
        elif error is not None:
            future.set_exception(error)
        else:
            future.set_result((photo, None) if photo is not None else None)

    def select(provider):
        nonlocal progress, callback
        if future.done():
            return
        if provider is None:
            deliver()
            return
        types = (('public.png', '.png'), ('public.jpeg', '.jpg'), ('com.compuserve.gif', '.gif'),
                 ('org.webmproject.webp', '.webp'), ('public.mpeg-4', '.mp4'),
                 ('com.apple.quicktime-movie', '.mov'), ('com.apple.m4v-video', '.m4v'))
        selected = next(((uti, suffix) for uti, suffix in types
                         if provider.hasItemConformingToTypeIdentifier(uti)), None)
        if selected is None:
            # Photos can vend a converted JPEG for unsupported image formats.
            selected = ('public.jpeg', '.jpg') if provider.hasItemConformingToTypeIdentifier('public.image') else None
        if selected is None:
            deliver(error=ValueError('Photos did not provide a supported image or video.'))
            return
        uti, suffix = selected
        suggested = str(native_value(provider.suggestedName) or 'Photo')
        name = (suggested if Path(suggested).suffix.lower() == suffix
                else (Path(suggested).stem or 'Photo') + suffix)
        limit = VIDEO_LIMIT if suffix in ('.mov', '.mp4', '.m4v') else IMAGE_LIMIT

        def loaded(url, error):
            stream = None
            try:
                if stopped.is_set():
                    return
                if error or not url:
                    raise ValueError('Photos could not provide the selected item.')
                path = Path(str(native_value(ObjCInstance(url).path)))
                # Photos owns the URL only during this callback.
                stream = TemporaryFile(dir=cache)
                with path.open('rb') as incoming:
                    bounded_copy(incoming, stream, limit, cancelled=stopped.is_set)
                stream.seek(0)
                loop.call_soon_threadsafe(deliver, _Photo(name, stream))
                stream = None
            except Exception as failure:
                if not stopped.is_set():
                    loop.call_soon_threadsafe(deliver, None, failure)
            finally:
                if stream is not None:
                    stream.close()

        callback = Block(loaded, None, objc_id, objc_id)
        progress = provider.loadFileRepresentationForTypeIdentifier(uti, completionHandler=callback)

    def stop():
        stopped.set()
        if progress is not None:
            progress.cancel()

    config = ObjCClass('PHPickerConfiguration').alloc().init()
    config.selectionLimit = 1
    config.preferredAssetRepresentationMode = 2  # Compatible representation.
    filters = ObjCClass('PHPickerFilter')
    config.filter = filters.anyFilterMatchingSubfilters([native_value(filters.imagesFilter), native_value(filters.videosFilter)])
    picker = ObjCClass('PHPickerViewController').alloc().initWithConfiguration(config)
    delegate = _photos_delegate.alloc().init()
    delegate.select = select
    return picker, delegate, stop


async def pick(app, source, *, valid):
    from services.mobile_prompts import ios_presenter

    window = app.main_window
    if window.id in _pickers:
        raise ValueError('A media picker is already open in this window.')
    future = asyncio.get_running_loop().create_future()
    stop = None
    if source == 'photos':
        picker, delegate, stop = _photo_picker(app.paths.cache, future)
    else:
        # Open mode retains the security grant until IOSDocuments closes it.
        picker = ObjCClass('UIDocumentPickerViewController').alloc().initWithDocumentTypes(
            ['public.image', 'public.movie'], inMode=1)
        picker.allowsMultipleSelection = False
        delegate = MediaFilesDelegate.alloc().init()
    delegate.future = future
    picker.delegate = delegate
    # A swipe dismissal has no Photos delegate result.
    picker.modalInPresentation = True
    _pickers[window.id] = delegate
    try:
        controller = await ios_presenter(window, valid)
        if controller is None:
            return None
        controller.presentViewController(picker, animated=True, completion=None)
        return await future
    finally:
        if future.cancelled() and native_value(picker.presentingViewController) is not None:
            picker.dismissViewControllerAnimated(False, completion=None)
        if stop is not None:
            stop()
        _pickers.pop(window.id, None)
