"""Native hue/saturation controls with transient preview and release-to-save."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import toga
from mobile.ui.metrics import BUTTON_HEIGHT
from toga.style import Pack
from toga.style.pack import COLUMN, ROW, CENTER

from .forms import SettingsLabel
from commonUtils.ui.native.appearance import accessible_name
from ..ui.appearance.surfaces import surface
from ..ui.appearance.theme import refresh_appearance
from ..ui.palette import DEFAULT_ACCENT, accent_colors, set_accent

ACCENT_KEYS = ('accent_hue', 'accent_saturation')
from ..reading.reader_progress import style_slider


class AccentControls(toga.Box):
    def __init__(self, app):
        super().__init__(style=Pack(direction=COLUMN, margin_bottom=20))
        self._settings_managed_content = True
        # Toga clears Widget.app when a cached category is detached.
        self._settings_app = app
        self._dragging = False
        from commonUtils.ui.native.preference_reset import PreferenceReset
        from .forms import reset_control
        # Hue and saturation are one choice with one reset (↶) beside its title.
        self.reset_binding = PreferenceReset(None, app.preferences, *ACCENT_KEYS, reset=self.reset_to_default,
                                             on_error=lambda error: setattr(app.settings_status, 'text', str(error)))
        self.reset_button = reset_control(self.reset_binding, 'accent color')
        heading = toga.Box(children=[SettingsLabel('Accent color', style=Pack(flex=1, font_weight='bold')),
                                     self.reset_button],
                           style=Pack(direction=ROW, align_items=CENTER, margin_bottom=12))
        heading._settings_heading_row = True
        self.add(heading)
        self.hue_label = SettingsLabel('Hue')
        self.hue = toga.Slider(min=0, max=359,
            value=float(app.preferences.values['accent_hue']), style=Pack(height=64))
        self.saturation_label = SettingsLabel('Saturation')
        self.saturation = toga.Slider(min=0, max=100,
            value=float(app.preferences.values['accent_saturation']), style=Pack(height=64))
        self.spectrum = toga.Canvas(on_resize=self.draw_spectrum, style=Pack(height=6, margin_top=8))
        self._spectrum_width = 100
        self.add(self.hue_label, self.spectrum, self.hue, self.saturation_label, self.saturation)
        for slider in (self.hue, self.saturation):
            slider._preference_reset, slider._preference_title = self.reset_binding, 'accent color'
        for slider, name in ((self.hue, 'Accent hue'), (self.saturation, 'Accent saturation')):
            accessible_name(slider, name)
            slider._accent_thumb_extent = 32
            style_slider(slider)
            slider.on_press = self.begin_drag
            slider.on_change = self.changed
            slider.on_release = self.save
        self.preview_color()

    def update_labels(self):
        for label, text in ((self.hue_label, f'Hue · {self.hue.value:.0f}°'),
                            (self.saturation_label, f'Saturation · {self.saturation.value:.0f}%')):
            if label.text != text:
                label.text = text

    def preview_color(self, widget=None, **kwargs):
        self.update_labels()
        self.draw_spectrum(width=self._spectrum_width)
        light, dark = accent_colors(self.hue.value, self.saturation.value)
        # The filled tracks and thumbs preview the exact same opaque accent
        # as app controls, even before the saved app color changes.
        backend = type(self._settings_app._impl).__module__
        for slider in (self.hue, self.saturation):
            slider._accent_preview = (light, dark)
            if self._dragging and backend.startswith('toga_android.'):
                # Preserve the native thumb/track while SeekBar owns the gesture.
                from android.content.res import ColorStateList
                from ..ui.palette import argb, android_palette, DARK, eink_enabled
                color = android_palette()['accent'] if eink_enabled() else dark if android_palette() is DARK else light
                tint = ColorStateList.valueOf(argb(color))
                slider._impl.native.setThumbTintList(tint)
                slider._impl.native.setProgressTintList(tint)
            else:
                style_slider(slider)

    def begin_drag(self, widget=None, **kwargs):
        self._dragging = True

    def changed(self, widget=None, **kwargs):
        self.preview_color()
        # VoiceOver, TalkBack and keyboard adjustments have no touch release.
        if not self._dragging:
            self.save()

    def draw_spectrum(self, widget=None, *, width, **kwargs):
        from ..ui.palette import eink_enabled
        self._spectrum_width = width
        key = (width, self.saturation.value, eink_enabled())
        if getattr(self, '_spectrum_key', None) == key:
            return
        self._spectrum_key = key
        self.spectrum.root_state.drawing_actions.clear()
        for step in range(72):
            color = '#000000' if eink_enabled() else accent_colors((step * 360 / 71) % 360,
                self.saturation.value)[0]
            with self.spectrum.fill(color=color):
                self.spectrum.rect(step * width / 72, 0, width / 72 + 1, 6)
        self.spectrum.redraw()

    def save(self, widget=None, **kwargs):
        self._dragging = False
        try:
            self._settings_app.preferences.save(accent_hue=str(self.hue.value),
                                      accent_saturation=str(self.saturation.value))
        except (OSError, ValueError) as error:
            self.set_values(float(self._settings_app.preferences.values['accent_hue']),
                            float(self._settings_app.preferences.values['accent_saturation']))
            self._settings_app.settings_status.text = str(error)
            return
        set_accent(self.hue.value, self.saturation.value)
        refresh_appearance(self._settings_app)
        self.preview_color()
        self.show_reset()
        self._settings_app.settings_status.text = ''

    def set_values(self, hue, saturation):
        # Programmatic changes must not preview half of a restored pair.
        self.hue.on_change = self.saturation.on_change = None
        try:
            self.hue.value, self.saturation.value = hue, saturation
        finally:
            self.hue.on_change = self.saturation.on_change = self.changed
        self.preview_color()

    def show_reset(self):
        self.reset_binding.refresh()

    def reset(self, widget=None, **kwargs):
        self.reset_binding.press()

    def reset_to_default(self):
        app = self._settings_app
        app.preferences.reset(*ACCENT_KEYS)
        self.set_values(*DEFAULT_ACCENT)
        set_accent(self.hue.value, self.saturation.value)
        refresh_appearance(app)
        self.preview_color()
        self.show_reset()
        app.settings_status.text = ''
