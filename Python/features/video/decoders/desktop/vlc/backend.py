"""LibVLC decoder adapted to the desktop player's Qt event/track contract."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from threading import Lock
from time import monotonic

from commonUtils.ui import pyside as qt
from PySide6.QtMultimedia import QMediaPlayer

from ..backend import AUDIO_SWITCH_TIMEOUT, SEEK_ERROR, SEEK_TIMEOUT, VIDEO_TRACK_ERROR, PlaybackCapabilities
from .audio_output import VLCAudio
from .audio_switching import VLCAudioSwitching
from .frames import VLCFrameDelivery
from .instance import VLCInstanceSettings, instance_for
from .stream_tails import VLCStreamTails
from .tracks import VLCTracks


class VLCPlayer(VLCFrameDelivery, VLCTracks, VLCAudioSwitching, VLCStreamTails, VLCInstanceSettings, qt.QObject):
    positionChanged = qt.Signal(int)
    durationChanged = qt.Signal(int)
    tracksChanged = qt.Signal()
    mediaStatusChanged = qt.Signal(object)
    playbackStateChanged = qt.Signal(object)
    errorOccurred = qt.Signal()
    picture = qt.Signal(object, object)
    renderedProgress = qt.Signal()
    audioProgress = qt.Signal()
    audioOnlyChanged = qt.Signal(bool)
    videoOnlyChanged = qt.Signal(bool)
    audioSwitchChanged = qt.Signal(bool, str)
    PlaybackState = QMediaPlayer.PlaybackState
    Error = QMediaPlayer.Error
    MediaStatus = QMediaPlayer.MediaStatus

    def __init__(self, vlc, instance, video, parent):
        super().__init__(parent)
        self.vlc, self.instance, self.video = vlc, instance, video
        self.native = instance.media_player_new()
        self.media = None
        self.retired = False
        self.generation = 0
        self.seek_generation = 0
        self._state = self.PlaybackState.StoppedState
        self._error = self.Error.NoError
        self._position = self._duration = 0
        self._tracks = ((), ())
        self._pending_seek = None
        self._seek_issued = False
        self._seek_target = self._seek_deadline = None
        self._seek_error = self._audio_only = self._seek_has_audio_and_video = self._completed = False
        self._clock_observation = None
        self._video_tail_audio = None
        self._end_observation = None
        self._last_audio_track = None
        self._played_audio = 0
        self._audio_switch = self._audio_seek = None
        self._paused_preview_target = None
        self._rate = 1.
        self._options = {}
        self._source = qt.QUrl()
        self._settings = None
        self._pause_after_open = False
        self._buffers = {}
        self._buffer_lock = Lock()
        self._format = None
        self._picture_pending = False
        self._held_position = None
        self._slaves = []
        self._restore_audio_track = self._restore_subtitle_track = None
        self._external_route = False
        self._embedded_subtitles = None
        self._software_subtitles = False
        self._source_size = None
        self._languages = {}
        self._audio_info = {}
        self._font_scale = 1.0
        self._opened = False
        self._advanced_start = False
        self._video_track_failed = False
        self.presentation_current = False
        self.stats = vlc.MediaStats()
        self._displayed = 0
        self.audio = VLCAudio(self.native, parent)
        self._callbacks = self.make_callbacks()
        self.native.video_set_callbacks(*self._callbacks[:3], None)
        self.native.video_set_format_callbacks(self._callbacks[3], self._callbacks[4])
        self._events = self.native.event_manager()
        self._events.event_attach(vlc.EventType.MediaPlayerBuffering, self.audio_switch_buffering)
        self.picture.connect(self.present_picture)
        self.timer = qt.QTimer(self)
        self.timer.setInterval(100)
        self.timer.timeout.connect(self.poll)
        self.timer.start()

    def videoSink(self):
        return self.video.videoSink()

    def setSource(self, url, *, audio_only=False, start_position=None):
        if self.retired:
            return
        if self.media is not None:
            self._restore_audio_track = self.selected_audio()
            self._restore_subtitle_track = self.native.video_get_spu()
        self.finish_audio_switch()
        self._source = url
        self.generation += 1
        self.audio.suppress(True)
        self.native.stop()
        self.native.set_media(None)
        if self.media is not None:
            self.media.release()
        self.media = None
        self._position = self._duration = 0
        self._pending_seek = None
        self._seek_issued = False
        self._seek_target = self._seek_deadline = None
        self._seek_error = self._seek_has_audio_and_video = self._completed = False
        was_audio_only = self._audio_only
        self._audio_only = audio_only
        self._end_observation = None
        self._clock_observation = None
        self.clear_video_tail()
        self._last_audio_track = None
        self._played_audio = 0
        self._paused_preview_target = None
        self._pause_after_open = False
        self._held_position = None
        self._error = self.Error.NoError
        self._tracks = ((), ())
        self._opened = False
        self._advanced_start = bool(start_position)
        self._video_track_failed = False
        self.presentation_current = False
        self._displayed = 0
        self._source_size = None
        self._languages = {}
        self._audio_info = {}
        if not audio_only:
            self.videoSink().setImage(qt.QImage())
        if not url.isEmpty():
            self.media = self.instance.media_new_location(url.toString())
            for option in (':network-caching=3000', ':no-sub-autodetect-file', ':no-video-title-show'):
                self.media.add_option(option)
            if start_position is not None:
                self.media.add_option(f':start-time={start_position / 1000}')
            if audio_only:
                self.media.add_option(':no-video')
            if self._software_subtitles:
                self.media.add_option(':codec=avcodec,any')
                self.media.add_option(':avcodec-hw=none')
            if self._settings is not None:
                settings = self._settings
                for option in (f':freetype-rel-fontsize={round(16 / settings.subtitle_scale)}',
                               f':audio-language={settings.audio_language}',
                               f':sub-language={settings.subtitle_language}'):
                    self.media.add_option(option)
            for name, identity in (('audio', self._restore_audio_track), ('sub', self._restore_subtitle_track)):
                if identity is not None and identity >= 0:
                    self.media.add_option(f':{name}-track-id={identity}')
            self.native.set_media(self.media)
            for subtitle, selected in self._slaves:
                self.media.slaves_add(self.vlc.MediaSlaveType.subtitle, 4 if selected else 0, subtitle)
        self.set_state(self.PlaybackState.StoppedState)
        if self._audio_only != was_audio_only:
            self.audioOnlyChanged.emit(self._audio_only)

    def set_state(self, state):
        if state != self._state:
            self._state = state
            self.playbackStateChanged.emit(state)

    def play(self, *, preserve_pause=False):
        if self.retired:
            return
        owner = self.parent()
        if not preserve_pause and not owner.playback_permitted():
            return
        if self._completed and not preserve_pause:
            # Replay restores the original A/V input after a terminal fallback.
            self.setSource(self._source, start_position=0)
        self._pause_after_open = preserve_pause
        if self.media is not None and self.native.play() == 0:
            switch = self._audio_switch
            self.audio.suppress(preserve_pause or self._pending_seek is not None)
            if switch is not None:
                switch.deadline = None if preserve_pause else monotonic() + AUDIO_SWITCH_TIMEOUT
                self._held_position = None
            elif self._held_position is not None:
                # A starvation hold may already equal the paused native clock.
                # Seeking to that exact position needlessly invalidates frames
                # and can miss the asynchronous seek acknowledgement window.
                if (self._pending_seek is not None
                        or self.native.get_time() != self._held_position):
                    if self._audio_only or self._video_tail_audio is not None:
                        self.seek_at(self._held_position)
                    else:
                        self.setPosition(self._held_position)
                self._held_position = None
            self.set_state(self.PlaybackState.PausedState if preserve_pause else self.PlaybackState.PlayingState)

    def pause(self):
        if self.retired:
            return
        self._held_position = self.position()
        if self._audio_only and self._pending_seek is None:
            self._held_position = max(self._held_position, self.native.get_time())
        if self._audio_switch is not None:
            self._audio_switch.deadline = None
        self._pause_after_open = True
        self.audio.suppress(True)
        self.native.set_pause(1)
        self.set_state(self.PlaybackState.PausedState)

    def stop(self):
        if self.retired:
            return
        self.finish_audio_switch()
        self._seek_target = self._seek_deadline = self._pending_seek = None
        self.native.stop()
        self.set_state(self.PlaybackState.StoppedState)

    def playbackState(self):
        return self._state

    def position(self):
        if self._audio_switch is not None:
            return self._audio_switch.position
        if self._pending_seek is not None:
            return self._pending_seek
        return self._held_position if self._held_position is not None else self._position

    def duration(self):
        bounds = getattr(getattr(self.parent(), 'content', None), 'media_bounds', None)
        return (bounds.get('end_ms') if bounds else None) or self._duration

    def setPosition(self, value):
        if self.retired:
            return
        target = max(0, int(value))
        if self.in_audio_tail(target) and not self._external_route:
            self.reopen_at(target, audio_only=True)
            return
        if (self._completed or self._error != self.Error.NoError or self._audio_only
                or self.native.get_state() in (self.vlc.State.Error, self.vlc.State.Ended)):
            self.reopen_at(target)
            return
        if self._video_tail_audio is not None:
            self.native.audio_set_track(self._video_tail_audio)
            self.clear_video_tail()
        self.seek_at(target)

    def reopen_at(self, position, *, audio_only=False):
        playing = self._state == self.PlaybackState.PlayingState
        startup_seek = not audio_only and self.native.video_get_spu() >= 0
        self.setSource(self._source, audio_only=audio_only,
                       start_position=position if startup_seek else None)
        self.seek_at(position)
        if startup_seek:
            # Input startup seek preserves a cue spanning this position. An
            # immediate second set_time can flush that cue from VLC's SPU queue.
            self._seek_issued = True
            self._seek_issued_at = monotonic()
            self._seek_output = (0, 0)
        self.mediaStatusChanged.emit(self.MediaStatus.BufferedMedia)
        self.play(preserve_pause=not playing)

    def seek_at(self, target):
        self._advanced_start |= target > 0
        self._end_observation = None
        if self._audio_switch is not None:
            self._audio_switch.position = target
            if self._audio_switch.deadline is not None:
                self._audio_switch.deadline = monotonic() + AUDIO_SWITCH_TIMEOUT
            if self._held_position is not None:
                self._held_position = target
            self.positionChanged.emit(target)
            return
        self._pending_seek = target
        self._seek_target = target
        self._seek_deadline = monotonic() + SEEK_TIMEOUT
        self._clock_observation = None
        self.presentation_current = False
        self.seek_generation += 1
        self.audio.suppress(True)
        self._seek_issued = False
        if self._held_position is not None:
            self._held_position = self._pending_seek
            self._paused_preview_target = self._pending_seek
        if self.native.get_state() in (self.vlc.State.Playing, self.vlc.State.Paused):
            self.issue_seek()
        self.positionChanged.emit(self._pending_seek)

    def hold_position(self, position):
        self._held_position = position
        self._paused_preview_target = None

    def error(self):
        return self._error

    def errorString(self):
        if self._video_track_failed:
            return VIDEO_TRACK_ERROR
        return SEEK_ERROR if self._seek_error else ''

    def issue_seek(self):
        self._seek_has_audio_and_video = self.native.audio_get_track() >= 0 and self.native.video_get_track() >= 0
        self._seek_issued_at = monotonic()
        self._seek_output = (self.stats.played_abuffers, self.stats.decoded_video)
        self.native.set_time(self._pending_seek)
        self._seek_issued = True

    def fail_seek(self):
        self.pause()
        self._pending_seek = self._seek_target = self._seek_deadline = None
        self._seek_error = True
        self._error = self.Error.ResourceError
        self.errorOccurred.emit()

    def route_renderer(self, renderer):
        if self.retired:
            return False
        position, playing = self.position(), self._state == self.PlaybackState.PlayingState
        self.finish_audio_switch()
        self._opened = False
        self.native.stop()
        if self.native.set_renderer(renderer) != 0:
            self.native.set_renderer(None)
            self._external_route = False
            self._pending_seek = position
            self._seek_issued = False
            if playing:
                self.native.play()
            return False
        self._external_route = renderer is not None
        self._error = self.Error.NoError
        self._pending_seek = position
        self._seek_issued = False
        if playing:
            self.native.play()
        return True

    def setPlaybackRate(self, value):
        self._rate = value
        if not self.retired:
            self.native.set_rate(value)

    def reload(self):
        self.reopen_at(self.position(), audio_only=self._audio_only)

    def poll(self):
        if self.retired or self.media is None or self._seek_error:
            return
        state = self.native.get_state()
        if state in (self.vlc.State.Playing, self.vlc.State.Paused):
            self._opened = True
            track = self.native.audio_get_track()
            if track >= 0:
                self._last_audio_track = track
        if state == self.vlc.State.Playing and self.native.get_rate() != self._rate:
            self.native.set_rate(self._rate)
        if self._handle_terminal_state(state):
            return
        duration = max(0, self.native.get_length())
        if duration > 0 and duration != self._duration:
            self._duration = duration
            self.durationChanged.emit(duration)
        position = max(0, self.native.get_time())
        got_stats = self.media.get_stats(self.stats)
        if self._audio_switch is not None:
            if got_stats:
                self.poll_audio_switch(state, position, self.stats.played_abuffers,
                                       self.stats.decoded_audio, self.stats.decoded_video)
            else:
                self.poll_audio_switch(state, position, None)
            if self._audio_switch is not None or self._error != self.Error.NoError:
                return
        self._advance_seek(state, position, got_stats)
        if got_stats and self.observe_output(position):
            return
        if got_stats and self.finish_declared_media(position):
            return
        if self._seek_deadline is not None and monotonic() >= self._seek_deadline:
            self.fail_seek()
            return
        if self._pending_seek is None and self._state == self.PlaybackState.PlayingState and not self._pause_after_open:
            self.audio.suppress(False)
        if self._pending_seek is None and self._held_position is None and position != self._position:
            self._position = position
            self.positionChanged.emit(position)
        if state == self.vlc.State.Playing and self._pause_after_open and self._pending_seek is None:
            if self._audio_only:
                self.native.set_pause(1)
                self._pause_after_open = False
                self._held_position = position
            else:
                self._paused_preview_target = position
        if got_stats:
            displayed = self.stats.displayed_pictures
            if displayed != self._displayed:
                self._displayed = displayed
                if self.presentation_current:
                    self.renderedProgress.emit()
        self._poll_tracks()

    def _handle_terminal_state(self, state):
        """Stop this tick before reading a clock from expired or reopened media."""
        if state == self.vlc.State.Stopped and self._opened and self._state != self.PlaybackState.StoppedState:
            self.finish_audio_switch()
            self._error = self.Error.ResourceError
            self.set_state(self.PlaybackState.StoppedState)
            self.errorOccurred.emit()
            return True
        if state == self.vlc.State.Error:
            self.finish_audio_switch()
            if self._error == self.Error.NoError:
                self._error = self.Error.NetworkError if self._external_route else self.Error.FormatError
                self.set_state(self.PlaybackState.StoppedState)
                self.errorOccurred.emit()
            return True
        if state == self.vlc.State.Ended:
            self._handle_end()
            return True
        return False

    def _handle_end(self):
        if self._audio_switch is not None:
            if self.duration() - max(self._audio_switch.position, self.native.get_time()) > 1500:
                self.fail_audio_switch()
                return
            self.finish_audio_switch()
        if (self._seek_target is not None and self.duration() - self._seek_target > 1500
                and self._seek_has_audio_and_video and not self._audio_only and not self._external_route):
            if (self.native.get_time() < self._seek_target - 500
                    or (self.media.get_stats(self.stats) and self.stats.played_abuffers > 0)):
                self.reopen_at(self._seek_target, audio_only=True)
                return
        if self._seek_target is not None and self.duration() - self._seek_target > 1500:
            self.fail_seek()
            return
        if self._state != self.PlaybackState.StoppedState and self._error == self.Error.NoError:
            self.set_state(self.PlaybackState.StoppedState)
            if self.failed_at_end():
                self._error = self.Error.FormatError
                self.errorOccurred.emit()
                return
            self._completed = True
            self.mediaStatusChanged.emit(self.MediaStatus.EndOfMedia)

    def _advance_seek(self, state, position, got_stats):
        if self._pending_seek is not None and state in (self.vlc.State.Playing, self.vlc.State.Paused):
            if not self._seek_issued:
                self.issue_seek()
            elif -200 <= position - self._pending_seek <= max(500, 500 * self._rate):
                self._pending_seek = None
        if self._seek_target is not None and self._pending_seek is None:
            advanced = position > self._seek_target + 100 and monotonic() - self._seek_issued_at >= .25
            has_output = self._external_route or (got_stats and (
                self.stats.played_abuffers > self._seek_output[0] or self.stats.decoded_video > self._seek_output[1]))
            if (advanced and has_output) or (state == self.vlc.State.Paused
                                            and abs(position - self._seek_target) <= 200):
                self._seek_target = self._seek_deadline = None
            elif position < self._seek_target - 200:
                # The reported time can jump back to the last video packet
                # after VLC initially echoes the requested time.
                self._pending_seek = self._seek_target

    def _poll_tracks(self):
        tracks = tuple(tuple(row for row in (fetch() or ()) if row[0] != -1)
            for fetch in (self.native.audio_get_track_description, self.native.video_get_spu_description))
        if self.native.video_get_spu() >= 0 and not self._software_subtitles:
            self._software_subtitles = True
            self.reload()
            return
        if tracks != self._tracks:
            self._tracks = tracks
            self.read_metadata()
            if self._restore_audio_track in {row[0] for row in tracks[0]}:
                selected = self._restore_audio_track
                self._restore_audio_track = None
                if self._pause_after_open and self._state == self.PlaybackState.PausedState:
                    self.native.audio_set_track(selected)
                else:
                    self.switch_audio(selected)
            if self._restore_subtitle_track == -1 or self._restore_subtitle_track in {row[0] for row in tracks[1]}:
                if self.native.video_get_spu() != self._restore_subtitle_track:
                    self.native.video_set_spu(self._restore_subtitle_track)
                self._restore_subtitle_track = None
            self.tracksChanged.emit()
            self.apply_offsets()
            self.audio.setVolume(self.audio.volume())
            self.audio.setMuted(self.audio.isMuted())

    def retire(self):
        if self.retired:
            return
        self.retired = True
        self.finish_audio_switch()
        self.timer.stop()
        self.generation += 1
        self.audio.suppress(True)
        self.native.stop()
        self._events.event_detach(self.vlc.EventType.MediaPlayerBuffering)
        self.native.set_media(None)
        if self.media is not None:
            self.media.release()
            self.media = None
        self.videoSink().setImage(qt.QImage())
        self.audio.closed = True
        self.native.release()
        self.instance.release()
        self._slaves.clear()


class VLCPlayback:
    capabilities = PlaybackCapabilities(external_formats=('.srt', '.vtt', '.ass', '.ssa'),
        embedded_subtitle_adjustment=True, audio_delay=True, receivers=True)

    def __init__(self, owner, *, interactive=True):
        from services.video_runtime import binding
        vlc = binding(interactive=interactive)
        instance = instance_for(vlc)
        from .surface import VideoSurface
        self.video = VideoSurface()
        self.player = VLCPlayer(vlc, instance, self.video, owner)
        self.audio = self.player.audio
        self.audio.setVolume(.8)
        self.receivers = None

    def show_receivers(self, owner, anchor):
        if self.receivers is None:
            from ....casting.desktop.receivers import VLCReceivers
            self.receivers = VLCReceivers(self.player)
        owner.show_settings('cast')

    def retire(self):
        if not self.player.retired:
            self.player.audio.suppress(True)
            self.player.native.stop()
        try:
            if self.receivers is not None:
                self.receivers.close()
        finally:
            self.player.retire()
