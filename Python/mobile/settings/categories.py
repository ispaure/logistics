"""Ordered Settings categories and their lazy page factories.

Substantial panels live in modules named for their visible Settings entry;
each feature's page is in ``feature_pages``. The owner methods remain the entry
points for existing host integrations.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass

from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from services.mobile_features import enabled

from .forms import page, SettingsLabel, page_button
from .speech import speech_voice_setting


class SettingsCategories:
    def __init__(self, app):
        self.app = app

    def category(self, title):
        return page(title)

    def application(self):
        from .app import application
        return application(self.app)

    def appearance(self):
        from .appearance import appearance
        return appearance(self.app)

    def features(self):
        from .feature_pages.pages import features_list
        return features_list(self.app)

    def speech(self):
        app = self.app
        box = self.category('Read aloud')
        voices = speech_voice_setting(app)
        box.add(voices)
        box._settings_on_open = voices._settings_on_open
        return box

    def privacy(self):
        from .privacy_security import privacy
        return privacy(self.app)

    def workspaces(self):
        from .workspaces import workspaces
        return workspaces(self.app)

    def connections(self):
        from .connections import connections
        return connections(self.app)

    def reset(self):
        app = self.app
        box = self.category('Reset')
        from .saved_data import TITLE as saved_data_title, show as show_saved_data
        box.add(page_button(saved_data_title, on_press=lambda widget, **kw: show_saved_data(app),
                            style=Pack(height=BUTTON_HEIGHT)))
        box.add(SettingsLabel('Neural views, reading positions, bookmarks, recent files, favourites and playlists for each '
                              'location. Delete them for one location or all of them, without a password.'))
        box.add(page_button('Cached documents', on_press=app.show_saved_files, style=Pack(height=BUTTON_HEIGHT)))
        box.add(SettingsLabel('Copies of imported books, comics and text documents. Clear the ones identical to '
                              'their original to free space.'))
        box.add(page_button('Erase all app data…', destructive=True, on_press=app.show_app_reset, style=Pack(height=BUTTON_HEIGHT)))
        box.add(SettingsLabel('Start over: deletes every app file, draft, setting, history and saved credential on '
                              'this device. You review everything it covers before confirming.'))
        return box

    def help(self):
        from .help import help
        return help(self.app)

    def show_about(self, widget=None, **kwargs):
        from .help import show_about
        return show_about(self.app, widget, **kwargs)

    def about(self):
        from .help import about
        return about(self.app)


@dataclass(frozen=True)
class Category:
    """A menu entry; when listed, at least one required feature must be enabled.

    ``group`` separates the menu: app-wide settings, Features, Connections,
    Help and About, then Reset on its own at the bottom.
    """
    title: str
    factory: str
    group: str
    icon: str = 'preferences'
    required_features: tuple[str, ...] = ()
    destructive: bool = False


CATEGORIES = (
    Category('App', 'application', 'general'),
    Category('Appearance', 'appearance', 'general', icon='appearance'),
    Category('Read aloud', 'speech', 'general', icon='speaker'),
    Category('Workspaces', 'workspaces', 'general', icon='folder'),
    Category('Privacy & Security', 'privacy', 'general', icon='storage_crypt'),
    Category('Features', 'features', 'features', icon='file_tiles'),
    Category('Connections', 'connections', 'connections', icon='cloud', required_features=('rclone', 'notebooks')),
    Category('Help', 'help', 'help', icon='help'),
    Category('About', 'about', 'help', icon='info'),
    Category('Reset', 'reset', 'reset', icon='reset', destructive=True),
)
BY_TITLE = {entry.title: entry for entry in CATEGORIES}


def settings_sections(app):
    """Return ordered lazy factories; constructing the registry creates no pages."""
    app.settings_status = SettingsLabel(app.preferences.error, style=Pack(margin_top=12))
    owner = SettingsCategories(app)
    return {entry.title: lambda entry=entry: getattr(owner, entry.factory)()
            for entry in CATEGORIES
            if not entry.required_features or any(enabled(app.preferences, name) for name in entry.required_features)}
