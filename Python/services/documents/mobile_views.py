"""Host policy for mobile document surfaces, retirement and source navigation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import inspect

from services.skins import media

_ios_keyboard_focus = None


def document_area(box):
    """Declare ``box`` as the area a document's content fills; return it.

    Readers, editors and the Notes Library mount whichever content the open
    document uses in one area, below their host rows. The mobile shell then
    gives every area the same display-edge behaviour (``mobile/documents/area.py``):
    content at the bottom of its route reaches the display edge and scrolls
    clear of the Home indicator. ``box`` keeps its ordinary Box API.
    """
    box._document_area = True
    return box


def claim_keyboard(view):
    """Give an on-screen editor page hardware-keyboard focus.

    Key events reach a page only while its WebView is the focused view. On iOS a
    tap on non-text web content, or a native list that took focus for its own
    shortcuts, otherwise leaves Cmd+S/Z and the arrow keys with another responder.
    """
    if getattr(view, '_document_retired', False):
        return False
    native = getattr(getattr(view, '_impl', None), 'native', None)
    if native is None:
        return False
    from commonUtils.ui.native.text_size import native_backend
    from commonUtils.ui.native.keyboard import native_value
    backend = native_backend(view)
    if backend.startswith('toga_iOS.'):
        if native_value(native.window) is None:
            return False
        return bool(native.becomeFirstResponder())
    if backend.startswith('toga_android.'):
        if not native.isShown():
            return False
        return bool(native.hasFocus() or native.requestFocus())
    return False


def _claim_on_load(widget):
    # Text editors (marked _document_editor) focus on a tap into their text;
    # loading one never takes the keyboard from another field.
    if not getattr(widget, '_document_editor', False):
        claim_keyboard(widget)


def _keyboard_on_load(handler):
    """Claim keyboard focus when the page loads, then run the caller's handler."""
    if handler is not None and inspect.iscoroutinefunction(handler):
        async def loaded(widget, *args, **kwargs):
            _claim_on_load(widget)
            _apply_media_on_load(widget)
            return await handler(widget, *args, **kwargs)
    else:
        def loaded(widget, *args, **kwargs):
            _claim_on_load(widget)
            _apply_media_on_load(widget)
            return None if handler is None else handler(widget, *args, **kwargs)
    loaded.__wrapped__ = handler
    return loaded


def _apply_media_on_load(view):
    if media.current() != media.MediaPreferences():
        _apply_media(view)


def _apply_media(view):
    if getattr(view, '_document_retired', False) or getattr(view, 'private_closed', False):
        return
    from commonUtils.ui.native.text_size import native_backend
    from services.skins.web import update_script
    native = getattr(getattr(view, '_impl', None), 'native', None)
    if native is None:
        return
    backend = native_backend(view)
    if backend.startswith('toga_iOS.'):
        native.evaluateJavaScript(update_script(), completionHandler=None)
    elif backend.startswith('toga_android.'):
        native.evaluateJavascript(update_script(), None)


def _install_tap_focus(view):
    """iOS: a tap or click anywhere in the page takes keyboard focus (Android does this itself)."""
    global _ios_keyboard_focus
    from commonUtils.ui.native.text_size import native_backend
    native = getattr(getattr(view, '_impl', None), 'native', None)
    if native is None or not native_backend(view).startswith('toga_iOS.'):
        return None
    from rubicon.objc import NSObject, ObjCClass, SEL, objc_method
    if _ios_keyboard_focus is None:
        class LogisticsWebKeyboardFocus(NSObject):
            @objc_method
            def claimKeyboard_(self, gesture) -> None:
                web = gesture.view
                if web is not None and web.window is not None:
                    web.becomeFirstResponder()

            @objc_method
            def gestureRecognizer_shouldRecognizeSimultaneouslyWithGestureRecognizer_(self, gesture, other) -> bool:
                return True

        _ios_keyboard_focus = LogisticsWebKeyboardFocus.alloc().init()
    gesture = ObjCClass('UITapGestureRecognizer').alloc().initWithTarget(
        _ios_keyboard_focus, action=SEL('claimKeyboard:'))
    # Observe only: WebKit still receives every touch, click and pencil stroke.
    gesture.cancelsTouchesInView = False
    gesture.delaysTouchesBegan = False
    gesture.delaysTouchesEnded = False
    gesture.delegate = _ios_keyboard_focus
    native.addGestureRecognizer(gesture)
    view._keyboard_focus_gesture = gesture
    return gesture


def remember_webview_content(backend):
    """Keep each native WebView's last loaded page so it can be redrawn.

    Patches the backend class once. The page is referenced from the view's own
    backend and dropped on retirement, so it lives no longer than the view.
    """
    if getattr(backend, '_logistics_recovery', False):
        return
    set_content, set_url = backend.set_content, backend.set_url

    def owned(impl):
        # Owners that rebuild their own page need no second copy of its HTML.
        view = getattr(impl, 'interface', None)
        return (getattr(view, '_on_content_terminated', None) is not None
                or getattr(view, '_document_editor', False))

    def remembered_content(self, root_url, content):
        self._recovery_page = None if owned(self) else ('content', root_url, content)
        return set_content(self, root_url, content)

    def remembered_url(self, value, future=None):
        self._recovery_page = None if owned(self) else ('url', value)
        return set_url(self, value, future)

    backend.set_content, backend.set_url = remembered_content, remembered_url
    backend._logistics_recovery = True


def webview_content_terminated(view):
    """Redraw a page whose native content process was terminated.

    An owner that holds editable state sets ``_on_content_terminated`` and
    rebuilds the page from its own current text. Pages without one reload
    their last content; an unowned editor is left alone so stale HTML can
    never replace newer edits.
    """
    if view is None or getattr(view, '_document_retired', False) or getattr(view, 'private_closed', False):
        return False
    import logging
    logging.getLogger(__name__).info('WebView content process terminated; redrawing the page.')
    handler = getattr(view, '_on_content_terminated', None)
    if handler is not None:
        handler()
        return True
    if getattr(view, '_document_editor', False):
        return False
    impl = getattr(view, '_impl', None)
    page = getattr(impl, '_recovery_page', None)
    if page is None:
        return False
    if page[0] == 'content':
        impl.set_content(page[1], page[2])
    else:
        impl.set_url(page[1])
    return True


def retire_webview(view):
    from commonUtils.ui.native.text_size import native_backend
    from commonUtils.ui.native.inline_html import set_inline_html
    if getattr(view, '_document_retired', False):
        return
    view._document_retired = True
    media.unfollow(view)
    view._on_content_terminated = None
    impl = getattr(view, '_impl', None)
    native = getattr(impl, 'native', None)
    if impl is not None:
        # Private pages bypass set_content when cleared; drop the copy first.
        impl._recovery_page = None
    binding = getattr(view, '_font_binding', None)
    if binding is not None:
        binding.dispose()
    gesture = getattr(view, '_keyboard_focus_gesture', None)
    if gesture is not None and native is not None:
        native.removeGestureRecognizer(gesture)
        view._keyboard_focus_gesture = None
    clear_private = getattr(view, 'clear_private_content', None)
    if clear_private is not None:
        parent = getattr(view, 'parent', None)
        if parent is not None:
            parent.remove(view)
        clear_private()
        return
    backend = native_backend(view)
    if backend.startswith('toga_android.') and native is not None:
        view.on_webview_load = None
        view.on_navigation_starting = None
        if view.parent is not None:
            view.parent.remove(view)
        # A replacement page leaves Chromium's native resources alive.
        view._impl._markdown_font_resource = None
        native.stopLoading()
        native.removeAllViews()
        native.destroy()
        return
    if backend.startswith('toga_iOS.') and native is not None:
        view.on_webview_load = None
        view.on_navigation_starting = None
        parent = getattr(view, 'parent', None)
        if parent is not None:
            parent.remove(view)
        native.stopLoading()
        native.navigationDelegate = None
        native.UIDelegate = None
        # WKWebView can defer replacement navigation while its pane is hidden.
        # Clear the live DOM immediately, even while this pane is hidden.
        # Keep the final navigation to replace the old document's script state.
        native.evaluateJavaScript('(()=>{const body=document.createElement("body");body.textContent="Document closed.";document.documentElement.replaceChildren(body);})()',
                                  completionHandler=None)
    set_inline_html(view, 'https://logistics.invalid/closed/', '<p>Document closed.</p>')


def document_webview(resource=None, *, inline_video=False, **options):
    """Choose the canvas privacy implementation at the host storage boundary.

    Pages take hardware-keyboard focus when they load and whenever they are
    tapped or clicked, so editor shortcuts work at once.
    """
    import toga
    from toga.platform import get_factory
    from services.mobile_host import host_object
    host_object('install_editor_accessory_policy')()
    private = resource is not None and not resource.policy.persistent
    backend = get_factory().WebView.__module__ if inline_video else ''
    view_type = toga.WebView
    if private:
        from commonUtils.ui.native.private_webview import PrivateWebView
        # An initial notebook page can exceed the text reader's HTML bound.
        # The private adapter keeps a separate in-memory HTML limit.
        view_type = PrivateWebView
        options['max_html_bytes'] = 128 * 1024 * 1024
    if inline_video and backend.startswith('toga_iOS.'):
        from rubicon.objc import CGRect, ObjCClass
        from toga_iOS.widgets.webview import TogaWebView, WebView

        class InlineBackend(WebView):
            def create(self):
                configuration = ObjCClass('WKWebViewConfiguration').alloc().init()
                configuration.allowsInlineMediaPlayback = True
                configuration.allowsPictureInPictureMediaPlayback = False
                configuration.allowsAirPlayForMediaPlayback = False
                # The Notes page starts media only after native audio approval.
                configuration.mediaTypesRequiringUserActionForPlayback = 0
                if private:
                    configuration.websiteDataStore = ObjCClass('WKWebsiteDataStore').nonPersistentDataStore()
                self.native = TogaWebView.alloc().initWithFrame(
                    CGRect((0, 0), (0, 0)), configuration=configuration)
                self.native.interface, self.native.impl = self.interface, self
                self.native.navigationDelegate = self.native
                self.native.UIDelegate = self.native
                self.loaded_future, self._allowed_url = None, None
                self.add_constraints()
                if private:
                    if self.native.configuration.websiteDataStore.isPersistent():
                        raise RuntimeError('Private view requires a nonpersistent WebView store.')
                    self.interface.private_configured = True

        class InlineVideoView(view_type):
            def _create(self):
                if private:
                    self.private_closed = self.private_configured = False
                return InlineBackend(interface=self)

        view_type = InlineVideoView
    options['on_webview_load'] = _keyboard_on_load(options.get('on_webview_load'))
    view = view_type(**options)
    media.follow(view, _apply_media)
    host_object('paint_webview_background')(view)
    if inline_video and backend.startswith('toga_android.'):
        view._impl.settings.setMediaPlaybackRequiresUserGesture(False)
    _install_tap_focus(view)
    return view


def markdown_webview(*, private=False, **options):
    """The host chooses a protected native surface; callers retain Source mode."""
    from types import SimpleNamespace
    from services.documents.storage import DocumentPolicy
    if private:
        from commonUtils.ui.native.private_webview import private_webview_supported
        if not private_webview_supported():
            raise ValueError('Private formatted Markdown is unavailable here. Use Source mode.')
    return document_webview(SimpleNamespace(policy=DocumentPolicy(not private, True)), **options)


async def show_reader_source(app, provider, path):
    """Admit a reader's source and reveal it through the host's file browser."""
    from services.documents.mobile_reading import reading_capabilities
    from services.documents.mobile_storage import document_source
    from services.mobile_host import host_object
    copies, key = document_source(provider, path)
    location = (dict(remote=copies.remote, key=key) if reading_capabilities(copies).remote
                else dict(provider=provider, key=path))
    return await host_object('show_folder_location')(app, location)
