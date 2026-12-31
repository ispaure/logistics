"""Sidebar settings host: session features, structured INI configuration and custom layouts."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from commonUtils.ui import pyside as qt
from feature_registry.application import registry
from desktop.settings.appearance import AppearanceSettingsPanel, InterfaceSettingsPanel
from desktop.settings.search import matches, search_hint
from desktop.settings.configuration import AdvancedPanel, ConfigurationPanel, UpdatesPanel
from desktop.settings.feature_settings import FeatureSettingsPanel, feature_checked
from desktop.settings.indexing import IndexSettingsPanel
from desktop.settings.workspaces import WorkspaceSettingsPanel
from commonUtils.ui.settings.layered_settings import LayeredSettingsEditor
from feature_registry.settings import initialize_settings
from feature_registry.settings import reset_personal_preferences


# Keep the historical import alongside the visible category name.
CommonUtilsPanel = AppearanceSettingsPanel


def can_edit_software_defaults():
    """Keep the local maintainer opt-in separate from the default personal scope."""
    return Path.home().name == 'marca'


class SettingsPage(qt.QWidget):
    # Earlier category keys that now open a part of a merged page.
    ALIASES = {'accounts:cloud': ('connections', 'cloud'), 'accounts:servers': ('connections', 'servers'),
               'accounts:remarkable': ('connections', 'remarkable'), 'saved-data': ('reset', 'saved-data')}

    def show_category(self, category):
        self.search.clear()
        category, part = self.ALIASES.get(category, (category, None))
        self._select(category)
        return self._show_part(category, part)

    def _show_part(self, category, part):
        panel = self.panels.get(category)
        if part == 'saved-data' and panel is not None:
            panel.show_saved_data()
        elif part is not None and panel is not None:
            panel.show_section(part)
        return panel

    def _select(self, category):
        if category in self._category_items:
            self.sidebar.setCurrentItem(self._category_items[category])
            if category == 'commonutils':
                self.sidebar.scrollToTop()
            if category not in self.panels:
                self._selected(self._category_items[category], None)

    def show_feature(self, name):
        self.show_category(f'feature:{name}')

    def __init__(self, parent=None):
        super().__init__(parent)
        initialize_settings()
        self.panels = {}
        self._category_items = {}
        layout = qt.QVBoxLayout(self)
        self.scope_selector = qt.QComboBox(self)
        self.scope_selector.setAccessibleName('Configuration scope')
        can_edit_defaults = can_edit_software_defaults()
        if can_edit_defaults:
            self.scope_selector.addItem('Default Software Configuration', 'application')
        self.scope_selector.addItem('Personal Settings', 'personal')
        self.scope_selector.setCurrentIndex(self.scope_selector.findData('personal'))
        self.scope_selector.setToolTip(
            'Software defaults apply to this installation. Personal settings override them.'
            if can_edit_defaults else 'Personal settings override the shipped defaults.')
        scope_row = qt.QHBoxLayout()
        if can_edit_defaults:
            scope_row.addWidget(self.scope_selector)
        else:
            self.scope_selector.hide()
            scope_row.addWidget(qt.QLabel('Personal settings'))
        scope_row.addStretch()
        self.search = qt.QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName('Find a setting')
        self.search.setPlaceholderText('Find a setting or feature…')
        self.search.setMaximumWidth(440)
        self.search.setToolTip('Find a setting or feature. Press Enter to open the first match.')
        self.search.setMinimumWidth(self.search.fontMetrics().horizontalAdvance('Find a setting…   '))
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self._open_match)
        scope_row.addWidget(self.search, 1)
        shortcut = qt.QShortcut(qt.QKeySequence.StandardKey.Find, self)
        shortcut.setContext(qt.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self._focus_search)
        # Shown on the Reset page, at the bottom of the sidebar. Until that page adopts it, a hidden
        # holder parents it: a parentless visible button would open as its own window.
        self._reset_holder = qt.QWidget(self)
        self._reset_holder.hide()
        self.reset_personal_button = qt.QPushButton('Reset All Personal Settings…', self._reset_holder)
        self.reset_personal_button.setToolTip('Restore defaults for every settings category.')
        self.reset_personal_button.clicked.connect(self._reset_all_personal_settings)
        self.reset_personal_button.setVisible(self.scope_selector.currentData() == 'personal')
        layout.addLayout(scope_row)
        self.result_hint = qt.QLabel()
        self.result_hint.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.result_hint.setAlignment(qt.Qt.AlignmentFlag.AlignRight)
        self.result_hint.setWordWrap(True)
        self.result_hint.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
        layout.addWidget(self.result_hint)
        self.reset_status = qt.QLabel()
        self.reset_status.setWordWrap(True)
        self.reset_status.setTextFormat(qt.Qt.TextFormat.PlainText)
        self.reset_status.setSizePolicy(qt.QSizePolicy.Policy.Preferred, qt.QSizePolicy.Policy.Maximum)
        self.reset_status.setAlignment(qt.Qt.AlignmentFlag.AlignLeft | qt.Qt.AlignmentFlag.AlignTop)
        self.reset_status.hide()
        layout.addWidget(self.reset_status)
        self.scope_selector.currentIndexChanged.connect(self._scope_changed)
        from commonUtils.ui.settings.navigation import SettingsNavigation
        splitter = SettingsNavigation(self)
        layout.addWidget(splitter, 1)
        self.sidebar = splitter.sidebar
        from commonUtils.ui.appearance.styling import bind_font
        bind_font(self.sidebar, 'ui')
        self.sidebar.setHeaderHidden(True)
        self.sidebar.setAccessibleName('Settings categories')
        self.sidebar.installEventFilter(self)
        self.search.installEventFilter(self)
        self.stack = splitter.stack
        self.sidebar.currentItemChanged.connect(self._selected)
        self.sidebar.itemChanged.connect(self._check_changed)
        self.sidebar.itemClicked.connect(self._open_match)
        self.sidebar.itemActivated.connect(self._open_match)
        self.sidebar.setRootIsDecorated(False)
        self.sidebar.setIndentation(10)
        self.sidebar.setItemsExpandable(False)
        self._feature_states = {}
        self._unsubscribe = registry.subscribe(self._changed)
        self.destroyed.connect(self._unsubscribe)
        self.refresh()

    def _focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def _filter(self):
        enabled = {name for name, state in self._feature_states.items() if state.enabled}
        query = self.search.text()
        terms = {}
        if query.strip():
            for entry in registry.get_settings():
                contribution = entry.contribution
                terms.setdefault(f'feature:{entry.feature_name}', []).extend(
                    (contribution.name, *contribution.search_terms))
        self._matches = matches(self._category_items, query, enabled, feature_terms=terms)
        with qt.QSignalBlocker(self.sidebar):
            for key, item in self._category_items.items():
                item.setHidden(key not in self._matches)
            for index in range(self.sidebar.topLevelItemCount()):
                group = self.sidebar.topLevelItem(index)
                if group.childCount():
                    group.setHidden(all(group.child(i).isHidden() for i in range(group.childCount())))
        self.result_hint.setVisible(bool(self.search.text().strip()))
        self.result_hint.setText(search_hint(self._category_items, self._matches))

    def _open_match(self, item=None):
        if not self._matches or not self.search.text().strip():
            return
        key = item.data(0, qt.Qt.ItemDataRole.UserRole) if item is not None else next(iter(self._matches))
        if key in self._matches:
            part = self._matches[key]
            self.search.clear()
            self._select(key)
            self._show_part(key, part)
            self.sidebar.setFocus()

    def _scope_changed(self):
        scope = self.scope_selector.currentData()
        # Sidebar checkboxes edit software defaults in that scope.
        qt.QTimer.singleShot(0, self.refresh)
        self.reset_personal_button.setVisible(scope == 'personal')
        for panel in self.panels.values():
            setter = getattr(panel, 'set_scope', None)
            if setter is not None:
                setter(scope)

    def _reset_all_personal_settings(self):
        if self.scope_selector.currentData() != 'personal':
            return
        answer = qt.QMessageBox.question(
            self, 'Reset All Personal Settings',
            'Reset personal settings in ALL categories to the shipped software defaults?\n\n'
            'This includes feature selection, appearance, editor options, indexing and other configuration overrides. '
            'Unsaved personal settings edits will be discarded.\n\n'
            'Your documents, accounts, workspaces, reading progress, installed software and Blender presets will be kept. '
            'Launcher settings apply on the next launch.',
            qt.QMessageBox.StandardButton.Yes | qt.QMessageBox.StandardButton.No,
            qt.QMessageBox.StandardButton.No)
        if answer != qt.QMessageBox.StandardButton.Yes:
            return
        self.reset_status.show()
        try:
            result = reset_personal_preferences(refresh_callbacks=(self._reload_personal_editors, self.refresh))
        except Exception as error:
            self.reset_status.setText(f'Could not reset personal settings: {error}')
            return
        if result.refresh_errors:
            self.reset_status.setText(f'All personal settings were reset. Some views could not refresh: {"; ".join(result.refresh_errors)}. '
                                      'Restart Logistics to finish applying the defaults.')
        else:
            self.reset_status.setText('All personal settings reset to software defaults. '
                                      'Open tools reload their preferences automatically; launcher settings apply on the next launch.')

    def _reload_personal_editors(self):
        for editor in self.findChildren(LayeredSettingsEditor):
            if editor.scope == 'personal':
                editor.pending.clear()
                if not editor.reload(initial=True):
                    raise ValueError('A personal settings editor could not reload')
        if privacy := self.panels.get('privacy'):
            privacy.reload()

    def _changed(self):
        qt.QTimer.singleShot(0, self.refresh)

    def _fit_sidebar(self):
        # The view's column hint includes the tree indentation and styled items.
        padding = self.sidebar.fontMetrics().horizontalAdvance('   ')
        scrollbar = self.sidebar.style().pixelMetric(qt.QStyle.PixelMetric.PM_ScrollBarExtent)
        width = self.sidebar.sizeHintForColumn(0) + padding + scrollbar + 2 * self.sidebar.frameWidth()
        if not self.search.text().strip():
            self.sidebar.setFixedWidth(max(1, width))

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == qt.QEvent.Type.KeyPress and event.key() == qt.Qt.Key.Key_Escape:
            self.search.clear()
            self.sidebar.setFocus()
            return True
        if watched is self.sidebar and event.type() in (qt.QEvent.Type.FontChange, qt.QEvent.Type.StyleChange):
            qt.QTimer.singleShot(0, self._fit_sidebar)
        return super().eventFilter(watched, event)

    # Same order as mobile: app-wide settings, Features, Connections, About,
    # then Reset. Rows without a heading sit at the sidebar's top level.
    GROUPS = (
        ('General', (('commonutils', 'Appearance'), ('workspaces', 'Workspaces & menus'),
                     ('browser', 'File browser'), ('indexing', 'File indexing'), ('paging', 'Page turning'),
                     ('privacy', 'Privacy & Security'), ('updates', 'Updates'), ('configuration', 'Advanced'))),
        ('Features', ()),
        (None, (('connections', 'Connections', ('rclone', 'notebooks')),)),
        (None, (('licenses', 'About'),)),
        (None, (('reset', 'Reset'),)),
    )

    def _structure(self, states):
        """Group headings and their (key, title) rows; Connections follows its features."""
        enabled = {state.name for state in states if state.enabled}
        groups = []
        for heading, rows in self.GROUPS:
            if heading == 'Features':
                rows = tuple((f'feature:{state.name}', state.label) for state in states)
            else:
                rows = tuple(row[:2] for row in rows if len(row) < 3 or enabled & set(row[2]))
            if rows:
                groups.append((heading, rows))
        return groups

    def _feature_checked(self, state):
        return feature_checked(state, self.scope_selector.currentData())

    def _decorate_feature(self, item, state):
        item.setText(0, state.label)
        item.setToolTip(0, getattr(state, 'error', '') or getattr(state, 'description', '')
                        if state.available else
                        (getattr(state, 'error', '') or 'Required feature packages are missing.'))
        flags = item.flags() | qt.Qt.ItemFlag.ItemIsUserCheckable
        if not state.available:
            flags &= ~qt.Qt.ItemFlag.ItemIsUserCheckable
        item.setFlags(flags)
        item.setCheckState(0, qt.Qt.CheckState.Checked if self._feature_checked(state)
                           else qt.Qt.CheckState.Unchecked)
        item.setData(0, qt.Qt.ItemDataRole.AccessibleDescriptionRole,
                     'Enabled' if self._feature_checked(state) else 'Disabled')

    def refresh(self):
        states = sorted(registry.get_feature_states(), key=lambda state: state.label.casefold())
        self._feature_states = {state.name: state for state in states}
        groups = self._structure(states)
        keys = [key for _, rows in groups for key, _ in rows]
        with qt.QSignalBlocker(self.sidebar):
            if self._category_items and keys == list(self._category_items):
                # Runtime toggles change labels and checks, not the structure. Retain
                # the items so selection, expansion and sidebar scrolling stay put.
                for state in states:
                    self._decorate_feature(self._category_items[f'feature:{state.name}'], state)
                    if f'feature:{state.name}' in self.panels:
                        self.panels[f'feature:{state.name}'].refresh(state)
                self._filter()
                self._fit_sidebar()
                return
            scroll_position = self.sidebar.verticalScrollBar().value()
            current = self.sidebar.currentItem()
            selected = current.data(0, qt.Qt.ItemDataRole.UserRole) if current else 'commonutils'
            self.sidebar.clear()
            items = {}
            for heading_text, rows in groups:
                heading = None
                if heading_text:
                    heading = qt.QTreeWidgetItem([heading_text.upper()])
                    heading.setFlags(qt.Qt.ItemFlag.ItemIsEnabled)
                    font = heading.font(0)
                    font.setBold(True)
                    font.setPointSizeF(font.pointSizeF() * 0.85)
                    heading.setFont(0, font)
                    heading.setForeground(0, self.palette().brush(qt.QPalette.ColorRole.PlaceholderText))
                    heading.setData(0, qt.Qt.ItemDataRole.AccessibleTextRole, heading_text)
                    self.sidebar.addTopLevelItem(heading)
                for key, title in rows:
                    item = qt.QTreeWidgetItem([title])
                    item.setData(0, qt.Qt.ItemDataRole.UserRole, key)
                    if heading is not None:
                        heading.addChild(item)
                    else:
                        self.sidebar.addTopLevelItem(item)
                    if key == 'reset':
                        from desktop.settings.reset import destructive_color
                        item.setForeground(0, destructive_color(self.sidebar))
                    items[key] = item
                    if key.startswith('feature:'):
                        state = self._feature_states[key.removeprefix('feature:')]
                        self._decorate_feature(item, state)
                        if key in self.panels:
                            self.panels[key].refresh(state)
                if heading is not None:
                    heading.setExpanded(True)
            self.sidebar.setCurrentItem(items.get(selected) or items['commonutils'])
            self._category_items = items
            self._filter()
        self.sidebar.verticalScrollBar().setValue(scroll_position)
        self._fit_sidebar()
        if self.isVisible() or self.panels:
            self._selected(self.sidebar.currentItem(), None)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.panels:
            self._selected(self.sidebar.currentItem(), None)
            self.sidebar.scrollToTop()

    def _check_changed(self, item, column):
        key = item.data(0, qt.Qt.ItemDataRole.UserRole) or ''
        if not key.startswith('feature:'):
            return
        state = self._feature_states.get(key.removeprefix('feature:'))
        enabled = item.checkState(0) == qt.Qt.CheckState.Checked
        if state is None or enabled == self._feature_checked(state):
            return
        self.set_feature(state, enabled)

    def set_feature(self, state, enabled):
        """Turn a feature on or off from its sidebar checkbox or its page."""
        try:
            if self.scope_selector.currentData() == 'application':
                registry.set_feature_default(state.name, enabled)
            else:
                registry.set_feature_enabled(state.name, enabled)
        except Exception as error:
            self.reset_status.setText(f'Could not {"enable" if enabled else "disable"} {state.label}: {error}')
            self.reset_status.show()
            # Restore the checkbox after Qt finishes delivering this change.
            qt.QTimer.singleShot(0, self.refresh)
        else:
            self.reset_status.hide()
            if self.scope_selector.currentData() == 'application':
                qt.QTimer.singleShot(0, self.refresh)

    def _selected(self, item, previous):
        if item is None:
            return
        key = item.data(0, qt.Qt.ItemDataRole.UserRole)
        if key is None:
            return
        if key not in self.panels:
            if key == 'connections':
                from desktop.settings.connections import ConnectionsPanel
                panel = ConnectionsPanel(self)
            elif key == 'reset':
                from desktop.settings.reset import ResetPanel
                panel = ResetPanel(self)
            elif key == 'workspaces':
                panel = WorkspaceSettingsPanel(self, scope=self.scope_selector.currentData())
            elif key == 'browser':
                panel = InterfaceSettingsPanel(self, scope=self.scope_selector.currentData(),
                    title='File browser', sections=('FileBrowser', 'Storage'),
                    description='Use Preview in an open tab to change just that tab. '
                                'Storage map animations play when moving between folders.')
            elif key == 'paging':
                panel = InterfaceSettingsPanel(self, scope=self.scope_selector.currentData(),
                    title='Page turning', sections=('WheelNavigation',),
                    description='Choose how the mouse wheel or trackpad turns pages. '
                                'Higher sensitivity means less scrolling. The delay applies only to smooth scrolling.')
            elif key == 'indexing':
                panel = IndexSettingsPanel(self, scope=self.scope_selector.currentData())
            elif key == 'configuration':
                panel = AdvancedPanel(self, scope=self.scope_selector.currentData())
            elif key == 'updates':
                panel = UpdatesPanel(self, scope=self.scope_selector.currentData())
            elif key == 'commonutils':
                panel = AppearanceSettingsPanel(self, layered=True, scope=self.scope_selector.currentData())
            elif key == 'privacy':
                from desktop.settings.privacy_security import PrivacyPanel
                panel = PrivacyPanel(self, scope=self.scope_selector.currentData())
            elif key == 'licenses':
                from desktop.settings.licenses import LicensesPanel
                panel = LicensesPanel(self)
            else:
                state = next(state for state in registry.get_feature_states() if key == f'feature:{state.name}')
                panel = FeatureSettingsPanel(state, self, scope=self.scope_selector.currentData(),
                                             toggle=self.set_feature)
            self.panels[key] = panel
            self.stack.addWidget(panel)
        panel = self.panels[key]
        if key == 'privacy':
            panel.reload()
        elif key == 'connections':
            panel.refresh()
        self.stack.setCurrentWidget(panel)

    def can_close(self):
        return all(getattr(panel, 'can_close', lambda: True)() for panel in self.panels.values())
