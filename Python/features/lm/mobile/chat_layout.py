"""Chat screen layout: drawer and message workspace, navigation clearance, header and composer sizing."""

from commonUtils.ui.native.forms import fit_text
from toga.style.pack import NONE, PACK

from features.lm.generation.mobile.on_device import MODELS, configured
from features.lm.conversations.mobile.presentation import COMPOSER_BOTTOM_GAP, composer_height


class ChatLayoutMixin:
    """Arrange the retained Chat views for the current window, keyboard and drawer state."""

    def toggle_chat_conversations(self, widget=None, **kwargs):
        self.chat_drawer_open = not self.chat_drawer_open
        self.render_chat_workspace()

    def render_chat_workspace(self):
        if not hasattr(self, 'chat_workspace'):
            return
        self.update_chat_readiness()
        self.reserve_chat_navigation()
        self.fit_chat_keyboard()
        if self.laptop.reflow(self):
            self.sync_chat_navigation()
            self.sync_chat_appearance()
            self.update_chat_header()
            self.resize_chat_composer()
            return
        children = []
        if self.chat_drawer_open:
            children.append(self.chat_sidebar)
        if not self.chat_drawer_open or self.adaptive.width() >= 640:
            children.append(self.chat_messages)
        if list(self.chat_workspace.children) != children:
            for child in list(self.chat_workspace.children):
                self.chat_workspace.remove(child)
            self.chat_workspace.add(*children)
        if len(children) == 2:
            self.chat_sidebar.style.width = self.chat_sidebar_width()
            self.chat_sidebar.style.flex = 0
            self.chat_messages.style.margin_left = 12
        else:
            del self.chat_sidebar.style.width
            self.chat_sidebar.style.flex = 1
            self.chat_messages.style.margin_left = 0
        self.sync_chat_navigation()
        self.reserve_chat_navigation()
        self.sync_chat_appearance()
        self.update_chat_header()
        self.update_chat_readiness()
        self.resize_chat_composer()

    def update_chat_readiness(self):
        ready = configured(self.chat_profile)
        hide_setup = ready or (self.chat_drawer_open and self.adaptive.width() < 640)
        if hide_setup and self.chat_setup in self.chat_setup_box.children:
            self.chat_setup_box.remove(self.chat_setup)
        elif not hide_setup and self.chat_setup not in self.chat_setup_box.children:
            self.chat_setup_box.add(self.chat_setup)
        self.chat_send.enabled = ((self.state.generating and not self.state.cancelled)
                                  or (ready and not self.state.busy))
        self.chat_setup.enabled = not self.state.busy

    def sync_chat_navigation(self):
        """Place the iPhone drawer in the same native bar as Documents' menu."""
        if not self.routes.apple or self.chat_view not in self.routes.body('chat').children:
            return
        # Native controls are mounted by the application's screen-toolbar pass.
        # The semantic title and drawer label remain feature-owned.
        self.chat_menu_button._workspace_menu_label = (
            'Close conversations' if self.chat_drawer_open else 'Conversations')
        self.chat_menu_button.accessible_name = self.chat_menu_button._workspace_menu_label

    def reserve_chat_navigation(self):
        """The floating UIKit tab bar can extend above its reported safe inset."""
        adapter = self.native_host.adapter
        if adapter is None or not hasattr(adapter, 'navigation'):
            return
        container = self.chat_view._impl.container
        if container is None or container.native.bounds.size.height <= 0:
            return
        tab = adapter.controller.tabBar
        hidden = adapter.tabs_hidden() if hasattr(adapter, 'tabs_hidden') else bool(tab.isHidden())
        if hidden:
            margin = COMPOSER_BOTTOM_GAP
        else:
            window = self.main_window._impl.native
            viewport = container.native.convertRect(container.native.bounds, toView=window)
            bar = tab.convertRect(tab.bounds, toView=window)
            bottom = float(viewport.origin.y + viewport.size.height - container.bottom_inset)
            top = float(viewport.origin.y + container.top_inset)
            from features.lm.conversations.mobile.presentation import navigation_clearance
            margin = navigation_clearance(top, bottom, float(bar.origin.y), float(bar.size.height),
                                          bar_width=float(bar.size.width))
        # Vertical Duo bars do not reserve the Home-indicator strip through
        # the content container. Keep the fixed composer within the window's
        # actual bottom safe area without double-counting horizontal tab bars.
        window = self.main_window._impl.native
        viewport = container.native.convertRect(container.native.bounds, toView=window)
        bottom = float(viewport.origin.y + viewport.size.height - container.bottom_inset)
        safe_bottom = float(window.bounds.size.height - window.safeAreaInsets.bottom)
        margin = max(margin, COMPOSER_BOTTOM_GAP + max(0, bottom - safe_bottom))
        from .laptop import docked_keyboard_top
        keyboard_top = docked_keyboard_top(self, container.native)
        if keyboard_top is not None:
            layout_bottom = float(container.native.bounds.size.height - container.bottom_inset)
            margin = max(margin, COMPOSER_BOTTOM_GAP + layout_bottom - keyboard_top)
        if self.chat_view.style.margin_bottom != margin:
            self.chat_view.style.margin_bottom = margin

    def chat_available_height(self):
        container = self.chat_view._impl.container
        if container is None:
            return 0
        return max(0, container.height - self.chat_view.style.margin_top - self.chat_view.style.margin_bottom)

    def fit_chat_keyboard(self):
        keyboard = self.chat_keyboard_visible()
        self.chat_compact_keyboard = keyboard and self.chat_available_height() < 210
        display = NONE if self.chat_compact_keyboard else PACK
        for item in (self.chat_header, self.chat_conversation_heading, self.chat_setup_box, self.chat_status_box):
            if item.style.display != display:
                item.style.display = display

    def chat_sidebar_width(self):
        return min(320, self.adaptive.content_width('chat') // 3)

    def chat_message_width(self):
        width = self.adaptive.content_width('chat')
        if self.chat_drawer_open and self.adaptive.width() >= 640 and not self.laptop.active:
            width -= self.chat_sidebar_width() + 12
        return width

    def update_chat_header(self):
        title = (self.state.current or {}).get('title', 'New conversation')
        model = self.chat_profile.get('model')
        provider = MODELS.get(self.chat_profile.get('provider'))
        identity = provider or ('Server · ' + model if model else 'Set up chat')
        width = max(24, int(self.chat_message_width()) - 16)
        for label, value in ((self.chat_title, title), (self.chat_model_label, identity)):
            if label.style.width != width:
                label.style.width = width
            if getattr(label, '_settings_source_text', None) != value:
                label.text = value
            fit_text(label, width)

    def resize_chat_composer(self):
        if not hasattr(self, 'chat_messages'):
            return
        width = self.chat_message_width()
        inset = max(0, int((width - 780) / 2))
        self.chat_composer.style.margin_left = self.chat_composer.style.margin_right = inset
        self.chat_status_box.style.margin_left = self.chat_status_box.style.margin_right = inset
        available_height = self.chat_available_height()
        self.chat_prompt.style.height = composer_height(self.chat_prompt.value, min(width, 780) - 84,
            self.presentation.font_size('markdown'), available_height=available_height or None)
        if self.laptop.active:
            self.chat_prompt.style.height = self.laptop.prompt_height

    def sync_chat_appearance(self):
        """Match the navigation/status area to Chat without moving its menu."""
        self.presentation.surface(self.routes.roots['chat'], radius=0, background='chat_background', outlined=False)
        if not self.routes.apple:
            return
        from rubicon.objc import ObjCClass
        navigation = self.native_host.adapter.navigation[self.native_host.destinations.index('chat')]
        color = self.presentation.apple_color('chat_background')
        navigation.view.backgroundColor = color
        bar = navigation.navigationBar
        if not hasattr(self, 'chat_bar_appearance'):
            self.chat_bar_appearance = ObjCClass('UINavigationBarAppearance').alloc().init()
            self.chat_bar_appearance.configureWithOpaqueBackground()
            self.chat_bar_appearance.backgroundColor = color
            self.chat_bar_appearance.shadowColor = ObjCClass('UIColor').clearColor
        bar.standardAppearance = self.chat_bar_appearance
        bar.scrollEdgeAppearance = self.chat_bar_appearance
        bar.compactAppearance = self.chat_bar_appearance
        bar.tintColor = self.presentation.apple_color('text')

    def show_chat_messages(self):
        if self.adaptive.width() < 640 or self.laptop.active:
            self.chat_drawer_open = False
        self.render_chat_workspace()
