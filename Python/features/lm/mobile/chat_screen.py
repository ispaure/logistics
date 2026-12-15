"""Native text chat controls; only explicit user actions contact a server."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from commonUtils.ui.native.forms import FittedLabel
import inspect
import toga
from services.mobile_sizes import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW, END

from features.lm.conversations.records import validate_settings
from features.lm.conversations.mobile.storage import ChatStore, DEFAULT_SETTINGS, export_chat
from features.lm.generation.mobile.transport import ChatClient
from features.lm.generation.mobile.on_device import MODELS, PROVIDERS, client_for
from features.lm.conversations.mobile.presentation import COMPOSER_BOTTOM_GAP, ConversationTree, transcript_document

from .chat_conversations import ChatConversationsMixin
from .chat_layout import ChatLayoutMixin
from .chat_settings import ChatSettingsPanel
from .chat_transcript import ChatTranscript, ChatTranscriptMixin


class ChatUI(ChatLayoutMixin, ChatConversationsMixin, ChatTranscriptMixin, ChatSettingsPanel):
    def show_chat(self, widget=None, *, present=True, **kwargs):
        if not self.active_host:
            return
        if not self.app.require_feature('lm', destination='chat', present=present):
            return
        if not hasattr(self, 'chat_store'):
            self.chat_store = ChatStore(self.private_root / 'LM')
            self.chat_labels = {}
            try:
                self.chat_profile, self.chat_profile_original = self.chat_store.profile()
                error = ''
            except (OSError, ValueError) as problem:
                self.chat_profile = dict(schema=1, base_url='', model='', settings=dict(DEFAULT_SETTINGS))
                self.chat_profile_original = None
                error = str(problem)
            self._build_chat_controls()
            self._build_chat_configuration()
            self._build_chat_workspace()
            self.state.needs_initial_selection = True
            self.refresh_chats()
            if error:
                self.set_chat_status(error)
            self.chat_transcript.set_content('https://logistics.invalid/chat/', transcript_document(theme_css=self.presentation.css_variables()))
        self.chat_prompt._font_binding.apply(self.presentation.font_size('markdown'))
        self.update_chat_transcript()
        if present:
            self.show_view(self.chat_view, destination='chat', root=True, title='Chat')
        else:
            # The native tab callback is already selecting Chat. Mount its lazy
            # content without starting a second native selection mid-transition.
            root = self.routes.roots['chat']
            if list(root.children) != [self.chat_view]:
                for child in list(root.children):
                    root.remove(child)
                root.add(self.chat_view)
            self.render_chat_workspace()

    def _build_chat_controls(self):
        """Build retained input controls before assembling the Chat views."""
        self._build_chat_connection_controls()
        self.chat_selector = toga.Selection(on_change=self.select_chat, style=Pack(height=BUTTON_HEIGHT))
        self.transcript.ready = False
        self.transcript.revision = 0
        self.transcript.generation = 0
        self.transcript.task = None
        self.transcript.key = None
        self.transcript.entries = []
        self.transcript.force_latest = False
        self.chat_transcript = ChatTranscript(on_navigation_starting=self.chat_transcript_navigation,
            on_webview_load=self.chat_transcript_loaded, style=Pack(flex=1))
        self.presentation.bind_font(self.chat_transcript, 'markdown', web=True)
        self.presentation.surface(self.chat_transcript, radius=0, background='chat_background', outlined=False)
        self.chat_prompt = toga.MultilineTextInput(on_change=self.chat_draft_changed,
            placeholder='Message…', style=Pack(flex=1, height=52, margin=4, margin_left=12))
        self.presentation.bind_font(self.chat_prompt, 'markdown')
        self.chat_send = self.presentation.icon_button('up', 'Send', on_press=self.chat_primary_action)
        self.chat_send.style.margin = 6
        self.chat_export = toga.Button('Export conversation…', on_press=self.export_chat, style=Pack(height=BUTTON_HEIGHT))

    def _build_chat_workspace(self):
        """Assemble the retained header, conversation drawer and message workspace."""
        self.chat_title = FittedLabel('New conversation', style=Pack(font_weight='bold', font_size=16))
        self.chat_model_label = FittedLabel('', style=Pack(font_size=12))
        self.chat_menu_button = self.presentation.menu_button(self.toggle_chat_conversations, 'Conversations')
        self.chat_header_new = self.presentation.icon_button('compose', 'New conversation', on_press=self.new_chat)
        self.chat_actions_button = self.presentation.icon_button('more', 'Conversation actions')
        self.chat_actions = self.presentation.NativeMenu(self.chat_actions_button, [
            ('New conversation', self.new_chat), ('Export conversation…', self.export_chat),
            ('Model & server settings', self.show_chat_configuration)], invoke=self.invoke_chat_action,
            context=lambda: self._impl.native, fallback=self.show_chat_actions)
        backend = type(self.chat_actions_button._impl).__module__
        if backend.startswith('toga_iOS.'):
            self.chat_actions_button._impl.native.accessibilityLabel = 'Conversation actions'
        elif backend.startswith('toga_android.'):
            self.chat_actions_button._impl.native.setContentDescription('Conversation actions')
        self.chat_conversation_list = self.presentation.summary_list(kind='Conversation',
            icon_kind='chat', icon_size=20, on_select=self._select_conversation_row, style=Pack(flex=1))
        self.chat_tree = ConversationTree(self.chat_conversation_list)
        self.chat_conversation_list.tree_actions = self.chat_tree
        self.chat_conversation_buttons = []  # Compatibility; rows are recycled natively.
        self.chat_drawer_settings = self.presentation.icon_button('preferences', 'Chat settings',
            on_press=self.show_chat_configuration)
        self.chat_sidebar_content = sidebar = toga.Box(children=[self.chat_conversation_list],
            style=Pack(direction=COLUMN, flex=1, margin=4))
        self.chat_sidebar = self.presentation.surface(toga.Box(children=[sidebar], style=Pack(direction=COLUMN, flex=1)),
            radius=16, background='surface', outlined=True)
        self.chat_status_box = toga.Box(style=Pack(direction=COLUMN))
        self.chat_composer = toga.Box(children=[self.chat_prompt, self.chat_send],
            style=Pack(direction=ROW, align_items=END, margin_top=6))
        self.presentation.surface(self.chat_composer, radius=16, background='surface', outlined=True)
        self.chat_setup = self.presentation.action_button(toga.Button('Set up chat', on_press=self.show_chat_configuration,
                                                    style=Pack(height=BUTTON_HEIGHT)))
        self.chat_setup_box = toga.Box(style=Pack(direction=COLUMN))
        self.chat_conversation_heading = toga.Box(children=[self.chat_title, self.chat_model_label],
            style=Pack(direction=COLUMN, margin=(4, 8, 6)))
        self.chat_transcript_card = toga.Box(
            children=[self.chat_conversation_heading, self.chat_setup_box, self.chat_transcript],
            style=Pack(direction=COLUMN, flex=1))
        self.presentation.surface(self.chat_prompt, radius=12, background='surface', foreground='text',
                                  outlined=False, eink_outlined=False)
        self.presentation.surface(self.chat_send, radius=12, background='text', foreground='window',
                                  outlined=False, eink_outlined=False)
        self.presentation.surface(self.chat_status, radius=0, background='chat_background', foreground='muted',
                                  outlined=False, eink_outlined=False)
        self.chat_messages = toga.Box(children=[self.chat_transcript_card, self.chat_status_box, self.chat_composer],
            style=Pack(direction=COLUMN, flex=1))
        self.chat_workspace = toga.Box(style=Pack(direction=ROW, flex=1))
        self.chat_drawer_open = self.adaptive.width() >= 640
        leading = [self.chat_menu_button, self.chat_header_new, self.chat_drawer_settings]
        self.chat_header = toga.Box(style=Pack(direction=ROW))
        self.chat_view = toga.Box(children=[self.chat_header, self.chat_workspace],
            style=Pack(direction=COLUMN, margin=(12, 12, COMPOSER_BOTTOM_GAP), flex=1))
        self.presentation.surface(self.chat_view, radius=0, background='chat_background', outlined=False)
        self.chat_view._chat_destination_header = self.chat_header
        self.chat_view._chat_destination_buttons = (*leading, self.chat_actions_button)
        self.adaptive.prepare(self.chat_view, 'chat', root=True)
        from .laptop import LaptopChat
        self.laptop = LaptopChat(self)

    def set_chat_status(self, value, *, validation=False):
        if not self.active_host:
            return
        anchor = self.chat_save_feedback if validation else self.chat_connection_feedback
        feedback = self.chat_config_status_box
        if feedback.parent is not anchor:
            feedback.parent.remove(feedback)
            anchor.add(feedback)
        for status, box in ((self.chat_status, self.chat_status_box),
                            (self.chat_config_status, feedback)):
            status.value = value
            if value and status not in box.children:
                box.add(status)
            elif not value and status in box.children:
                box.remove(status)
        if hasattr(self, 'laptop') and self.laptop.active:
            self.render_chat_workspace()

    def show_chat_actions(self, widget=None, **kwargs):
        """Fallback page for hosts without native menus: the ⋯ menu's own commands.

        Phones show these in the top bar's native menu. Each command returns to the
        conversation first, as it would when chosen from that menu.
        """
        def command(target):
            def press(widget=None, **kwargs):
                self.show_chat()
                self.chat_actions.invoke(target)
            return press
        box = toga.Box(children=[toga.Button(title, on_press=command(callback), style=Pack(height=BUTTON_HEIGHT))
                                 for title, callback in self.chat_actions.actions],
                       style=Pack(direction=COLUMN, margin=12))
        self.show_view(box, destination='chat', route='chat-actions', title='Conversation')

    def invoke_chat_action(self, callback):
        if self.state.busy or not self.active_host:
            return
        result = callback()
        if inspect.isawaitable(result):
            self.loop.create_task(result)

    def save_chat_configuration(self, widget=None, **kwargs):
        if not self.active_host:
            return
        if self.state.busy:
            return
        try:
            if not self.chat_model.value.strip():
                raise ValueError('Check on-device availability first.' if PROVIDERS[self.chat_provider.value] != 'server' else 'Connect & load models, then choose a model, or enter its exact ID.')
            self.chat_fields()
            self.set_chat_status('Configuration saved.' if self.chat_profile.get('provider', 'server') != 'server' else 'Configuration saved. The API key stays in this session only.')
            self.update_chat_readiness()
            self.update_chat_transcript()
            destination = self.native_host.state.destination
            screens = self.routes.screens[destination]
            if screens and screens[-1][0] == 'chat-settings':
                self.routes.back()
        except (OSError, ValueError) as error:
            self.set_chat_status(str(error), validation=True)

    async def chat_primary_action(self, widget=None, **kwargs):
        if not self.active_host:
            return
        if self.state.busy:
            if self.state.generating:
                self.cancel_chat()
        else:
            await self.send_chat()

    def _update_chat_operation_controls(self):
        if not self.active_host:
            return
        busy = self.state.busy
        self.chat_config_save.enabled = not busy
        for control in (self.chat_provider, self.chat_url, self.chat_key, self.chat_model, self.chat_models, self.chat_selector,
                        self.chat_header_new, self.chat_refresh, self.chat_export, self.chat_actions_button,
                        self.chat_context, self.chat_max_tokens):
            control.enabled = not busy
        self.presentation.apply_icon(self.chat_send, 'stop' if self.state.generating else 'up',
                   'Stop' if self.state.generating else 'Send')
        self.presentation.surface(self.chat_send, radius=24, background='text', foreground='window',
                                  outlined=False, eink_outlined=False)
        self.update_chat_readiness()
        self.chat_conversation_list.enabled = not busy
        if not busy:
            self.select_chat_provider()
        if not busy and self.state.needs_initial_selection:
            # Initial discovery can finish while Connect owns the controls.
            # Complete selection once idle instead of dropping it when the
            # guarded new/open actions decline to run during that request.
            self.refresh_chats()

    def chat_fields(self):
        settings = dict(self.chat_profile['settings'], context_tokens=int(self.chat_context.value),
                        max_tokens=int(self.chat_max_tokens.value))
        validate_settings(settings)
        provider = PROVIDERS[self.chat_provider.value]
        if provider != 'server':
            settings['context_tokens'] = min(settings['context_tokens'], 4096 if provider == 'apple' else 3072)
            settings['max_tokens'] = min(settings['max_tokens'], 1024)
        url = self.chat_url.value.strip() if provider == 'server' else self.chat_profile['base_url']
        profile = dict(schema=1, base_url=url, model=self.chat_model.value.strip(), settings=settings)
        if provider != 'server':
            profile['provider'] = provider
            profile['model'] = self.chat_model.value.strip()
            if profile['model'] and profile['model'] != MODELS[provider]:
                raise ValueError('Check on-device availability before saving.')
        self.chat_profile, self.chat_profile_original = self.chat_store.save_profile(profile, self.chat_profile_original)
        self.chat_url.value = self.chat_profile['base_url']
        self.chat_context.value = str(settings['context_tokens'])
        self.chat_max_tokens.value = str(settings['max_tokens'])
        return self.chat_profile

    def select_chat_model(self, widget, **kwargs):
        if not self.state.loading and widget.value:
            self.chat_model.value = widget.value

    def _chat_request_client(self, profile, api_key):
        if profile.get('provider', 'server') == 'server':
            return ChatClient(profile['base_url'], api_key)
        return client_for(profile)

    def _show_chat_models(self, profile, models):
        # Replacing Selection.items can fire on_change for its first item.
        # Retain the configured/manual model if the server still offers it.
        selected = profile['model'] if profile['model'] in models else (models[0] if models else '')
        self.state.loading = True
        try:
            self.chat_models.items = models
            if selected:
                self.chat_models.value = selected
        finally:
            self.state.loading = False
        if models:
            self.chat_model.value = selected
            self.chat_fields()
        elif profile.get('provider', 'server') == 'server' and self.chat_model not in self.chat_manual_box.children:
            self.toggle_chat_manual_model()
        if profile.get('provider') in MODELS:
            status = 'On-device model ready. Save settings to finish.'
        elif models:
            status = f'Connected. {len(models)} model(s) available. Save settings to finish.'
        else:
            status = 'Connected, but no models were listed. Load a model on the server or enter its exact ID below.'
        self.set_chat_status(status)

    def _show_chat_model_error(self, error):
        if PROVIDERS[self.chat_provider.value] != 'server':
            self.chat_model.value = ''
            try:
                self.chat_fields()
            except (OSError, ValueError):
                pass
        self.set_chat_status('Models unavailable: ' + str(error)[:400])

    def _set_chat_draft(self, value):
        self.state.loading = True
        try:
            self.chat_prompt.value = value
        finally:
            self.state.loading = False

    def _show_chat_pending_turn(self):
        self._set_chat_draft('')
        self.resize_chat_composer()
        self.transcript.force_latest = True
        self.update_chat_transcript()

    async def export_chat(self, widget=None, **kwargs):
        if not self.active_host:
            return
        if self.state.busy or self.state.current is None:
            return
        try:
            content = export_chat(self.state.current).encode('utf-8')
            done = await self.presentation.export_document(self, 'Conversation.md', content)
            self.set_chat_status('Conversation exported.' if done else 'Export cancelled.')
        except Exception as error:
            self.set_chat_status('Export failed: ' + str(error)[:400])
