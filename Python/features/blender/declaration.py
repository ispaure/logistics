"""What the Blender feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

def create_page(parent=None):
    from .desktop.page import BlenderPage
    return BlenderPage(parent)


def create_settings(parent, scope):
    from .desktop.settings_page import BlenderSettings
    return BlenderSettings(parent, scope=scope)


def declare():
    from feature_registry.contributions import Feature, PageContribution, SettingsContribution
    return Feature(
        id='blender', label='Blender',
        pages=[PageContribution('Blender', 'blender', create_page, order=65,
                                navigation_icon='blender')],
        settings=[SettingsContribution('Blender configuration', 'blender_release_defaults',
                    lambda parent: create_settings(parent, 'application'), scope='application'),
                  SettingsContribution('Blender configuration', 'blender_release_overrides',
                    lambda parent: create_settings(parent, 'personal'), scope='personal')],
    )
