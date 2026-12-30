"""Application document metadata around the shared editing widget."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui import pyside as qt
from commonUtils.ui.code_editor.views import EditorViews
from commonUtils.persistence.text import TextSnapshot
from commonUtils.formats.code_language import LanguageSelection


class Document(qt.QWidget):
    changed = qt.Signal()

    def __init__(self, snapshot=None, parent=None):
        super().__init__(parent)
        self.snapshot = snapshot or TextSnapshot(None, b"", "")
        self.encoding = self.snapshot.encoding
        self.newline_override = None
        self.bom_override = None
        self.simple = len(self.snapshot.original) > 1024 * 1024
        self.external_changed = False
        self.external_acknowledged = False
        self.language_selection = LanguageSelection()
        self.views = EditorViews(self)
        self.views.active_changed.connect(self.changed)
        layout = qt.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.views)
        self.editor.setPlainText(self.snapshot.text)
        self.editor.document().setModified(False)
        self.editor.document().modificationChanged.connect(self.changed)
        self.editor.cursorPositionChanged.connect(self.changed)
        self.editor.focused.connect(self.changed)
        from ui_toolkit.qt.code_editors.change_markers import ChangeMarkers
        self.markers = ChangeMarkers(self, self.editor.document(), lambda: self.snapshot,
            lambda: [v for v in (self.views.primary, self.views.secondary) if v is not None])
        self.markers.watch(self)

    def bind_position(self, *, restore=True):
        if not hasattr(self, 'position'):
            from ui_toolkit.qt.documents.reading_position.text_position import TextPosition

            self.position = TextPosition(self, {'source': self.views.primary}, notice=self.position_notice)
        self.position.bind(None, self.path, self.snapshot.original, kind='desktop-text', restore=restore)

    def position_notice(self, text):
        status_bar = getattr(self.window(), 'statusBar', None)
        if status_bar is not None:
            status_bar().showMessage(text)

    @property
    def language(self):
        return self.language_selection.language_id

    @language.setter
    def language(self, value):
        self.language_selection.select(value)

    @property
    def editor(self):
        return self.views.active

    @property
    def path(self):
        return self.snapshot.path

    @property
    def modified(self):
        return self.editor.document().isModified()

    @property
    def title(self):
        return (self.path.name if self.path else "Untitled") + (
            " *" if self.modified else ""
        )

    def contents(self):
        return self.snapshot.encode(
            self.editor.toPlainText(),
            encoding=self.encoding,
            newline=self.newline_override,
            bom=self.bom_override,
        )

    def replace(self, snapshot):
        if hasattr(self, 'position'):
            self.position.retire()
        self.snapshot = snapshot
        self.encoding = snapshot.encoding
        self.newline_override = None
        self.bom_override = None
        self.external_changed = False
        self.external_acknowledged = False
        self.simple = len(snapshot.original) > 1024 * 1024
        self.editor.setPlainText(snapshot.text)
        self.editor.document().setModified(False)
        self.changed.emit()
        self.bind_position()
