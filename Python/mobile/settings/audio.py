"""Discoverable device-local Bluetooth consent management for all app audio."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW
from .forms import SettingsLabel, settings_presentation, fit_section
from ..system.audio_output import for_app


def controls(app, box):
    owner = for_app(app)
    box.add(SettingsLabel('While session-only protection is active, Bluetooth devices need approval '
        'to play audio. If Logistics cannot identify the output, playback stays paused. '
        'Changing outputs pauses playback even on approved devices. After approval, press Play to resume.'))
    current = SettingsLabel('')
    status = SettingsLabel('')
    rows = toga.Box(style=Pack(direction=COLUMN))
    rows._settings_managed_content = True
    def render(widget=None, **kwargs):
        owner.refresh()
        outputs = owner.policy.route
        current.text = 'Current output: ' + (', '.join(item.label for item in outputs) if outputs else 'Unavailable')
        rows.clear()
        for identity, name in owner.approved().items():
            def remove(widget=None, identity=identity, **kwargs):
                values = owner.approved()
                values.pop(identity, None)
                try:
                    owner.save(values)
                    status.text = 'Approval removed. Protected playback stays paused; ordinary playback is unaffected.'
                    render()
                except (OSError, ValueError) as error:
                    status.text = str(error)
            row = toga.Box(children=[SettingsLabel(name + ' · ' + identity[:8], style=Pack(flex=1)),
                toga.Button('Remove', on_press=remove, style=Pack(width=88, height=BUTTON_HEIGHT))], style=Pack(direction=ROW))
            row._settings_action_row = True
            rows.add(row)
        if not rows.children:
            rows.add(SettingsLabel('No approved Bluetooth devices. Connect one using system controls, '
                'then choose Approve current output while a session-only document is open.'))
        settings_presentation(rows)
        adaptive = getattr(app, 'adaptive', None)
        if adaptive is not None:
            width = getattr(box, '_settings_fit_width', None)
            fit_section(box, width if width is not None else adaptive.content_width('settings'))
    async def approve(widget=None, **kwargs):
        if not owner.protected():
            status.text = 'Session-only protection is inactive. Ordinary playback does not need Bluetooth approval.'
            return
        owner.pause()
        if owner.prepare():
            owner.refresh()
        owner.offer(explicit=True)
        task = owner.prompt
        if task is not None:
            await task
        status.text = 'Playback remains paused. Press Play in the player when ready.'
        render()
    box.add(current)
    box.add(toga.Button('Refresh output and approvals', on_press=render, style=Pack(height=BUTTON_HEIGHT)))
    box.add(toga.Button('Approve current output…', on_press=approve, style=Pack(height=BUTTON_HEIGHT)))
    box.add(rows)
    box.add(status)
    render()
    return rows
