"""Comic metadata editor for mobile: categories, mixed values, per-field undo and a review before saving.

One editor serves a single comic and any batch (a selection or a folder). Fields
are grouped like Settings: a list of categories, each opening its fields, with an
"Edited" marker on every category that holds a change. A wide window shows the
categories beside their fields. Nothing is written until the person reviews the
changes and saves them.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from inspect import isawaitable
import textwrap

import toga
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, NONE, PACK, ROW

from commonUtils.ui.native.appearance import accessible_name
from commonUtils.ui.native.forms import borderless_field, disclosure
from commonUtils.ui.native.multi_pane import MultiPaneGeometry
from services.mobile_sizes import BUTTON_HEIGHT

from .. import field_groups as groups
from ..catalog_values import split_values
from ..edit_state import MetadataEditState

SUGGESTION_LIMIT = 5
MIXED_NOTE = 'Different in each comic'
KEEP_EACH = 'Mixed (keep existing values)'
NOT_SET = 'Not set'
SMALL_HEIGHT = 36
CATEGORY_ICONS = {'Title & series': 'books', 'Credits': 'group', 'Publication': 'archive',
                  'Story': 'view', 'Genre & rating': 'favourite', 'Notes': 'compose'}


def _show(widget, visible):
    wanted = PACK if visible else NONE
    if widget.style.display != wanted:
        widget.style.display = wanted


def _detach(widget):
    if widget is not None and widget.parent is not None:
        widget.parent.remove(widget)


def _short(text, limit=120):
    text = ' '.join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def _matches(suggestions, typed, exclude=()):
    typed = typed.strip().casefold()
    if not typed:
        return []
    excluded = {value.casefold() for value in exclude}
    starts = [value for value in suggestions if value.casefold().startswith(typed) and value.casefold() not in excluded]
    within = [value for value in suggestions if typed in value.casefold() and not value.casefold().startswith(typed)
              and value.casefold() not in excluded]
    return [value for value in (*starts, *within) if value.casefold() != typed][:SUGGESTION_LIMIT]


class _SuggestionList:
    """Up to five matching suggestions under a field; choosing one is an explicit edit."""
    def __init__(self, suggestions, choose):
        self.suggestions, self.choose = list(suggestions), choose
        self.box = toga.Box(style=Pack(direction=COLUMN, margin_top=4))
        _show(self.box, False)

    def update(self, typed, exclude=()):
        for child in list(self.box.children):
            self.box.remove(child)
        found = _matches(self.suggestions, typed, exclude)
        for value in found:
            self.box.add(toga.Button(value, on_press=lambda *args, value=value, **kw: self.choose(value),
                                     style=Pack(height=SMALL_HEIGHT)))
        _show(self.box, bool(found))


class _TextControl:
    def __init__(self, row, value, *, multiline, suggestions=()):
        self.row = row
        placeholder = MIXED_NOTE if row.entry.mixed else ''
        if multiline:
            self.input = toga.MultilineTextInput(value=value, placeholder=placeholder, on_change=self.typed,
                                                 style=Pack(height=120))
        else:
            self.input = toga.TextInput(value=value, placeholder=placeholder, on_change=self.typed,
                                        style=Pack(height=BUTTON_HEIGHT))
        borderless_field(self.input)
        accessible_name(self.input, groups.label(row.name))
        self.list = _SuggestionList(suggestions, self.chosen) if suggestions else None
        self.box = toga.Box(children=[self.input, *([self.list.box] if self.list else [])],
                            style=Pack(direction=COLUMN))

    def typed(self, widget, **kwargs):
        if self.row.editor.syncing:
            return
        if self.list is not None:
            self.list.update(widget.value)
        self.row.edited(widget.value)

    def chosen(self, value):
        self.input.value = value
        if self.list is not None:
            self.list.update('')
        self.row.edited(value)

    def get(self):
        return self.input.value

    def set(self, value):
        self.input.value = value
        if self.list is not None:
            self.list.update('')

    def enable(self, enabled):
        self.input.readonly = not enabled
        if self.list is not None:
            for button in self.list.box.children:
                button.enabled = enabled


class _ChoiceControl:
    def __init__(self, row, value):
        self.row = row
        field = row.name
        if field == 'LanguageISO':
            options = [(name, code) for name, code in groups.LANGUAGES]
        else:
            options = [(groups.CHOICE_LABELS.get(choice, choice), choice) for choice in groups.CHOICE_FIELDS[field]]
        options.insert(0, (NOT_SET, ''))
        if value and value not in [stored for _, stored in options]:
            options.append((value, value))
        if row.entry.mixed:
            options.insert(0, (KEEP_EACH, None))
        self.options = dict(options)
        self.select = toga.Selection(items=list(self.options), on_change=self.picked, style=Pack(height=BUTTON_HEIGHT))
        accessible_name(self.select, groups.label(field))
        self.set(value)
        self.box = self.select

    def picked(self, widget, **kwargs):
        if self.row.editor.syncing:
            return
        stored = self.options.get(widget.value)
        if stored is None:
            self.row.editor.undo(self.row.name)
        else:
            self.row.edited(stored)

    def get(self):
        return self.options.get(self.select.value) or ''

    def set(self, value):
        mixed_kept = self.row.entry.mixed and self.row.entry.pending is None
        display = KEEP_EACH if mixed_kept else next((name for name, stored in self.options.items() if stored == value),
                                                    NOT_SET)
        with self.row.editor.sync():
            self.select.value = display

    def enable(self, enabled):
        self.select.enabled = enabled


class _ListControl:
    """Names, tags and similar: one row per value, an entry to add more and matching suggestions."""
    def __init__(self, row, value, suggestions):
        self.row = row
        self.values = split_values(value)
        self.rows = toga.Box(style=Pack(direction=COLUMN))
        self.entry = toga.TextInput(placeholder='Add ' + groups.label(row.name).lower(), on_change=self.typed,
                                    on_confirm=self.add_typed, style=Pack(flex=1, height=BUTTON_HEIGHT))
        borderless_field(self.entry)
        self.add = row.editor.icon('add', 'Add ' + groups.label(row.name).lower(), self.add_typed, fallback='+')
        self.list = _SuggestionList(suggestions, self.add_value)
        self.note = toga.Label('Adding values replaces each comic’s current list.', style=Pack(margin_top=4, font_size=12))
        self.box = toga.Box(children=[self.rows, toga.Box(children=[self.entry, self.add],
                                                          style=Pack(direction=ROW, align_items=CENTER)),
                                      self.list.box], style=Pack(direction=COLUMN))
        self._draw()

    def _draw(self):
        for child in list(self.rows.children):
            self.rows.remove(child)
        for value in self.values:
            remove = self.row.editor.icon('close', f'Remove {value}',
                lambda *args, value=value, **kw: self.remove(value), fallback='×')
            self.rows.add(toga.Box(children=[toga.Label(value, style=Pack(flex=1)), remove],
                                   style=Pack(direction=ROW, align_items=CENTER, margin_bottom=4)))

    def typed(self, widget, **kwargs):
        if not self.row.editor.syncing:
            self.list.update(widget.value, exclude=self.values)

    def add_typed(self, widget=None, **kwargs):
        added = split_values(self.entry.value)
        if added:
            self.add_value(*added)

    def add_value(self, *values):
        self.values = list(dict.fromkeys([*self.values, *values]))
        with self.row.editor.sync():
            self.entry.value = ''
        self.list.update('')
        self._draw()
        self.row.edited(self.get())

    def remove(self, value):
        self.values = [item for item in self.values if item != value]
        self._draw()
        self.row.edited(self.get())

    def get(self):
        return ', '.join(self.values)

    def set(self, value):
        self.values = split_values(value)
        with self.row.editor.sync():
            self.entry.value = ''
        self.list.update('')
        self._draw()

    def enable(self, enabled):
        self.entry.readonly = not enabled
        self.add.enabled = enabled
        for row in self.rows.children:
            row.children[-1].enabled = enabled


class _FieldRow:
    def __init__(self, editor, name):
        self.editor, self.name = editor, name
        self.entry = editor.state.fields[name]
        value = self.entry.baseline
        suggestions = editor.choices.get(name, ())
        kind = groups.kind(name)
        if kind == 'list':
            self.control = _ListControl(self, value, suggestions)
        elif kind in ('choice', 'language'):
            self.control = _ChoiceControl(self, value)
        else:
            if name == 'Format':
                suggestions = list(dict.fromkeys([*groups.FORMATS, *suggestions]))
            self.control = _TextControl(self, value, multiline=kind == 'multiline',
                                        suggestions=suggestions if kind == 'value' else ())
        self.label = toga.Label(groups.label(name), style=Pack(flex=1, font_weight='bold', font_size=15))
        self.marker = toga.Label('', style=Pack(margin_left=6, font_size=12))
        self.clear = editor.icon('close', f'Clear {groups.label(name)} in all comics',
                                 lambda *args, **kw: editor.clear(name), fallback='×')
        self.undo = editor.icon('reset', f'Revert {groups.label(name)}',
                                lambda *args, **kw: editor.undo(name), fallback='↶')
        self.actions = toga.Box(style=Pack(direction=ROW, align_items=CENTER))
        header = toga.Box(children=[self.label, self.marker, self.actions],
                          style=Pack(direction=ROW, align_items=CENTER, height=BUTTON_HEIGHT))
        header.style.margin_left = 8
        self.control.box.style.update(margin_left=8, margin_right=8, margin_bottom=8)
        self.box = toga.Box(children=[header, self.control.box], style=Pack(direction=COLUMN, margin_bottom=10))
        if editor.presentation is not None:
            editor.presentation.surface(self.box, radius=8, background='surface', eink_outlined=False)
        self.refresh()

    def edited(self, value):
        self.entry.edit(value)
        self.editor.field_changed(self.name)

    def refresh(self):
        entry = self.entry
        cleared = entry.changed and entry.pending == ''
        self.label.text = groups.label(self.name) + (' *' if entry.changed else '')
        self.marker.text = ('Will clear' if cleared else 'Edited') if entry.changed else ('Mixed' if entry.mixed else '')
        if isinstance(self.control, _ListControl):
            note = self.control.note
            if entry.mixed and not entry.changed and note.parent is None:
                self.control.box.add(note)
            elif entry.changed:
                _detach(note)
        # A mixed value has no single string to delete, so it needs a clear action.
        buttons = ([self.clear] if entry.mixed and not cleared else []) + ([self.undo] if entry.changed else [])
        if list(self.actions.children) != buttons:
            for button in list(self.actions.children):
                self.actions.remove(button)
            self.actions.add(*buttons)


class FieldAccess:
    """One field's value as the editor shows it. Assigning edits it, as typing would."""
    def __init__(self, editor, name):
        self.editor, self.name = editor, name

    @property
    def value(self):
        entry = self.editor.state.fields[self.name]
        return entry.pending if entry.pending is not None else entry.baseline

    @value.setter
    def value(self, value):
        self.editor.set_value(self.name, value)

    @property
    def readonly(self):
        return self.editor.busy

    @readonly.setter
    def readonly(self, value):
        self.editor.enable(not value)


class MetadataEditor:
    """Edits ComicInfo snapshots; ``save(changes)`` writes them and returns a message for the person.

    ``reload()`` (optional) returns fresh snapshots after a save, so the editor shows what was written.
    """
    def __init__(self, snapshots, *, save, back, choices=None, cancel=None, reload=None,
                 destination='', presentation=None, confirm_discard=None, title=None, storage_status='',
                 storage_kinds=(), toolbar_changed=None, width=640, height=800):
        self.save, self.back, self.cancel, self.reload = save, back, cancel, reload
        self.presentation, self.destination = presentation, destination
        self.confirm_discard = confirm_discard
        self.toolbar_changed = toolbar_changed
        self.title = title or ('Edit comic metadata' if len(snapshots) == 1 else f'Edit {len(snapshots)} comics')
        self.state = MetadataEditState()
        self.fields, self.baseline = {}, {}
        self.busy = self.disposed = self.syncing = self.leaving = False
        self.choices = groups.merged_suggestions(choices, snapshots)
        self.page = None
        self.review_category = None
        self.wide = None
        self.width, self.height = width, height
        self.status = toga.Label('', style=Pack(margin_left=16, margin_right=16, font_size=13))
        self.heading = toga.Label('Categories', style=Pack(flex=1, font_weight='bold', font_size=18))
        self.review_button = self.icon('view', 'Review changes', self.commit, fallback='Review')
        if self.presentation is None:
            self.review_button.style.width = 84
        self.action_mode = None
        self.back_button = self.icon('back', 'Back', self.leave, fallback='‹')
        self.toolbar = toga.Box(style=Pack(direction=ROW, align_items=CENTER,
                                          margin_left=12, margin_right=12, gap=8))
        self.header = toga.Box(style=Pack(direction=COLUMN))
        self.body = toga.Box(style=Pack(direction=ROW, flex=1))
        self.view = toga.Box(children=[self.header, self.body], style=Pack(direction=COLUMN, flex=1))
        self.view.metadata_editor = self
        self.view._panel_back = self.leave
        self.apple = type(self.view._impl).__module__.startswith('toga_iOS.')
        if self.apple:
            self.view._ios_toolbar_document_title = True
            self.view._ios_toolbar_title = self.title
            self.view._document_storage_status = storage_status
            self.view._document_storage_kinds = storage_kinds
            self.view._ios_toolbar_leading = [self.back_button]
            self.view._ios_toolbar_buttons = lambda: [self.review_button] if self.action_mode else []
            self.view._ios_toolbar_replaces_back = True
        else:
            self.toolbar.add(self.back_button, self.heading)
            self.header.add(self.toolbar)
        if self.presentation is not None:
            self.presentation.surface(self.view, radius=0, background='settings_background', eink_outlined=False)
        self.reset(snapshots)
        self.resize(width, height)

    def icon(self, icon, label, action, *, fallback):
        if self.presentation is not None:
            button = self.presentation.icon_button(icon, label, on_press=action)
            return self.presentation.surface(button, radius=8, background='transparent',
                                             foreground='accent', eink_outlined=False)
        button = toga.Button(fallback, on_press=action, style=Pack(width=BUTTON_HEIGHT, height=BUTTON_HEIGHT))
        accessible_name(button, label)
        return button

    # --- State ----------------------------------------------------------------------------------------------------

    def reset(self, snapshots):
        if not snapshots:
            raise ValueError('Select at least one comic.')
        self.count = len(snapshots)
        self.state.reset(snapshots, snapshots[0].keys())
        self.groups = groups.categories(self.state.fields)
        self.rows, self.pages, self.category_rows = {}, {}, {}
        # Updated in place: hosts keep these mappings to check for unsaved edits.
        self.fields.clear()
        self.fields.update({name: FieldAccess(self, name) for name in self.state.fields})
        self.baseline.clear()
        self.baseline.update({name: entry.baseline for name, entry in self.state.fields.items()})
        self.menu = self._menu()
        if self.page not in (*dict(self.groups), None):
            self.page = None
        self._refresh_status()

    def sync(self):
        editor = self

        class Syncing:
            def __enter__(self):
                self.previous, editor.syncing = editor.syncing, True

            def __exit__(self, *exc):
                editor.syncing = self.previous
        return Syncing()

    def changes(self):
        return self.state.changes()

    def set_value(self, name, value):
        row = self._row(name)
        with self.sync():
            row.control.set(value)
        row.edited(value)

    def undo(self, name):
        self.state.revert(name)
        row = self._row(name)
        with self.sync():
            row.control.set(row.entry.baseline)
        self.field_changed(name)

    def clear(self, name):
        row = self._row(name)
        row.entry.edit('')
        with self.sync():
            row.control.set('')
        self.field_changed(name)

    def field_changed(self, name):
        if name in self.rows:
            self.rows[name].refresh()
        self._refresh_markers()
        self._refresh_status()
        if self.page == 'review':
            self._show_review()

    # --- Layout ---------------------------------------------------------------------------------------------------

    def resize(self, width, height, fold=None):
        self.width, self.height, self.fold = width, height, fold
        geometry = MultiPaneGeometry.measure(width, height, fold, sidebar_fraction=.28, sidebar_range=(216, 288))
        self.detail_width = geometry.detail_width
        wide = geometry.wide and not geometry.stacked
        if wide != self.wide:
            self.wide = wide
            self._mount()
        if wide:
            self.sidebar.style.update(width=geometry.sidebar_width, margin_right=geometry.gap_x)

    def _mount(self):
        for child in list(self.body.children):
            self.body.remove(child)
        for scroll in (getattr(self, 'sidebar', None), getattr(self, 'detail', None)):
            if scroll is not None:
                scroll.content = None
        self.detail = toga.ScrollContainer(horizontal=False, style=Pack(flex=1))
        if self.wide:
            self.sidebar = toga.ScrollContainer(horizontal=False, content=self.menu)
            self.body.add(self.sidebar, self.detail)
        else:
            self.sidebar = None
            self.body.add(self.detail)
        self._show(self.page)

    def _menu(self):
        from commonUtils.ui.native.presentation import list_button
        rows = []
        for title, fields in self.groups:
            button = list_button(toga.Button(title, on_press=lambda *args, title=title, **kw: self.open(title),
                                              style=Pack(flex=1, height=52, font_size=15)))
            if self.presentation is not None:
                self.presentation.leading_icons(button, [(CATEGORY_ICONS.get(title, 'contents'), '')])
                self.presentation.surface(button, background='transparent', foreground='text', eink_outlined=False)
                disclosure(button, apple_color=self.presentation.apple_color)
            marker = toga.Label('', style=Pack(margin_right=8, text_align='right', font_size=12))
            self.category_rows[title] = (button, marker)
            row = button._category_row = toga.Box(children=[button], style=Pack(direction=ROW, align_items=CENTER))
            if self.presentation is not None:
                self.presentation.surface(row, radius=8, background='surface', eink_outlined=False)
            rows.append(row)
        self._refresh_markers()
        return toga.Box(children=rows, style=Pack(direction=COLUMN, margin=12, gap=2))

    def _refresh_markers(self):
        for title, fields in self.groups:
            if title not in self.category_rows:
                continue
            edited = sum(self.state.fields[name].changed for name in fields)
            mixed = any(self.state.fields[name].mixed for name in fields)
            button, marker = self.category_rows[title]
            marker.text = f'{edited} edited' if edited else 'Mixed' if mixed else ''
            if marker.text and marker.parent is None:
                button._category_row.add(marker)
            elif not marker.text:
                _detach(marker)
            accessible_name(button, f'{title}, {marker.text}' if marker.text else title)

    def _row(self, name):
        if name not in self.rows:
            self.rows[name] = _FieldRow(self, name)
        return self.rows[name]

    def _category_page(self, title):
        if title not in self.pages:
            rows = [self._row(name).box for name in dict(self.groups)[title]]
            self.pages[title] = toga.Box(children=rows, style=Pack(direction=COLUMN, margin=16))
        return self.pages[title]

    def open(self, title):
        if self.busy or self.disposed:
            return
        if self.page == 'review':
            self.review_category = title
            self._show_review()
            return
        self._show(title)

    def _show(self, page):
        if page is None and self.wide and self.groups:
            page = self.groups[0][0]
        self.page = page
        self.heading.text = 'Review changes' if page == 'review' else page or 'Categories'
        if self.apple:
            show_heading = page is not None and not self.wide
            if show_heading and self.toolbar.parent is None:
                self.toolbar.add(self.heading)
                self.header.insert(0, self.toolbar)
            elif not show_heading and self.toolbar.parent is not None:
                _detach(self.toolbar)
                _detach(self.heading)
        self._refresh_status()
        if page == 'review':
            self._show_review()
            return
        self._select_category(page)
        if page is None:
            content = self.menu if not self.wide else toga.Box()
        else:
            content = self._category_page(page)
        self._present(content)

    def _select_category(self, page, reviewing=None):
        if self.sidebar is not None:
            show_sidebar = reviewing is None or len(reviewing) > 1
            if show_sidebar and self.sidebar.parent is None:
                self.body.insert(0, self.sidebar)
            elif not show_sidebar:
                _detach(self.sidebar)
        rows = []
        for title, (button, _) in self.category_rows.items():
            if reviewing is not None and title not in reviewing:
                continue
            rows.append(button._category_row)
            selected = self.wide and title == page
            if self.presentation is not None:
                self.presentation.surface(button._category_row, radius=8,
                                          background='hover' if selected else 'surface',
                                          eink_outlined=False, eink_selected=selected)
            if self.apple:
                button._impl.native.accessibilityTraits = (1 | 4) if selected else 1
        if list(self.menu.children) != rows:
            for row in list(self.menu.children):
                self.menu.remove(row)
            self.menu.add(*rows)

    def _present(self, content):
        if self.detail.content is content:
            return
        self.detail.content = None
        _detach(content)
        self.detail.content = content
        self.detail.vertical_position = 0

    def _refresh_status(self, message=None):
        mode = ('save' if self.page == 'review' else 'view') if self.state.changes() else None
        self.review_button.enabled = mode is not None and not self.busy
        if mode != self.action_mode:
            self.action_mode = mode
            label = 'Save' if mode == 'save' else 'Review changes'
            if mode is not None and self.presentation is not None:
                self.presentation.apply_icon(self.review_button, mode, label, preserve_layout=True)
            elif mode is not None:
                self.review_button.text = 'Save' if mode == 'save' else 'Review'
                accessible_name(self.review_button, label)
            if self.apple:
                if self.toolbar_changed is not None and self.view.parent is not None:
                    self.toolbar_changed()
            elif mode is None:
                _detach(self.review_button)
            elif self.review_button.parent is None:
                self.toolbar.add(self.review_button)
        if message is not None:
            self.status.text = textwrap.fill(message, max(30, int(self.width // 8)))
        if self.status.text and self.status.parent is None:
            self.header.add(self.status)

    # --- Review and save ------------------------------------------------------------------------------------------

    def review(self, widget=None, **kwargs):
        if self.busy or self.disposed or not self.state.changes():
            return
        if self.page != 'review':
            self._return_page = self.review_category = self.page
        self._show('review')

    def _show_review(self):
        changes = self.state.changes()
        if not changes:
            self._show(getattr(self, '_return_page', None))
            return
        edited = {title: [name for name in fields if name in changes] for title, fields in self.groups}
        edited = {title: fields for title, fields in edited.items() if fields}
        if self.review_category not in edited:
            self.review_category = next(iter(edited))
        self._select_category(self.review_category, reviewing=edited)
        children = []
        if self.wide:
            title = f'Review · {self.review_category}' if self.apple else self.review_category
            children.append(toga.Label(title, style=Pack(font_size=18, font_weight='bold', margin_bottom=8)))
        target = 'this comic' if self.count == 1 else f'all {self.count} comics'
        notice = self.destination or f'These changes are written to {target}.'
        if self.wide and len(edited) > 1:
            notice += ' The checkmark saves all categories.'
        width = self.detail_width if self.wide and len(edited) > 1 else self.width
        children.append(toga.Label(textwrap.fill(notice, max(30, int((width - 32) // 10))),
                                   style=Pack(font_size=14, margin_bottom=12)))
        for title, fields in edited.items():
            if self.wide and title != self.review_category:
                continue
            if not self.wide:
                children.append(toga.Label(title, style=Pack(font_weight='bold', margin_bottom=6)))
            children.extend(self._review_card(name, changes[name]) for name in fields)
        if self.cancel is not None and self.busy:
            children.insert(0, toga.Button('Stop after current comic', on_press=self.cancel,
                                          style=Pack(height=BUTTON_HEIGHT)))
        self._present(toga.Box(children=children, style=Pack(direction=COLUMN, margin=16)))

    def _review_card(self, name, value):
        entry = self.state.fields[name]
        before = MIXED_NOTE.lower() if entry.mixed else (_short(entry.baseline) or 'empty')
        after = _short(value) or 'empty'
        undo = self.icon('reset', f'Revert {groups.label(name)}', lambda *args, **kw: self.undo(name), fallback='↶')
        undo.enabled = not self.busy
        previous = toga.Label('Before: ' + before, style=Pack(font_size=14, margin_left=10, margin_right=10))
        proposed = toga.Label('After: ' + after, style=Pack(font_size=14, margin_left=10, margin_right=10,
                                                         margin_top=4, margin_bottom=10))
        card = toga.Box(children=[
            toga.Box(children=[toga.Label(groups.label(name), style=Pack(flex=1, font_weight='bold')), undo],
                     style=Pack(direction=ROW, align_items=CENTER, margin_left=10, margin_right=4)),
            previous, proposed], style=Pack(direction=COLUMN, margin_bottom=8))
        if self.presentation is not None:
            self.presentation.surface(card, radius=8, background='surface', eink_outlined=False)
            self.presentation.surface(previous, radius=0, background='transparent', foreground='muted',
                                      eink_outlined=False)
        return card

    async def commit(self, widget=None, **kwargs):
        if self.page == 'review':
            await self.save_changes()
        else:
            self.review()

    def enable(self, enabled):
        for row in self.rows.values():
            row.control.enable(enabled)
            row.undo.enabled = row.clear.enabled = enabled
        for button, _ in self.category_rows.values():
            button.enabled = enabled
        self.back_button.enabled = enabled
        native_back = getattr(self.back_button, '_ios_action_item', None)
        if native_back is not None:
            native_back.enabled = enabled
        self.review_button.enabled = enabled and bool(self.state.changes())

    async def save_changes(self, widget=None, **kwargs):
        changes = self.state.changes()
        if self.busy or self.disposed or not changes:
            return
        self.busy = True
        self.enable(False)
        if self.page == 'review':
            self._show_review()
        saved = False
        try:
            message = await self.save(changes)
            saved = True
        except Exception as error:
            message = 'Save failed; edits retained: ' + str(error)[:300]
        finally:
            self.busy = False
        if self.disposed:
            return
        if saved:
            snapshots = self.reload() if self.reload is not None else self._applied_snapshots(changes)
            if snapshots:
                self.reset(snapshots)
                self.wide = None
                self.page = getattr(self, '_return_page', None)
                self.resize(self.width, self.height, self.fold)
        self.enable(True)
        self._refresh_status(message)
        if self.page == 'review':
            self._show(getattr(self, '_return_page', None) if saved else 'review')

    def _applied_snapshots(self, changes):
        """What every comic holds once ``changes`` are written, for hosts that cannot read it back."""
        return [{name: changes.get(name, entry.originals[index]) for name, entry in self.state.fields.items()}
                for index in range(self.count)]

    async def leave(self, widget=None, **kwargs):
        if self.busy or self.disposed or self.leaving:
            return
        if self.page == 'review':
            self._show(self._return_page)
            return
        if not self.wide and self.page is not None:
            self._show(None)
            return
        self.leaving = True
        try:
            if self.changes():
                if self.confirm_discard is None or not await self.confirm_discard():
                    return
                for name in self.changes():
                    self.undo(name)
            result = self.back(widget, **kwargs)
            if isawaitable(result):
                await result
        finally:
            self.leaving = False

    def dispose(self, message='Private batch closed. Reopen the folder to edit again.'):
        """Forget every value; a private batch leaves nothing readable behind."""
        self.disposed = True
        with self.sync():
            for row in self.rows.values():
                row.control.set('')
        self.rows.clear()
        self.pages.clear()
        self.fields.clear()
        self.baseline.clear()
        self.choices = {}
        self.state.fields.clear()
        self.status.text = ''
        self.title = 'Edit comic metadata'
        if self.apple:
            self.view._ios_toolbar_title = self.title
            self.view._document_storage_status = ''
            self.view._document_storage_kinds = ()
            self.action_mode = None
        for child in list(self.view.children):
            self.view.remove(child)
        self.view.add(toga.Label(message, style=Pack(margin=12)))


def metadata_editor(snapshots, *, app=None, key='editor', **kwargs):
    """Build an editor and return its view; ``view.metadata_editor`` is the editor.

    With ``app``, the editor follows the window: rotating, splitting or unfolding
    switches between the category list and the two-pane layout.
    """
    if app is not None:
        size = app.main_window.size
        kwargs.setdefault('width', size.width)
        kwargs.setdefault('height', size.height)
        kwargs.setdefault('presentation', getattr(app, 'presentation', None))
        kwargs.setdefault('toolbar_changed', getattr(getattr(app, 'adaptive', None), 'render', None))

        async def discard():
            from services.mobile_prompts import confirm
            return await confirm(app.main_window, 'Discard metadata edits?',
                                 'Your changes to comic metadata will be lost.', destructive_label='Discard',
                                 valid=lambda: not editor.disposed and getattr(app, 'active_host', True))

        kwargs.setdefault('confirm_discard', discard)
    editor = MetadataEditor(snapshots, **kwargs)
    editor.view.dispose_metadata = editor.dispose
    follow = getattr(app, 'follow_layout', None)
    if follow is not None:
        def reflow(editor, frame):
            if not editor.disposed:
                fold = editor.presentation.fold_division(editor.view) if editor.presentation is not None else None
                editor.resize(frame.width, app.main_window.size.height, fold)
        editor.subscription = follow(('comic-metadata', key), editor, reflow)
    return editor.view
