"""Launch Android system photo activities and normalize their results off the UI thread."""

import asyncio


def _helper(app):
    from java import jclass

    return jclass('io.github.ispaure.logistics.notebooks.NotebookPhotos'), app._impl.native


def photo_sources(app):
    helper, activity = _helper(app)
    return ['photos', 'camera'] if helper.cameraAvailable(activity) else ['photos']


async def choose_photo(app, source):
    from java import jclass

    helper, activity = _helper(app)
    if source == 'camera' and not helper.cameraAvailable(activity):
        raise ValueError('The camera is unavailable.')
    capture = helper.camera(activity) if source == 'camera' else None
    future = asyncio.get_running_loop().create_future()
    ok = jclass('android.app.Activity').RESULT_OK

    def close_capture():
        if capture is not None:
            capture.close()

    def complete(code, data):
        if future.done():
            close_capture()
        elif code != ok:
            future.set_result(None)
        elif capture is not None:
            future.set_result(capture)
        else:
            future.set_result(data.getData() if data else None)

    try:
        intent = capture.intent() if capture is not None else helper.choose(activity)
        app._impl.start_activity(intent, on_complete=complete)
    except BaseException:
        close_capture()
        raise
    try:
        selected = await future
    except asyncio.CancelledError:
        # An outstanding camera activity still needs its file grant. Its
        # callback closes the capture if this canvas has already retired.
        if not future.cancelled():
            close_capture()
        raise
    if selected is None:
        close_capture()
        return None

    def encode():
        try:
            return bytes(capture.png() if capture is not None else helper.png(activity, selected))
        finally:
            close_capture()

    return await asyncio.shield(asyncio.to_thread(encode))
