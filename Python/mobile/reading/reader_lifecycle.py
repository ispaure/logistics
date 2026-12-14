"""One explicit exit policy for mobile document owners and storage sources."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


def session_route(route):
    return route == 'editor' or (route or '').startswith(('private:', 'reader:', 'notebook:', 'file-loading:'))


def document_route(route):
    """Own the screen without changing a nested editor's return destination."""
    return session_route(route) or (route or '').startswith('notes-library:')


def document_view(view):
    return (hasattr(view, '_reader_session_id')
            or any(document_view(child) for child in getattr(view, 'children', ())))


def document_stack(screens):
    return any(document_route(route) or document_view(panel) for route, panel, _ in screens)


def epub_page_back(reader):
    footer = getattr(reader, 'page_footer', None)
    pagination = getattr(footer, 'epub_pagination', None)
    if pagination is None or not pagination.visits.previous:
        return None
    async def back():
        async def show(position):
            chapter, page = position
            if chapter != pagination.chapter:
                await footer.move(chapter)
            if pagination.chapter == chapter:
                await pagination.seek_page(chapter, page)
        await pagination.visits.back(show)
    return back


def scroll_position(widget):
    if widget is None:
        return None
    native = getattr(widget._impl, 'native', None)
    backend = getattr(widget, 'backend_name', type(widget._impl).__module__)
    if backend.startswith('toga_android.'):
        return max(0, int(native.getScrollX())), max(0, int(native.getScrollY()))
    if backend.startswith('toga_iOS.'):
        scroll = native.scrollView if hasattr(native, 'scrollView') else native
        point = scroll.contentOffset
        return max(0, int(point.x)), max(0, int(point.y))
    return None


def restore_scroll(widget, position):
    if widget is None or position is None:
        return
    native = getattr(widget._impl, 'native', None)
    backend = getattr(widget, 'backend_name', type(widget._impl).__module__)
    if backend.startswith('toga_android.'):
        native.scrollTo(*position)
    elif backend.startswith('toga_iOS.'):
        from rubicon.objc import CGPoint
        scroll = native.scrollView if hasattr(native, 'scrollView') else native
        scroll.setContentOffset(CGPoint(*position), animated=False)


async def restore_drawn_scroll(widget, position, valid):
    """Font/viewport reflow must finish before restoring native scroll offsets."""
    import asyncio
    from commonUtils.ui.native.draw_ready import wait_for_draw
    binding = getattr(widget, '_font_binding', None)
    pending = getattr(binding, 'task', None)
    if pending is not None and not pending.done():
        try:
            await asyncio.wait_for(asyncio.shield(pending), timeout=.5)
        except asyncio.TimeoutError:
            pass
    if valid():
        await wait_for_draw(widget)
    if valid():
        restore_scroll(widget, position)


def restore_loaded_scroll(widget, position, valid):
    """Wait for actual WebView content, preserving its search/load handler."""
    if position is None:
        return
    previous = widget.on_webview_load
    restored = False
    async def loaded(view, **kwargs):
        nonlocal restored
        import inspect
        result = previous(**kwargs) if previous is not None else None
        if inspect.isawaitable(result):
            await result
        if not restored and valid():
            restored = True
            await restore_drawn_scroll(view, position, valid)
        if getattr(view.on_webview_load, '_raw', None) is loaded:
            view.on_webview_load = getattr(previous, '_raw', previous)
    widget.on_webview_load = loaded


class ReaderLifecycle:
    def bind_reader_exit(self, view, route, destination):
        """Main documents use Close; secondary screens keep route Back."""
        key = None
        if route and route.startswith(('private:', 'reader:', 'notebook:', 'notes-library:')) and route.count(':') == 1:
            key = route.split(':')[1]
        elif route in ('editor', 'preview'):
            session = getattr(self.editor_view, 'session', None)
            key = session.id if session is not None else None
        if key is None or key not in self.workspace.sessions:
            return
        returns = self.__dict__.setdefault('_reader_returns', {})
        presentations = self.routes.screens[destination]
        if destination == 'documents':
            presentations = [*presentations, *self.adaptive.detail_routes]
        presented = any(getattr(child, '_reader_session_id', None) == key
                        for _, panel, _ in presentations for child in panel.children)
        if (key not in returns or returns[key][0] != destination
                or not presented
                or getattr(self, '_file_loading', None) is not None):
            origin = self.native_host.state.destination
            screens = self.routes.screens[origin]
            count = len(screens)
            drawer = self.adaptive.menu_open.get(origin, False)
            while count and (screens[count - 1][0].startswith('file-loading:')
                             or (not drawer and session_route(screens[count - 1][0]))):
                count -= 1
            returns[key] = origin, screens[count - 1][0] if count else None, drawer
        if route.startswith('notes-library:') and destination == 'files' and returns[key][0] != 'files':
            returns[key] = 'files', None, False
        view._reader_session_id = key
        if not hasattr(view, '_reader_close_button'):
            from ..ui.control_icons import icon_button
            button = icon_button('close', 'Close document',
                on_press=lambda widget=None, **kw: self.reader_exit(view, key))
            view._reader_close_button = button
            toolbar = getattr(view, '_native_reader_toolbar', None)
            if toolbar is not None:
                toolbar.insert(0, button)

    def reader_tool_back(self, view):
        """Return the innermost tool's dismiss action, without closing its owner."""
        from ..app.routes import contains
        for owner in self.text_views.values():
            if contains(view, owner.search.box):
                return owner.toggle_search
        readers = getattr(self, 'readers', None)
        for owner in getattr(readers, 'controllers', {}).values():
            sidebar = getattr(owner, 'chapter_sidebar', None)
            if (contains(view, getattr(owner, 'library_view', None)) and sidebar is not None
                    and not sidebar.expanded and sidebar.sidebar_open):
                return sidebar.show_detail
        private = getattr(self, 'private_sessions', None)
        for owner in getattr(private, 'controllers', {}).values():
            epub = getattr(owner, 'provider_epub_view', None)
            if epub is not None:
                if contains(view, getattr(epub, 'find_box', None)):
                    return epub.close_find
                sidebar = getattr(epub, 'sidebar', None)
                if (contains(view, epub) and sidebar is not None
                        and not sidebar.expanded and sidebar.sidebar_open):
                    return sidebar.show_detail
            for tools in (getattr(owner, 'pdf_tools', None),
                          getattr(epub, 'tools', None) if getattr(epub, 'sidebar', None) is None else None):
                if tools is not None and contains(view, tools.panel):
                    return tools.close
        return None

    def reader_back_action(self, view):
        """Choose a system-Back tool action for the active reader."""
        from ..app.routes import contains
        readers = getattr(self, 'readers', None)
        reader = readers.active if readers is not None else None
        if reader is not None and contains(view, getattr(reader, 'library_view', None)):
            chapters = getattr(reader, 'chapter_sidebar', None)
            if chapters is not None and not chapters.expanded and chapters.sidebar_open:
                return chapters.show_detail
            navigation = getattr(reader, 'comic_navigation', None)
            if navigation is not None and navigation.visits.previous:
                async def comic_back():
                    async def show(position):
                        navigation.requested_half = position[1]
                        await reader.move_book_page(position[0])
                    await navigation.visits.back(show)
                return comic_back
            action = epub_page_back(reader)
            if action is not None:
                return action

        private = getattr(self, 'private_sessions', None)
        reader = private.active if private is not None else None
        if reader is not None and contains(view, getattr(reader, 'crypt_view', None)):
            epub = getattr(reader, 'provider_epub_view', None)
            if epub is not None and contains(view, getattr(epub, 'find_box', None)):
                return epub.close_find
            chapters = getattr(epub, 'sidebar', None)
            if chapters is not None and not chapters.expanded and chapters.sidebar_open:
                return chapters.show_detail
            tools = getattr(epub, 'tools', None)
            if chapters is None and tools is not None and contains(view, tools.panel):
                return tools.close
            tools = getattr(reader, 'pdf_tools', None)
            if tools is not None and contains(view, tools.panel):
                return tools.close

            navigation = getattr(reader.crypt_reader, 'comic_navigation', None)
            if navigation is not None and navigation.visits.previous:
                async def private_comic_back():
                    async def show(position):
                        navigation.requested_half = position[1]
                        await reader.move_private_page(position[0])
                    await navigation.visits.back(show)
                return private_comic_back
            navigation = getattr(reader.crypt_reader, 'pdf_navigation', None)
            if navigation is not None and navigation.visits.previous:
                return lambda: navigation.visits.back(reader.move_private_page)
            action = epub_page_back(reader)
            if action is not None:
                return action

        return None

    def refresh_reader_exit(self, view):
        button = getattr(view, '_reader_close_button', None)
        if button is not None:
            from ..ui.control_icons import apply_icon
            tool = self.reader_tool_back(view)
            icon, label = ('back', 'Back to document') if tool else ('close', 'Close document')
            if button.control_icon != icon:
                apply_icon(button, icon, label)

    def reader_exit(self, view, key):
        tool = self.reader_tool_back(view)
        if tool is not None:
            tool()
            self.refresh_reader_exit(view)
            self.adaptive.render()
            return True
        return self.request_reader_close(key)

    def visible_reader(self):
        def keys(view):
            key = getattr(view, '_reader_session_id', None)
            if key in self.workspace.sessions:
                yield key
            for child in view.children:
                yield from keys(child)
        visible = list(keys(self.body))
        return self.workspace.active if self.workspace.active in visible else next(iter(visible), None)

    def request_reader_close(self, key):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).request_reader_close(key)

    def keep_reader_editing(self, key):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).keep_reader_editing(key)

    @staticmethod
    def book_edits_dirty(owner):
        return any(field.value != owner.book_metadata_initial.get(name, '')
                   for name, field in getattr(owner, 'book_metadata_fields', {}).items())

    def request_book_close(self, owner):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).request_book_close(owner)

    def document_close_dialog(self, key, title, save, discard):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).document_close_dialog(key, title, save, discard)

    def reader_closed(self, key, *, refresh_roots=False):
        from ..documents.session_workflows.transitions import transitions_for
        return transitions_for(self).reader_closed(key, refresh_roots=refresh_roots)


def source_scroll_anchor(widget):
    """UTF-16 start of the rendered line, plus the fraction scrolled into it."""
    from commonUtils.ui.native.text_size import native_backend
    backend = native_backend(widget)
    native = getattr(widget._impl, 'native', None)
    if native is None:
        return None
    try:
        if backend.startswith('toga_iOS.'):
            from rubicon.objc import CGPoint
            manager, container = native.layoutManager, native.textContainer
            manager.ensureLayoutForTextContainer(container)
            if manager.numberOfGlyphs == 0:
                return None
            y = max(0, float(native.contentOffset.y - native.textContainerInset.top))
            glyph = manager.glyphIndexForPoint(CGPoint(0, y), inTextContainer=container,
                                               fractionOfDistanceThroughGlyph=None)
            line = manager.lineFragmentRectForGlyphAtIndex(glyph, effectiveRange=None)
            offset = int(manager.characterIndexForGlyphAtIndex(glyph))
            top, height = float(line.origin.y), float(line.size.height)
        elif backend.startswith('toga_android.'):
            layout = native.getLayout()
            if layout is None:
                return None
            y = int(native.getScrollY()) - int(native.getTotalPaddingTop())
            line = layout.getLineForVertical(max(0, y))
            offset = int(layout.getLineStart(line))
            top = int(layout.getLineTop(line))
            height = int(layout.getLineBottom(line)) - top
        else:
            return None
        return [offset, round(max(0, min(1, (y - top) / max(1, height))), 5)]
    except (AttributeError, RuntimeError, TypeError, ValueError):
        return None


def source_anchor_offset(widget, anchor):
    """Resolve a line anchor after native text layout has adopted the content."""
    if (not isinstance(anchor, list) or len(anchor) != 2 or type(anchor[0]) is not int
            or anchor[0] < 0 or type(anchor[1]) not in (int, float) or not 0 <= anchor[1] <= 1):
        return None
    from commonUtils.ui.native.text_size import native_backend
    backend = native_backend(widget)
    native = getattr(widget._impl, 'native', None)
    offset, fraction = anchor
    try:
        if backend.startswith('toga_iOS.'):
            if offset >= int(native.textStorage.length()):
                return None
            manager, container = native.layoutManager, native.textContainer
            manager.ensureLayoutForTextContainer(container)
            glyph = manager.glyphIndexForCharacterAtIndex(offset)
            line = manager.lineFragmentRectForGlyphAtIndex(glyph, effectiveRange=None)
            return round(line.origin.y + native.textContainerInset.top + line.size.height * fraction)
        if backend.startswith('toga_android.'):
            layout = native.getLayout()
            if layout is None or offset >= native.length():
                return None
            line = layout.getLineForOffset(offset)
            top = layout.getLineTop(line)
            return round(top + native.getTotalPaddingTop() + (layout.getLineBottom(line) - top) * fraction)
    except (AttributeError, RuntimeError, TypeError, ValueError):
        pass
    return None


def _scroll_extent(widget):
    native = getattr(widget._impl, 'native', None)
    backend = getattr(widget, 'backend_name', type(widget._impl).__module__)
    if native is None:
        return None
    if backend.startswith('toga_iOS.'):
        scroll = native.scrollView if hasattr(native, 'scrollView') else native
        content, bounds = scroll.contentSize, scroll.bounds.size
        return max(0, content.width - bounds.width), max(0, content.height - bounds.height)
    if backend.startswith('toga_android.'):
        if hasattr(native, 'getContentHeight'):
            return 0, max(0, native.getContentHeight() * native.getScale() - native.getHeight())
        if hasattr(native, 'getLayout'):
            layout = native.getLayout()
            if layout is not None:
                return (max(0, layout.getWidth() - native.getWidth()),
                        max(0, layout.getHeight() - native.getHeight()
                            + native.getTotalPaddingTop() + native.getTotalPaddingBottom()))
    return None


async def restore_reading_scroll(widget, position, valid, *, source_anchor=None):
    """Wait for settled text geometry and confirm the restored native offset."""
    import asyncio
    from commonUtils.ui.native.text_size import native_backend
    if (not isinstance(position, list) or len(position) != 2
            or any(type(value) not in (float, int) or not 0 <= value <= 1 for value in position)):
        return
    if not native_backend(widget).startswith(('toga_iOS.', 'toga_android.')):
        restore_normalized_scroll(widget, position)
        return
    pending = getattr(getattr(widget, '_font_binding', None), 'task', None)
    if pending is not None and not pending.done():
        await asyncio.wait({pending}, timeout=.5)
    previous = None
    settled = 0
    for _ in range(20):
        if not valid():
            return
        extent = _scroll_extent(widget)
        if extent is not None and all(size > 0 or not fraction for size, fraction in zip(extent, position)):
            x, y = (round(fraction * size) for fraction, size in zip(position, extent))
            anchor_y = source_anchor_offset(widget, source_anchor)
            if anchor_y is not None:
                y = max(0, min(extent[1], anchor_y))
            target = x, int(y)
            actual = scroll_position(widget)
            if actual is not None and all(abs(a - b) <= 2 for a, b in zip(actual, target)):
                settled = settled + 1 if target == previous else 1
                if settled >= 2:
                    return
            else:
                restore_scroll(widget, target)
                settled = 0
            previous = target
        await asyncio.sleep(.05)


def normalized_scroll(widget):
    extent = _scroll_extent(widget)
    if extent is None:
        return None
    position = scroll_position(widget)
    return [round(max(0, min(1, offset / size)), 5) if size else 0
            for offset, size in zip(position, extent)]


def restore_normalized_scroll(widget, position):
    if (not isinstance(position, list) or len(position) != 2
            or any(type(value) not in (float, int) or not 0 <= value <= 1 for value in position)):
        return
    extent = _scroll_extent(widget)
    if extent is not None:
        restore_scroll(widget, tuple(round(fraction * size) for fraction, size in zip(position, extent)))
