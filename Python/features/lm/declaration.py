"""What the LM Chat feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

def create_page(parent=None):
    from .desktop.page import LMPage
    return LMPage(parent)


def declare():
    from pathlib import Path
    from feature_registry.contributions import Feature, PageContribution, SettingsContribution
    return Feature(id='lm', label='LM Chat', pages=[
        PageContribution('LM Chat', 'lm.chat', create_page, order=20, navigation_icon='lm'),
    ], settings=[SettingsContribution('Chat defaults', 'lm.defaults',
                                     config_files=(Path(__file__).with_name('config') / 'config.ini',),
                                     scope='personal', config_scope='application')])
