"""Mobile-owned INI preferences in an explicitly supplied private directory."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from configparser import Error
import json
from pathlib import Path

from commonUtils.configuration.preferences import INIPreferenceFile, PreferenceObservers
from ..reading.magnifier import normalize_saved_zoom
from .preference_schema import DEFAULTS, WORKSPACE_LOCAL_GROUPS, validate as validate_preferences

SECTION = 'Mobile'
MAX_BYTES = 65536
FONT_KEYS = frozenset({'markdown_font_size', 'text_font_size', 'epub_font_size'})
# Older files chose the restart behaviour and the shared size with these keys.
LEGACY_RESTART = ('clear_unmodified_documents_on_restart', 'restore_last_document')
LEGACY_SOURCES = (*LEGACY_RESTART, 'font_size')
# Written for compatibility but never read back.
RETIRED = frozenset({'show_legacy', 'document_card_overview'})


class Preferences:
    """Mobile settings in ``preferences.ini``, section ``[Mobile]``.

    commonUtils ``INIPreferenceFile`` owns the file: reading, the size and
    symbolic-link limits, the changed-on-disk check, atomic writes and which
    keys are stored. This layer keeps the mobile rules on top of it: older keys
    migrate into current ones, retired keys stay in the file but are never
    read, values are validated together, and session-only connections never
    reach disk.
    """

    def __init__(self, root):
        root = Path(root)
        if not root.is_absolute():
            raise ValueError('Preferences require an absolute app-private directory.')
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = root / 'preferences.ini'
        self.changed = None
        self.file = None
        self.observers = PreferenceObservers()
        self.reload()

    def _read(self):
        if self.file is None:
            self.file = INIPreferenceFile(self.path, DEFAULTS, section=SECTION, max_bytes=MAX_BYTES)
        else:
            self.file.reload()
        return self.file.stored

    def reload(self):
        self.error = ''
        self.values = dict(DEFAULTS)
        self.explicit = set()
        try:
            stored = self._read()
            if self.file.original is not None:
                for key in DEFAULTS:
                    if key not in RETIRED and key in stored:
                        self.values[key] = stored[key]
                        self.explicit.add(key)
                self.explicit.update(key for key in LEGACY_SOURCES if key in stored)
                if 'document_restart' not in stored:
                    if stored.get('clear_unmodified_documents_on_restart', 'true') == 'false':
                        self.values['document_restart'] = 'keep_open'
                    elif stored.get('restore_last_document', 'true') == 'false':
                        self.values['document_restart'] = 'home'
                # Seed each new category from the old shared size only when absent.
                for key in FONT_KEYS:
                    if key not in stored:
                        self.values[key] = self.values['font_size']
                self.values['magnifier_zoom'] = normalize_saved_zoom(self.values['magnifier_zoom'])
                self.validate(self.values)
                if 'notes_library_migrated' not in stored:
                    disabled = set(json.loads(self.values['disabled_features']))
                    if 'text_editor' in disabled:
                        disabled.add('notes_library')
                    self.save(disabled_features=json.dumps(sorted(disabled)), notes_library_migrated='true')
                # Older session-only imports persisted package/remote labels.
                # Remove those associations as part of the privacy migration.
                packages = json.loads(self.values['remote_packages'])
                retained = [item for item in packages if not item['session_only']]
                if retained != packages:
                    self.save(remote_packages=json.dumps(retained))
        except (OSError, ValueError, UnicodeError, Error) as error:
            self.error = 'Preferences were preserved; using defaults. ' + str(error)
            self.values = dict(DEFAULTS)
            self.explicit = set()
        return self.values

    def is_set(self, key):
        """Whether the person chose this value, even one equal to its default."""
        if key == 'document_restart':
            return bool(self.explicit & {key, *LEGACY_RESTART})
        if key in FONT_KEYS:
            return key in self.explicit or self.values[key] != DEFAULTS[key]
        return key in self.explicit

    @staticmethod
    def default(key):
        """The value that applies while ``key`` is not stored."""
        return DEFAULTS[key]

    def observe(self, callback):
        """Call ``callback(keys)`` after each save that stores or removes keys.

        Bound methods are held weakly; the returned function stops the callback.
        """
        return self.observers.observe(callback)

    def reset(self, *keys):
        """Remove stored choices so their defaults apply again."""
        if self.error:
            raise ValueError('Repair or move the preserved preferences file before saving settings.')
        remove = set(keys)
        if not remove <= set(DEFAULTS) or remove & RETIRED:
            raise ValueError('Choose stored mobile settings to reset.')
        keep = {}
        if 'document_restart' in remove:
            remove.update(LEGACY_RESTART)
        if remove & FONT_KEYS:
            # The other sizes still follow the retired shared size; keep them.
            keep = {key: self.values[key] for key in FONT_KEYS - remove
                    if key not in self.explicit and self.values[key] != DEFAULTS[key]}
            remove.add('font_size')
        remove &= self.explicit
        if remove or keep:
            # A value can follow a legacy key without being stored itself;
            # it returns to its default now, as it would after a restart.
            self._write(keep, remove, restore=set(keys) - set(keep))

    @staticmethod
    def validate(values):
        validate_preferences(values)

    def save(self, *, _window=None, **changes):
        if self.error:
            raise ValueError('Repair or move the preserved preferences file before saving settings.')
        # Retain retired keys for INI compatibility, but keep cards and the saved legacy toggle off.
        # Only the values passed here become stored choices; the rest keep following their defaults.
        changes = dict(changes, show_legacy='false', document_card_overview='false', notes_library_migrated='true')
        self._write(changes, set(), window=_window)

    def _write(self, changes, remove, *, window=None, restore=frozenset()):
        values = dict(self.values, **changes)
        for key in (remove | restore) & set(DEFAULTS):
            values[key] = DEFAULTS[key]
        self.validate(values)
        # Session-only associations must never reach disk, including through autosave.
        packages = json.loads(values['remote_packages'])
        retained = [item for item in packages if not item['session_only']]
        if retained != packages:
            values['remote_packages'] = changes['remote_packages'] = json.dumps(retained)
        # An atomic replace, not a hard link: Android sandboxes forbid links.
        self.file.write(changes, remove=remove)
        previous = self.values
        self.values = values
        self.explicit = (self.explicit - remove) | (set(changes) - RETIRED)
        modified = {key for key, value in values.items() if value != previous[key]}
        touched = (set(changes) | remove | restore) - RETIRED
        if touched & {*LEGACY_RESTART}:
            touched.add('document_restart')
        if 'font_size' in touched:
            touched |= FONT_KEYS
        self.observers.notify(touched)
        if modified and self.changed is not None:
            self.changed(window, modified)


class WindowPreferences:
    """Share device settings without giving a second window connection records."""
    def __init__(self, preferences, window):
        self.feature_preferences = preferences
        self.window = window
        self.local_group = preferences.values['workspace_local_group']

    @property
    def revision(self):
        return self.feature_preferences.values

    @property
    def values(self):
        return dict(self.revision, remote_packages='[]', workspace_local_group=self.local_group)

    @property
    def error(self):
        return self.feature_preferences.error

    @property
    def path(self):
        return self.feature_preferences.path

    def reload(self):
        self.feature_preferences.reload()
        return self.values

    def is_set(self, key):
        return self.feature_preferences.is_set(key)

    def default(self, key):
        return self.feature_preferences.default(key)

    def observe(self, callback):
        return self.feature_preferences.observe(callback)

    def reset(self, *keys):
        if {'remote_packages', 'workspace_local_group'} & set(keys):
            raise ValueError('Use the original window to change connections.')
        self.feature_preferences.reset(*keys)

    def save(self, **changes):
        if 'remote_packages' in changes:
            raise ValueError('Use the original window to change connections.')
        group = changes.pop('workspace_local_group', self.local_group)
        if group not in WORKSPACE_LOCAL_GROUPS:
            raise ValueError('Invalid local workspace tab.')
        if changes:
            self.feature_preferences.save(_window=self.window, **changes)
        self.local_group = group

