"""Desktop video track menus, external subtitle attachment and background sidecar discovery."""

from pathlib import Path
from threading import Thread

from PySide6.QtMultimedia import QMediaMetaData

from features.video.playback.content import SubtitleContent


class PlaybackTracks:
    """Mixin for `VideoWindow`: audio and subtitle choices, sidecars and media bounds."""

    def refresh_tracks(self):
        def label(track, index):
            parts = dict.fromkeys(str(track.stringValue(key)) for key in
                (QMediaMetaData.Key.Title, QMediaMetaData.Key.Language) if track.stringValue(key))
            return ' · '.join(parts) or f'Track {index + 1}'
        self.audio_tracks.clear()
        audio_labels = self.player.audioTrackLabels() if hasattr(self.player, 'audioTrackLabels') else []
        for index, track in enumerate(self.player.audioTracks()):
            self.audio_tracks.addItem(audio_labels[index] if index < len(audio_labels) else label(track, index), index)
        self.audio_tracks.setCurrentIndex(self.player.activeAudioTrack())
        self.subtitle_tracks.clear()
        self.subtitle_tracks.addItem('Subtitles off', -1)
        for index, track in enumerate(self.player.subtitleTracks()):
            self.subtitle_tracks.addItem(label(track, index), index)
        if self.subtitles:
            self.subtitle_tracks.addItem('External subtitles', -2)
        for index, (name, subtitles) in enumerate(self.sidecar_data):
            self.subtitle_tracks.addItem(name, -3 - index)
        selected = self.external_selection if self.external_selection is not None else (
            -2 if self.external else self.player.activeSubtitleTrack())
        self.subtitle_tracks.setCurrentIndex(self.subtitle_tracks.findData(selected))

    def select_subtitle(self, index):
        if not self.controls_allowed():
            return
        selected = self.subtitle_tracks.itemData(index)
        if selected is None:
            return
        if selected <= -3:
            name = self.sidecar_data[-3 - selected][0]
            resource = next((item for item in self.subtitle_resources if Path(item.path).name == name), None)
            self.change_setting('subtitle_file', resource.path if resource is not None else name)
            if hasattr(self.player, 'add_subtitle'):
                if self.player.add_subtitle(self.sidecar_data[-3 - selected][1]):
                    self.external_selection = selected
                    self.external = False
                return
            self.subtitles = self.sidecar_data[-3 - selected][1]
            selected = -2
        if selected >= -1:
            self.change_setting('subtitle_track', selected)
        self.external_selection = None
        self.external = selected == -2
        self.player.setActiveSubtitleTrack(-1 if self.external else selected)
        self.position_changed(self.player.position())

    def load_subtitles(self):
        if not self.controls_allowed():
            return
        from ui_toolkit.qt.documents.opening.editors import choose_editor_resource
        from features.video.tracks.subtitles import Subtitles, MAX_SUBTITLE
        # A private video's subtitle picker starts in the same encrypted folder.
        choice = choose_editor_resource(self, 'open', self.content.provider,
            extensions=self.backend.capabilities.external_formats, directory=self.content.path.rpartition('/')[0])
        if choice is None:
            return
        resource = None
        try:
            from services.documents.storage import DocumentPolicy
            if (not DocumentPolicy.for_provider(choice.provider).persistent and
                    (choice.provider.storage_id, getattr(choice.provider, 'storage_namespace', '')) !=
                    (self.content.provider.storage_id, getattr(self.content.provider, 'storage_namespace', ''))):
                raise ValueError('Choose private subtitles from the same storage as the video.')
            resource = SubtitleContent(choice.provider, choice.path)
            same_source = choice.provider is self.content.provider or (
                choice.provider.storage_id == self.content.provider.storage_id and
                getattr(choice.provider, 'storage_namespace', '') == getattr(self.content.provider, 'storage_namespace', ''))
            self.change_setting('subtitle_file', choice.path if same_source else '')
            if hasattr(self.player, 'add_subtitle'):
                url = self.transport.add_subtitle(resource)
                if not self.player.add_subtitle(url):
                    raise ValueError('The decoder could not attach these subtitles.')
                self.subtitle_resources.append(resource)
                self.sidecar_data.append((Path(resource.path).name, url))
                self.external_selection = -3 - (len(self.sidecar_data) - 1)
                self.refresh_tracks()
                resource = None
                return
            with resource.open() as stream:
                self.subtitles = Subtitles(stream.read(MAX_SUBTITLE + 1))
            self.external = True
            self.player.setActiveSubtitleTrack(-1)
            self.refresh_tracks()
            self.position_changed(self.player.position())
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
        finally:
            if resource is not None:
                resource.close()
            choice.close()

    def bounds_loaded(self, bounds):
        if self.closing or self.chapter_cancelled.is_set():
            return
        try:
            self.content.check_access()
        except (OSError, ValueError):
            return
        self.content.media_bounds = bounds
        self.duration_changed(self.player.duration())

    def start_sidecars(self):
        def load():
            from dataclasses import asdict
            from features.video.tracks.chapters import read_media_bounds
            try:
                bounds = read_media_bounds(self.content, cancelled=self.chapter_cancelled.is_set)
                if not self.chapter_cancelled.is_set():
                    self.bounds_result.emit({**asdict(bounds), 'end_ms': bounds.end_ms})
            except (OSError, ValueError):
                pass
            from features.video.tracks.sidecars import discover_sidecars
            from features.video.tracks.subtitles import Subtitles, MAX_SUBTITLE
            resources = []
            rows = []
            try:
                resources = discover_sidecars(self.content,
                    cancelled=self.chapter_cancelled.is_set,
                    extensions=self.backend.capabilities.external_formats,
                    preferred=self.settings.subtitle_file)
                for resource in resources:
                    if self.chapter_cancelled.is_set():
                        break
                    try:
                        if hasattr(self.player, 'add_subtitle'):
                            url = self.transport.add_subtitle(resource)
                            self.subtitle_resources.append(resource)
                            rows.append((Path(resource.path).name, url))
                            continue
                        with resource.open() as stream:
                            subtitles = Subtitles(stream.read(MAX_SUBTITLE + 1))
                        rows.append((Path(resource.path).name, subtitles))
                    except (OSError, ValueError):
                        continue
            except (OSError, ValueError):
                pass
            finally:
                for resource in resources:
                    if resource not in self.subtitle_resources:
                        resource.close()
            if not self.chapter_cancelled.is_set():
                self.sidecar_result.emit(rows)
        self.sidecar_worker = Thread(target=load, name='video-subtitle-discovery')
        self.sidecar_worker.start()

    def sidecars_loaded(self, rows):
        if self.closing or self.chapter_cancelled.is_set():
            return
        if self.resume_guard is not None and self.resume_guard.blocked:
            self.deferred_sidecars = rows
            return
        try:
            self.content.check_access()
        except (OSError, ValueError):
            return
        # Preserve manual attachments made while discovery was still running;
        # their stable indices also identify the selected external subtitle.
        for row in rows:
            if row not in self.sidecar_data:
                self.sidecar_data.append(row)
        self.refresh_tracks()
        saved = Path(self.settings.subtitle_file).name
        if saved:
            for index, (name, _) in enumerate(self.sidecar_data):
                if name == saved:
                    self.select_subtitle(self.subtitle_tracks.findData(-3 - index))
                    break

    def restore_sidecars(self):
        if self.deferred_sidecars is not None:
            rows, self.deferred_sidecars = self.deferred_sidecars, None
            self.sidecars_loaded(rows)
