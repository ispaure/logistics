"""Touch and keyboard Kanban board embedded in the guarded Notes document pane."""

from ..surface import NAMESPACE, KanbanSession, execute, surface_html
from ......core.documents import MAX_NOTE
from ......structured_page.mobile.editor import StructuredPageView


class KanbanBoardView(StructuredPageView):
    kind = "kanban"
    content_url, namespace, max_bytes = "https://logistics.invalid/kanban/", NAMESPACE, MAX_NOTE
    unavailable = "The Kanban board could not be displayed."

    @classmethod
    def create_session(cls, browser, resource, snapshot):
        return KanbanSession(browser.library, resource, snapshot)

    @staticmethod
    def surface(token):
        return surface_html(token, mobile=True)

    @staticmethod
    def run(session, action, args, cancelled):
        return execute(session, action, args, cancelled)
