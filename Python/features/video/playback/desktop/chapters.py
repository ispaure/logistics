"""Desktop video chapters: background chapter reading, timeline marks and chapter skips."""

from threading import Thread

from features.video.tracks.chapters import chapter_targets, read_chapters


class PlaybackChapters:
    """Mixin for `VideoWindow`: loads chapters and moves between their starts."""

    def show_chapters(self):
        if not self.controls_allowed():
            return
        self.refresh_native_chapters()
        self.show_settings('chapters')

    def load_chapters(self):
        if self.chapter_worker is not None:
            return

        def load():
            try:
                rows = read_chapters(self.content, cancelled=lambda:
                                     self.chapter_cancelled.is_set() or self.resource_changed)
            except (OSError, ValueError, PermissionError):
                rows = []
            if not self.chapter_cancelled.is_set():
                self.chapter_result.emit(rows)

        self.chapter_worker = Thread(target=load, name='video-chapters')
        self.chapter_worker.start()

    def refresh_native_chapters(self):
        if self.chapter_data or self.resource_changed or not hasattr(self.player, 'chapters'):
            return
        rows = self.player.chapters()
        if rows:
            self.chapters_loaded(rows)

    def chapters_loaded(self, rows):
        if self.closing or self.chapter_cancelled.is_set() or self.resource_changed:
            return
        if rows or not self.chapter_data:
            self.chapter_data = sorted({row.start_ms: row for row in rows if row.start_ms >= 0}.values(),
                                       key=lambda row: row.start_ms)
        self.update_chapter_timeline()
        self.refresh_settings('chapters')

    def update_chapter_timeline(self):
        starts = tuple(row.start_ms for row in self.chapter_data or ()
                       if row.start_ms < self.seek.maximum() and self.progress.duration > 0)
        if starts == self.seek.chapter_starts:
            return False
        self.seek.chapter_starts = starts
        self.seek.setAccessibleDescription(
            'Chapter starts are marked. Open Chapters for named positions and chapter skips.'
            if self.seek.chapter_starts else '')
        self.seek.update()
        self.update_chapter_actions()
        return True

    def update_chapter_actions(self):
        if self.chapter_skip_buttons:
            targets = chapter_targets(self.seek.chapter_starts, self.chapter_position())
            for button, target in zip(self.chapter_skip_buttons, targets):
                button.setEnabled(target is not None)

    def skip_chapter(self, direction):
        target = chapter_targets(self.seek.chapter_starts, self.chapter_position())[direction]
        if target is not None:
            self.seek_chapter(target)

    def chapter_position(self):
        return self.seek.maximum() if self.ended else self.player.position()

    def seek_chapter(self, target):
        if not self.resource_changed and target in self.seek.chapter_starts and self.controls_allowed():
            self.ended = False
            self.seek_to(target)
