"""LM page server connection: profile selection, session tokens and model listing."""

from commonUtils.ui import pyside as qt
from ..generation.desktop.profiles import ProfilesDialog


class ServerProfilesMixin:
    """Server profile and model behaviour for ``LMPage``."""

    def load_profiles(self):
        try:
            self.profiles = self.store.profiles()
        except (OSError, ValueError, UnicodeError) as error:
            self.profiles = []
            self.status.setText(f'Could not read server profiles: {error}')
        selected = self.data['profile_id'] if self.data else self.profile.currentData()
        self.loading = True
        self.profile.clear()
        for profile in self.profiles:
            self.profile.addItem(profile['name'], profile['id'])
        index = self.profile.findData(selected)
        self.profile.setCurrentIndex(index if selected else (0 if self.profiles else -1))
        self.token.setText(self.session_tokens.get(self.profile.currentData(), ''))
        self.loading = False

    def current_profile(self):
        return next((p for p in self.profiles if p['id'] == self.profile.currentData()), None)

    def profile_changed(self):
        if self.loading:
            return
        self.token.setText(self.session_tokens.get(self.profile.currentData(), ''))
        self.model.clear()
        self.changed()

    def token_changed(self, text):
        if not self.loading and self.profile.currentData():
            self.session_tokens[self.profile.currentData()] = text

    def edit_profiles(self):
        if self.client.busy or not self.persist():
            return
        try:
            dialog = ProfilesDialog(self.store, self)
        except (OSError, ValueError, UnicodeError) as error:
            self.status.setText(str(error))
            return
        if dialog.exec() == qt.QDialog.DialogCode.Accepted:
            self.load_profiles()
            self.changed()
            self.update_controls()

    def refresh_models(self):
        profile = self.current_profile()
        if self.client.busy or profile is None:
            self.status.setText('Choose a server profile first.')
            return
        try:
            self.client.start(profile, self.token.text())
        except ValueError as error:
            self.status.setText(str(error))
            return
        self.status.setText('Connecting and loading models…')
        self.update_controls()

    def models_loaded(self, models):
        current = self.model.currentText()
        self.loading = True
        self.model.clear()
        self.model.addItems(models)
        self.model.setCurrentText(current or (models[0] if models else ''))
        self.loading = False
        self.changed()
        self.status.setText(f'Connected. {len(models)} models available.' if models else 'Connected, but no models were listed. Load a model on the server and refresh models.')
