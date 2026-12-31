"""The mobile Workspaces root controls and retained source trees."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
import json

import toga
from toga.style import Pack
from services.mobile_busy import busy_bar
from toga.style.pack import CENTER, COLUMN, END, ROW

from commonUtils.ui.native.forms import FittedLabel
from services.folders.labels import local_source_label, RCLONE_REMOTES

from commonUtils.ui.native.appearance import accessible_name
from ..ui.appearance.surfaces import batch_surfaces
from ..ui.control_icons import apply_icon, button_icons
from .transfer_status import SyncButton
from .folder_choices import credential_choices, source_choices, without_hidden_credentials
from .style import (
    SOURCE_LABELS, compact_icon, folder_scroll, source_actions, source_tab, surface, toolbar_button,
)
from .tree_view import FolderTreeView
from ..files.apple_drives import apple_host
from ..files.local_sources import device_files_label, device_label as device_label
from ..ui.metrics import CAPTION_TEXT, CONTROL_TEXT, TOUCH_TARGET


def subtab_button(label, *, on_press=None):
    """Keep full captions readable in narrow workspace sidebars."""
    button = toga.Button(label, on_press=on_press,
                         style=Pack(flex=1, height=TOUCH_TARGET, font_size=CONTROL_TEXT))
    backend = type(button._impl).__module__
    if backend.startswith('toga_iOS.'):
        button._impl.native.titleLabel.numberOfLines = 2
        button._impl.native.titleLabel.lineBreakMode = 0
        button._impl.native.titleLabel.textAlignment = 1
    elif backend.startswith('toga_android.'):
        native = button._impl.native
        padding = button._impl.scale_in(4)
        native.setPaddingRelative(padding, 0, padding, 0)
        native.setSingleLine(False)
        native.setMaxLines(2)
    return button


@dataclass(frozen=True)
class _WorkspaceSources:
    configured: set
    credentials: dict
    loaded_remotes: set
    crypt_remotes: set
    hidden_remotes: frozenset = frozenset()  # Only hidden (legacy) credentials provide these.


class WorkspacesScreen:
    """Present the root on the folder controller that owns its state."""

    def open_workspace_search(self):
        if self.folder_source != 'Local' or self.folder_local_group == 'External':
            return False
        return self.app.hub_controller().open_document_search(destination='files',
            scope='copies' if self.folder_local_group == 'Rclone' else 'device')

    def set_folder_loading(self, message='', *, busy=False):
        """Idle loading controls have no native view or reserved layout space."""
        self.folder_loading_status.text = message
        children = [self.folder_loading_status] if message else []
        if busy:
            children.append(self.folder_loading_progress)
        if list(self.folder_loading_box.children) != children:
            for child in list(self.folder_loading_box.children):
                self.folder_loading_box.remove(child)
            for child in children:
                self.folder_loading_box.add(child)

    def selected_folder_credential(self):
        try:
            selected = self.folder_credential.value
        except IndexError:
            # UIKit may still report the old row while credential items change.
            selected = getattr(self, 'folder_credential_name', 'All')
        return selected if selected in self.folder_credentials else 'All'

    def _style_folder_view_toggle(self):
        grouped = self.preferences.values['workspace_folder_view'] == 'hierarchy'
        button = self.folder_view_toggle
        apply_icon(button, 'group' if grouped else 'contents',
                   'Show flat folder list' if grouped else 'Show folder hierarchy')
        compact_icon(button, width=TOUCH_TARGET, size=20, background='surface', foreground='text')

    def _toggle_folder_view(self, widget=None, **kwargs):
        view = 'list' if self.preferences.values['workspace_folder_view'] == 'hierarchy' else 'hierarchy'
        try:
            self.preferences.save(workspace_folder_view=view)
        except (OSError, ValueError) as error:
            self.set_folder_loading('Could not remember folder view: ' + str(error))
            return
        self._style_folder_view_toggle()
        self.update_folder_list(self.folder_all_choices)

    def build_folder_picker(self, *, choices=None):
        # Finish discovery before replacing references to the visible controls.
        choices = self.folder_choices() if choices is None else choices
        self.folder_source = getattr(self, 'folder_source', 'Local')
        self._build_folder_source_tabs()
        self.folder_local_group = getattr(self, 'folder_local_group', self.preferences.values['workspace_local_group'])
        self.folder_local_styled = None
        self.folder_local_tabs = toga.Box(style=Pack(direction=ROW, margin_bottom=4))
        self.folder_local_buttons = {}
        apple = apple_host(self.app)
        groups = ('Rclone', 'Others', 'External') if apple else ('Rclone', 'Others')
        if self.folder_local_group not in groups:
            self.folder_local_group = 'Others'
        for group in groups:
            def select_local(widget=None, selected=group, **kwargs):
                if self.folder_local_group != selected:
                    self.folder_credential_name = 'All'
                    self.folder_credential.on_change = None
                    self.folder_credential.value = 'All'
                    self.folder_credential.on_change = self.change_folder_credential
                refresh_header = (self.folder_local_group == 'External') != (selected == 'External')
                self.folder_local_group = selected
                self.update_folder_list(self.folder_all_choices)
                if refresh_header:
                    self.app.adaptive.render()
                try:
                    self.preferences.save(workspace_local_group=selected)
                except (OSError, ValueError) as error:
                    self.set_folder_loading('Could not remember workspace tab: ' + str(error))
            caption = ('External' if group == 'External' else device_files_label(self.app)
                       if group == 'Others' else local_source_label(group))
            button = subtab_button(caption, on_press=select_local)
            self.folder_local_buttons[group] = button
            self.folder_local_tabs.add(button)
        remotes_tab = subtab_button(RCLONE_REMOTES)
        source_tab(remotes_tab, True, quiet=True)
        accessible_name(remotes_tab, f'{RCLONE_REMOTES} selected')
        self.folder_cloud_tabs = toga.Box(children=[remotes_tab], style=Pack(direction=ROW, margin_bottom=4))
        groups = self.server_groups()
        if getattr(self, 'folder_server_group', None) not in groups:
            self.folder_server_group = groups[0] if groups else 'Computer'
        self.folder_server_tabs = toga.Box(style=Pack(direction=ROW, margin_bottom=4))
        for group in groups:
            def select_server(widget=None, selected=group, **kwargs):
                if self.folder_server_group != selected:
                    self.folder_server_group = selected
                    self.update_folder_list(self.folder_all_choices)
                    self.app.refresh_transfer_status()
                    self.app.adaptive.render()
            self.folder_server_tabs.add(subtab_button(group, on_press=select_server))
        self.folder_subtab_header = toga.Box(style=Pack(direction=COLUMN))
        self.folder_list = toga.Box(style=Pack(direction=COLUMN))
        self.folder_tab_views = {}
        self.folder_tab_snapshot = None
        self.folder_collapsed = getattr(self, 'folder_collapsed', set())
        self.folder_credentials = ({'All': None} if self.ordinary_window else
            self.credential_groups(source_choices(choices, 'Local' if self.folder_source == 'Local' else 'rclone',
                                                  self.network_share_remotes(), local_group='Rclone')))
        selected = getattr(self, 'folder_credential_name', 'All')
        self.folder_credential = toga.Selection(items=list(self.folder_credentials),
            value=selected if selected in self.folder_credentials else 'All',
            style=Pack(flex=1, height=TOUCH_TARGET, font_size=CONTROL_TEXT))
        self.folder_credential.on_change = self.change_folder_credential
        accessible_name(self.folder_credential, 'Credential filter')
        if type(self.folder_credential._impl).__module__.startswith('toga_iOS.'):
            from rubicon.objc import ObjCClass, CGRect
            native = self.folder_credential._impl.native
            image = ObjCClass('UIImage').systemImageNamed('chevron.down')
            accessory = ObjCClass('UIImageView').alloc().initWithImage(image)
            accessory.frame = CGRect((0, 0), (32, 20))
            accessory.contentMode = 4  # UIViewContentModeCenter
            accessory.tintColor = ObjCClass('UIColor').secondaryLabelColor()
            accessory.isAccessibilityElement = False
            native.rightView = accessory
            native.rightViewMode = 3  # UITextFieldViewModeAlways
            native.accessibilityHint = 'Opens the list of credentials'
        self.folder_transfers_button = SyncButton(self.app)
        self.folder_transfers_button.update(False, None, False)
        from .external import open_external
        async def external(widget):
            await open_external(self.app, choose_folder=apple)
        self.folder_external_button = toga.Button('Choose folder in Files…' if apple else 'External storage…', on_press=external,
                                                  style=Pack(height=TOUCH_TARGET, font_size=CONTROL_TEXT, flex=1))
        from ..ui.appearance.controls import list_button
        button_icons(list_button(self.folder_external_button), [('storage_drive', '')])
        self.folder_add_share_button = toga.Button('Add share…', on_press=self.show_smb_connection,
                                                  style=Pack(height=TOUCH_TARGET, font_size=CONTROL_TEXT, flex=1))
        toolbar_button(self.folder_add_share_button, 'plus')
        self.folder_add_remote_button = toga.Button('Add remote…', on_press=self.show_cloud_connections,
                                                   style=Pack(height=TOUCH_TARGET, font_size=CONTROL_TEXT, flex=1))
        toolbar_button(self.folder_add_remote_button, 'plus')
        self.folder_loading_status = toga.Label('', style=Pack(font_size=12, margin_bottom=4))
        self.folder_loading_progress = busy_bar(max=100)
        backend = type(self.folder_add_share_button._impl).__module__
        if backend.startswith('toga_iOS.'):
            self.folder_add_share_button._impl.native.accessibilityLabel = 'Add SMB / Mac share'
        elif backend.startswith('toga_android.'):
            self.folder_add_share_button._impl.native.setContentDescription('Add SMB / Mac share')
        self.folder_credential_label = surface(toga.Label('Credential', style=Pack(
            font_size=CAPTION_TEXT, margin_right=6)),
            background='transparent', foreground='muted', outlined=False)
        self.folder_credential_row = toga.Box(children=[self.folder_credential_label, self.folder_credential],
                                             style=Pack(direction=ROW, align_items=CENTER, flex=1))
        self.folder_view_toggle = toga.Button(on_press=self._toggle_folder_view)
        self._style_folder_view_toggle()
        self.folder_picker_header = toga.Box(style=Pack(direction=ROW, align_items=CENTER, justify_content=END))
        self.folder_source_actions = toga.Box(style=Pack(direction=ROW))
        self.folder_loading_box = toga.Box(style=Pack(direction=COLUMN))
        incoming = getattr(self.app, 'incoming_status', '')
        self.app.incoming_notice = FittedLabel(incoming,
            style=Pack(display='pack' if incoming else 'none', font_size=12, margin_top=4))
        self.app._files_status_row = toga.Box(children=[self.folder_source_tabs],
            style=Pack(direction=ROW, align_items=CENTER, margin_bottom=4))
        scroll = folder_scroll(self.folder_list)
        box = toga.Box(children=[self.app._files_status_row, self.folder_subtab_header, self.folder_picker_header, self.folder_source_actions,
            self.folder_loading_box, self.app.incoming_notice, scroll],
            style=Pack(direction=COLUMN, margin=(8, 16, 12, 16), flex=1))
        box._workspaces_source_row = self.app._files_status_row
        from ..ui.scroll_edges import fill_bottom
        fill_bottom(box, scroll)
        self.update_folder_list(choices)
        self.register_transfer_status(box)
        self.folder_picker_view = box
        from .folder_actions import reflow_folder_notice

        reflow_folder_notice(self.app)
        return box

    def _workspace_sources(self, choices, source, network_remotes, associations=None):
        """Read source and credential metadata once for this presentation."""
        if self.ordinary_window:
            return _WorkspaceSources(set(), {'All': None}, set(), set())
        # Setup hints depend on configuration, not search/visibility filters or
        # the selected credential. Retained locked connections count too.
        if associations is None:
            associations = self.credential_associations()
        loaded_remotes = set(self.loaded_remote_names())
        packages = getattr(getattr(self, 'cloud_client', None), 'package_records', ())
        configured = set(loaded_remotes)
        configured.update(remote for item in associations for remote in item['remotes'])
        configured.update(remote for item in packages for remote in item['remotes'])
        configured_sources = set()
        if network_remotes:
            configured_sources.add('Network shares')
        if configured - network_remotes:
            configured_sources.add('rclone')
        credentials = self.credential_groups(source_choices(choices,
            'Local' if source == 'Local' else 'rclone', network_remotes, local_group='Rclone'),
            loaded_remotes=loaded_remotes)
        crypt_remotes = set(getattr(self.app, 'cloud_crypt_remotes', ()))
        crypt_remotes.update(remote for package in packages
                             for remote in package.get('crypt_identities', {}))
        crypt_remotes.update(remote for package in associations for remote in package.get('crypt_remotes', ()))
        hidden = frozenset(self.credential_hidden_remotes(loaded_remotes=loaded_remotes))
        return _WorkspaceSources(configured_sources, credentials, loaded_remotes, crypt_remotes, hidden)

    def _sync_source_credentials(self, credentials):
        if credentials != self.folder_credentials:
            self.folder_credentials = credentials
            selected = self.selected_folder_credential()
            self.folder_credential.on_change = None
            self.folder_credential.items = list(credentials)
            self.folder_credential.value = selected if selected in credentials else 'All'
            self.folder_credential_name = selected if selected in credentials else 'All'
            self.folder_credential.on_change = self.change_folder_credential
        credential = self.selected_folder_credential()
        if type(self.folder_credential._impl).__module__.startswith('toga_android.'):
            # Android's native spinner supplies the arrow. Name the current
            # value explicitly because the content description labels the spinner.
            accessible_name(self.folder_credential, f'Credential filter: {credential}')
        return credential

    @batch_surfaces()
    def update_folder_list(self, choices):
        source = self.folder_source
        associations = [] if self.ordinary_window else self.credential_associations()
        network_remotes = self.network_share_remotes(associations)
        metadata = self._workspace_sources(choices, source, network_remotes, associations)
        self.folder_configured_sources = metadata.configured
        credential = self._sync_source_credentials(metadata.credentials)
        self.folder_all_choices = choices
        self.folder_picker_choices = choices

        local_group = self.folder_local_group if source == 'Local' else None
        visible = source_choices(choices, source, network_remotes, local_group=local_group)
        has_device_root = any(entry.get('device_root') for entry in visible.values())
        credential_filter = not self.ordinary_window and (source == 'rclone' or local_group == 'Rclone')
        selected = metadata.credentials.get(credential)
        if credential_filter and selected is not None:
            visible = credential_choices(visible, selected)
        elif credential_filter and metadata.hidden_remotes:
            visible = without_hidden_credentials(visible, metadata.hidden_remotes)
        tablet = source == 'Network shares' and self.folder_server_group == 'reMarkable'
        panel = getattr(self, 'tablet_panel', None)
        if not tablet and panel is not None and panel.pending is not None:
            panel.disconnect()
        self._mount_source_controls(source, local_group, has_device_root, credential_filter)
        source_actions(self.app)
        if local_group == 'External':
            from .external_tab import ExternalTab
            if getattr(self, 'external_tab', None) is None:
                self.external_tab = ExternalTab(self.app)
            self.folder_buttons, self.folder_tree_buttons = {}, {}
            self.mount_folder_tab(self.external_tab.content)
            self.external_tab.start()
            return
        if tablet:
            self._mount_tablet_source(panel)
            return

        # Show Legacy is about rclone remotes and their copies, not ordinary folders.
        def rclone(entry):
            return bool(entry.get('remote') or any(copy.get('remote') for copy in entry.get('copies', ())))
        visible = {name: entry for name, entry in visible.items()
                   if entry.get('device_root') or not rclone(entry)
                   or (self.location_visible(workspace=name)
                       and self.location_visible(workspace=entry.get('remote')))}
        self.folder_picker_choices = {**choices, **visible}
        # Discovery can change without changing the rows of the current source.
        self._render_folder_tab(visible, metadata.loaded_remotes, metadata.crypt_remotes)

    def _mount_source_controls(self, source, local_group, has_device_root, credential_filter):
        subtabs = {'Local': self.folder_local_tabs, 'rclone': self.folder_cloud_tabs,
                   'Network shares': self.folder_server_tabs}.get(source)
        if source == 'Network shares':
            for button in self.folder_server_tabs.children:
                active = button.text == self.folder_server_group
                source_tab(button, active, quiet=True)
                accessible_name(button, button.text + (' selected' if active else ''))
        subtab_header = self.folder_subtab_header
        if list(subtab_header.children) != ([subtabs] if subtabs is not None else []):
            for child in list(subtab_header.children):
                subtab_header.remove(child)
            if subtabs is not None:
                subtab_header.add(subtabs)
        if has_device_root:
            button = self.folder_local_buttons['Others']
            caption = device_files_label(self.app)
            if button.text != caption:
                button.text = caption
                self.folder_local_styled = None
        if source == 'Local' and self.folder_local_styled != local_group:
            for group, button in self.folder_local_buttons.items():
                source_tab(button, group == local_group, quiet=True)
                accessible_name(button, button.text + (' selected' if group == local_group else ''))
            self.folder_local_styled = local_group
        if self.folder_source_styled != source:
            for key, button in self.folder_source_buttons.items():
                source_tab(button, key == source, quiet=True)
                accessible_name(button, SOURCE_LABELS[key] + (' selected' if key == source else ''))
            self.folder_source_styled = source
        scope = [self.folder_credential_row] if credential_filter else []
        if list(self.folder_picker_header.children) != scope:
            for child in list(self.folder_picker_header.children):
                self.folder_picker_header.remove(child)
            self.folder_picker_header.add(*scope)
            from .folder_actions import reflow_folder_notice
            reflow_folder_notice(self.app)

    def server_groups(self):
        """Computer shares need rclone; the tablet needs only Notebooks."""
        return tuple(group for group, feature in (('Computer', 'rclone'), ('reMarkable', 'notebooks'))
                     if self.app.feature_enabled(feature))

    def _mount_tablet_source(self, panel):
        from ..app.composition.notebooks import new_tablet_panel
        if self.app.cloud_client is None:
            # The tablet SSH client lives in the native engine; rclone need not be on.
            self.app.prepare_cloud()
        if panel is None:
            panel = self.tablet_panel = new_tablet_panel(self.app)
        elif panel.view.parent is not self.folder_list:
            panel.render()
        if panel.view.parent is not None and panel.view.parent is not self.folder_list:
            panel.view.parent.remove(panel.view)
        self.folder_buttons, self.folder_tree_buttons = {}, {}
        self.mount_folder_tab(panel.view)
        if self.app.feature_enabled('notebooks') and self.app.cloud_client is not None:
            panel.connect_automatically()

    def _build_folder_source_tabs(self):
        """Build source selectors with each callback bound to its own source."""
        self.folder_source_styled = None
        self.folder_source_buttons = {}
        self.folder_source_tabs = toga.Box(style=Pack(direction=ROW, flex=1))
        remote = not self.ordinary_window and self.app.feature_enabled('rclone')
        tablet = not self.ordinary_window and self.app.feature_enabled('notebooks')
        sources = ('Local', *(('rclone',) if remote else ()), *(('Network shares',) if remote or tablet else ()))
        for source in sources:
            def select_source(widget=None, selected=source, **kwargs):
                if self.folder_source != selected:
                    from commonUtils.ui.native.haptics import feedback
                    feedback(widget)
                    self.change_folder_source(selected)
            button = toga.Button(SOURCE_LABELS[source], on_press=select_source,
                                 style=Pack(flex=1, height=TOUCH_TARGET,
                                            font_size=CONTROL_TEXT, margin=2))
            backend = type(button._impl).__module__
            if backend.startswith('toga_iOS.'):
                button._impl.native.titleLabel.numberOfLines = 2
                button._impl.native.titleLabel.lineBreakMode = 0
                button._impl.native.titleLabel.textAlignment = 1
            elif backend.startswith('toga_android.'):
                # Use the full touch height for the label.
                pad = button._impl.scale_in(4)
                button._impl.native.setPaddingRelative(pad, 0, pad, 0)
                button._impl.native.setSingleLine(False)
                button._impl.native.setMaxLines(2)
            self.folder_source_buttons[source] = button
            self.folder_source_tabs.add(button)

    def _render_folder_tab(self, visible, loaded_remotes, crypt_remotes):
        """Project a filtered source into its retained native tree and mount it once."""
        key = (self.folder_source, self.folder_local_group if self.folder_source == 'Local' else None)
        tab = self.folder_tab_views.get(key)
        if tab is None:
            tab = FolderTreeView(
                browse=lambda name: self.browse_hub_folder(name),
                actions=lambda name: self.workspace_menu_actions(name),
                invoke=self.invoke_workspace_action,
                native_context=lambda: self.app._impl.native,
            )
            self.folder_tab_views[key] = tab
        on_device = key == ('Local', 'Others')
        tab.render(visible, self.folder_source, loaded_remotes, crypt_remotes,
                   grouped=not on_device and self.preferences.values['workspace_folder_view'] == 'hierarchy',
                   device_label=self.folder_local_buttons['Others'].text if on_device else None)
        self.folder_buttons, self.folder_tree_buttons = tab.buttons, tab.tree_buttons
        self.mount_folder_tab(tab.content)

    def mount_folder_tab(self, content):
        if list(self.folder_list.children) != [content]:
            for child in list(self.folder_list.children):
                self.folder_list.remove(child)
            self.folder_list.add(content)
