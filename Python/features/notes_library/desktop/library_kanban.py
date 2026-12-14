"""An embedded Kanban board using the shared structured-document web host."""

from ..kanban.surface import CHANNEL, NAMESPACE, KanbanSession, execute, surface_html
from .library_base import LibraryBaseEditor


class LibraryKanbanEditor(LibraryBaseEditor):
    channel, namespace = CHANNEL, NAMESPACE
    loading, updating, title = "Loading board…", "Saving board…", "Board changes"
    reads = ("load", "refresh", "open")

    def create_session(self, resource, snapshot):
        return KanbanSession(self.owner.library, resource, snapshot)

    def surface(self, token):
        return surface_html(token)

    def run(self, session, action, args, cancelled):
        return execute(session, action, args, cancelled)
