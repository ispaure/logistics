"""What the Personal Links feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
"""
UI contributions exposed by the Logistics Links feature.
"""

from feature_registry.contributions import Feature, PageContribution, SettingsContribution

def create_page(parent=None):
    from features.links.desktop.page import LinksPage

    return LinksPage(parent=parent)


def declare() -> Feature:
    """Declare what Links contributes to the app."""

    return Feature(
        id='links', label='Personal Links',
        settings=[SettingsContribution('Configuration', 'links_config',
                    config_files=(Path(__file__).with_name('config') / 'config.ini',))],
        pages=[
            PageContribution(
                name='Links',
                page_id='links',
                create_page=create_page,
                order=40,
                navigation_icon='links'
            )
        ]
    )
