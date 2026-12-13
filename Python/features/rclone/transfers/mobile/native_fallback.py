"""Native transfer progress and fallback controls for transfer review."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack, contextmanager
from datetime import datetime

import toga
from services.mobile_sizes import BUTTON_HEIGHT, ROW_GAP
from toga.style import Pack
from services.mobile_busy import busy_bar
from toga.style.pack import CENTER, COLUMN, ROW
from commonUtils.ui.native.appearance import accessible_name
from commonUtils.ui.native.forms import FittedLabel, disclosure, fit_section, fit_text


@contextmanager
def batch_layout(*widgets):
    """Keep native updates, but measure each affected Toga layout root once."""
    dirty = set()
    roots = dict.fromkeys(widget._root if widget._root is not None else widget for widget in widgets)
    with ExitStack() as restore:
        for root in roots:
            if 'refresh' in vars(root):
                restore.callback(setattr, root, 'refresh', root.refresh)
            else:
                restore.callback(delattr, root, 'refresh')
            root.refresh = lambda root=root: dirty.add(root)
        yield
    for root in roots:
        if root in dirty:
            root.refresh()


class NativeTransferFallback(toga.Box):
    def __init__(self, surface):
        super().__init__(style=Pack(direction=COLUMN, flex=1))
        self.surface = surface
        self.presentation = getattr(surface.host, 'presentation', None)
        self.android = type(self._impl).__module__.startswith('toga_android.')
        self.title = FittedLabel('Transfers', style=Pack(font_size=22, font_weight='bold'))
        self.status = self.label('', size=15, muted=True)
        self.amount = self.label('', size=36, bold=True)
        self.metrics = self.label('', size=14)
        self.paths = self.label('', size=13, muted=True)
        self.stages = toga.Box(style=Pack(direction=ROW, gap=ROW_GAP))
        self.stage_labels = [self.label(name, size=12, bold=True, muted=True) for name in
                             ('Scan', 'Transfer', 'Verify')]
        self.stages.add(*self.stage_labels)
        for label in self.stage_labels:
            label.style.flex = 1
        self.progress_stage = None
        self.fields = toga.Box(style=Pack(direction=COLUMN, gap=12, margin_top=6))
        self.fact_names = ()
        self.fact_cells = []
        self.file_heading = self.label('Copying now', size=17, bold=True)
        self.rows = toga.Box(style=Pack(direction=COLUMN, gap=9))
        self.file_group = toga.Box(children=[self.rows], style=Pack(direction=COLUMN, gap=12))
        self.buttons = toga.Box(style=Pack(direction=COLUMN, gap=ROW_GAP, margin=12))
        self.row_signature = self.button_signature = None
        self._rendered_layout = None
        self.file_cells = []
        self.active_cards = {}
        self.scope = self.remote = None
        self._fitted_width = None
        self._layout_subscription = None
        self.progress = busy_bar(max=100)
        self.summary = toga.Box(children=[self.title, self.status, self.metrics, self.paths],
                                style=Pack(direction=COLUMN, margin=16, gap=ROW_GAP))
        self.card = toga.Box(children=[self.summary], style=Pack(direction=COLUMN))
        if self.presentation:
            self.presentation.surface(self.card, radius=16, background='surface', eink_outlined=True)
            self.presentation.surface(self.amount, radius=0, background='transparent',
                                      foreground='accent', eink_outlined=False)
        self.review_page = self.label('', size=13, muted=True)
        self.review_navigation = toga.Box(style=Pack(direction=ROW, gap=ROW_GAP))
        self.finished_group = None
        self.finished_signature = None
        self.review_filters = None
        self.history_signature = None
        self.active_card = None
        self.history = toga.Box(style=Pack(direction=COLUMN, gap=ROW_GAP))
        self.body = toga.Box(children=[self.card, self.file_group],
                             style=Pack(direction=COLUMN, gap=12, margin=12))
        content = toga.Box(children=[self.body], style=Pack(direction=COLUMN, align_items=CENTER))
        self.add(toga.ScrollContainer(content=content, horizontal=False, style=Pack(flex=1)), self.buttons)
        if self.presentation is not None and hasattr(surface.host, 'adaptive'):
            self._layout_subscription = self.presentation.register_layout(
                ('transfer', surface.token), self, NativeTransferFallback.reflow_surface)
            self.reflow_surface()

    def label(self, text, *, size=14, bold=False, muted=False):
        label = FittedLabel(text, style=Pack(font_size=size, font_weight='bold' if bold else 'normal'))
        if self.presentation and muted:
            self.presentation.surface(label, radius=0, background='transparent',
                                      foreground='muted', eink_outlined=False)
        return label

    def button(self, title, action, enabled=True, **args):
        # Full approval remains bound to the displayed comparison. An early
        # start authorizes this review's transfer independently of its rows.
        revision = self.surface.revision
        async def press(widget=None, **kwargs):
            if self.surface is not None:
                current_revision = revision
                if action == 'early':
                    if control.parent is not self.buttons or not control.enabled or not self.surface.visible():
                        return
                    current_revision = self.surface.delivered_revision
                await self.surface.dispatch(action, dict(args, revision=str(current_revision)))
        control = toga.Button(title, enabled=enabled, on_press=press, style=Pack(height=BUTTON_HEIGHT))
        if self.presentation:
            if action in ('approve', 'resume-download', 'downloads', 'start-review', 'background', 'open-transfer'):
                self.presentation.action_button(control)
            else:
                foreground = 'destructive' if action in ('stop', 'discard-download') else 'muted'
                self.presentation.surface(control, radius=10, background='transparent',
                                          foreground=foreground, eink_outlined=True)
        return control

    def reflow_surface(self, frame=None):
        if self.surface is None or not self.surface.visible():
            return
        if type(self._impl).__module__.startswith('toga_iOS.'):
            # A route inside the native Workspaces columns is narrower than
            # the destination. The container also accounts for the side rail.
            container = self._impl.container
            if container is not None and container.width > 0:
                self.reflow(container.width)
                return
        host = self.surface.host
        destination = host.native_host.state.destination
        width = (frame.content_width(destination, margin=0) if frame else
                 host.adaptive.content_width(destination, margin=0))
        self.reflow(width)

    def reflow(self, width):
        self._fitted_width = width
        content_width = min(640, max(1, width - 32))
        self.body.style.width = content_width
        in_scroll = self.buttons.parent is self.body
        side_by_side = in_scroll and content_width >= 460
        self.buttons.style.direction = ROW if side_by_side else COLUMN
        buttons = self.buttons.children
        button_width = max(24, content_width - 24)
        if side_by_side and buttons:
            button_width = max(24, (button_width - 8 * (len(buttons) - 1)) // len(buttons))
        for button in buttons:
            button.style.flex = 1 if side_by_side else 0
            fit_text(button, button_width)
        inner = max(24, content_width - 32)
        for control in self.summary.children:
            if isinstance(control, toga.Label):
                fit_text(control, inner)
        for label in self.stage_labels:
            fit_text(label, max(24, (inner - 16) // 3))
        for row in self.fields.children:
            cell_width = inner if len(row.children) == 1 else max(24, (inner - 12) // 2)
            for cell in row.children:
                fit_section(cell, cell_width)
        fit_text(self.file_heading, content_width - self.file_heading.style.margin_left
                 - self.file_heading.style.margin_right)
        if self.android and self.active_cards:
            self.reflow_file_rows(content_width)
        else:
            fit_section(self.rows, content_width)
        fit_section(self.history, content_width, fit=fit_transfer_control)
        if self.active_card is not None:
            fit_section(self.active_card, content_width, fit=fit_transfer_control)
        if self.review_filters is not None:
            fit_text(self.review_page, content_width)

    def render(self, model):
        if self.android:
            # The scroll content is a separate layout root from its footer.
            with batch_layout(self, self.body):
                self._render(model)
        else:
            self._render(model)

    def _render(self, model):
        mode = model.get('mode')
        if mode != 'progress':
            self.show_copying_group(False)
        if mode == 'overview':
            self.render_overview(model)
            return
        if mode != 'progress':
            paths = 'Source: ' + model.get('source', '—') + '\nDestination: ' + model.get('destination', '—')
            if getattr(self.paths, '_settings_source_text', self.paths.text) != paths:
                self.paths.text = paths
        buttons = []
        presentation = model['presentation']
        if mode == 'progress':
            phase = model.get('phase', 'idle')
            title = presentation['phase_title']
            status = progress_status(model)
            if getattr(self.title, '_settings_source_text', self.title.text) != title:
                self.title.text = title
            if getattr(self.status, '_settings_source_text', self.status.text) != status:
                self.status.text = status
            show_card = phase != 'idle' or status != 'No transfer is running.'
            if show_card and self.card.parent is None:
                self.body.insert(0, self.card)
            elif not show_card and self.card.parent is self.body:
                self.body.remove(self.card)
            self.render_progress_summary(model, phase)
            active_files = model.get('active_files', ())
            playing = model.get('playing_files', {})
            rows = tuple((str(row.get('name', '')), row.get('size', 0) > 0, playing.get(row.get('name')))
                         for row in active_files)
            self.render_finished(model)
            if presentation['show_stop']:
                buttons.append(('Stop transfer', 'stop', presentation['stop_enabled'], {}))
            if presentation['show_native_continue']:
                buttons.append(('Continue browsing', 'background', True, {}))
            if buttons and self.buttons.parent is not self.body:
                if self.buttons.parent is self:
                    self.remove(self.buttons)
                self.body.insert(self.body.children.index(self.file_group), self.buttons)
            elif not buttons and self.buttons.parent is not None:
                self.buttons.parent.remove(self.buttons)
            if not model.get('detail'):
                self.render_history(model)
        elif mode == 'review':
            operation = model.get('operation', 'Transfer')
            title = f'Review {operation.lower()} changes'
            status = review_status(model)
            metrics = 'Destination replacements and deletions have no undo.'
            if presentation['skip_review']:
                metrics += ' Skipping the review can replace or delete additional files.'
            for label, value in ((self.title, title), (self.status, status), (self.metrics, metrics)):
                if getattr(label, '_settings_source_text', label.text) != value:
                    label.text = value
            if self.fields.parent is None:
                self.summary.insert(2, self.fields)
            self.render_fields(review_fields(model))
            self.render_review_navigation(model)
            rows = tuple(model.get('rows', ()))
            if presentation['show_native_approve']:
                buttons.append(('Start ' + operation.lower(), 'approve', presentation['approve'], {}))
            if presentation['skip_review']:
                buttons.append(('Skip preview and start', 'early', True, {}))
            buttons.append(('Cancel review', 'background', True, {}))
        else:
            self.title.text = model.get('workspace') or 'Transfers'
            self.status.text = 'Review additions, replacements and deletions before anything changes.'
            self.metrics.text = 'The current destination is shown above.'
            rows = ()
            if self.scope is None:
                self.rows.clear()
                remotes = model.get('remotes', ())
                specific = model.get('destination') != model.get('workspace', '') + ':'
                self.scope = toga.Switch('As a subfolder', value=specific)
                self.remote = toga.Selection(items=remotes)
                selected = model.get('destination', '').split(':', 1)[0]
                if specific and selected in remotes:
                    self.remote.value = selected
                async def scope_changed(widget=None, **kwargs):
                    if self.surface is not None:
                        await self.surface.dispatch('scope', dict(specific='1' if self.scope.value else '0', remote=self.remote.value or ''))
                self.scope.on_change = self.remote.on_change = scope_changed
                self.rows.add(self.scope, toga.Label('Remote destination'), self.remote)
            buttons.extend([('Review Push', 'start-review', True, {}),
                ('Transfer settings', 'settings', True, {}), ('Cancel', 'background', True, {})])
        if mode in ('progress', 'review') and rows != self.row_signature:
            self.row_signature = rows
            if mode == 'progress':
                if not self.active_cards:
                    self.rows.clear()
                self.show_copying_group(bool(rows))
                self.render_active_cards(rows)
            else:
                self.rows.clear()
                self.active_cards.clear()
                self.rows.add(*(self.history_card(self.label(name, size=14, bold=True),
                    self.label(kind.capitalize(), size=12, muted=True)) for kind, name in rows))
        if mode == 'progress':
            count = model.get('active', len(rows))
            files = 'file' if count == 1 else 'files'
            visible = f'{len(rows)} of ' if count > len(rows) else ''
            heading = f'Copying now · {visible}{count} {files}'
            if getattr(self.file_heading, '_settings_source_text', self.file_heading.text) != heading:
                self.file_heading.text = heading
            for row, (detail, bar) in zip(active_files, self.file_cells):
                done, total = row.get('bytes', 0), row.get('size', 0)
                caption = transfer_size(done) + (' of ' + transfer_size(total) if total > 0 else ' copied')
                if getattr(detail, '_settings_source_text', detail.text) != caption:
                    detail.text = caption
                if bar is not None:
                    progress = max(0, min(100, 100 * done / total))
                    if bar.value != progress:
                        bar.value = progress
        # Keep controls stable as progress or partial review results arrive.
        binds_revision = any(action in ('approve', 'start-review') for _, action, _, _ in buttons)
        signature = (buttons, self.surface.revision if binds_revision else None)
        if signature != self.button_signature:
            self.button_signature = signature
            self.buttons.clear()
            for title, action, enabled, args in buttons:
                self.buttons.add(self.button(title, action, enabled, **args))
        layout = (mode, self.row_signature, self.button_signature, self.fact_names,
                  tuple(self.summary.children), self.history_signature)
        if self._fitted_width is not None and (not self.android or self._rendered_layout != layout):
            self.reflow(self._fitted_width)
        self._rendered_layout = layout

    def show_copying_group(self, visible):
        if visible == (self.file_heading.parent is self.file_group):
            return
        if visible:
            self.file_group.insert(0, self.file_heading)
        else:
            self.file_group.remove(self.file_heading)
        if self.android:
            # Keep the native list background inside the frame's stroke and corners.
            inset = 6 if visible else 0
            self.rows.style.update(margin_left=inset, margin_right=inset, margin_bottom=8 if visible else 0)
            self.file_heading.style.update(margin_top=10, margin_left=12 + inset, margin_right=12 + inset)
            if self.presentation:
                self.presentation.surface(self.file_group, radius=16, background='transparent',
                                          eink_outlined=visible)

    def render_active_cards(self, rows):
        for key in self.active_cards.keys() - set(rows):
            card, _, _ = self.active_cards.pop(key)
            self.rows.remove(card)
        self.file_cells = []
        for index, key in enumerate(rows):
            if key not in self.active_cards:
                name, known, token = key
                detail = self.label('', size=13, muted=True)
                bar = busy_bar(max=100) if known else None
                controls = [self.label(name, size=14, bold=True), detail]
                if bar is not None:
                    accessible_name(bar, 'Progress for ' + name)
                    if self.android:
                        controls[1] = toga.Box(children=[detail, bar],
                            style=Pack(direction=ROW, align_items=CENTER, gap=10))
                        bar.style.flex = 1
                    else:
                        controls.append(bar)
                if token:
                    controls.append(self.button('Play', 'play-file', id=token))
                card = self.history_card(*controls)
                if self.android:
                    card.children[0].style.update(margin_top=6, margin_bottom=6)
                self.active_cards[key] = card, detail, bar
            card, detail, bar = self.active_cards[key]
            if index >= len(self.rows.children) or self.rows.children[index] is not card:
                if card.parent is self.rows:
                    self.rows.remove(card)
                self.rows.insert(index, card)
            self.file_cells.append((detail, bar))

    def render_finished(self, model):
        rows = tuple(model.get('finished_files', ()))
        page, count = model.get('finished_page', 0), model.get('finished_count', 0)
        query = model.get('finished_query', '')
        if not rows and not query:
            if self.finished_group is not None and self.finished_group.parent is self.body:
                self.body.remove(self.finished_group)
            self.finished_signature = None
            return
        if self.finished_group is None:
            # Setup and review should mount without building detached progress controls.
            self.finished_rows = toga.Box(style=Pack(direction=COLUMN, gap=6))
            self.finished_search = toga.TextInput(placeholder='Search finished files')

            async def search_finished(widget, **kwargs):
                if self.surface is not None:
                    await self.surface.dispatch('find-finished', dict(query=widget.value))

            self.finished_search.on_change = search_finished
            self.finished_group = toga.Box(children=[self.label('Finished copying', size=17, bold=True),
                self.finished_search, self.finished_rows], style=Pack(direction=COLUMN, gap=ROW_GAP))
        signature = rows, page, count, query
        if signature == self.finished_signature:
            return
        self.finished_signature = signature
        if self.finished_search.value != query:
            self.finished_search.value = query
        self.finished_rows.clear()
        for name, token in rows:
            controls = [self.label(name)]
            if token:
                controls.append(self.button('Play', 'play-file', id=token))
            self.finished_rows.add(self.history_card(*controls))
        from ..presentation import PAGE_SIZE
        if not rows:
            self.finished_rows.add(self.label('No matching files'))
        if page or count > PAGE_SIZE:
            self.finished_rows.add(self.button('Previous', 'finished-page', page > 0, direction='previous'),
                                   self.button('Next', 'finished-page', (page + 1) * PAGE_SIZE < count, direction='next'))
        if self.finished_group.parent is None:
            self.body.add(self.finished_group)

    def reflow_file_rows(self, width):
        width -= self.rows.style.margin_left + self.rows.style.margin_right
        for card, detail, bar in self.active_cards.values():
            content = card.children[0]
            available = max(24, width - content.style.margin_left - content.style.margin_right)
            fit_text(content.children[0], available)
            detail_width = available
            if bar is not None:
                line = detail.parent
                # Give the byte counts a shared column while reserving room for a readable bar.
                inline = available >= 176
                line.style.direction = ROW if inline else COLUMN
                bar.style.flex = 1 if inline else 0
                if inline:
                    line.style.align_items = CENTER
                    detail_width = min(228, available - line.style.gap - 64)
                else:
                    del line.style.align_items
                detail.style.width = detail_width
            fit_text(detail, detail_width)

    def render_review_navigation(self, model):
        if self.review_filters is None:
            labels = dict(All='all', Add='add', Replace='replace', Delete='delete', Cleanup='cleanup')
            kind = toga.Selection(items=list(labels), style=Pack(flex=1, height=BUTTON_HEIGHT))
            search = toga.TextInput(placeholder='Find a change', style=Pack(flex=2, height=BUTTON_HEIGHT))
            accessible_name(kind, 'Change type')
            accessible_name(search, 'Find a change')

            async def filter_rows(widget=None, **kwargs):
                if self.surface is not None:
                    await self.surface.dispatch('filter', dict(kind=labels[kind.value], query=search.value))

            kind.on_change = search.on_change = filter_rows
            self.review_filters = toga.Box(children=[kind, search], style=Pack(direction=ROW, gap=ROW_GAP))
            self.body.insert(1, self.review_filters)
            self.body.insert(2, self.review_page)
            self.body.add(self.review_navigation)
            self.review_previous = self.button('Previous', 'previous')
            self.review_next = self.button('Next', 'next')
            self.review_previous.style.flex = self.review_next.style.flex = 1
            self.review_navigation.add(self.review_previous, self.review_next)
        page, size, total = model.get('page', 0), model.get('page_size', 30), model.get('total', 0)
        caption = review_page_caption(model)
        if getattr(self.review_page, '_settings_source_text', self.review_page.text) != caption:
            self.review_page.text = caption
        self.review_previous.enabled = page > 0
        self.review_next.enabled = (page + 1) * size < total
        self.review_navigation.style.display = 'pack' if total > size else 'none'

    def render_progress_summary(self, model, phase):
        percentage = model.get('percentage')
        amount = f'{percentage:.0f}%' if percentage is not None else ''
        if self.amount.text != amount:
            self.amount.text = amount
        stage = {'scan': 0, 'transfer': 1, 'verify': 2, 'complete': 3}.get(phase)
        if self.progress_stage != stage:
            self.progress_stage = stage
            for index, (label, name) in enumerate(zip(self.stage_labels, ('Scan', 'Transfer', 'Verify'))):
                current = index == stage
                completed = stage is not None and index < stage
                marker = '✓ ' if completed else ''
                if self.android and not completed:
                    marker = '● ' if current else '○ '
                label.text = marker + name
                if self.android:
                    label.style.font_weight = 'bold' if current else 'normal'
                    state = 'in progress' if current else 'complete' if completed else 'pending'
                    accessible_name(label, f'{name}, {state}')
                if self.presentation:
                    self.presentation.surface(label, radius=0, background='transparent',
                                              foreground='accent' if current else 'muted',
                                              eink_outlined=False)
        show_bar = bool(model.get('busy')) or phase == 'complete'
        controls = [self.title, self.status]
        if stage is not None:
            controls.insert(0, self.stages)
        if percentage is not None and phase != 'idle':
            controls.append(self.amount)
        if show_bar:
            controls.append(self.progress)
        if phase != 'idle':
            controls.append(self.fields)
        if list(self.summary.children) != controls:
            # Keep shared controls attached across frequent progress updates.
            for control in tuple(self.summary.children):
                if control not in controls:
                    self.summary.remove(control)
            for index, control in enumerate(controls):
                if control.parent is None:
                    self.summary.insert(index, control)
        if show_bar:
            maximum = 100 if percentage is not None else None
            if self.progress.max != maximum:
                self.progress.stop()
                self.progress.max = maximum
                if maximum is None:
                    self.progress.start()
            if percentage is not None and self.progress.value != percentage:
                self.progress.value = percentage
        else:
            self.progress.stop()
        self.render_fields(progress_fields(model) if phase != 'idle' else ())

    def render_fields(self, rows):
        names = tuple(tuple(name for name, _ in fields) for fields in rows)
        if names != self.fact_names:
            self.fields.clear()
            self.fact_cells = []
            for fields in names:
                row = toga.Box(style=Pack(direction=ROW, gap=12))
                for name in fields:
                    label = self.label(name, size=12, muted=True)
                    value = self.label('', size=15, bold=True)
                    row.add(toga.Box(children=[label, value], style=Pack(direction=COLUMN, gap=3, flex=1)))
                    self.fact_cells.append(value)
                self.fields.add(row)
            self.fact_names = names
        for value, (_, detail) in zip(self.fact_cells, (field for row in rows for field in row)):
            if getattr(value, '_settings_source_text', value.text) != detail:
                value.text = detail

    def render_overview(self, model):
        if self.card.parent is self.body:
            self.body.remove(self.card)
        if self.buttons.parent is self:
            self.remove(self.buttons)
        phase = model.get('phase', 'idle')
        show_card = model.get('busy') or phase in ('failed', 'conflict', 'cancelled')
        if show_card:
            title = {
                'scan': 'Preparing transfer', 'verify': 'Verifying transfer',
                'stopping': 'Stopping transfer', 'failed': 'Transfer stopped',
                'conflict': 'Files changed during sync', 'cancelled': 'Transfer cancelled',
            }.get(phase, {'Pull': 'Pulling', 'Push': 'Pushing', 'Download': 'Downloading'}.get(
                model.get('operation'), 'Transferring'))
            percentage = model.get('percentage')
            suffix = f' · {percentage:.0f}%' if percentage is not None else ''
            caption = title + suffix
            workspace = model.get('workspace')
            if workspace and workspace != '—':
                caption += ' · ' + workspace
            if self.active_card is None:
                control = self.button(caption, 'open-transfer')
                disclosure(control)
                control.style.height = 68
                self.active_card = self.history_card(control, self.progress)
                self.body.insert(0, self.active_card)
            else:
                control = self.active_card.children[0].children[0]
                if getattr(control, '_settings_source_text', control.text) != caption:
                    control.text = caption
            display = 'pack' if percentage is not None else 'none'
            if self.progress.style.display != display:
                self.progress.style.display = display
            if percentage is not None and self.progress.value != percentage:
                self.progress.value = percentage
        elif self.active_card is not None:
            self.remove_active_card()
        previous_history = self.history_signature
        self.render_history(model)
        if self._fitted_width is not None:
            width = max(24, min(640, self._fitted_width - 32))
            if self.active_card is not None:
                fit_section(self.active_card, width, fit=fit_transfer_control)
            if self.history_signature != previous_history:
                fit_section(self.history, width, fit=fit_transfer_control)
        if self.active_card is not None:
            accessible_name(control, caption + '. View transfer details')

    def remove_active_card(self):
        self.active_card.children[0].remove(self.progress)
        self.body.remove(self.active_card)
        self.active_card = None

    def render_history(self, model):
        downloads, completed = model.get('downloads'), model.get('history')
        history_error = model.get('history_error')
        signature = (bool(model.get('busy')), downloads, completed, model.get('downloads_notice'),
                     model.get('history_notice'), history_error)
        if self.history_signature == signature:
            return
        self.history_signature = signature
        if self.history.parent is None:
            self.body.add(self.history)
        self.history.clear()
        if model.get('busy') and model.get('mode') != 'overview':
            self.render_completed(completed, history_error, model)
            return
        self.history.add(self.label('Interrupted downloads', size=17, bold=True))
        if not downloads:
            self.history.add(self.label(model.get('downloads_notice', 'Loading interrupted downloads…'), muted=True))
        for job in downloads or ():
            title = self.label(job['name'], size=16, bold=True)
            progress = transfer_size(job['offset']) + ' of ' + transfer_size(job['size'])
            status = ('Folder · ' if job.get('folder') else '') + job['path'] + '\n' + progress
            status = self.label(status, size=13, muted=True)
            actions = dict(id=job['id'])
            idle = not model.get('busy')
            resume = self.button('Resume', 'resume-download', idle, **actions)
            discard = self.button('Discard…', 'discard-download', idle, **actions)
            accessible_name(resume, 'Resume ' + job['name'])
            accessible_name(discard, 'Discard ' + job['name'])
            resume.style.flex = discard.style.flex = 1
            self.history.add(self.history_card(title, status,
                toga.Box(children=[resume, discard], style=Pack(direction=ROW, gap=ROW_GAP))))
        self.render_completed(completed, history_error, model)

    def render_completed(self, completed, history_error, model):
        heading = self.label('Completed transfers', size=17, bold=True)
        self.history.add(heading)
        if history_error:
            self.history.add(self.label(history_error, muted=True))
        if not completed and not history_error:
            self.history.add(self.label(model.get('history_notice', 'Loading transfer history…'), muted=True))
        for entry in completed or ():
            date = datetime.fromtimestamp(entry['time'] / 1_000_000_000)
            title = entry['operation'].capitalize() + ' completed'
            status = entry['source'] + '\n→ ' + entry['destination'] + '\n' + date.strftime('%b %d, %Y %H:%M')
            if entry['bytes']:
                status += ' · ' + transfer_size(entry['bytes'])
            self.history.add(self.history_card(self.label(title, size=16, bold=True),
                                              self.label(status, size=13, muted=True)))
        if completed and not model.get('busy'):
            self.history.add(self.button('Clear history…', 'clear-history'))

    def history_card(self, *controls):
        contents = toga.Box(children=controls, style=Pack(direction=COLUMN, gap=6, margin=12))
        card = toga.Box(children=[contents], style=Pack(direction=COLUMN))
        if self.presentation:
            self.presentation.surface(card, radius=12, background='surface', eink_outlined=False)
        return card

    def clear_private_content(self):
        if self._layout_subscription is not None:
            self._layout_subscription.dispose()
            self._layout_subscription = None
        self.progress.stop()
        self.surface = None
        self.title.text = self.paths.text = self.status.text = self.metrics.text = self.amount.text = ''
        for value in self.fact_cells:
            value.text = ''
        self.render_fields(())
        def clear_text(control):
            if isinstance(control, (toga.Label, toga.Button)):
                control.text = ''
                accessible_name(control, '')
            elif isinstance(control, toga.Selection):
                control.items = []
            elif isinstance(control, toga.ProgressBar):
                accessible_name(control, '')
            elif isinstance(control, toga.Box):
                for child in control.children:
                    clear_text(child)

        if self.active_card is not None:
            clear_text(self.active_card)
            self.remove_active_card()
        if self.finished_group is not None:
            self.finished_search.value = ''
            clear_text(self.finished_rows)
            self.finished_rows.clear()
        for section in (self.rows, self.history, self.buttons):
            clear_text(section)
            section.clear()
        if self.review_filters is not None:
            self.review_filters.children[1].value = ''
        self.history_signature = None
        self.row_signature = self.button_signature = None
        self.file_cells = []
        self.active_cards.clear()
        self.show_copying_group(False)
        self.scope = self.remote = None


def fit_transfer_control(control, width):
    fit_text(control, width)
    if getattr(control, 'accessible_name', None):
        accessible_name(control, control.accessible_name)


def transfer_size(size):
    if size >= 1_000_000_000:
        return f'{size / 1_000_000_000:,.2f} GB'
    if size >= 1_000_000:
        return f'{size / 1_000_000:,.1f} MB'
    return f'{size:,} bytes'


def review_status(model):
    return model.get('notice') or 'Review the changes before starting.'


def review_fields(model):
    counts = model.get('counts', {})
    return [
        (('Add', f"{counts.get('add', 0):,}"), ('Replace', f"{counts.get('replace', 0):,}")),
        (('Delete', f"{counts.get('delete', 0):,}"), ('Local cleanup', f"{counts.get('cleanup', 0):,}")),
    ]


def review_page_caption(model):
    page, size, total = model.get('page', 0), model.get('page_size', 30), model.get('total', 0)
    return f"{total:,} matching changes · Page {page + 1} of {max(1, (total + size - 1) // size)}"


def progress_status(model):
    phase = model.get('phase', 'idle')
    if phase == 'idle':
        return model.get('message') or 'No transfer is running.'
    if model.get('busy'):
        if model.get('retrying'):
            return f"Retrying · Attempt {model.get('attempt', 0)} of {model.get('max_attempts', 0)}"
        status = {'scan': model.get('status') or 'Finding and comparing files…',
                  'verify': model.get('status') or 'Verifying the destination…',
                  'stopping': 'Stopping transfer…'}.get(phase, model.get('status', 'Copying files…'))
        if (phase == 'transfer' and model.get('operation') in ('Pull', 'Push')
                and model.get('percentage') is not None):
            status += ' Totals reflect work found so far.'
        return status
    return model.get('message') or model.get('status') or 'No transfer is running.'


def progress_fields(model):
    done = transfer_size(model.get('done', 0))
    total = model.get('total', 0)
    files = model.get('files', 0)
    total_files = model.get('total_files', 0)
    amount = f'{done} / {transfer_size(total)}' if total else done
    count = f'{files:,} / {total_files:,}' if total_files else f'{files:,}'
    rows = [(('Files copied', count), ('Data copied', amount))]
    verified = model.get('verified_bytes')
    verification_total = model.get('verification_total')
    if model.get('phase') == 'verify' and verified is not None and verification_total:
        rows.append((('Verified on disk', f'{transfer_size(verified)} / {transfer_size(verification_total)}'),))
    if model.get('busy'):
        rate = model.get('bytes_per_second')
        minutes, seconds = divmod(model.get('elapsed', 0), 60)
        rows.append((('Speed', f'{rate / 1_000_000:,.2f} MB/s' if rate is not None else '—'),
                     ('Elapsed', f'{minutes}:{seconds:02d}')))
        if model.get('retrying') and model.get('max_attempts'):
            rows.append((('Attempt', f"{model.get('attempt', 1)} / {model['max_attempts']}"),))
    if model.get('checks') or model.get('listed'):
        rows.append((('Files found', f"{model.get('listed', 0):,}"),
                     ('Files compared', f"{model.get('checks', 0):,}")))
    removals = tuple((label, f'{model[key]:,}') for key, label in (
        ('file_delete_attempts', 'File deletion attempts'), ('folder_removal_attempts', 'Folder removal attempts'))
        if model.get(key) is not None)
    if removals:
        rows.append(removals)
    rows.extend(((('Source', model.get('source', '—')),), (('Destination', model.get('destination', '—')),)))
    return rows
