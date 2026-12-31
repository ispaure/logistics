"""What the Git feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

def create_page(parent=None):
    from .desktop.page import GitPage
    return GitPage(parent)


def create_settings(parent=None):
    from .desktop.settings_page import GitPreferencesPanel
    return GitPreferencesPanel(parent)


def declare():
    from pathlib import Path
    from feature_registry.contributions import Feature, PageContribution, SettingsContribution
    return Feature(id='git', label='Git', pages=[
        PageContribution('Git', 'git.workspace', create_page, order=15, navigation_icon='git'),
    ], settings=[SettingsContribution('Git preferences', 'git.preferences', create_settings, scope='personal',
                                      config_files=(Path(__file__).with_name('config') / 'config.ini',),
                                      config_scope='application', separate_tab=True,
                                      search_terms=('commit message', 'repository', 'diff', 'staging'))])
