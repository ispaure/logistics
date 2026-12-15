"""Audio-language switching for the LibVLC player: selection, native seek cycle and readiness."""

from dataclasses import dataclass
from time import monotonic

from ..backend import AUDIO_SWITCH_ERROR, AUDIO_SWITCH_TIMEOUT, VIDEO_WITHOUT_AUDIO


@dataclass
class AudioSwitch:
    track: int
    position: int
    deadline: float | None


@dataclass
class AudioSeek:
    track: int
    position: int
    buffering: bool = False
    buffered: bool = False
    played: int | None = None
    decoded_audio: int | None = None
    decoded_video: int | None = None
    observed_audio_at: float = 0


class VLCAudioSwitching:
    """Mixin for `VLCPlayer`: holds the position while a new audio track primes."""

    def activeAudioTrack(self):
        identity = self.selected_audio()
        return next((index for index, row in enumerate(self._tracks[0]) if row[0] == identity), -1)

    def selected_audio(self):
        if self._audio_switch is not None:
            return self._audio_switch.track
        if self._video_tail_audio is not None:
            return self._video_tail_audio
        track = self.native.audio_get_track()
        return self._last_audio_track if track < 0 and self._last_audio_track is not None else track

    def setActiveAudioTrack(self, index):
        if self.retired or not 0 <= index < len(self._tracks[0]):
            return
        self._restore_audio_track = None
        self.switch_audio(self._tracks[0][index][0])

    def switch_audio(self, identity):
        switch = self._audio_switch
        if switch is not None and switch.track == identity:
            return
        if switch is None and self.selected_audio() == identity and self._error == self.Error.NoError:
            return
        self.clear_video_tail()
        if self._state == self.PlaybackState.StoppedState:
            self.native.audio_set_track(identity)
            return
        deadline = monotonic() + AUDIO_SWITCH_TIMEOUT if self._state == self.PlaybackState.PlayingState else None
        if switch is not None:
            switch.track, switch.deadline = identity, deadline
            return
        position = self.position()
        if self._pending_seek is None and self._held_position is None:
            position = max(position, self.native.get_time())
        self._audio_switch = AudioSwitch(identity, position, deadline)
        self._pending_seek = self._paused_preview_target = None
        self._seek_target = self._seek_deadline = None
        self.seek_generation += 1
        self.presentation_current = False
        # The native seek coordinates A/V preroll. Keep valid output audible
        # once it starts: polled statistics can lag behind by a full second.
        self.audio.suppress(self._state != self.PlaybackState.PlayingState)
        self.audioSwitchChanged.emit(True, '')

    def audio_switch_buffering(self, event):
        # LibVLC calls this on the input thread. Record the cycle without
        # calling back into the decoder from its event handler.
        seek = self._audio_seek
        if seek is not None:
            if event.u.new_cache < 100:
                seek.buffering = True
                seek.buffered = False
            elif seek.buffering:
                seek.buffered = True

    def finish_audio_switch(self, error=''):
        if self._audio_switch is not None:
            self._audio_switch = self._audio_seek = None
            self.audioSwitchChanged.emit(False, error)

    def fail_audio_switch(self):
        self._error = self.Error.ResourceError
        self.pause()
        self.finish_audio_switch(AUDIO_SWITCH_ERROR)

    def poll_audio_switch(self, state, position, played, decoded_audio=None, decoded_video=None):
        switch, seek = self._audio_switch, self._audio_seek
        if switch.deadline is not None and monotonic() >= switch.deadline:
            self.fail_audio_switch()
            return
        if state not in (self.vlc.State.Playing, self.vlc.State.Paused):
            return
        if state == self.vlc.State.Playing and self._state == self.PlaybackState.PausedState:
            self.native.set_pause(1)
        if not self.native.is_seekable():
            self.fail_audio_switch()
            return
        target = (switch.track, switch.position)
        if seek is None or (seek.buffered and (seek.track, seek.position) != target):
            if self.native.audio_get_track() != switch.track and self.native.audio_set_track(switch.track) != 0:
                self.fail_audio_switch()
                return
            # The seek flushes the prior track and restarts demux and both
            # decoders at the held position. Serialize consecutive requests
            # across the native buffering boundaries.
            self._audio_seek = AudioSeek(*target)
            self.native.set_time(switch.position)
            return
        if not seek.buffered:
            return
        if decoded_audio != seek.decoded_audio:
            seek.decoded_audio = decoded_audio
            seek.decoded_video = decoded_video
            seek.observed_audio_at = monotonic()
        audio_ready = switch.track < 0 or (self._external_route and position > switch.position)
        if not self._external_route and switch.track >= 0 and played is not None:
            # LibVLC reports 100% before the decoder releases buffered audio.
            # Only an increase after the new cycle demonstrates actual output.
            if seek.played is None:
                seek.played = played
            audio_ready = played > seek.played
        if (state != self.vlc.State.Playing or self._state != self.PlaybackState.PlayingState
                or self.native.audio_get_track() != switch.track):
            return
        if audio_ready and position >= switch.position - 200:
            self._error = self.Error.NoError
            self.finish_audio_switch()
            return
        if (decoded_audio is None or decoded_video <= seek.decoded_video
                or getattr(self.parent(), 'network_waits', ())):
            return
        if position - switch.position >= 1250:
            self._error = self.Error.NoError
            self.finish_audio_switch(VIDEO_WITHOUT_AUDIO)
        elif (position <= switch.position + 100 and not audio_ready
                and monotonic() - seek.observed_audio_at >= 1.5
                and not self._external_route and self.native.audio_set_track(-1) == 0):
            # Reenabling an exhausted language can reattach VLC's clock to it.
            # Keep the chosen language for the next seek into playable audio.
            self._video_tail_audio = switch.track
            self._error = self.Error.NoError
            self.finish_audio_switch(VIDEO_WITHOUT_AUDIO)
            self.seek_at(switch.position)
