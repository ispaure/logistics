"""LibVLC track catalogue: audio and subtitle rows, native track metadata, sidecars and chapters."""

import ctypes

from commonUtils.ui import pyside as qt
from PySide6.QtMultimedia import QMediaMetaData


class NativeMediaTrack(ctypes.Structure):
    # libvlc_media_track_t has ONE union pointer. The pinned generated Python
    # binding incorrectly lays out audio/video/subtitle as three pointers.
    _fields_ = [('codec', ctypes.c_uint32), ('original_fourcc', ctypes.c_uint32),
        ('id', ctypes.c_int), ('type', ctypes.c_int), ('profile', ctypes.c_int),
        ('level', ctypes.c_int), ('payload', ctypes.c_void_p), ('bitrate', ctypes.c_uint),
        ('language', ctypes.c_char_p), ('description', ctypes.c_char_p)]


class VLCTracks:
    """Mixin for `VLCPlayer`: the Qt track contract over LibVLC descriptions."""

    def audioTracks(self):
        return self.metadata(self._tracks[0], self.vlc.TrackType.audio)

    def audioTrackLabels(self):
        from features.video.tracks.audio import audio_label
        result = []
        for index, (identity, name) in enumerate(self._tracks[0]):
            if identity < 0:
                result.append('Audio off')
                continue
            info = self._audio_info.get(identity, {})
            language = self._languages.get((self.vlc.TrackType.audio.value, identity), '')
            if language and language != 'und':
                language = qt.QLocale.languageToString(qt.QLocale(language).language())
            result.append(audio_label(sum(row[0] >= 0 for row in self._tracks[0][:index + 1]),
                title=name.decode('utf-8', 'replace') if isinstance(name, bytes) else str(name),
                language=language, **info))
        return result

    def subtitleTracks(self):
        return self.metadata(self.subtitle_rows(), self.vlc.TrackType(2))  # libvlc_track_text

    def subtitle_rows(self):
        return tuple(row for row in self._tracks[1]
            if self._embedded_subtitles is None or row[0] in self._embedded_subtitles)

    def metadata(self, rows, kind):
        result = []
        for identity, label in rows:
            metadata = QMediaMetaData()
            metadata.insert(QMediaMetaData.Key.Title, label.decode('utf-8', 'replace') if isinstance(label, bytes) else str(label))
            language = self._languages.get((kind.value, identity))
            if language:
                metadata.insert(QMediaMetaData.Key.Language, qt.QLocale(language).language())
            result.append(metadata)
        return result

    def read_metadata(self):
        if self.media is None or self.retired:
            return
        table = ctypes.POINTER(ctypes.POINTER(NativeMediaTrack))()
        fetch = ctypes.CFUNCTYPE(ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(type(table)))(
            ('libvlc_media_tracks_get', self.vlc.dll))
        count = fetch(self.media, ctypes.byref(table))
        active_video = self.native.video_get_track()
        try:
            for index in range(min(count, 4096)):
                track = table[index].contents
                if track.language:
                    self._languages[(track.type, track.id)] = track.language.decode('utf-8', 'replace')
                if track.type == self.vlc.TrackType.audio.value and track.payload:
                    audio = ctypes.cast(track.payload, ctypes.POINTER(self.vlc.AudioTrack)).contents
                    self._audio_info[track.id] = dict(
                        codec=track.codec.to_bytes(4, 'little').decode('ascii', 'replace').strip('\x00 '),
                        description=track.description.decode('utf-8', 'replace') if track.description else '',
                        channels=audio.channels, sample_rate=audio.rate)
                if track.type == 1 and track.payload and track.id == active_video:
                    info = ctypes.cast(track.payload, ctypes.POINTER(self.vlc.VideoTrack)).contents
                    width, height = info.width, info.height
                    normalized = round(width * (info.sar_num or 1) / (info.sar_den or 1))
                    if 0 < normalized <= 8192:
                        width = normalized
                    if info.orientation.value in (4, 5, 6, 7):
                        width, height = height, width
                    if 0 < width <= 8192 and 0 < height <= 8192:
                        self._source_size = qt.QSize(width, height)
        finally:
            if count:
                release = ctypes.CFUNCTYPE(None, type(table), ctypes.c_uint)(
                    ('libvlc_media_tracks_release', self.vlc.dll))
                release(table, count)

    def activeSubtitleTrack(self):
        return next((index for index, row in enumerate(self.subtitle_rows()) if row[0] == self.native.video_get_spu()), -1)

    def setActiveSubtitleTrack(self, index):
        if self.retired:
            return
        self._restore_subtitle_track = None
        rows = self.subtitle_rows()
        identity = rows[index][0] if 0 <= index < len(rows) else -1
        self._slaves = [(url, False) for url, selected in self._slaves]
        if identity >= 0 and not self._software_subtitles:
            self._software_subtitles = True
            self.reload()
            self._restore_subtitle_track = identity
        else:
            if self.native.video_get_spu() != identity:
                self.native.video_set_spu(identity)
                self.seek_at(self.position())

    def add_subtitle(self, url, select=True):
        if self.retired or self.media is None:
            return False
        if self._embedded_subtitles is None:
            self._embedded_subtitles = {row[0] for row in (self.native.video_get_spu_description() or ()) if row[0] != -1}
        self._slaves = [(path, selected and not select) for path, selected in self._slaves if path != url]
        self._slaves.append((url, select))
        if select:
            # VLC 3 cannot blend SPU pictures onto opaque hardware surfaces
            # (e.g. VideoToolbox CVPN). Keep hardware decoding for movies that
            # do not use captions; reopen with software composition when needed.
            self._software_subtitles = True
            self.reload()
            self._restore_subtitle_track = None  # Explicit attachment overrides Off.
        return True

    def chapters(self):
        if self.retired:
            return []
        from features.video.tracks.chapters import Chapter
        table = ctypes.POINTER(ctypes.POINTER(self.vlc.ChapterDescription))()
        # The pinned Python binding declares the C output pointer one level too
        # shallow; use the documented ABI locally, without changing global bindings.
        fetch = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_int,
            ctypes.POINTER(type(table)))(('libvlc_media_player_get_full_chapter_descriptions', self.vlc.dll))
        count = fetch(self.native, -1, ctypes.byref(table))
        try:
            return [Chapter(table[index].contents.time_offset,
                (table[index].contents.name or f'Chapter {index + 1}'.encode()).decode('utf-8', 'replace').strip())
                for index in range(max(0, min(count, 10000)))]
        finally:
            if count > 0:
                self.vlc.libvlc_chapter_descriptions_release(table, count)
