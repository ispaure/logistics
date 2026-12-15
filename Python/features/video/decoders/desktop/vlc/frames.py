"""LibVLC video callbacks that copy decoded RV32 frames into the Qt video sink."""

import ctypes

from commonUtils.ui import pyside as qt


class VLCFrameDelivery:
    """Mixin for `VLCPlayer`: native frame buffers and current-frame presentation."""

    def make_callbacks(self):
        vlc = self.vlc
        # c_char_p converts a writable four-byte chroma pointer into bytes; use
        # the ABI-equivalent void pointer so the setup callback can write it.
        setup_type = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
            ctypes.c_void_p, *([ctypes.POINTER(ctypes.c_uint)] * 4))

        @setup_type
        def setup(opaque, chroma, width, height, pitches, lines):
            if not 0 < width[0] <= 8192 or not 0 < height[0] <= 8192:
                return 0
            ctypes.memmove(chroma, b'RV32', 4)
            pitch = (width[0] * 4 + 31) & ~31
            pitches[0], lines[0] = pitch, (height[0] + 31) & ~31
            self._format = width[0], height[0], pitch, lines[0]
            self._source_size = None
            return 1

        @vlc.CallbackDecorators.VideoLockCb
        def lock(opaque, planes):
            width, height, pitch, lines = self._format
            buffer = ctypes.create_string_buffer(pitch * lines + 31)
            address = (ctypes.addressof(buffer) + 31) & ~31
            with self._buffer_lock:
                self._buffers[address] = (buffer, width, height, pitch,
                    (self.generation, self.seek_generation, self._pending_seek is None))
            planes[0] = address
            return address

        @vlc.CallbackDecorators.VideoUnlockCb
        def unlock(opaque, picture, planes):
            pass

        @vlc.CallbackDecorators.VideoDisplayCb
        def display(opaque, picture):
            with self._buffer_lock:
                value = self._buffers.pop(picture, None)
                pending = self._picture_pending
                if value is not None and not pending:
                    self._picture_pending = True
            if value is not None and not self.retired and not pending:
                buffer, width, height, pitch, generation = value
                offset = int(picture) - ctypes.addressof(buffer)
                # Copy while this native picture still belongs to the callback.
                pixels = memoryview(buffer).cast('B')[offset:offset + pitch * height]
                image = qt.QImage(pixels, width, height, pitch, qt.QImage.Format.Format_RGB32).copy()
                self.picture.emit(image, generation)

        @vlc.CallbackDecorators.VideoCleanupCb
        def cleanup(opaque):
            with self._buffer_lock:
                self._buffers.clear()

        return lock, unlock, display, setup, cleanup

    def present_picture(self, image, generation):
        with self._buffer_lock:
            self._picture_pending = False
        preview = (self._paused_preview_target is not None
            and abs(self.native.get_time() - self._paused_preview_target) <= 200) if not self.retired else False
        current = generation[:2] == (self.generation, self.seek_generation)
        if (not self.retired and self.media is not None and current
                and self._error == self.Error.NoError
                and ((self._state == self.PlaybackState.PlayingState and generation[2]) or preview)):
            if self._source_size is None:
                self.read_metadata()
            if self._source_size is not None and image.size() != self._source_size:
                image = image.scaled(self._source_size, qt.Qt.AspectRatioMode.IgnoreAspectRatio,
                    qt.Qt.TransformationMode.SmoothTransformation)
            self.video.videoSink().setImage(image)
            self.presentation_current = True
            self._paused_preview_target = None
            if self._pause_after_open:
                self.native.set_pause(1)
                self._pause_after_open = False
                self._held_position = self._position
                self.audio.suppress(True)
