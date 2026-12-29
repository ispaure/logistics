"""Desktop video document; private media stays in revocable provider streams."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.documents.keymap import qt_keys
from pathlib import Path
from threading import Event
from time import monotonic

from commonUtils.ui import pyside as qt
from PySide6.QtMultimedia import QMediaPlayer

from features.video.playback.content import VideoContent, VIDEO_EXTENSIONS
from features.video.playback.progress import VideoProgress
from features.video.playback.transport import VideoTransport


def clock(milliseconds):
    seconds = max(0, milliseconds // 1000)
    return f'{seconds // 3600}:{seconds // 60 % 60:02}:{seconds % 60:02}'


from .controls import PlaybackTools
from ...decoders.desktop.backend import (
    AUDIO_VIDEO_ERROR, OPEN_ERROR, OPEN_TIMEOUT, SEEK_ERROR, UNKNOWN_DURATION, VIDEO_TRACK_ERROR, QtPlayback,
)
from .presentation import PlaybackPresentation
from .chrome import DockedChrome
from .panels import PlaybackPanels
from ...desktop.icons import video_icon
from .tracks import PlaybackTracks
from .chapters import PlaybackChapters


class VideoWindow(PlaybackPresentation, PlaybackTools, DockedChrome, PlaybackPanels, PlaybackTracks, PlaybackChapters,
                  qt.QMainWindow):
    idle = qt.Signal()
    queue_result = qt.Signal(object)
    chapter_result = qt.Signal(object)
    stream_problem = qt.Signal(str)
    network_wait = qt.Signal(object, bool)
    sidecar_result = qt.Signal(object)
    bounds_result = qt.Signal(object)

    def __init__(self, choice, *, backend_factory=QtPlayback):
        super().__init__()
        self.choice = choice
        self.document_read_only = True
        self.closing = True  # Failed construction must also tolerate a Qt close event.
        self.retired = False
        self._retiring = False
        self.initialized = False
        self.subtitles = None
        self.external = False
        self.external_selection = None
        self.ended = False
        self.seek_at_end = False
        self._last_progress_position = None
        self.chapter_cancelled, self.chapter_worker = Event(), None
        self.chapter_data, self.chapter_menu = None, None
        self.chapter_skip_buttons = ()
        self.transport_failure = None
        self.open_deadline = None
        self.open_failed = False
        self.has_playback_output = False
        self.resource_changed = False
        self.resume_guard = None
        self.sidecar_worker = None
        self.sidecar_data = []
        self.deferred_sidecars = None
        self.subtitle_resources = []
        self.casting = False
        self.receiver_menu = None
        self.process_checks = ()
        from services.desktop_video_access import session_contexts
        self.process_contexts = session_contexts()
        self.backend_factory = backend_factory
        try:
            self.content = VideoContent(choice.provider, choice.path)
            self.transport = VideoTransport(self.content, failed=self.stream_problem.emit,
                waiting=self.network_wait.emit)
            from commonUtils.filesystem.storage import cache_directory
            self.progress = VideoProgress(self.content, cache_directory(create=False) / 'Video')
            self.resume_at = self.progress.load() or None
            self.build()
            self.queue_result.connect(self.queue_loaded)
            self.build_tools(cache_directory(create=False) / 'Video')
            self.build_presentation()
            self.sidecar_result.connect(self.sidecars_loaded)
            self.bounds_result.connect(self.bounds_loaded)
            self.start_sidecars()
            self._last_progress_position = self.progress.position
            if self.progress.resume_notice:
                self.status.setText(self.progress.resume_notice)
            self.closing = False
            self.initialized = True
            self.load_chapters()
            if getattr(self, '_renderer_warning', None):
                self.status.setText(self._renderer_warning)
        except BaseException:
            self.chapter_cancelled.set()
            if self.chapter_worker is not None and self.chapter_worker.is_alive():
                self.chapter_worker.join()
            if self.sidecar_worker is not None:
                self.sidecar_worker.join()
            if hasattr(self, 'lifecycle'):
                self.lifecycle.close()
            if hasattr(self, 'backend'):
                self.backend.retire()
            if hasattr(self, 'transport'):
                self.transport.close()
            for resource in self.subtitle_resources:
                resource.close()
            if hasattr(self, 'content'):
                self.content.close()
            self.deleteLater()
            raise
        self.setAttribute(qt.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(Path(choice.path).name)
        self.resize(1000, 720)
        from ui_toolkit.qt.documents.protection.private_views import protect_private_view
        protect_private_view(self, self.content.provider)
        self.destroyed.connect(choice.close)
        self.player.setSource(qt.QUrl(self.transport.url))
        if self.resume_at:
            self.player.setPosition(self.resume_at)
        self.resume_guard = None
        if self.content.restricted or self.process_contexts:
            try:
                from .privacy import VideoResumeGuard
                from services.desktop_video_access import process_authorization
                authorization, self.process_checks = process_authorization() if not self.content.restricted else (None, ())
                self.resume_guard = VideoResumeGuard(self, authorization=authorization)
            except BaseException:
                self.retire_private_content()
                self.deleteLater()
                raise
        self.startup_pending = True
        qt.QTimer.singleShot(0, self.start_initial_playback)

    def start_initial_playback(self):
        if not self.closing and self.startup_pending:
            self.toggle_play()

    def build(self):
        self.build_chrome()
        self.player.positionChanged.connect(self.position_changed)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.tracksChanged.connect(self.refresh_tracks)
        self.player.mediaStatusChanged.connect(self.media_status)
        self.player.playbackStateChanged.connect(self.update_play)
        self.stream_problem.connect(self.transport_problem)
        self.player.errorOccurred.connect(self.playback_error)
        self.timer = qt.QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.checkpoint)
        self.timer.start()
        self.install_menus()

    def install_menus(self):
        """File, Edit and View menus; every playback key is one of these commands."""
        from ui_toolkit.qt.menus.commands import Command, CommandMenus
        commands = [
            Command("close", "Close", self.close, "File", qt_keys('features.video.playback', 'close'), group="close"),
            Command("undo-seek", "Undo Jump", lambda: self.undo_seek(), "Edit", qt_keys('features.video.playback', 'undo-seek'), group="history"),
            Command("play", "Play / Pause", self.toggle_play, "View", qt_keys('features.video.playback', 'play'), group="playback"),
            Command("back", "Back 10 Seconds", lambda: self.skip(-10000), "View", qt_keys('features.video.playback', 'back'), group="playback"),
            Command("forward", "Forward 10 Seconds", lambda: self.skip(10000), "View", qt_keys('features.video.playback', 'forward'), group="playback"),
            Command("go-to-time", "Go to Time…", lambda: self.go_to_time(), "View", qt_keys('features.video.playback', 'go-to-time'), group="playback"),
            Command("mute", "Mute", lambda: self.mute.click(), "View", qt_keys('features.video.playback', 'mute'), group="sound"),
            Command("previous", "Previous in Queue", lambda: self.queue_move(-1), "View", qt_keys('features.video.playback', 'previous'),
                    lambda: getattr(self, 'queue', None) is not None, group="queue"),
            Command("next", "Next in Queue", lambda: self.queue_move(1), "View", qt_keys('features.video.playback', 'next'),
                    lambda: getattr(self, 'queue', None) is not None, group="queue"),
            Command("full-screen", "Full Screen", self.toggle_fullscreen, "View", qt_keys('features.video.playback', 'full-screen'), group="window"),
            Command("leave", "Exit Full Screen", self.escape_playback, "View", qt_keys('features.video.playback', 'leave'), group="window"),
        ]
        self.command_menus = CommandMenus(self, lambda: [commands])

    def update_play(self, state):
        if hasattr(self, 'requested_play') and not self.network_hold:
            if state == QMediaPlayer.PlaybackState.PausedState:
                self.requested_play = False
            elif state == QMediaPlayer.PlaybackState.PlayingState:
                self.requested_play = True
        playing = getattr(self, 'requested_play', False) or state == QMediaPlayer.PlaybackState.PlayingState
        label = 'Pause' if playing else 'Play'
        video_icon(self.play, 'pause' if playing else 'play')
        self.play.setText(label)
        self.play.setAccessibleName(label)
        self.play.setToolTip(label + ' (Space)')
        if self.status.text() in {'Ready. Press Play to start.', 'Playing.', 'Paused.'}:
            self.status.setText('Playing.' if playing else 'Paused.')

    def update_mute(self, muted):
        label = 'Unmute' if muted else 'Mute'
        self.mute.setText(label)
        self.mute.setChecked(muted)
        video_icon(self.mute, 'muted' if muted else 'speaker')
        self.mute.setAccessibleName(label)
        self.mute.setToolTip(label + ' (M)')

    def skip(self, offset):
        if self.resume_guard is not None and self.resume_guard.blocked:
            return
        try:
            self.content.check_access()
            self.seek_to(self.player.position() + offset)
        except (OSError, ValueError, PermissionError) as error:
            self.player.pause()
            self.status.setText(str(error))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.reflow_chrome()

    def toggle_play(self):
        self.startup_pending = False
        if self.controls_locked or (self.resume_guard is not None and self.resume_guard.blocked):
            return
        if self.resource_changed:
            self.status.setText('The video changed while it was open. Close and reopen it.')
            return
        if self.requested_play:
            self.pause_requested()
            self.checkpoint()
            return
        try:
            self.content.check_access()
            self.transport.resume()
        except (OSError, ValueError, PermissionError) as error:
            self.status.setText(str(error))
            self.player.pause()
            return
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.pause_requested()
            self.checkpoint()
        else:
            if self.player.error() != QMediaPlayer.Error.NoError or self.transport_failure or self.open_failed:
                self.resume_at = self.resume_at or self.player.position() or None
                self.player.setSource(qt.QUrl())
                self.player.setSource(qt.QUrl(self.transport.url))
                if self.resume_at:
                    self.player.setPosition(self.resume_at)
            self.transport_failure = None
            self.open_failed = False
            if self.ended:
                self.seek_at_end = False
            self.requested_play = True
            self.last_frame = self.last_clock = monotonic()
            self.last_audio = 0
            if not self.has_playback_output:
                self.open_deadline = self.last_clock + OPEN_TIMEOUT
                self.status.setText('Opening video…')
            self.player.play()
            self.update_play(self.player.playbackState())
            self.show_controls()

    def duration_changed(self, duration):
        bounds = self.content.media_bounds
        duration = (bounds.get('end_ms') if bounds else None) or duration
        if duration <= 0:
            return
        self.progress.duration = duration
        self.seek.setEnabled(True)
        self.seek.setRange(0, min(duration, 2147483647))
        if self.update_chapter_timeline():
            self.refresh_settings('chapters')
        if self.resume_at is not None and duration > 0:
            self.status.setText("Resumed playback. Use Playback → Start over to restart.")
            self.have_frame = False
            self.last_frame = self.last_clock = monotonic()
            self.last_audio = 0
            self.player.setPosition(min(self.resume_at, duration - 1))
            self.resume_at = None
        self.position_changed(self.player.position())

    def position_changed(self, position):
        self.last_clock = monotonic()
        if (position > 0 and self.open_deadline is not None and self.requested_play
                and not hasattr(self.player, 'audioProgress') and self.player.hasAudio()
                and not self.player.hasVideo()):
            self.clear_playback_wait()
        if not self.seek.isSliderDown():
            self.seek.setValue(position)
        self.update_chapter_actions()
        duration = self.player.duration() or self.progress.duration
        self.update_time(position, duration)
        self.caption.setText(self.subtitles.at(position - self.settings.subtitle_delay_ms) if self.external and self.subtitles else '')
        self.caption.setVisible(bool(self.caption.text()))
        if (not self.closing and self.resume_at is None and not self.ended and not self.seek_at_end
                and self.player.duration() > 0
                and position != self._last_progress_position):
            self.progress.observe(position)
            self._last_progress_position = position

    def transport_problem(self, category):
        if category == 'changed' and not self.resource_changed:
            self.resource_changed = True
            self.chapter_data = []
            self.update_chapter_timeline()
            self.refresh_settings('chapters')
        messages = {
            'access': 'Video access expired. Unlock the source, then press Play to retry.',
            'changed': 'The video changed while it was open. Close and reopen it.',
            'read': 'Video data could not be read. Check the connection, then press Play to retry.',
            'busy': 'The video connection is busy. Press Play to retry.',
        }
        self.transport_failure = messages['changed'] if self.resource_changed else messages.get(category, messages['read'])

    def playback_error(self, *args):
        if self.closing:
            return
        self.open_deadline = None
        self.requested_play = False
        self.network_hold = False
        self.show_controls()
        self.wait_indicator.hide()
        messages = {
            QMediaPlayer.Error.FormatError: AUDIO_VIDEO_ERROR if self.player.duration() > 0 else OPEN_ERROR,
            QMediaPlayer.Error.AccessDeniedError: 'Video access was denied. Unlock the source and press Play to retry.',
            QMediaPlayer.Error.NetworkError: 'The video connection failed. Press Play to retry.',
        }
        detail = self.player.errorString()
        self.status.setText(self.transport_failure or (
            detail if detail in (SEEK_ERROR, VIDEO_TRACK_ERROR) else messages.get(self.player.error(),
                'Playback could not continue. Press Play to retry from this position.')))

    def update_time(self, position, duration):
        self.time.setText(f'{clock(position)} / {clock(duration) if duration else UNKNOWN_DURATION}')

    def seek_to(self, position):
        if self.closing or (self.resume_guard is not None and self.resume_guard.blocked):
            return
        try:
            self.content.check_access()
            duration = self.progress.duration or self.player.duration()
            position = max(0, min(duration, position) if duration else position)
            self.remember_seek(position)
            self.seek_at_end = duration > 0 and position == duration
            if not self.seek_at_end:
                self.progress.observe(position)
                self._last_progress_position = position
            self.have_frame = False
            self.last_frame = self.last_clock = monotonic()
            self.last_audio = 0
            if self.status.text() == SEEK_ERROR:
                self.status.setText('Playing.' if self.requested_play else 'Paused.')
            if self.player.duration() <= 0:
                self.resume_at = position
            self.player.setPosition(position)
        except (OSError, ValueError, PermissionError):
            self.player.pause()
            self.status.setText('Unlock the video before seeking.')

    def toggle_fullscreen(self):
        self.fullscreen.toggle()

    def reopen_renderer(self, renderer, *, cast=False):
        """Retain the same resource and playback intent while changing decoders."""
        if not self.controls_allowed():
            return
        from commonUtils.runtime.resources.selection import ResourceChoice
        from ui_toolkit.qt.documents.opening.editors import retain
        from ...decoders.desktop.backend import desktop_playback
        from ...decoders.desktop.vlc.backend import VLCPlayback
        playing, position, fullscreen = self.requested_play, self.player.position(), self.isFullScreen()
        self.pause_requested()
        self.checkpoint()
        provider = self.content.provider
        release = provider.acquire() if hasattr(provider, 'acquire') else lambda: None
        choice = ResourceChoice(provider, self.content.path, release)
        candidate = None
        try:
            candidate = VideoWindow(choice, backend_factory=VLCPlayback if renderer == 'compatibility' else desktop_playback)
            candidate.startup_pending = False
            candidate.player.setPosition(position)
            if not playing:
                candidate.player.pause()
                if isinstance(candidate.backend, VLCPlayback):
                    candidate.player.play(preserve_pause=True)
            if fullscreen:
                self.fullscreen.leave()
            retain(candidate)
            if fullscreen and not cast:
                candidate.fullscreen.toggle()
            if playing and not (candidate.resume_guard and candidate.resume_guard.blocked):
                qt.QTimer.singleShot(0, candidate.toggle_play)
            if cast:
                qt.QTimer.singleShot(0, candidate.show_receivers)
            self.close()
        except (OSError, RuntimeError, ValueError) as error:
            if candidate is not None:
                candidate.close()
            else:
                choice.close()
            self.status.setText(str(error))

    def show_receivers(self):
        if self.closing or (self.resume_guard is not None and self.resume_guard.blocked):
            return
        try:
            from services.desktop_video_access import require_external
            require_external(self.content)
            self.backend.show_receivers(self, self.cast_button)
        except (OSError, ValueError):
            self.status.setText('Casting is unavailable for this protected source.')

    def show_in_folder(self):
        if self.closing or (self.resume_guard is not None and self.resume_guard.blocked):
            return
        try:
            self.content.check_access()
            from .source_folder import VideoSourceFolder
            from ui_toolkit.qt.documents.opening.editors import retain
            browser = retain(VideoSourceFolder(self.content))
            browser.show()
            self.close()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def media_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.open_deadline = None
            if self.transport_failure:
                self.playback_error()
                return
            was_requested = self.requested_play
            self.requested_play = False
            if self.status.text() == 'Opening video…':
                self.status.setText('Playback finished.')
            self.show_controls()
            self.ended = True
            self.update_chapter_actions()
            self.checkpoint(completed=True)
            if self.settings.autoplay_next and was_requested:
                qt.QTimer.singleShot(0, lambda: self.queue_move(1))
        elif status == QMediaPlayer.MediaStatus.BufferedMedia:
            self.ended = False

    def checkpoint(self, completed=False):
        if self.closing or (self.resume_guard is not None and self.resume_guard.blocked):
            return
        try:
            if completed or self.seek_at_end:
                self.progress.observe(0, completed=True)
                self._last_progress_position = 0
            if self.progress.flush() == 'locked':
                self.status.setText(self.progress.resume_notice)
        except (OSError, ValueError, PermissionError) as error:
            try:
                self.content.check_access()
            except (OSError, ValueError, PermissionError):
                self.player.pause()
            self.status.setText('Resume unavailable: ' + str(error))
        self.idle.emit()

    def retire_private_content(self):
        if self.retired or self._retiring:
            return
        self._retiring = True
        try:
            self._retire_content()
            self.retired = True
        finally:
            self._retiring = False

    def _retire_content(self):
        self.closing = True
        self.requested_play = False
        self.audio.setMuted(True)
        self.player.pause()
        self.transport.suspend()
        self.retire_presentation()
        if self.receiver_menu is not None:
            self.receiver_menu.close()
            self.receiver_menu.clear()
        self.chapter_cancelled.set()
        if self.sidecar_worker is not None:
            self.sidecar_worker.join()
        self.sidecar_data = []
        self.deferred_sidecars = None
        if self.chapter_menu is not None:
            self.chapter_menu.close()
            self.chapter_menu.clear()
        if self.chapter_worker is not None:
            self.chapter_worker.join()
        self.chapter_data = None
        self.update_chapter_timeline()
        if getattr(self, "queue_worker", None) is not None:
            self.queue_worker.join()
        self.queue = None
        if self.tools_menu is not None:
            self.tools_menu.close()
            self.tools_menu.clear()
        self.cache_timer.stop()
        if self.resume_guard is not None:
            self.resume_guard.dispose()
        self.timer.stop()
        self.backend.retire()
        self.caption.clear()
        self.subtitles = None
        self.transport.close()
        for resource in self.subtitle_resources:
            resource.close()
        self.subtitle_resources = []
        self.progress.retire()
        self.content.close()
        self.lifecycle.close()

    close_without_veto = True

    def closeEvent(self, event):
        if self.initialized and not self.retired:
            if not self.closing:
                self.checkpoint()
            self.closing = True
            self.timer.stop()
            self.retire_private_content()
        event.accept()


def open_video_choice(choice, parent=None):
    from ui_toolkit.qt.documents.opening.editors import retain
    try:
        from feature_registry.application import registry
        if not registry.is_feature_enabled('video'):
            raise ValueError('Enable Video Player in Settings → Features before opening a video.')
        from ...decoders.desktop.backend import desktop_playback
        return retain(VideoWindow(choice, backend_factory=desktop_playback))
    except BaseException:
        choice.close()
        raise


def open_video(path, parent=None):
    from ui_toolkit.qt.documents.opening.editors import local_document_choice
    return open_video_choice(local_document_choice(path), parent)


def launch(parent):
    from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
    choice = choose_editor_resource(parent, 'open', extensions=tuple(sorted(VIDEO_EXTENSIONS)))
    return open_video_choice(choice, parent) if choice is not None else None
