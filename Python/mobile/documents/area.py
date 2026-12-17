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
code of its own. Notebook, Neural view and board canvases draw beneath the indicator
through their own page insets (``reading/reader_edges.py``) and count as edge
documents too, so the shell asks one question: ``edge_document(view)``.

Android applies the same rule through ``android_route``: ``SystemChrome.java``
drops the app's bottom margin while the visible route ends in a document area,
and the area's surfaces receive the gesture or button bar's height. Native
scrollers get bottom padding; WebViews get a ``--document-bottom-inset`` CSS
variable that the shared document page styles add below their last line.

See docs/development/architecture/editor-controls.md#document-area.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from math import ceil

from services.documents.mobile_views import document_area  # noqa: F401  Features declare areas there.

MAX_DEPTH = 16
SYSTEM_CHROME = 'io.github.ispaure.logisticsmobile.SystemChrome'
# Read by READING_CSS and the formatted editor's EDITOR_CSS; 0px when unset.
WEB_INSET_VARIABLE = '--document-bottom-inset'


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
    """Neural view and board pages place their own controls from ``--edge-*`` insets."""
    return getattr(widget, '_edge_insets', None) is not None or getattr(widget, '_neural_view_canvas', False)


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
    from ..reading.reader_edges import embedded_edge_surface
    return embedded_edge_surface(view, include_side_only=False) is not None or bottom_area(view) is not None


def android_route(app, view=None):
    """Let an Android route ending in a document area reach the display bottom.

    ``SystemChrome`` keeps the app above the system bars; this tells it whether
    the visible route's bottom is a document area, and pads that area's
    surfaces by the bar height it now draws beneath. A visible bottom
    destination bar, or a route ending in fixed controls, keeps the margin.
    Returns whether the route reaches the edge.
    """
    if not type(getattr(app, '_impl', None)).__module__.startswith('toga_android.'):
        return False
    if view is None:
        body = app.routes.body()
        view = body.children[0] if body.children else None
    adapter = getattr(app.native_host, 'adapter', None)
    try:
        from java import jclass
    except ImportError:
        return False  # No Android runtime (a host test naming the Android backend).
    chrome = jclass(SYSTEM_CHROME)
    edge = (view is not None and getattr(view, '_impl', None) is not None
            and _android_bottom_free(adapter) and bottom_area(view) is not None)
    chrome.setDocumentBottom(edge)
    extend_panes = getattr(view, '_reader_bottom_extension', None)
    if not edge:
        if view is not None:
            release(view)
            if extend_panes is not None:
                extend_panes(0, 0)
            if hasattr(view, '_android_route_margin'):
                view.style.margin_bottom = view.__dict__.pop('_android_route_margin')
        return False
    # The area reaches the edge itself; a route margin would lift it again.
    if not hasattr(view, '_android_route_margin'):
        view._android_route_margin = view.style.margin_bottom
    if view.style.margin_bottom:
        view.style.margin_bottom = 0
    impl = view._impl
    clearance = 0 if _android_keyboard(impl.native) else ceil(impl.scale_out(chrome.bottomInset(impl.native)))
    if extend_panes is not None:
        # Side panes with their own bottom policy (the Notes Files drawer).
        extend_panes(0, clearance)
    return reserve(view, clearance)


def _android_bottom_free(adapter):
    """Whether no bottom destination bar sits between the route and the display edge."""
    if adapter is None or not hasattr(adapter, 'impl'):
        return True
    if getattr(adapter, 'mode', 'bottom') == 'rail':
        return True
    bar = getattr(adapter.impl, 'native_navigationview', None)
    return bar is None or bar.getVisibility() != 0  # VISIBLE


def _android_keyboard(native):
    """The keyboard lifts the route above the bar; nothing is covered then."""
    from java import jclass
    insets = jclass('androidx.core.view.ViewCompat').getRootWindowInsets(native)
    return bool(insets and insets.isVisible(jclass('androidx.core.view.WindowInsetsCompat$Type').ime()))


def reserve(view, clearance):
    """Give the surfaces along route ``view``'s bottom ``clearance`` units of inset.

    Pages that place their own controls with ``--edge-*`` insets (Neural view,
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
    """Apply a bottom content inset that scrolls with the document."""
    import toga
    impl = getattr(widget, '_impl', None)
    native = getattr(impl, 'native', None)
    if native is None:
        return
    backend = type(impl).__module__
    if backend.startswith('toga_android.'):
        _android_inset(widget, impl, native, bottom)
        return
    if not backend.startswith('toga_iOS.'):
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


def _android_inset(widget, impl, native, bottom):
    import toga
    if isinstance(widget, toga.WebView):
        _web_inset(widget, native, ceil(bottom))
        return
    # Scroll containers and text views: padding inside the scroll range
    # (scroll_edges._pad_bottom does the same for lists). A scroll container
    # draws its content through the padding, beneath the bar; a text view
    # (not a ViewGroup) always clips its text above its padding.
    base = getattr(widget, '_document_base_padding', None)
    if base is None:
        base = widget._document_base_padding = native.getPaddingBottom()
    padding = base + (impl.scale_in(bottom) if bottom else 0)
    if native.getPaddingBottom() != padding:
        native.setPadding(native.getPaddingLeft(), native.getPaddingTop(), native.getPaddingRight(), padding)
    if hasattr(native, 'setClipToPadding'):
        native.setClipToPadding(False)


def _web_script(pixels):
    root = 'document.documentElement'
    if pixels:
        apply = f"r.style.setProperty('{WEB_INSET_VARIABLE}','{pixels}px')"
    else:
        apply = f"r.style.removeProperty('{WEB_INSET_VARIABLE}')"
    # CSSOM writes are not inline styles, so strict page policies allow them.
    return f'(function(){{var r={root};if(r){{{apply};}}}})();'


def _web_inset(widget, native, pixels):
    """Expose the covered height to the page, now and after every reload.

    Android System WebView does not report the bar to ``env(safe-area-inset-
    bottom)`` for an app-drawn edge, so the page reads a CSS variable. A
    document-start script re-applies it on every load or reload.
    """
    if getattr(widget, '_document_web_inset', 0) == pixels:
        return
    widget._document_web_inset = pixels
    from java import jclass
    feature = jclass('androidx.webkit.WebViewFeature')
    if feature.isFeatureSupported(feature.DOCUMENT_START_SCRIPT):
        handler = getattr(widget, '_document_web_script', None)
        if handler is not None:
            handler.remove()
            widget._document_web_script = None
        if pixels:
            rules = jclass('java.util.Collections').singleton('*')
            widget._document_web_script = jclass('androidx.webkit.WebViewCompat').addDocumentStartJavaScript(
                native, _web_script(pixels), rules)
    native.evaluateJavascript(_web_script(pixels), None)
