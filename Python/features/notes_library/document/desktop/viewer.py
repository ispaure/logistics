"""The Notes Library note viewer: Markdown reading with room for generated views."""

from commonUtils.ui.markdown.viewer import MarkdownViewer

from ...core.extensions import note_views


class NotesMarkdownViewer(MarkdownViewer):
    """Shows a note; a sub-feature's note views may replace parts of what it renders."""

    def __init__(self, *args, **kwargs):
        self.data_views = None
        self.view_key = self.view_output = None
        super().__init__(*args, **kwargs)

    def clear_data_views(self):
        self.view_key = self.view_output = None
        if self.data_views is not None:
            self.data_views.stop()

    def set_editing(self, enabled):
        super().set_editing(enabled)
        # The library's ⋯ document menu lists the properties commands; one ⋯ per row.
        self.properties_button.hide()
        if self.edit_button.isChecked():
            self.clear_data_views()

    def _render_source(self, text, **kwargs):
        owner = self.storage.window
        views = note_views.first()
        if (views is None or owner.locked or owner.closing or self.storage.path is None or owner.library is None
                or self.edit_button.isChecked()):
            self.clear_data_views()
            return super()._render_source(text, **kwargs)
        return super()._render_source(views.desktop(self, text), **kwargs)
