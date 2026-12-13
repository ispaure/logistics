"""One document area for every document type: the display-edge rule lives here.

A document route stacks its host rows (title, navigation, the document's own
tool row) above a *document area*, and the document type mounts its content in
that area: a Markdown page, a source editor, a board, a preview. Features
declare the area with ``services.documents.mobile_views.document_area``. The
area, not the document type, decides how the content meets the display bottom:

* When the area is the bottom of its route, the route reaches the display
  edge, beneath the iOS Home indicator.
* Every scrolling surface along that edge (the document, and side lists such
  as a contents pane) then receives the covered height as a bottom inset, so
  its last line scrolls clear of the indicator instead of stopping above it.
* An area whose bottom is a fixed control (a button row, a status line, a
  reader footer) keeps the safe area: a control never sits under the indicator.

A new document type gets this by mounting into an area; it needs no geometry
code of its own. Notebook, graph and board canvases draw beneath the indicator
through their own page insets (``reading/reader_edges.py``) and count as edge
documents too, so the shell asks one question: ``edge_document(view)``.

Android keeps all app content above its system bars (``SystemChrome.java``),
so the areas change nothing there yet.

See docs/development/architecture/editor-controls.md#document-area.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.documents.mobile_views import document_area  # noqa: F401  Features declare areas there.

MAX_DEPTH = 16


def is_document_area(widget):
    return getattr(widget, '_document_area', False)


def _visible(widget):
    from toga.style.pack import NONE
    style = getattr(widget, 'style', None)
    return style is not None and style.display != NONE


def _children(box):
    """Visible children, skipping empty placeholder boxes that take no room."""
    import toga
    from toga.style.pack import NONE

    def empty(child):
        return (isinstance(child, toga.Box) and not child.style.flex and child.style.height == NONE
                and not any(_visible(grandchild) for grandchild in child.children))
    return [child for child in box.children if _visible(child) and not empty(child)]


def _fills_height(widget):
    from toga.style.pack import NONE
    return widget.style.height == NONE and not widget.style.margin_bottom


def _owns_edges(widget):
    """Graph and board pages place their own controls from ``--edge-*`` insets."""
    return getattr(widget, '_edge_insets', None) is not None or getattr(widget, '_graph_canvas', False)


def surfaces(widget, depth=0, *, root=False):
    """The scrolling surfaces along ``widget``'s bottom edge, or ``()``.

    A surface is a WebView or a native scroller (scroll container, text view)
    that can carry a bottom inset. Any fixed control along the bottom edge
    makes the whole edge ineligible. A ``root`` box's own margin is ignored:
    a route's bottom margin belongs to ``appearance.reserve_navigation``.
    """
    import toga
    if depth > MAX_DEPTH or not _visible(widget):
        return ()
    if _owns_edges(widget):
        return (widget,)
    if isinstance(widget, (toga.WebView, toga.MultilineTextInput)):
        return (widget,)
    if isinstance(widget, toga.ScrollContainer):
        return (widget,) if widget.vertical else ()
    if not isinstance(widget, toga.Box) or (widget.style.margin_bottom and not root):
        return ()
    children = _children(widget)
    if not children:
        return ()
    from toga.style.pack import COLUMN
    if widget.style.direction == COLUMN:
        last = children[-1]
        return surfaces(last, depth + 1) if last.style.flex and _fills_height(last) else ()
    sides = [surfaces(child, depth + 1) if _fills_height(child) else () for child in children]
    return tuple(surface for side in sides for surface in side) if all(sides) else ()


def bottom_area(view, depth=0):
    """The document area that forms the bottom edge of route ``view``, if any.

    The walk follows only the bottommost, height-filling child of each column,
    so an area above a footer, status line or margin is not at the bottom. In a
    row, the area may sit beside side panes.
    """
    import toga
    if depth > MAX_DEPTH or not _visible(view) or not isinstance(view, toga.Box):
        return None
    if is_document_area(view):
        return view if surfaces(view, depth, root=True) else None
    if depth and view.style.margin_bottom:
        return None
    children = _children(view)
    if not children:
        return None
    from toga.style.pack import COLUMN
    if view.style.direction == COLUMN:
        last = children[-1]
        return bottom_area(last, depth + 1) if last.style.flex and _fills_height(last) else None
    for child in children:
        if _fills_height(child):
            found = bottom_area(child, depth + 1)
            if found is not None:
                return found
    return None


def edge_surfaces(view, depth=0):
    """Every surface along the bottom of a route whose document area is there.

    Side panes that keep their own bottom policy (``_bottom_scrolls``, such as
    the Notes Files drawer and its footer) are left to it.
    """
    import toga
    if depth > MAX_DEPTH or not _visible(view):
        return ()
    if is_document_area(view):
        return surfaces(view, depth, root=True)
    if getattr(view, '_bottom_scrolls', ()) or not isinstance(view, toga.Box):
        return () if getattr(view, '_bottom_scrolls', ()) else surfaces(view, depth)
    if depth and view.style.margin_bottom:
        return ()
    children = _children(view)
    if not children:
        return ()
    from toga.style.pack import COLUMN
    if view.style.direction == COLUMN:
        last = children[-1]
        return edge_surfaces(last, depth + 1) if last.style.flex and _fills_height(last) else ()
    return tuple(surface for child in children if _fills_height(child)
                 for surface in edge_surfaces(child, depth + 1))


def edge_document(view):
    """Whether route ``view`` draws its document beneath the bottom system edge."""
    if getattr(view, '_notebook_canvas', None) is not None:
        return True
    from .reading.reader_edges import embedded_graph
    return embedded_graph(view) is not None or bottom_area(view) is not None


def reserve(view, clearance):
    """Give the surfaces along route ``view``'s bottom ``clearance`` units of inset.

    Pages that place their own controls with ``--edge-*`` insets (graph,
    boards) receive them from ``reader_edges``; every other surface gets a
    native scroll inset here. Surfaces that left the edge are restored.
    Returns whether the route has a document area at its bottom.
    """
    if bottom_area(view) is None:
        release(view)
        return False
    current = {id(surface): surface for surface in edge_surfaces(view) if not _owns_edges(surface)}
    padded = _padded(view)
    for key, surface in list(padded.items()):
        if key not in current:
            _inset(surface, 0)
            del padded[key]
    for key, surface in current.items():
        _inset(surface, clearance)
        padded[key] = surface
    return True


def release(view):
    """Restore every surface ``reserve`` padded on route ``view``."""
    padded = getattr(view, '_document_edge_insets', None)
    if not padded:
        return
    for surface in padded.values():
        _inset(surface, 0)
    padded.clear()


def _padded(view):
    padded = getattr(view, '_document_edge_insets', None)
    if padded is None:
        padded = view._document_edge_insets = {}
    return padded


def _inset(widget, bottom):
    """Apply a bottom content inset that scrolls with the document (iOS)."""
    import toga
    impl = getattr(widget, '_impl', None)
    native = getattr(impl, 'native', None)
    if native is None or not type(impl).__module__.startswith('toga_iOS.'):
        return
    from rubicon.objc import UIEdgeInsets
    web = isinstance(widget, toga.WebView)
    scroll = native.scrollView if web else native
    if web and int(scroll.contentInsetAdjustmentBehavior) != 2:
        # WebKit already adds the safe area it overlaps; add only the rest
        # (a floating bar), never the Home indicator twice.
        bottom = max(0.0, bottom - float(scroll.safeAreaInsets.bottom))
    elif not web:
        scroll.contentInsetAdjustmentBehavior = 2  # Never: the area measured the edge.
    current = scroll.contentInset
    if abs(current.bottom - bottom) > .5:
        scroll.contentInset = UIEdgeInsets(current.top, current.left, bottom, current.right)
    indicator = scroll.verticalScrollIndicatorInsets
    if abs(indicator.bottom - bottom) > .5:
        scroll.verticalScrollIndicatorInsets = UIEdgeInsets(
            indicator.top, indicator.left, bottom, indicator.right)
