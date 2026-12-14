"""What the Aviation Tools feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from feature_registry.contributions import Feature, PageContribution


def create_page(parent=None):
    from .desktop.page import AviationToolsPage
    return AviationToolsPage(parent)


def declare():
    return Feature(
        id='aviation_tools', label='Aviation Tools',
        pages=[PageContribution('Aviation Tools', 'aviation_tools', create_page, order=40, navigation_icon='aviation')],
    )
