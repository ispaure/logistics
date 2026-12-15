"""An embedded Bases table using the Notes document lifecycle and palette."""

from .....structured_page.desktop.editor import StructuredPageEditor
from ..query import BaseSession
from ..surface import execute, surface_html


class BaseTableEditor(StructuredPageEditor):
    channel, namespace = "bases", "Base"
    loading, updating, title = "Loading base…", "Updating view…", "Base changes"
    reads = ("load", "refresh", "view", "page", "inspect", "open")

    def create_session(self, resource, snapshot):
        return BaseSession(self.owner.library, resource, snapshot, visible=lambda path, **kw: True)

    def surface(self, token):
        return surface_html(token)

    def run(self, session, action, args, cancelled):
        return execute(session, action, args, cancelled)
