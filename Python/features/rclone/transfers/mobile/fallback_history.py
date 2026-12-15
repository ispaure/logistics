"""Finished-file, overview and transfer-history sections of the native transfer fallback."""

from datetime import datetime

import toga
from services.mobile_sizes import ROW_GAP
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from commonUtils.ui.native.appearance import accessible_name
from commonUtils.ui.native.forms import disclosure, fit_section, fit_text

from .transfer_captions import transfer_size


class TransferHistorySections:
    """Render finished files, the overview card and history for NativeTransferFallback."""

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


def fit_transfer_control(control, width):
    fit_text(control, width)
    if getattr(control, 'accessible_name', None):
        accessible_name(control, control.accessible_name)
