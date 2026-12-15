"""Unequal audio/video stream ends for the LibVLC player: tail fallbacks, output stalls and completion."""

from dataclasses import dataclass
from time import monotonic

from ..backend import SEEK_TIMEOUT


@dataclass
class OutputObservation:
    position: int
    decoded_audio: int
    played_audio: int
    decoded_video: int
    displayed_video: int
    audio_changed: float
    video_changed: float


class VLCStreamTails:
    """Mixin for `VLCPlayer`: keeps playing when one stream ends before the other."""

    def failed_at_end(self):
        if self._external_route:
            return False
        if not self.media.get_stats(self.stats):
            return not (self._displayed or self._played_audio)
        if self._displayed or self.stats.decoded_video:
            return False
        if not (self._played_audio or self.stats.decoded_audio):
            return True
        if not self._audio_only and not self._advanced_start and self._source.path().lower().endswith('.avi'):
            self._video_track_failed = any(
                track.type == self.vlc.TrackType.video for track in (self.media.tracks_get() or ()))
        return self._video_track_failed

    def follow_audio_tail(self, position):
        if (self._audio_only or self._external_route
                or (self.duration() - position <= 1500 and not self.in_audio_tail(position))
                or getattr(self.parent(), 'network_waits', ())
                or self.native.audio_get_track() < 0 or self.native.video_get_track() < 0):
            return False
        self.reopen_at(position, audio_only=True)
        return True

    def in_audio_tail(self, position):
        bounds = getattr(getattr(self.parent(), 'content', None), 'media_bounds', None)
        if not bounds or self.native.audio_get_track() < 0 or self.native.video_get_track() < 0:
            return False
        video = [track.get('end_ms') for track in bounds.get('video', ())]
        audio = [track.get('end_ms') for track in bounds.get('audio', ())]
        if not video or not audio or any(value is None for value in video + audio):
            return False
        return max(video) - 100 <= position < max(audio) and max(video) < max(audio)

    def clear_video_tail(self):
        if self._video_tail_audio is not None:
            self._video_tail_audio = None
            self.videoOnlyChanged.emit(False)

    def follow_video_tail(self, position):
        if (self._video_tail_audio is not None or self._external_route or self.duration() - position <= 1500
                or getattr(self.parent(), 'network_waits', ())
                or self.native.video_get_track() < 0):
            return False
        audio = self.native.audio_get_track()
        if audio < 0 or self.native.audio_set_track(-1) != 0:
            return False
        # VLC's clock can stay attached to the finished audio stream.
        # Re-prime the remaining video without discarding its subtitle output.
        self._video_tail_audio = audio
        self.seek_at(position)
        self.videoOnlyChanged.emit(True)
        return True

    def observe_output(self, position):
        played, decoded = self.stats.played_abuffers, self.stats.decoded_video
        if played > self._played_audio and self._state == self.PlaybackState.PlayingState:
            self.audioProgress.emit()
        self._played_audio = played
        if self._state != self.PlaybackState.PlayingState:
            self._clock_observation = None
            return False
        now = monotonic()
        observation = self._clock_observation
        if observation is None or position != observation.position:
            self._clock_observation = OutputObservation(
                position, self.stats.decoded_audio, played, decoded, self.stats.displayed_pictures, now, now)
            return False
        if decoded != observation.decoded_video:
            observation.decoded_video, observation.video_changed = decoded, now
            observation.played_audio = played
        if self.stats.decoded_audio != observation.decoded_audio:
            observation.decoded_audio, observation.audio_changed = self.stats.decoded_audio, now
            observation.displayed_video = self.stats.displayed_pictures
        if self._audio_only and played != observation.played_audio:
            observation.played_audio, observation.audio_changed = played, now
        if self._audio_only and now - max(observation.audio_changed, observation.video_changed) >= SEEK_TIMEOUT:
            # Unknown stream bounds cannot justify completion. A native tail
            # which stops producing output must leave a bounded, retryable error.
            self.fail_seek()
            return True
        target = self._seek_target if self._seek_target is not None else position
        if played > observation.played_audio and now - observation.video_changed >= 1.5:
            return self.follow_audio_tail(target)
        if self.stats.displayed_pictures > observation.displayed_video and now - observation.audio_changed >= 1.5:
            return self.follow_video_tail(target)
        return False

    def finish_declared_media(self, position):
        bounds = getattr(getattr(self.parent(), 'content', None), 'media_bounds', None)
        end = bounds.get('end_ms') if bounds else None
        if (not end or self._state != self.PlaybackState.PlayingState
                or self._pending_seek is not None or self._seek_target is not None
                or position < end - 100):
            self._end_observation = None
            return False
        # VLC's final clock tick can precede the final sample boundary. Wait for
        # the clock and delivered audio to settle, rather than a late SPU EOF.
        output = position, self.stats.played_abuffers
        now = monotonic()
        if self._end_observation is None or self._end_observation[:2] != output:
            self._end_observation = (*output, now)
            return False
        if now - self._end_observation[2] < .5:
            return False
        self.stop()
        self._completed = True
        self._position = end
        self.positionChanged.emit(end)
        self.mediaStatusChanged.emit(self.MediaStatus.EndOfMedia)
        return True
