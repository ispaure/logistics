"""Private reading positions and bookmarks in the user cache, one file per book."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import hashlib
import json
from pathlib import Path
from commonUtils.persistence import atomic_write_json
from commonUtils.runtime.streams import read_up_to

from commonUtils.filesystem.storage import cache_directory

MAX_STATE_BYTES = 128 * 1024


class ReadingState:
    """One file per absolute book path: independent windows cannot lose other books.

    State contains reading preferences and up to 50 bookmarks, never book text.
    Changed chapters are validated by the reader before restoring a position.
    """
    def __init__(self, book_path, *, folder=None):
        from services.documents.history_controls import PositionLease
        self._position_lease = PositionLease()
        self.book_path = Path(book_path).resolve()
        self.root = Path(folder) if folder else cache_directory(create=False)
        identifier = hashlib.sha256(str(self.book_path).encode()).hexdigest()
        self.path = (Path(folder) if folder else cache_directory(create=False) / 'Books') / (identifier + '.json')

    def legacy_load(self):
        if not self._position_lease.valid():
            return {}
        try:
            with self.path.open('rb') as stream:
                content = read_up_to(stream, MAX_STATE_BYTES + 1)
            if len(content) > MAX_STATE_BYTES:
                return {}
            data = json.loads(content.decode('utf-8'))
            if not isinstance(data, dict):
                return {}
            expected = {'path': str, 'font_family': str, 'theme': str, 'font_size': int,
                        'line_spacing': int, 'reading_width': int, 'position': (int, float), 'location': int, 'bookmarks': list,
                        'chapter': int, 'chapters': int}
            return {key: value for key, value in data.items() if key in expected and isinstance(value, expected[key])}
        except (OSError, ValueError):
            return {}

    def save(self, data):
        if not self._position_lease.valid():
            return
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._position_lease.publish(lambda: atomic_write_json(self.path, data, max_bytes=MAX_STATE_BYTES))

    def load(self):
        return self.legacy_load()

    def badge(self, spine=None, *, revision=None):
        from services.documents.progress import open_progress

        progress = open_progress(None, self.book_path, self.root, kind='desktop-epub', revision=revision)
        state = progress.load()
        if progress.can_import_legacy:
            state = self.legacy_load()
        progress.retire()
        total, chapter = state.get('chapters'), state.get('chapter')
        if spine is not None:
            if state.get('path') not in spine:
                return ''
            total, chapter = len(spine), spine.index(state['path'])
        if type(total) is not int or type(chapter) is not int or total <= 0 or not 0 <= chapter < total:
            return ''
        return f'Ch {chapter + 1}/{total}'
