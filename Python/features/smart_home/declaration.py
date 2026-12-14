"""What the Smart Home feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
"""
UI contributions exposed by the Logistics Smart Home feature.
"""

from feature_registry.contributions import Feature, PageContribution, SettingsContribution

def create_page(parent=None):
    from features.smart_home.desktop.page import SmartHomePage

    return SmartHomePage(parent=parent)


def declare() -> Feature:
    """Declare what Smart Home contributes to the app."""

    return Feature(
        id='smart_home', label='Smart Home',
        settings=[SettingsContribution('Configuration', 'smart_home_config',
                    config_files=(Path(__file__).with_name('config') / 'config.ini',))],
        pages=[
            PageContribution(
                name='Smart Home',
                page_id='smart_home',
                create_page=create_page,
                order=30,
                navigation_icon='smart_home'
            )
        ]
    )
