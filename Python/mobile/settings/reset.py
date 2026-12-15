"""Explicit destructive reset scope, separate from changing a collection drive."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from services.mobile_prompts import confirm as prompt_confirm, set_window_available

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN

from .forms import SettingsLabel, fit_section
from ..app.reset import schedule_reset, reset_android


def is_ios(app):
    return type(app._impl).__module__.startswith('toga_iOS.')


class ResetUI:
    def show_app_reset(self, widget=None, **kwargs):
        from .forms import (ConnectionSettingsPage, connection_field, connection_group,
                                     connection_heading, connection_note)
        from ..ui.appearance.surfaces import surface
        app = self.app
        ios = is_ios(app)
        self.reset_phrase = toga.TextInput(placeholder='ERASE', on_change=self.reset_phrase_changed, style=Pack(height=BUTTON_HEIGHT))
        self.reset_button = toga.Button('Erase on next launch…' if ios else 'Erase all app data…',
            enabled=False, on_press=self.confirm_app_reset, style=Pack(height=BUTTON_HEIGHT))
        self.reset_status = connection_note('')
        children = [
            connection_heading('Deleted'),
            connection_note('Private documents and unsaved drafts, imported books, chat, saved credentials and '
                            'device keys, settings, transfer mappings, reading progress, metadata and caches.'),
            connection_note('Also every file in On My iPhone / iPad → Logisticks, including Local and files you '
                            'added in Files.' if ios else
                            'Also internal Local and LocalCrypt files and app-owned storage folders on SD cards. '
                            'Android closes the app and resets its permissions.'),
            connection_heading('Kept'),
            connection_note(('Cloud files and SMB server files. ' if ios else
                             'Public shared-storage Logistics folders outside app-owned storage, cloud files and SMB '
                             'server files. ')
                            + 'You will need the original credential ZIPs and passwords to unlock retained LocalCrypt '
                            'files.'),
            connection_heading('When'),
            connection_note('Erasure runs before startup after you fully close Logistics in the app switcher and '
                            'reopen it. Until then the app is locked on a reset notice.' if ios else
                            'Android erases this app’s data immediately. Reopen Logistics to start fresh.'),
            connection_heading('Confirm'),
            connection_field('This cannot be undone. Export anything you need first, then type ERASE.',
                             self.reset_phrase),
            connection_group([self.reset_button]),
            self.reset_status,
        ]
        surface(self.reset_button, radius=0, background='transparent', foreground='destructive',
                outlined=False, eink_outlined=False)
        page = ConnectionSettingsPage(app, 'Erase all app data', '', children)
        self.reset_page = page.content
        app.show_view(page, destination='settings', route='app-reset', title='Erase all app data')

    def reset_phrase_changed(self, widget=None, **kwargs):
        if hasattr(self, 'reset_button'):
            self.reset_button.enabled = (self.reset_phrase.value == 'ERASE'
                and not getattr(self, '_reset_confirming', False)
                and not getattr(self.app, '_reset_scheduled', False))

    async def confirm_app_reset(self, widget=None, **kwargs):
        app = self.app
        page, phrase, origin = self.reset_page, self.reset_phrase, app.navigation_generation

        def current():
            return (app.active_host and not getattr(app, '_reset_scheduled', False)
                    and self.reset_page is page and self.reset_phrase is phrase and phrase.value == 'ERASE'
                    and app.navigation_generation == origin)

        if getattr(self, '_reset_confirming', False) or not current():
            return
        self._reset_confirming = True
        self.reset_button.enabled = False
        try:
            if not self.reset_available():
                return
            ios = is_ios(app)
            if not await prompt_confirm(app.main_window, 'Permanently erase all app data?',
                'All private app files, drafts, settings, metadata, chat and saved credentials will be lost. '
                + ('All files in the Logisticks folder in Files will also be lost. Erasure starts when you fully close and reopen the app. ' if ios else 'Internal Local and LocalCrypt files and app-owned SD-card folders will also be lost. Android will close the app. ')
                + ('Remote server files are kept. ' if ios else 'Public shared collections outside app-owned storage and remote server files are kept. ')
                + 'This cannot be undone.', destructive_label='Erase', valid=current):
                return
            if not current() or not self.reset_available():
                return
            if ios:
                schedule_reset(app.private_root)
                app._reset_scheduled = True
                app.scene_manager.app._reset_scheduled = True
                app.active_host = False
                set_window_available(app.main_window, False)
                from features.reading.speech.mobile.markdown import stop_markdown_speech
                from features.reading.speech.mobile.media.controls import stop_media
                stop_markdown_speech(app)
                stop_media(app)
                for name in ('cloud_client', 'chat_client'):
                    client = getattr(app, name, None)
                    if client is not None:
                        client.cancel()
                notice = toga.Box(style=Pack(direction=COLUMN, margin=24))
                notice.add(SettingsLabel('Erase scheduled — restart required', style=Pack(font_size=22)))
                notice.add(SettingsLabel('Your data has not been erased yet. Logistics is locked to prevent further changes.'))
                notice.add(SettingsLabel('1. Open the app switcher (swipe up from the bottom and pause, or double-click the Home button).\n2. Swipe the Logistics app preview up to close it.\n3. Open Logistics again.'))
                notice.add(SettingsLabel('Erasure runs before documents or services load. Sending the app to the Home Screen is not enough.'))
                fit_section(notice, max(280, app.adaptive.content_width('settings')))
                app.main_window.content = toga.ScrollContainer(horizontal=False, content=notice, style=Pack(flex=1))
            else:
                reset_android(app)
                self.reset_status.text = 'Android is erasing app data. Reopen Logistics when it closes.'
        except (OSError, ValueError) as error:
            self.reset_status.text = 'Reset could not start: ' + str(error)
        finally:
            self._reset_confirming = False
            self.reset_phrase_changed()

    def reset_available(self):
        app = self.app
        if (getattr(app, 'cloud_busy', False) or getattr(app, 'transfer_busy', False)
                or getattr(app, 'chat_busy', False) or getattr(self, '_storage_changing', False)):
            self.reset_status.text = 'Wait for transfers and other operations to finish, then retry.'
            return False
        if len(app.scene_manager.owners.hosts) > 1:
            self.reset_status.text = 'Close the other Logistics windows before resetting app data.'
            return False
        return True
