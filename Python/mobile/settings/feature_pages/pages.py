"""Settings → Features: the list of features and each feature's page."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from importlib import import_module

import toga
from toga.style import Pack

from mobile.ui.metrics import BUTTON_HEIGHT
from services.mobile_features import BY_NAME, FEATURES, group_enabled, sub_feature_choice, sub_feature_stored
from ..forms import page, page_button, section_heading, switch_row, SettingsLabel
from ..feature_pages import SETTINGS_MODULES, sub_features

ROUTE = 'settings-feature'


def features_list(app):
    """The Features category: one row per feature, each opening its page."""
    box = page('Features')
    box.add(SettingsLabel('Open a feature to turn it on or off and change its settings.'))
    box.feature_buttons = {}
    for feature in FEATURES:
        button = page_button(row_title(app, feature.name), style=Pack(height=BUTTON_HEIGHT),
                             on_press=lambda widget=None, name=feature.name, **kw: show_feature(app, name))
        box.feature_buttons[feature.name] = button
        box.add(button)
    box.add(toga.Button('Enable all features', on_press=lambda widget=None, **kw: enable_all(app),
                        style=Pack(height=BUTTON_HEIGHT)))
    box.add(SettingsLabel('Turning a feature off hides it. Its files and settings are kept.'))
    return box


def row_title(app, name):
    feature = BY_NAME[name]
    return feature.label if group_enabled(app.preferences, name) else feature.label + ' · Off'


def enable_all(app):
    from ...app.feature_settings import hosts, refresh_features
    from services.mobile_features import selection_preferences
    try:
        preferences = selection_preferences(app.preferences)
        preferences.save(disabled_features='[]')
    except (OSError, ValueError) as error:
        app.settings_status.text = str(error)
        return
    from services.mobile_features import publish_sub_features
    publish_sub_features(preferences)
    for host in hosts(app):
        if host.preferences is not preferences:
            host.preferences.feature_preferences = preferences
        host.loop.call_soon(refresh_features, host)


def feature_page(app, name):
    """A feature's switch, then its settings while it is on, then its sub-features."""
    feature = BY_NAME[name]
    box = page(feature.label)
    box.feature_name = feature.name
    switch = toga.Switch(feature.label, value=group_enabled(app.preferences, feature.name),
                         style=Pack(height=BUTTON_HEIGHT))
    box.feature_switch = switch
    from services.mobile_features import disabled_features, selection_preferences
    from commonUtils.ui.native.preference_reset import set_through_handler

    def turned_off():
        # Only a feature turned off is stored; on is its default.
        stored = disabled_features(selection_preferences(app.preferences).values['disabled_features'])
        return bool(stored & set(feature.names))
    box.add(switch_row(app, feature.label, switch, feature.description,
                       is_set=turned_off, reset=lambda: set_through_handler(switch, True)))
    box.settings_body = toga.Box(style=Pack(direction='column'))
    box.add(box.settings_body)
    _fill(app, box)

    def change(widget, **kwargs):
        from ...app.feature_settings import set_enabled
        try:
            set_enabled(app, feature.name, bool(widget.value))
        except (OSError, ValueError) as error:
            widget.on_change = None
            widget.value = group_enabled(app.preferences, feature.name)
            widget.on_change = change
            app.settings_status.text = str(error)
            return
        app.settings_status.text = ''
        _refill(app, box)

    switch.on_change = change
    return box


def _fill(app, box):
    """Add the feature's own settings and sub-features while it is on."""
    body = box.settings_body
    if not group_enabled(app.preferences, box.feature_name):
        return
    module = SETTINGS_MODULES.get(box.feature_name)
    if module is not None:
        import_module(f'{__package__}.{module}').settings_controls(app, body)
    parts = sub_features(box.feature_name)
    if parts:
        body.add(section_heading('Sub-features'))
        box.sub_feature_switches = {}
        for part in parts:
            _add_sub_feature(app, box, part)


def _add_sub_feature(app, box, part):
    """One sub-feature switch, with ↶ back to its default while a choice is stored."""
    from ...app.feature_settings import set_sub_feature_enabled
    switch = toga.Switch(part.label, value=sub_feature_choice(app.preferences, part.name),
                         style=Pack(height=BUTTON_HEIGHT))
    box.sub_feature_switches[part.name] = switch

    def store(value):
        try:
            set_sub_feature_enabled(app, part.name, value)
        except (OSError, ValueError) as error:
            app.settings_status.text = str(error)
        else:
            app.settings_status.text = ''
        _refill(app, box)

    switch.on_change = lambda widget, **kwargs: store(bool(widget.value))
    box.settings_body.add(switch_row(app, part.label, switch, part.description,
                                     is_set=lambda: sub_feature_stored(app.preferences, part.name),
                                     reset=lambda: store(None)))


def _refill(app, box):
    from ...ui.appearance.surfaces import batch_surfaces
    from ..forms import fit_section, settings_presentation
    body = box.settings_body
    with batch_surfaces():
        for child in list(body.children):
            body.remove(child)
        _fill(app, box)
        settings_presentation(body)
    width = getattr(box, '_settings_fit_width', None)
    if width:
        fit_section(box, width)


def show_feature(app, name):
    """Push a feature's page above the Features list; return the page once shown."""
    from ...ui.appearance.surfaces import batch_surfaces, surface
    from ..forms import fit_section, settings_presentation
    if not app.checkpoint():
        return None
    with batch_surfaces():
        box = feature_page(app, name)
        surface(box, radius=0, background='settings_background', outlined=False, eink_outlined=False)
        settings_presentation(box)
        navigation = getattr(app, 'settings_navigation', None)
        width = navigation.detail_width if navigation is not None and navigation.wide else \
            app.adaptive.content_width('settings', margin=0)
        fit_section(box, width)
        box._settings_fit_width = width
        view = toga.ScrollContainer(horizontal=False, content=box, style=Pack(flex=1))
    view.feature_page = box
    shown = app.show_view(view, checkpoint=False, destination='settings', route=ROUTE, title=BY_NAME[name].label)
    return box if shown else None
