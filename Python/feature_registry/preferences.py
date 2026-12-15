"""Preference precedence, migrations and persistence independently of activation."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from configparser import Error
from datetime import datetime
from io import StringIO
import configparser
import logging
from pathlib import Path
import json
from commonUtils.persistence import atomic_write_bytes
from commonUtils.runtime.diagnostics import Severity, log


class PreferenceState:
    def __init__(self, settings_store):
        self.feature_settings_store = settings_store
        self.disabled = set()
        self.path = None
        self.layered = False

    def default_disabled_features(self):
        raw = self.feature_settings_store().safe_values('application').get(('FeatureDefaults', 'disabled_list-str'), '[]')
        try:
            values = json.loads(raw)
            if isinstance(values, list) and all(isinstance(name, str) for name in values):
                return set(values)
        except ValueError:
            pass
        return set()


    def load_feature_preferences(self, path=None):
        """Load defaults before feature initialization; no package folders are renamed."""
        from services.personal_preferences import preferences_path
        self.layered = path is None
        path = Path(path) if path is not None else preferences_path()
        if self.layered:
            store = self.feature_settings_store()
            legacy_disabled = None
            try:
                from .settings import migration_ledger
                overrides = store.overrides()
                def migrate():
                    nonlocal legacy_disabled
                    legacy_disabled = read_legacy_disabled(path)
                    if legacy_disabled is not None:
                        store.save({('FeatureDefaults', 'disabled_list-str'): json.dumps(sorted(legacy_disabled))})
                migration_ledger(store).run('feature-enable-v1', migrate,
                                           already_applied=('Migration', 'features_bool') in overrides)
                # Later migrations consume the import. Do not complete them
                # until its data and completion marker have both been saved.
                legacy_disabled = None
                self._migrate_feature_overrides(store)
                self._migrate_notes_library(store)
                from .migrations import migrate_feature_ids
                migrate_feature_ids(store)
            except (OSError, UnicodeError, Error, ValueError) as error:
                log(Severity.ERROR, 'Feature settings', f'Could not migrate preferences; original files preserved: {error}')
            disabled = self._effective_disabled_features(store, fallback=legacy_disabled)
        else:
            disabled = load_disabled(path)
            if path.exists():
                disabled = migrate_notes_library(path, disabled)
                disabled = migrate_renamed_features(path, disabled)
        self.disabled.clear()
        self.disabled.update(disabled)
        self.path = path


    def feature_overrides(self):
        """Return explicit per-engine personal choices, including matching defaults."""
        result = {}
        for (section, key), value in self.feature_settings_store().overrides().items():
            if section == 'FeatureOverrides' and key.endswith('_bool'):
                if value.lower() in ('true', 'false'):
                    result[key.removesuffix('_bool')] = value.lower() == 'true'
        return result


    def _effective_disabled_features(self, store, *, fallback=None):
        disabled = self.default_disabled_features() if fallback is None else set(fallback)
        # Preserve the old selection if migration cannot publish; retry next launch.
        try:
            legacy = store.overrides().get(('FeatureDefaults', 'disabled_list-str'))
        except (OSError, UnicodeError, Error):
            return disabled
        if legacy is not None:
            try:
                values = json.loads(legacy)
                if isinstance(values, list) and all(isinstance(name, str) for name in values):
                    disabled = set(values)
            except ValueError:
                pass
        for name, enabled in self.feature_overrides().items():
            if enabled:
                disabled.discard(name)
            else:
                disabled.add(name)
        return disabled


    def _migrate_feature_overrides(self, store):
        from .settings import migration_ledger
        def migrate():
            overrides = store.overrides()
            identity = 'FeatureDefaults', 'disabled_list-str'
            if identity not in overrides:
                return
            values = json.loads(overrides[identity])
            if not isinstance(values, list) or not all(isinstance(name, str) for name in values):
                raise ValueError('Invalid legacy feature selection; personal file preserved')
            disabled = set(values)
            # Legacy snapshots cannot tell deliberate matching values from untouched
            # features. Preserve differences and let matching choices inherit again.
            changes = {identity: None}
            for name in disabled ^ self.default_disabled_features():
                key = 'FeatureOverrides', name + '_bool'
                if key not in overrides:
                    changes[key] = 'false' if name in disabled else 'true'
            store.save(changes)
        migration_ledger(store).run('feature-overrides-v2', migrate)


    def _migrate_notes_library(self, store):
        from .settings import migration_ledger
        def migrate():
            key = 'FeatureOverrides', 'notes_library_bool'
            if key not in store.overrides():
                disabled = self._effective_disabled_features(store)
                if ('text_editor' in disabled) != ('notes_library' in disabled):
                    store.save({key: str('text_editor' not in disabled).lower()})
        migration_ledger(store).run('notes-library-feature-v1', migrate)

    def save(self, changes=None):
        if self.layered:
            store = self.feature_settings_store()
            fields = ({('FeatureOverrides', name + '_bool'): None if enabled is None else str(enabled).lower()
                       for name, enabled in changes.items()} if changes is not None else
                      {key: None for key in store.overrides() if key[0] == 'FeatureOverrides'})
            if changes is None:
                fields['FeatureDefaults', 'disabled_list-str'] = None
            store.save(fields)
            return
        if self.path is not None:
            save_disabled(self.path, self.disabled)


# Legacy unlayered feature selection: [Features] disabled in preferences.ini.

def _read(path, *, saving=False):
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding='utf-8') as stream:
            parser.read_file(stream)
    except FileNotFoundError:
        pass
    except (configparser.Error, UnicodeError):
        backup = path.with_name(path.name + '.broken-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        try:
            path.replace(backup)
        except OSError:
            if saving:
                raise
            logging.warning('Cannot read feature preferences at %s; using defaults and keeping the original file.', path)
        else:
            logging.warning('Malformed feature preferences preserved at %s; using defaults.', backup)
        return configparser.ConfigParser(interpolation=None)
    except OSError:
        if saving:
            raise
        logging.warning('Cannot read feature preferences at %s; using defaults.', path)
        return configparser.ConfigParser(interpolation=None)
    return parser


def load_disabled(path):
    parser = _read(path)
    return set(parser.get('Features', 'disabled', fallback='').split())


def read_legacy_disabled(path):
    """Read a migration source without recovery or fallback on read failure.

    None means no source exists. Parse and access errors must leave migration
    pending; treating them as an empty selection would discard saved choices.
    The forgiving load_disabled API remains available to unlayered hosts.
    """
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with path.open(encoding='utf-8') as stream:
            parser.read_file(stream)
    except FileNotFoundError:
        return None
    return set(parser.get('Features', 'disabled', fallback='').split())


def save_disabled(path, disabled):
    parser = _read(path, saving=True)
    if not parser.has_section('Features'):
        parser.add_section('Features')
    parser.set('Features', 'disabled', '\n'.join(sorted(disabled)))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    stream = StringIO()
    parser.write(stream)
    atomic_write_bytes(path, stream.getvalue().encode('utf-8'))


def migrate_renamed_features(path, disabled, renamed=None):
    """Apply feature id renames once each in legacy unlayered settings."""
    from .migrations import RENAMED_FEATURES, rename_disabled
    pending = [(migration, renames) for migration, renames in (RENAMED_FEATURES if renamed is None else renamed)]
    parser = _read(path, saving=True)
    pending = [(migration, renames) for migration, renames in pending
               if parser.get('Migrations', migration, fallback='false').lower() != 'true']
    if not pending:
        return disabled
    for _, renames in pending:
        disabled = rename_disabled(disabled, renames)
    for section in ('Migrations', 'Features'):
        if not parser.has_section(section):
            parser.add_section(section)
    for migration, _ in pending:
        parser.set('Migrations', migration, 'true')
    parser.set('Features', 'disabled', '\n'.join(sorted(disabled)))
    stream = StringIO()
    parser.write(stream)
    atomic_write_bytes(path, stream.getvalue().encode('utf-8'))
    return disabled


def migrate_notes_library(path, disabled):
    """Seed the split library preference once in legacy unlayered settings."""
    parser = _read(path, saving=True)
    if parser.get('Migrations', 'notes_library', fallback='false').lower() == 'true':
        return disabled
    disabled = set(disabled)
    if 'text_editor' in disabled:
        disabled.add('notes_library')
    if not parser.has_section('Migrations'):
        parser.add_section('Migrations')
    parser.set('Migrations', 'notes_library', 'true')
    if not parser.has_section('Features'):
        parser.add_section('Features')
    parser.set('Features', 'disabled', '\n'.join(sorted(disabled)))
    stream = StringIO()
    parser.write(stream)
    atomic_write_bytes(path, stream.getvalue().encode('utf-8'))
    return disabled
