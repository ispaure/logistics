"""LibVLC instance creation and the player settings that reconfigure or replace it."""


def instance_for(vlc, scale=1.0):
    from services.video_runtime import decoder_instance
    instance = decoder_instance(vlc, ('--quiet', '--ignore-config', '--no-media-library',
        '--no-metadata-network-access', '--no-lua', '--no-video-title-show',
        '--no-snapshot-preview', '--audio-filter=scaletempo', '--avcodec-hw=any',
        f'--freetype-rel-fontsize={round(16 / scale)}'))
    if instance is None:
        raise RuntimeError('The LibVLC runtime could not initialize its plugins.')
    return instance


class VLCInstanceSettings:
    """Mixin for `VLCPlayer`: applies playback settings, replacing the instance for text scale."""

    def configure(self, settings):
        if self.retired:
            return
        previous = self._settings
        if settings.subtitle_scale != self._font_scale and getattr(self.parent(), 'casting', False):
            raise ValueError('Stop casting before changing subtitle size.')
        self._settings = settings
        self._options = dict(subtitle_delay_ms=settings.subtitle_delay_ms,
            audio_delay_ms=settings.audio_delay_ms)
        self.apply_offsets()
        if settings.subtitle_scale != self._font_scale:
            self.replace_instance(settings.subtitle_scale)
            return
        if self.media is not None and previous is not None and any(
                getattr(settings, key) != getattr(previous, key)
                for key in ('subtitle_scale', 'audio_language', 'subtitle_language')):
            self.reload()
            if previous.audio_language != settings.audio_language:
                self._restore_audio_track = None
            if previous.subtitle_language != settings.subtitle_language:
                self._restore_subtitle_track = None

    def replace_instance(self, scale):
        """VLC text renderer preferences belong to an instance, not media options."""
        opened = self.media is not None
        position, paused = self.position(), self._state != self.PlaybackState.PlayingState
        selected = self.selected_audio(), self.native.video_get_spu()
        candidate = instance_for(self.vlc, scale)
        native = candidate.media_player_new()
        try:
            native.video_set_callbacks(*self._callbacks[:3], None)
            native.video_set_format_callbacks(self._callbacks[3], self._callbacks[4])
        except BaseException:
            native.release()
            candidate.release()
            raise
        backend = self.parent().backend
        if backend.receivers is not None:
            backend.receivers.close()
            backend.receivers = None
        menu = getattr(self.parent(), 'receiver_menu', None)
        if menu is not None:
            menu.close()
            menu.clear()
        self.generation += 1
        self.audio.suppress(True)
        self.native.stop()
        self._events.event_detach(self.vlc.EventType.MediaPlayerBuffering)
        self.native.set_media(None)
        if self.media is not None:
            self.media.release()
            self.media = None
        self.native.release()
        self.instance.release()
        self.native, self.instance = native, candidate
        self._events = native.event_manager()
        self._events.event_attach(self.vlc.EventType.MediaPlayerBuffering, self.audio_switch_buffering)
        self.audio.player = native
        self.audio.setVolume(self.audio.volume())
        self._font_scale = scale
        if opened:
            self.setSource(self._source)
            self._restore_audio_track, self._restore_subtitle_track = selected
            self.setPosition(position)
            self.play(preserve_pause=paused)

    def apply_offsets(self):
        self.native.video_set_spu_delay(self._options.get('subtitle_delay_ms', 0) * 1000)
        self.native.audio_set_delay(self._options.get('audio_delay_ms', 0) * 1000)
