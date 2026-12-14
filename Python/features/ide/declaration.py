"""What the IDE feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

def create_page(parent=None):
    from features.ide.desktop.page import IDEPage
    return IDEPage(parent)


def declare():
    from feature_registry.contributions import Feature, PageContribution
    return Feature(id='ide', label='IDE', pages=[
        PageContribution('IDE', 'ide.workspace', create_page, order=16, navigation_icon='text')])
