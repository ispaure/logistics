"""Application launch choices and chrome for sidebar-free workspaces."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass

from commonUtils.ui.appearance.typography import point_size, setting_size
from commonUtils.ui import pyside as qt
from commonUtils.ui.appearance import spacing
from commonUtils.ui.appearance.icons import set_painted_icon
from desktop.shell.sidebar import DestinationGlyph, DestinationIcon


@dataclass(frozen=True)
class _LaunchColumns:
    width: int
    choices_width: int
    saved_width: int
    split: bool
    document_columns: int
    tool_columns: int

    @classmethod
    def measure(cls, viewport_width, *, documents_only, has_saved_files, column_spacing, tool_spacing):
        margin, maximum = (16, 880) if documents_only else (36, 1200)
        width = max(240, min(maximum, viewport_width - 2 * margin))
        split = not documents_only and has_saved_files and width >= 720
        choices_width = (width - column_spacing) * 2 // 3 if split else width
        saved_width = width - column_spacing - choices_width if split else width
        document_columns = 1 + int(choices_width >= 640) + int(choices_width >= 960)
        tool_columns = 2 if choices_width >= 680 + tool_spacing else 1
        return cls(width, choices_width, saved_width, split, document_columns, tool_columns)


class LaunchCard(qt.QPushButton):
    """One keyboard-accessible choice with a title, description and glyph."""

    def __init__(self, title, detail, icon, parent=None):
        super().__init__(parent)
        self.setObjectName('launchCard')
        self.setAccessibleName(title)
        self.setAccessibleDescription(detail)
        self.setMinimumHeight(88)
        self.setCursor(qt.Qt.CursorShape.PointingHandCursor)
        layout = qt.QHBoxLayout(self)
        layout.setContentsMargins(*spacing.margins(20, spacing.SECTION))
        layout.setSpacing(14)
        glyph = DestinationGlyph()
        glyph.setFixedSize(28, 28)
        set_painted_icon(glyph, DestinationIcon, icon)
        layout.addWidget(glyph)
        text = qt.QVBoxLayout()
        text.setSpacing(spacing.TIGHT)
        heading = qt.QLabel(title)
        heading.setObjectName('launchTitle')
        heading.setWordWrap(True)
        description = qt.QLabel(detail)
        description.setObjectName('launchDetail')
        description.setWordWrap(True)
        text.addWidget(heading)
        text.addWidget(description)
        layout.addLayout(text, 1)
        for child in self.findChildren(qt.QWidget):
            child.setAttribute(qt.Qt.WidgetAttribute.WA_TransparentForMouseEvents)


class LandingPage(qt.QWidget):
    chooser_requested = qt.Signal()
    workspace_settings_requested = qt.Signal()
    launch_requested = qt.Signal(str)
    document_requested = qt.Signal(str, bool)
    saved_lists_changed = qt.Signal()

    def __init__(self, parent=None, *, documents_only=False):
        super().__init__(parent)
        self._documents_only = documents_only
        self._tool_columns = 1
        self._document_columns = 3
        self._tool_signature = None
        self._tool_cards = []
        self._document_cards = []
        self._preparing_layout = False
        self._layout_pending = True
        self._card_timer = qt.QTimer(self)
        self._card_timer.setSingleShot(True)
        self._card_timer.timeout.connect(self._settle_layout)
        self.setStyleSheet('''
            QPushButton#launchCard, QFrame#documentCard {
                background: palette(base); border: 1px solid palette(mid);
                border-radius: 10px;
            }
            QPushButton#launchCard:hover, QFrame#documentCard:hover { background: palette(midlight); border-color: palette(highlight); }
            QPushButton#launchCard:focus { border: 2px solid palette(highlight); }
            QPushButton#launchCard:pressed { background: palette(button); }
            QPushButton#launchCard:disabled { background: palette(window); }
            QLabel#launchTitle { font-weight: bold; }
            QLabel#launchDetail { color: palette(text); }
            QLabel#launchHint { color: palette(placeholder-text); }
            QLabel#sectionTitle { font-weight: bold; font-size: %s; }
            QPushButton#savedFile { text-align: left; padding: 4px 8px; }
            QPushButton#documentAction { min-height: 0px; padding: 2px 10px; }
        ''' % ('15px' if documents_only else f'{point_size(19.5)}pt'))
        outer = qt.QVBoxLayout(self)
        outer.setContentsMargins(*spacing.NO_MARGINS)
        # Reserve a stable gutter before the first layout. Native Windows
        # scrollbar admission otherwise changes wrapping after cards paint.
        scroll = self.scroll = qt.resizable_scroll_area(
            self, framed=False,
            horizontal_policy=qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
            vertical_policy=qt.Qt.ScrollBarPolicy.ScrollBarAlwaysOn,
        )
        outer.addWidget(scroll)
        canvas = qt.QWidget()
        scroll.setWidget(canvas)
        centered = qt.QVBoxLayout(canvas)
        centered.setContentsMargins(16 if documents_only else 36, 24 if documents_only else 36,
                                   16 if documents_only else 36, 32 if documents_only else 64)
        if documents_only:
            centered.addStretch()
        content = self.content = qt.QWidget()
        content.installEventFilter(self)
        content.setMinimumWidth(240)
        content.setMaximumWidth(1200 if not documents_only else 880)
        content.setSizePolicy(qt.QSizePolicy.Policy.Expanding, qt.QSizePolicy.Policy.Preferred)
        layout = qt.QVBoxLayout(content)
        layout.setContentsMargins(*spacing.NO_MARGINS)
        layout.setSpacing(spacing.SECTION)
        if documents_only:
            heading = qt.QLabel('New / Open Document')
            font = heading.font()
            font.setPointSizeF(point_size(19.5))
            font.setBold(True)
            heading.setFont(font)
            heading.setWordWrap(True)
            layout.addWidget(heading)
            introduction = qt.QLabel('Choose a format to create, read or edit.')
            introduction.setWordWrap(True)
            layout.addWidget(introduction)
        self.buttons = {}
        self.columns = qt.QGridLayout()
        self.columns.setContentsMargins(*spacing.NO_MARGINS)
        self.columns.setHorizontalSpacing(48)
        self.columns.setVerticalSpacing(24)
        layout.addLayout(self.columns)
        self.choices = qt.QWidget()
        choices_layout = qt.QVBoxLayout(self.choices)
        choices_layout.setContentsMargins(*spacing.NO_MARGINS)
        choices_layout.setSpacing(spacing.SECTION)
        self.columns.addWidget(self.choices, 0, 0)
        if not documents_only:
            features_heading = qt.QLabel('Features')
            features_heading.setObjectName('sectionTitle')
            header = qt.QHBoxLayout()
            header.addWidget(features_heading, 1)
            self.open_chooser = qt.QPushButton('New / Open Document')
            self.open_chooser.clicked.connect(self.chooser_requested)
            header.addWidget(self.open_chooser)
            choices_layout.addLayout(header)
            self.tool_grid = qt.QGridLayout()
            self.tool_grid.setSpacing(spacing.SECTION)
            choices_layout.addLayout(self.tool_grid)
            hint = qt.QLabel('<a href="workspaces">Show sidebar on launch</a>')
            hint.setToolTip('Settings → Workspaces & menus → Show sidebar on launch')
            hint.setTextInteractionFlags(qt.Qt.TextInteractionFlag.TextBrowserInteraction)
            hint.setFocusPolicy(qt.Qt.FocusPolicy.StrongFocus)
            hint.linkActivated.connect(lambda _key: self.workspace_settings_requested.emit())
            self.workspace_settings_link = hint
            choices_layout.addWidget(hint)
        self.document_section = qt.QWidget()
        self.document_grid = qt.QGridLayout(self.document_section)
        self.document_grid.setContentsMargins(*spacing.NO_MARGINS)
        self.document_grid.setSpacing(spacing.SECTION)
        title = qt.QLabel('Read & edit')
        title.setObjectName('sectionTitle')
        choices_layout.addWidget(title)
        choices_layout.addWidget(self.document_section)
        choices_layout.addStretch()
        self.editor_buttons = {}
        self.editor_new_buttons = {}
        self._launcher_signature = None
        from ..documents.catalog import INITIAL_SAVED_ROWS
        self._saved_limits = {False: INITIAL_SAVED_ROWS, True: INITIAL_SAVED_ROWS}
        self._saved_models = {}
        self._saved_buttons = {}
        self._catalog_subscriptions = []
        self.saved_lists_changed.connect(self.refresh_saved_lists)
        from ..documents.catalog import signals
        self._saved_timer = qt.QTimer(self)
        self._saved_timer.setSingleShot(True)
        self._saved_timer.timeout.connect(self.refresh_saved_lists)
        signals.lists_changed.connect(self._lists_changed)
        self.empty_saved_hint = qt.QLabel('Favourites and recent documents will appear here.')
        self.empty_saved_hint.setObjectName('launchHint')
        self.empty_saved_hint.setWordWrap(True)
        self.saved_files = qt.QWidget()
        self.saved_files.hide()
        saved_layout = qt.QVBoxLayout(self.saved_files)
        saved_layout.setContentsMargins(*spacing.NO_MARGINS)
        saved_layout.setSpacing(spacing.SECTION)
        self.favourites_layout = qt.QVBoxLayout()
        self.favourites_layout.setSpacing(spacing.GROUP)
        saved_layout.addLayout(self.favourites_layout)
        saved_layout.addSpacing(16 if not documents_only else 0)
        self.recent_layout = qt.QVBoxLayout()
        self.recent_layout.setSpacing(spacing.GROUP)
        saved_layout.addLayout(self.recent_layout)
        saved_layout.addStretch()
        self.columns.addWidget(self.saved_files, 1, 0)
        layout.addWidget(self.empty_saved_hint)
        centered.addWidget(content, 0, qt.Qt.AlignmentFlag.AlignHCenter)
        centered.addStretch()
        self.scroll.viewport().installEventFilter(self)
        self._fit_content()

    def eventFilter(self, watched, event):
        if self._preparing_layout:
            return super().eventFilter(watched, event)
        if watched is self.scroll.viewport() and event.type() == qt.QEvent.Type.Resize:
            self._fit_content()
        if isinstance(watched, qt.QLabel) and (event.type() == qt.QEvent.Type.FontChange
                or event.type() == qt.QEvent.Type.Resize and event.size().width() != event.oldSize().width()):
            # QLabel's height-for-width includes its minimum height. Discard the
            # previous measurement when the text metrics or available width change.
            watched.setMinimumHeight(0)
        if event.type() in (qt.QEvent.Type.FontChange, qt.QEvent.Type.LayoutRequest, qt.QEvent.Type.Resize):
            self._schedule_layout()
        return super().eventFilter(watched, event)

    def _schedule_layout(self):
        if self._preparing_layout:
            return
        self._layout_pending = True
        self._card_timer.start(0)
        self.update()

    def paintEvent(self, event):
        # Font and viewport changes can arrive after showEvent. Resolve dirty
        # geometry before Qt paints any of the child cards.
        if self._layout_pending:
            self._settle_layout()
        super().paintEvent(event)

    def showEvent(self, event):
        self.refresh_saved_lists()
        self._settle_layout()
        self._layout_pending = True
        super().showEvent(event)

    def _lists_changed(self):
        # Hidden pages always reload on show. Lock events bypass this delay.
        if self.isVisible():
            self._saved_timer.start(0)

    def _catalog_locked(self):
        self.saved_lists_changed.emit()

    def show_more(self, recent, *, collapse=False):
        from ..documents.catalog import INITIAL_SAVED_ROWS, SAVED_BATCH
        previous = self._saved_buttons[recent]
        self._saved_limits[recent] = INITIAL_SAVED_ROWS if collapse else len(self._saved_models[recent].items) + SAVED_BATCH
        self.refresh_saved_lists()
        buttons = self._saved_buttons[recent]
        if collapse:
            target = buttons.get(f'toggle:{recent}')
        else:
            # Continue from the first newly revealed file, ahead of its remove action.
            target = next((button for key, button in buttons.items()
                           if key not in previous and key.startswith(('recent:', 'favourite:'))), None)
        if target is not None:
            target.setFocus(qt.Qt.FocusReason.TabFocusReason)
            qt.QTimer.singleShot(0, target, lambda: self.scroll.ensureWidgetVisible(target) if target.hasFocus() else None)

    def refresh_saved_lists(self):
        self._saved_timer.stop()
        from ..documents.catalog import INITIAL_SAVED_ROWS, populate, saved_list, unlocked_ciphers
        from features.rclone.credentials import application_session as session
        for unsubscribe in self._catalog_subscriptions:
            unsubscribe()
        ciphers = unlocked_ciphers()
        self._catalog_subscriptions = [session.on_forget(cipher.provider.context, self._catalog_locked)
                                       for cipher in ciphers]
        bar = self.scroll.verticalScrollBar()
        position = bar.value()
        focus = self.focusWidget()
        key = focus.property('saved_key') if focus is not None else None
        changed = False
        for recent, layout in ((False, self.favourites_layout), (True, self.recent_layout)):
            model = saved_list(ciphers, recent=recent, limit=self._saved_limits[recent])
            if model.total <= INITIAL_SAVED_ROWS:
                self._saved_limits[recent] = INITIAL_SAVED_ROWS
            previous = self._saved_models.get(recent)
            if previous == model:
                continue
            buttons = populate(layout, self, model, recent=recent, previous=previous,
                               old_buttons=self._saved_buttons.get(recent, {}))
            self._saved_models[recent] = model
            self._saved_buttons[recent] = buttons
            changed = True
            if key in buttons:
                buttons[key].setFocus()
        if changed:
            has_saved = any(model.total for model in self._saved_models.values())
            self.saved_files.setVisible(has_saved)
            self.empty_saved_hint.setVisible(not has_saved)
            self._fit_content()
            # Batches and edits create new widgets after the existing Recent rows.
            # Restore visual keyboard order, including the remove and fold buttons.
            order = [button for group in self._saved_buttons.values() for button in group.values()]
            for previous, button in zip(order, order[1:]):
                qt.QWidget.setTabOrder(previous, button)
        bar.setValue(position)

    def _settle_layout(self):
        # Card heights and their parent grids must change in one pass: a height
        # update alone leaves the old row spacing visible until another event.
        self._preparing_layout = True
        try:
            widgets = (self, *self.findChildren(qt.QWidget))
            for widget in widgets:
                widget.ensurePolished()
            previous = None
            for _ in range(6):
                self._settle_layout_pass(widgets)
                state = self._layout_signature()
                if state == previous:
                    break
                previous = state
            self._card_timer.stop()
            self._layout_pending = False
        finally:
            self._preparing_layout = False

    def _settle_layout_pass(self, widgets):
        self.layout().activate()
        self.scroll.widget().layout().activate()
        self._fit_content()
        self.content.layout().activate()
        for card in self._tool_cards + self._document_cards:
            card.layout().activate()
        self._fit_card_heights()
        self.content.layout().invalidate()
        self.content.layout().activate()
        self.content.updateGeometry()
        self.scroll.widget().layout().invalidate()
        self.scroll.widget().layout().activate()
        # Drain only our layout requests while the reentrancy guard is
        # active. Otherwise this pass schedules another pass indefinitely.
        for widget in widgets:
            qt.QCoreApplication.sendPostedEvents(widget, qt.QEvent.Type.LayoutRequest)

    def _layout_signature(self):
        return (self.content.geometry().getRect(), self.scroll.viewport().size(),
                self._tool_columns, self._document_columns,
                tuple(card.geometry().getRect() for card in self._tool_cards + self._document_cards))

    def _watch_card(self, card):
        card.installEventFilter(self)
        for child in card.findChildren(qt.QWidget):
            child.installEventFilter(self)

    def _fit_card_heights(self):
        # A long description only affects cards sharing its row.
        for cards, columns in ((self._tool_cards, self._tool_columns), (self._document_cards, self._document_columns)):
            for start in range(0, len(cards), columns):
                row = cards[start:start + columns]
                height = max(88, max(self._layout_text_height(card.layout()) + 2 for card in row))
                for card in row:
                    if card.minimumHeight() != height or card.maximumHeight() != height:
                        card.setFixedHeight(height)

    @classmethod
    def _layout_text_height(cls, layout):
        heights = []
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item.layout() is not None:
                height = cls._layout_text_height(item.layout())
            elif item.widget() is not None:
                widget = item.widget()
                height = max(widget.minimumSizeHint().height(), widget.sizeHint().height())
                if isinstance(widget, qt.QLabel) and widget.wordWrap():
                    height = max(0, widget.heightForWidth(widget.width()))
                    if widget.minimumHeight() != height:
                        widget.setMinimumHeight(height)
            else:
                height = item.sizeHint().height()
            heights.append(height)
        margins = layout.contentsMargins()
        if isinstance(layout, qt.QVBoxLayout):
            content = sum(heights) + max(0, len(heights) - 1) * layout.spacing()
        else:
            content = max(heights, default=0)
        return margins.top() + content + margins.bottom()

    def _fit_content(self):
        tool_grid = getattr(self, 'tool_grid', None)
        columns = _LaunchColumns.measure(
            self.scroll.viewport().width(), documents_only=self._documents_only,
            has_saved_files=not self.saved_files.isHidden(),
            column_spacing=self.columns.horizontalSpacing(),
            tool_spacing=tool_grid.spacing() if tool_grid is not None else 0,
        )
        if self.content.minimumWidth() != columns.width or self.content.maximumWidth() != columns.width:
            self.content.setFixedWidth(columns.width)
        position = (0, 1) if columns.split else (1, 0)
        if self.columns.getItemPosition(self.columns.indexOf(self.saved_files))[:2] != position:
            self.columns.removeWidget(self.saved_files)
            self.columns.addWidget(self.saved_files, *position)
        # Saved filenames and large fonts must not steal width from the tools.
        self.choices.setFixedWidth(columns.choices_width)
        self.saved_files.setFixedWidth(columns.saved_width)
        self.columns.setColumnStretch(0, 2 if columns.split else 1)
        self.columns.setColumnStretch(1, int(columns.split))
        self._document_columns = columns.document_columns
        if tool_grid is not None:
            # Keep at least 340 pixels per feature card for wrapped descriptions.
            self._tool_columns = columns.tool_columns
            self._arrange_cards(tool_grid, self._tool_cards, self._tool_columns)
        self._arrange_cards(self.document_grid, self._document_cards, self._document_columns)
        self._schedule_layout()

    @staticmethod
    def _arrange_cards(grid, cards, columns):
        arrangement = (tuple(id(card) for card in cards), columns)
        if getattr(grid, '_launch_arrangement', None) == arrangement:
            return
        grid._launch_arrangement = arrangement
        for card in cards:
            grid.removeWidget(card)
        for index, card in enumerate(cards):
            grid.addWidget(card, index // columns, index % columns)
        for column in range(3):
            grid.setColumnStretch(column, int(column < columns))

    def set_tool_launchers(self, entries):
        """Logistics supplies enabled page cards; the view knows no feature IDs."""
        signature = tuple(entries)
        if signature == self._tool_signature:
            return
        self._tool_signature = signature
        for card in self._tool_cards:
            self.tool_grid.removeWidget(card)
            card.hide(); card.deleteLater()
        self._tool_cards = []
        self.buttons = {}
        for key, title, detail, icon in entries:
            button = LaunchCard(title, detail, icon)
            button.clicked.connect(lambda checked=False, key=key: self.launch_requested.emit(key))
            self.buttons[key] = button
            self._tool_cards.append(button)
            self._watch_card(button)
        self._fit_content()
        self._order_actions()

    def _order_actions(self):
        if self._documents_only:
            return
        order = [self.open_chooser, *self._tool_cards, self.workspace_settings_link]
        for key, button in self.editor_buttons.items():
            if key in self.editor_new_buttons:
                order.append(self.editor_new_buttons[key])
            order.append(button)
        for previous, button in zip(order, order[1:]):
            qt.QWidget.setTabOrder(previous, button)

    def set_document_launchers(self, launchers):
        signature = tuple((key, entry.name, entry.icon, bool(entry.new_document), entry.description)
                          for key, entry in launchers.items())
        if signature == self._launcher_signature:
            return
        self._launcher_signature = signature
        while self.document_grid.count():
            widget = self.document_grid.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        self.editor_buttons = {}
        self.editor_new_buttons = {}
        self._document_cards = []
        for index, (key, entry) in enumerate(launchers.items()):
            card = qt.QFrame()
            card.setObjectName('documentCard')
            card.setAttribute(qt.Qt.WidgetAttribute.WA_Hover)
            layout = qt.QHBoxLayout(card)
            layout.setContentsMargins(*spacing.margins(20, spacing.SECTION))
            layout.setSpacing(14)
            card.setMinimumHeight(88)
            heading = qt.QVBoxLayout()
            heading.setSpacing(spacing.TIGHT)
            glyph = DestinationGlyph()
            glyph.setFixedSize(28, 28)
            set_painted_icon(glyph, DestinationIcon, entry.icon or key)
            layout.addWidget(glyph)
            label = qt.QLabel(entry.name)
            label.setObjectName('launchTitle')
            label.setWordWrap(True)
            heading.addWidget(label)
            detail = qt.QLabel(entry.description or 'Open files with ' + entry.name + '.')
            detail.setWordWrap(True)
            heading.addWidget(detail)
            layout.addLayout(heading, 1)
            actions = qt.QVBoxLayout()
            actions.setSpacing(spacing.TIGHT)
            if entry.new_document:
                new = qt.QPushButton('New')
                new.setObjectName('documentAction')
                new.setCursor(qt.Qt.CursorShape.PointingHandCursor)
                new.setAccessibleName('New ' + entry.name)
                new.clicked.connect(lambda checked=False, key=key: self.document_requested.emit(key, True))
                actions.addWidget(new)
                self.editor_new_buttons[key] = new
            button = qt.QPushButton('Open…')
            button.setObjectName('documentAction')
            button.setCursor(qt.Qt.CursorShape.PointingHandCursor)
            button.setAccessibleName('Open ' + entry.name)
            button.clicked.connect(lambda checked=False, key=key: self.document_requested.emit(key, False))
            actions.addWidget(button)
            self.editor_buttons[key] = button
            layout.addLayout(actions)
            self._document_cards.append(card)
            self._watch_card(card)
        self._fit_content()
        self._order_actions()


class DocumentChooser(LandingPage):
    """The launch page's document cards, sized for a workspace tab."""
    def __init__(self, parent=None):
        super().__init__(parent, documents_only=True)



class LaunchSurface(qt.QWidget):
    """Reserve header clearance for settings and release controls."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from services.build_version import installed_build
        identity = installed_build()
        self.version_label = qt.QLabel(identity.label, self)
        self.version_label.setObjectName('buildVersion')
        self.version_label.setToolTip(identity.details)
        self.version_label.setAccessibleName('Installed Logistics version: ' + identity.label)
        self.version_label.setTextInteractionFlags(qt.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.version_label.setAlignment(qt.Qt.AlignmentFlag.AlignRight)
        palette = self.version_label.palette()
        grey = palette.color(qt.QPalette.ColorGroup.Disabled, qt.QPalette.ColorRole.Text)
        for group in (qt.QPalette.ColorGroup.Active, qt.QPalette.ColorGroup.Inactive):
            palette.setColor(group, qt.QPalette.ColorRole.WindowText, grey)
        self.version_label.setPalette(palette)
        self.version_label.setStyleSheet('QLabel#buildVersion { padding: 4px; }')
        self.update_button = qt.QPushButton('Update Logistics', self)
        self.update_button.setObjectName('updateLogistics')
        self.update_button.setAccessibleName('Update Logistics')
        self.update_button.setMinimumHeight(32)
        self.update_button.setStyleSheet('''
            QPushButton#updateLogistics {
                background: palette(highlight); color: palette(highlighted-text);
                border: 1px solid palette(highlight); border-radius: 6px;
                padding: 6px 14px; font-weight: bold;
            }
            QPushButton#updateLogistics:hover, QPushButton#updateLogistics:focus {
                border-color: palette(highlighted-text);
            }
        ''')
        self.update_button.hide()
        self.settings_button = qt.QToolButton(self)
        self.settings_button.setObjectName('floatingSettings')
        self.settings_button.setAccessibleName('Settings and launch navigation')
        self.settings_button.setToolTip('Settings and launch choices')
        self.settings_button.setToolButtonStyle(qt.Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.settings_button.setPopupMode(qt.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.settings_button.setIconSize(qt.QSize(20, 20))
        self.settings_button.setFixedSize(36, 36)
        self.settings_button.setAutoRaise(False)
        self.settings_button.setAutoFillBackground(True)
        self.settings_button.setStyleSheet('''
            QToolButton#floatingSettings {
                background: palette(window); border: 1px solid palette(mid);
                border-radius: 6px; padding: 0px;
            }
            QToolButton#floatingSettings:hover { background: palette(button); border-color: palette(highlight); }
            QToolButton#floatingSettings:focus { border: 2px solid palette(highlight); }
            QToolButton#floatingSettings::menu-indicator { image: none; width: 0px; }
        ''')
        set_painted_icon(self.settings_button, DestinationIcon, 'settings')

    def position_settings(self):
        button = self.settings_button
        update = self.update_button
        version = self.version_label
        on_landing = not version.isHidden()
        button.move(12, 12 if on_landing else max(12, self.height() - button.height() - 12))
        button.raise_()
        version.setMaximumWidth(max(0, self.width() - 24))
        version.adjustSize()
        version.move(max(12, self.width() - version.width() - 12), 12)
        version.raise_()
        update.adjustSize()
        update.move(max(12, self.width() - update.width() - 12),
                    12 + version.height() + 6 if version.isVisible() else 12)
        update.raise_()
        # Keep the scrollable launch page below the floating release controls.
        # Top-aligned section headings otherwise sit underneath an update offer.
        header_controls = (button, version, update) if on_landing else (version, update)
        header_clearance = max((control.geometry().bottom() + 13
                                for control in header_controls if not control.isHidden()), default=0)
        layout = self.layout()
        if layout is not None and layout.contentsMargins().top() != header_clearance:
            layout.setContentsMargins(0, header_clearance, 0, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.position_settings()
