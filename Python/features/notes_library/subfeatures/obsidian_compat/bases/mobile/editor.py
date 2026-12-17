"""Touch and keyboard Bases table embedded in the guarded Notes document pane."""

from .....structured_page.mobile.editor import StructuredPageView
from ..config import MAX_BASE
from ..query import BaseSession
from ..surface import execute, surface_html

CONTENT_URL = "https://logistics.invalid/bases/"


class BaseTableView(StructuredPageView):
    kind = "base"
    extends_side_rail = True
    content_url, namespace, max_bytes = CONTENT_URL, "Base", MAX_BASE
    unavailable = "The base table could not be displayed."

    @classmethod
    def create_session(cls, browser, resource, snapshot):
        return BaseSession(browser.library, resource, snapshot, visible=browser.host.folder_visible)

    @staticmethod
    def surface(token):
        return surface_html(token, mobile=True)

    @staticmethod
    def run(session, action, args, cancelled):
        return execute(session, action, args, cancelled)
