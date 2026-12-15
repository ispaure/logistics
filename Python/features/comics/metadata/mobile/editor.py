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

import textwrap

import toga
from toga.style import Pack
from toga.style.pack import CENTER, COLUMN, NONE, PACK, ROW

from commonUtils.ui.native.appearance import accessible_name
from commonUtils.ui.native.multi_pane import MultiPaneGeometry
from services.mobile_sizes import BUTTON_HEIGHT

from .. import field_groups as groups
from ..catalog_values import split_values
from ..edit_state import MetadataEditState

SUGGESTION_LIMIT = 5
MIXED_NOTE = 'Different in each comic'
KEEP_EACH = 'Keep each comic’s value'
NOT_SET = 'Not set'
SMALL_HEIGHT = 36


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
        self.add = toga.Button('Add', on_press=self.add_typed, style=Pack(height=BUTTON_HEIGHT, margin_left=8))
        self.list = _SuggestionList(suggestions, self.add_value)
        self.note = toga.Label('Adding values replaces them in every comic.', style=Pack(margin_top=4))
        _show(self.note, row.entry.mixed)
        self.box = toga.Box(children=[self.rows, toga.Box(children=[self.entry, self.add],
                                                          style=Pack(direction=ROW, align_items=CENTER)),
                                      self.list.box, self.note], style=Pack(direction=COLUMN))
        self._draw()

    def _draw(self):
        for child in list(self.rows.children):
            self.rows.remove(child)
        for value in self.values:
            remove = toga.Button('Remove', on_press=lambda *args, value=value, **kw: self.remove(value),
                                 style=Pack(height=SMALL_HEIGHT, margin_left=8))
            accessible_name(remove, f'Remove {value}')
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
        self.marker = toga.Label('', style=Pack(margin_left=8))
        self.clear = toga.Button('Clear in all', on_press=lambda *args, **kw: editor.clear(name),
                                 style=Pack(height=SMALL_HEIGHT, margin_left=8))
        self.undo = toga.Button('Undo', on_press=lambda *args, **kw: editor.undo(name),
                                style=Pack(height=SMALL_HEIGHT, margin_left=8))
        header = toga.Box(children=[toga.Label(groups.label(name), style=Pack(flex=1, font_weight='bold')),
                                    self.marker, self.clear, self.undo],
                          style=Pack(direction=ROW, align_items=CENTER, margin_bottom=4))
        self.box = toga.Box(children=[header, self.control.box], style=Pack(direction=COLUMN, margin_bottom=16))
        self.refresh()

    def edited(self, value):
        entry = self.entry
        if entry.mixed and value == '':
            # Emptying a mixed field keeps each comic's value; Clear in all clears them.
            entry.pending = None
        else:
            entry.edit(value)
        self.editor.field_changed(self.name)

    def refresh(self):
        entry = self.entry
        cleared = entry.changed and entry.pending == ''
        self.marker.text = ('Cleared' if cleared else 'Edited') if entry.changed else ('Mixed' if entry.mixed else '')
        _show(self.undo, entry.changed)
        _show(self.clear, entry.mixed and not cleared)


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
    def __init__(self, snapshots, *, save, back, choices=None, cancel=None, reload=None, back_label='Back',
                 destination='', actions=(), width=640, height=800):
        self.save, self.back, self.cancel, self.reload = save, back, cancel, reload
        self.back_label, self.destination = back_label, destination
        self.state = MetadataEditState()
        self.fields, self.baseline = {}, {}
        self.busy = self.disposed = self.syncing = False
        self.choices = groups.merged_suggestions(choices, snapshots)
        self.page = None
        self.wide = None
        self.width, self.height = width, height
        self.status = toga.Label('', style=Pack(margin_bottom=6))
        self.review_button = toga.Button('Review changes', on_press=self.review, style=Pack(flex=1, height=BUTTON_HEIGHT))
        self.back_button = toga.Button(back_label, on_press=self.leave, style=Pack(height=BUTTON_HEIGHT, margin_right=8))
        # Host decisions such as discarding the document stay below the editor's own buttons.
        self.actions = [toga.Button(title, on_press=handler, style=Pack(height=SMALL_HEIGHT, margin_top=6))
                        for title, handler in actions]
        bar = toga.Box(children=[self.status, toga.Box(children=[self.back_button, self.review_button],
                                                       style=Pack(direction=ROW)), *self.actions],
                       style=Pack(direction=COLUMN, margin=12))
        self.body = toga.Box(style=Pack(direction=ROW, flex=1))
        self.view = toga.Box(children=[self.body, bar], style=Pack(direction=COLUMN, flex=1))
        self.view.metadata_editor = self
        self.reset(snapshots)
        self.resize(width, height)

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
        row.entry.pending = ''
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
        self.width, self.height = width, height
        geometry = MultiPaneGeometry.measure(width, height, fold)
        wide = geometry.wide and not geometry.stacked
        self.sidebar_width = geometry.sidebar_width
        if wide != self.wide:
            self.wide = wide
            self._mount()
        elif wide:
            self.sidebar.style.width = self.sidebar_width

    def _mount(self):
        for child in list(self.body.children):
            self.body.remove(child)
        for scroll in (getattr(self, 'sidebar', None), getattr(self, 'detail', None)):
            if scroll is not None:
                scroll.content = None
        self.detail = toga.ScrollContainer(horizontal=False, style=Pack(flex=1))
        if self.wide:
            self.sidebar = toga.ScrollContainer(horizontal=False, content=self.menu,
                                                style=Pack(width=self.sidebar_width))
            self.body.add(self.sidebar, self.detail)
            if self.page is None:
                self.page = self.groups[0][0]
        else:
            self.sidebar = None
            self.body.add(self.detail)
        self._show(self.page)

    def _menu(self):
        from commonUtils.ui.native.presentation import list_button
        rows = []
        for title, fields in self.groups:
            button = list_button(toga.Button(title, on_press=lambda *args, title=title, **kw: self.open(title),
                                             style=Pack(flex=1, height=52)))
            marker = toga.Label('', style=Pack(width=64, margin_left=8, text_align='right'))
            self.category_rows[title] = (button, marker)
            rows.append(toga.Box(children=[button, marker], style=Pack(direction=ROW, align_items=CENTER)))
        self._refresh_markers()
        return toga.Box(children=rows, style=Pack(direction=COLUMN, margin=12))

    def _refresh_markers(self):
        for title, fields in self.groups:
            if title not in self.category_rows:
                continue
            edited = sum(self.state.fields[name].changed for name in fields)
            mixed = any(self.state.fields[name].mixed for name in fields)
            self.category_rows[title][1].text = ('Edited' if edited else ('Mixed' if mixed else ''))

    def _row(self, name):
        if name not in self.rows:
            self.rows[name] = _FieldRow(self, name)
        return self.rows[name]

    def _category_page(self, title):
        if title not in self.pages:
            children = []
            if not self.wide:
                children.append(toga.Button('All categories', on_press=lambda *args, **kw: self.open(None),
                                            style=Pack(height=SMALL_HEIGHT, margin_bottom=8)))
            children.append(toga.Label(title, style=Pack(font_weight='bold', font_size=17, margin_bottom=12)))
            children += [self._row(name).box for name in dict(self.groups)[title]]
            self.pages[title] = toga.Box(children=children, style=Pack(direction=COLUMN, margin=12))
        return self.pages[title]

    def open(self, title):
        if self.busy or self.disposed:
            return
        self._show(title if title is not None or not self.wide else self.groups[0][0])

    def _show(self, page):
        self.page = page
        if page == 'review':
            self._show_review()
            return
        if page is None:
            content = self.menu
        else:
            # A narrow page rebuilds with its own back button; its fields stay.
            if self.wide is not getattr(self, '_pages_wide', None):
                for built in self.pages.values():
                    for child in list(built.children):
                        built.remove(child)
                self.pages, self._pages_wide = {}, self.wide
            content = self._category_page(page)
        self._present(content)
        for title, (button, marker) in self.category_rows.items():
            button.enabled = not (self.wide and title == page) and not self.busy

    def _present(self, content):
        if self.detail.content is content:
            return
        self.detail.content = None
        _detach(content)
        self.detail.content = content

    def _refresh_status(self, message=None):
        changed = len(self.state.changes())
        self.review_button.text = f'Review changes ({changed})' if changed else 'Review changes'
        self.review_button.enabled = bool(changed) and not self.busy
        if message is not None:
            self.status.text = textwrap.fill(message, max(30, int(self.width // 8)))
        elif not self.status.text and self.count > 1:
            self.status.text = f'Editing {self.count} comics.'

    # --- Review and save ------------------------------------------------------------------------------------------

    def review(self, widget=None, **kwargs):
        if self.busy or self.disposed or not self.state.changes():
            return
        self._return_page = self.page if self.page != 'review' else getattr(self, '_return_page', None)
        self._show('review')

    def _show_review(self):
        changes = self.state.changes()
        if not changes:
            self._show(getattr(self, '_return_page', None))
            return
        where = {name: title for title, fields in self.groups for name in fields}
        children = [toga.Label('Review changes', style=Pack(font_weight='bold', font_size=17, margin_bottom=4))]
        target = 'this comic' if self.count == 1 else f'{self.count} comics'
        children.append(toga.Label(textwrap.fill(self.destination or f'These changes are written to {target}.',
                                                 max(30, int(self.width // 8))), style=Pack(margin_bottom=12)))
        for name, value in changes.items():
            entry = self.state.fields[name]
            before = MIXED_NOTE.lower() if entry.mixed else (_short(entry.baseline) or 'empty')
            after = _short(value) or 'empty'
            undo = toga.Button('Undo', on_press=lambda *args, name=name, **kw: self.undo(name),
                               style=Pack(height=SMALL_HEIGHT))
            children.append(toga.Box(children=[
                toga.Box(children=[toga.Label(f'{where.get(name, "Other")} · {groups.label(name)}',
                                              style=Pack(flex=1, font_weight='bold')), undo],
                         style=Pack(direction=ROW, align_items=CENTER)),
                toga.Label('Before: ' + before), toga.Label('After: ' + after)],
                style=Pack(direction=COLUMN, margin_bottom=12)))
        self.save_button = toga.Button('Save' if self.count == 1 else f'Save to {self.count} comics',
                                       on_press=self.save_changes, style=Pack(height=BUTTON_HEIGHT, margin_bottom=8))
        self.keep_button = toga.Button('Keep editing', on_press=lambda *args, **kw: self._show(self._return_page),
                                       style=Pack(height=BUTTON_HEIGHT, margin_bottom=8))
        children += [self.save_button, self.keep_button]
        if self.cancel is not None:
            self.stop_button = toga.Button('Stop after current comic', on_press=self.cancel,
                                           style=Pack(height=BUTTON_HEIGHT))
            _show(self.stop_button, self.busy)
            children.append(self.stop_button)
        self._present(toga.Box(children=children, style=Pack(direction=COLUMN, margin=12)))

    def enable(self, enabled):
        for row in self.rows.values():
            row.control.enable(enabled)
            row.undo.enabled = row.clear.enabled = enabled
        for button, _ in self.category_rows.values():
            button.enabled = enabled
        self.back_button.enabled = enabled
        self.review_button.enabled = enabled and bool(self.state.changes())

    async def save_changes(self, widget=None, **kwargs):
        changes = self.state.changes()
        if self.busy or self.disposed or not changes:
            return
        self.busy = True
        self.enable(False)
        if self.page == 'review':
            self.save_button.enabled = self.keep_button.enabled = False
            if self.cancel is not None:
                _show(self.stop_button, True)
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
                self.resize(self.width, self.height)
        self.enable(True)
        self._refresh_status(message)
        if self.page == 'review':
            self._show(getattr(self, '_return_page', None) if saved else 'review')

    def _applied_snapshots(self, changes):
        """What every comic holds once ``changes`` are written, for hosts that cannot read it back."""
        return [{name: changes.get(name, entry.originals[index]) for name, entry in self.state.fields.items()}
                for index in range(self.count)]

    def leave(self, widget=None, **kwargs):
        if self.busy:
            return None
        return self.back(widget, **kwargs)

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
    editor = MetadataEditor(snapshots, **kwargs)
    editor.view.dispose_metadata = editor.dispose
    follow = getattr(app, 'follow_layout', None)
    if follow is not None:
        def reflow(editor, frame):
            if not editor.disposed:
                editor.resize(frame.width, app.main_window.size.height)
        editor.subscription = follow(('comic-metadata', key), editor, reflow)
    return editor.view
