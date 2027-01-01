"""Applying and persisting preference changes made in Settings."""


class PreferenceChanges:
    """Apply Settings switches and save or reload the stored preferences."""

    def change_seasonal_snow(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'seasonal_snow', self.change_seasonal_snow, self.settings_status):
            return
        self.seasonal_snow.refresh()
        self.settings_status.text = ''

    def change_android_eink(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'android_eink', self.change_android_eink, self.settings_status):
            return
        from ..ui.appearance.theme import configure_android_eink
        configure_android_eink(self)
        self.refresh_native_theme()
        self.settings_status.text = ''

    def change_session_speech(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'session_speech_when_locked', self.change_session_speech, self.settings_status):
            return
        from features.reading.speech.mobile.media.controls import settings_changed
        settings_changed(self)
        self.settings_status.text = ''

    def change_playlist_speech(self, widget, **kwargs):
        from ..settings.forms import save_boolean_switch
        if not save_boolean_switch(self.preferences, widget, 'playlist_speech_when_locked',
                                   self.change_playlist_speech, self.settings_status):
            return
        from features.reading.speech.mobile.media.controls import settings_changed
        settings_changed(self)
        self.settings_status.text = ''

    def save_preferences(self, widget=None, **kwargs):
        try:
            from ..reading.font_scaling import FONT_KEYS, refresh
            previous_fonts = tuple(self.preferences.values[key] for key in FONT_KEYS)
            alignment_keys = ('markdown_justify', 'epub_justify')
            previous_alignment = tuple(self.preferences.values[key] for key in alignment_keys)
            changes = {}
            for key in FONT_KEYS:
                choice = getattr(self, key + '_choice', None)
                if choice is not None:
                    changes[key] = choice.value
            for key in alignment_keys:
                choice = getattr(self, key + '_choice', None)
                if choice is not None:
                    changes[key] = 'true' if choice.value else 'false'
            self.preferences.save(**changes)
            if (tuple(self.preferences.values[key] for key in FONT_KEYS) != previous_fonts
                    or tuple(self.preferences.values[key] for key in alignment_keys) != previous_alignment):
                refresh(self)
            self.settings_status.text = ''
        except (OSError, ValueError) as error:
            self.settings_status.text = str(error)

    def reload_preferences(self, widget=None, **kwargs):
        self.preferences.reload()
        from services.skins import media
        media.configure(media.MediaPreferences.read(self.preferences.values.get))
        from ..privacy.clipboard import controller
        policy = controller(self)
        if policy is not None:
            policy.publish()
        from ..ui.palette import set_accent
        set_accent(self.preferences.values['accent_hue'], self.preferences.values['accent_saturation'])
        from ..reading.magnifier import refresh
        refresh(self.preferences)
        from ..ui.appearance.theme import configure_android_eink
        configure_android_eink(self)
        self.refresh_native_theme()
        self.folder_controller().refresh_folder_visibility()
        from ..reading.font_scaling import refresh
        refresh(self)
        self.refresh_document_overview()
        self.show_settings(rebuild=True)
