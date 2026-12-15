"""Rendering a note's generated views into its mobile reader page (see ``core.extensions.note_views``)."""

import re
from functools import partial
from html import unescape
from urllib.parse import quote
from ...core.extensions import note_views


class DataViews:
    """Render the open note's data view blocks and publish each result into the page."""

    def data_view_html(self, html, *, active=False, base=None):
        base = self.base if base is None else base
        html = re.sub(r'href="([^"]*)"', lambda match: 'href="' + base + '?target='
                      + quote(unescape(match[1]), safe='') + '"', html)
        views = note_views.first() if active else None
        if views is not None:
            html = html.replace('<body>', '<body data-logistics-data-view="' + base + '">', 1)
            return views.page_policy(html)
        return html

    async def render_data_views(self, plan, base, path):
        page = self._page
        if self._has_page(page) and page.base == base and self.path == path:
            await self._render_data_view(page, plan, path, self._load_marker)

    async def _render_data_view(self, page, plan, path, marker):
        await page.views.render(plan, path, marker,
            current=lambda: self._has_dom(page, marker) and self.path == path,
            preview=partial(self.note_preview, path=path, base=page.base),
            remember_position=self.browser.remember_position,
            publish=partial(self._publish_data_view, page), show_error=self.document_error)

    def _publish_data_view(self, page, html, videos):
        self.page_search.loading()
        page.views.loading = False
        self.publish_html(page.base, html)
        self._clear_page_videos()
        self._set_page_videos(page, videos)
