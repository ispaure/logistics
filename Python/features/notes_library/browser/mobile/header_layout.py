"""Mount and fit the retained Notes Library title, actions and breadcrumbs.

The rows follow docs/development/architecture/editor-controls.md: line 1 is the
title row (panes, file name, Close); line 2 (``secondary``) is history, the
breadcrumbs, Edit/View and the ⋯ document actions; line 3 (``document_row``)
holds the controls of that document type, such as a PDF's page field or the
Neural view's Nodes and Settings. Every row is flat: no fill or trim of its own.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import PurePosixPath

from toga.style.pack import NONE, PACK

from features.notes_library.core.documents import MARKDOWN
from services.mobile_sizes import COMPACT_BUTTON_HEIGHT


def refresh_library_chrome(browser):
    if hasattr(browser, 'open_card'):
        browser.open_card.style.display = NONE if browser.sidebar.sidebar_open or browser.sidebar.expanded else PACK
    available = getattr(browser, '_notes_available', 320)
    policy = browser.sidebar.policy
    files_extent = policy.sidebar_width + policy.gap if browser.sidebar.expanded else 0
    article_width = max(0, available - files_extent)
    browser.welcome_content.style.width = min(360, max(0, article_width - 48))
    left, right = (8, 8) if browser.sidebar.wide else browser.host.toolbar_insets(browser.secondary)
    backend = type(browser.close_button._impl).__module__
    compact_header = getattr(browser.view, '_notes_compact_title', False)
    if compact_header or backend.startswith('toga_android.'):
        left = right = 4
    if (browser.secondary.style.margin_left, browser.secondary.style.margin_right) != (left, right):
        browser.secondary.style.margin_left, browser.secondary.style.margin_right = left, right
    neural_view = getattr(browser, 'neural_view_showing', False)
    show = (browser.path is not None or neural_view) and not browser.sidebar.sidebar_open
    browser.secondary.style.display = PACK if show else NONE
    _mount_article_chrome(browser, show)
    _refresh_actions(browser)
    _mount_document_row(browser, show, left, right)
    _fit_breadcrumb_row(browser, article_width - left - right)


def document_row(browser):
    """Line 3: the document type's own controls, under the breadcrumbs."""
    row = getattr(browser, 'document_row', None)
    if row is None:
        import toga
        from toga.style import Pack
        row = browser.document_row = toga.Box(style=Pack(direction='row', gap=4, margin_left=8, margin_right=8))
    return row


def _mount_document_row(browser, show, left, right):
    row = document_row(browser)
    if (row.style.margin_left, row.style.margin_right) != (left, right):
        row.style.margin_left, row.style.margin_right = left, right
    wanted = show and bool(row.children) and browser.secondary.parent is not None
    if wanted:
        parent = browser.secondary.parent
        index = list(parent.children).index(browser.secondary) + 1
        if row.parent is not parent or list(parent.children).index(row) != index:
            if row.parent is not None:
                row.parent.remove(row)
            parent.insert(index, row)
    elif row.parent is not None:
        row.parent.remove(row)


def _mount_article_chrome(browser, show):
    header = getattr(browser.view, '_document_title_header', None)
    # The Files tabs and document title share the same top edge. Keep
    # the header in the article even when the persistent pane is hidden.
    parent = browser.article if browser.host.apple or browser.sidebar.expanded else browser.view
    browser.view._document_title_parent = parent
    if not browser.host.apple and browser.toolbar.children and browser.toolbar.parent is not parent:
        if browser.toolbar.parent is not None:
            browser.toolbar.parent.remove(browser.toolbar)
        parent.insert(0, browser.toolbar)
    if (header is not None and not getattr(browser.view, '_reader_top_band_state', None)
            and (header.parent is not parent or parent.children[0] is not header)):
        if header.parent is not None:
            header.parent.remove(header)
        parent.insert(0, header)
    if show and browser.secondary.parent is not parent:
        if browser.secondary.parent is not None:
            browser.secondary.parent.remove(browser.secondary)
        anchors = [child for child in (header, browser.toolbar)
                   if child is not None and child.parent is parent]
        index = max((list(parent.children).index(child) for child in anchors), default=-1) + 1
        parent.insert(index, browser.secondary)
    elif not show and browser.secondary.parent is not None:
        browser.secondary.parent.remove(browser.secondary)


def _page_controls(browser):
    """A paged file (PDF) puts its "‹ [page] of N ›" field on line 3."""
    embedded = getattr(browser, 'embedded', None)
    pager = getattr(embedded, 'pager', None)
    row = document_row(browser)
    shown = getattr(browser, '_pager_in_header', None)
    if shown is not None and shown is not pager and shown.parent is row:
        row.remove(shown)
    browser._pager_in_header = pager
    if pager is not None and pager.parent is not row:
        if pager.parent is not None:
            pager.parent.remove(pager)
        row.insert(0, pager)


def edit_applies(browser):
    """Whether Edit/View shows: a writable library with Markdown (or no file) in front."""
    neural_view = getattr(browser, 'neural_view_showing', False)
    editable = not neural_view and (not browser.path or PurePosixPath(browser.path).suffix.lower() in MARKDOWN)
    return editable and browser.library.writable


def _refresh_actions(browser):
    _page_controls(browser)
    neural_view = getattr(browser, 'neural_view_showing', False)
    rail = getattr(browser, '_rail', False)
    # On the Duo's side rail (``native_note_buttons``) Edit/View and ⋯ live in the
    # native bar; otherwise ⋯ ends the breadcrumb row with Edit/View before it.
    actions = browser.reader_actions_button
    if neural_view and actions.parent is browser.secondary:
        browser.secondary.remove(actions)
    if rail:
        for button in (browser.edit, actions):
            if button.parent is browser.secondary:
                browser.secondary.remove(button)
    else:
        if not neural_view and actions.parent is not browser.secondary:
            if actions.parent is not None:
                actions.parent.remove(actions)
            browser.secondary.add(actions)
        if edit_applies(browser) and browser.edit.parent is not browser.secondary:
            if browser.edit.parent is not None:
                browser.edit.parent.remove(browser.edit)
            children = list(browser.secondary.children)
            browser.secondary.insert(children.index(actions) if actions in children else len(children),
                                     browser.edit)
        elif not edit_applies(browser) and browser.edit.parent is browser.secondary:
            browser.secondary.remove(browser.edit)
    if getattr(browser, '_rail_chrome', False) != rail:
        browser._rail_chrome = rail
        browser.host.sync_document_bar(browser.view)
    if getattr(browser, '_edit_chrome', None) != browser.editing:
        browser._edit_chrome = browser.editing
        browser.host.presentation.apply_icon(browser.edit, 'view' if browser.editing else 'edit',
                                          'View document' if browser.editing else 'Edit document',
                                          preserve_layout=True)
    active = (browser.sidebar.expanded or browser.sidebar.side == 'files',
              browser.sidebar.side == 'links', browser.editing)
    if getattr(browser, '_quiet_toolbar_state', None) != active:
        browser._quiet_toolbar_state = active
        for button, selected in zip((browser.menu, browser.links_button, browser.edit,
                                    browser.back_button, browser.forward_button, browser.reader_actions_button),
                                   (*active, False, False, False)):
            browser.host.presentation.surface(button, radius=8,
                background='notes_selection' if selected else 'transparent',
                foreground='accent' if selected else 'text',
                outlined=False, eink_selected=selected)


def _fit_breadcrumb_row(browser, available):
    controls = [button for button in (browser.back_button, browser.forward_button, browser.edit,
                                      browser.reader_actions_button)
                if button.parent is browser.secondary]
    gap = browser.secondary.style.gap
    # Preserve a useful breadcrumb viewport without adding another toolbar row.
    width = round(48 * .6) if available - len(controls) * (48 + gap) < 160 else 48
    title_width = round(48 * .8) if not browser.sidebar.wide and width < 48 else 48
    for button in browser.view._notes_title_controls:
        if button.style.width != title_width:
            button.style.width = title_width
    for button in controls:
        # Line 2 is a dense strip beside the document, as tall as its breadcrumbs.
        if button.style.height != COMPACT_BUTTON_HEIGHT:
            button.style.height = COMPACT_BUTTON_HEIGHT
        if button.style.width != width:
            button.style.width = width
            impl = button._impl
            if type(impl).__module__.startswith('toga_android.'):
                native = impl.native
                padding = impl.scale_in(2 if width < 48 else 12)
                native.setPaddingRelative(padding, native.getPaddingTop(), padding, native.getPaddingBottom())
    browser._breadcrumb_width = max(0, available - len(controls) * (width + gap))
    browser.refresh_breadcrumbs()
