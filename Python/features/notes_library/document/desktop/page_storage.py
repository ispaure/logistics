"""Provider-backed reads, writes, media and links for a desktop library document page."""

from pathlib import Path
from commonUtils.ui import pyside as qt
from ...core.documents import MAX_NOTE


class PageStorage:
    def __init__(self, window):
        self.window, self.data, self.path = window, b'', None
        self.resources = {}
        self.private = True  # Never render diagrams through a temporary file.
    def read_bytes(self, path):
        if path != self.path:
            raise ValueError('Open notes through the Notes Library navigation.')
        return self.data
    def submit_write(self, path, data, expected, completed):
        owner = self.window
        if owner.progress.busy or owner.locked or owner.library is None:
            completed('Notes Library is busy or locked.')
            return
        if path != self.path:
            completed('Save notes through their selected library context.')
            return
        relative = owner.library.contained(path.relative_to(owner.provider.root.resolve()).as_posix())
        owner.pending = ('save', relative, data, completed)
        owner.set_navigation_enabled(False)
        owner.viewer.setEnabled(False)
        def write(report, cancelled):
            from services.documents.storage import DocumentResource
            with DocumentResource(owner.provider, relative, max_bytes=MAX_NOTE, independent=False) as resource:
                if resource.read(cancelled=cancelled) != expected:
                    raise ValueError('Note changed. Reopen it before saving.')
                resource.save(data, cancelled=cancelled)
        owner.progress.start(write, message='Saving note…')

    def load_resource(self, kind, url):
        if self.window.locked or self.path is None or not self.window.check_provider():
            return qt.QImage() if kind == qt.QTextDocument.ResourceType.ImageResource else qt.QByteArray()
        if not url.isLocalFile():
            url = qt.QUrl.fromLocalFile(str(self.path.parent) + '/').resolved(url)
        target = Path(url.toLocalFile()).resolve()
        data = self.resources.get(target)
        if kind == qt.QTextDocument.ResourceType.ImageResource:
            from commonUtils.ui.markdown.images import prepared_image
            return prepared_image(data, getattr(self.resources, 'errors', {}).get(target))
        return qt.QByteArray(data or b'')

    def video_source(self, url):
        if self.window.locked or not self.window.check_provider():
            return None
        return getattr(self.resources, 'videos', {}).get(Path(url.toLocalFile()).resolve())
    def open_markdown_link(self, target):
        from urllib.parse import urlsplit
        link = urlsplit(target)
        if link.scheme == 'file' or link.path.startswith('/'):
            if qt.QUrl(target).host() != qt.QUrl.fromLocalFile(str(self.path)).host():
                self.window.viewer.status.setText('Choose a note inside this Notes Library.')
                return
            import posixpath
            base = qt.QUrl.fromLocalFile(str(self.path.parent)).path(qt.QUrl.ComponentFormattingOption.FullyEncoded)
            name = posixpath.relpath(link.path, base)
            target = link._replace(scheme='', netloc='', path=name).geturl()
        self.window.open_note(target, fragment=link.fragment, resolve_link=True)

    def open_link(self, path, fragment=''):
        owner = self.window
        if owner.library is not None:
            try:
                import posixpath
                from urllib.parse import quote
                relative = path.relative_to(owner.provider.root.resolve()).as_posix()
                current = self.path.relative_to(owner.provider.root.resolve()).as_posix()
                owner.open_note(quote(posixpath.relpath(relative, posixpath.dirname(current) or '.'), safe='/'),
                                fragment=fragment, resolve_link=True)
            except ValueError as error:
                owner.viewer.status.setText(str(error))
