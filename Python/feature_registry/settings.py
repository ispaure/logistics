"""Desktop configuration: registered INI layers, their validation and personal reset.

Logistics owns the paths; commonUtils owns layered configuration mechanics.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
from contextlib import contextmanager
from dataclasses import dataclass
import shutil
import logging
from tempfile import TemporaryDirectory
from uuid import uuid4

from commonUtils.configuration.layered import LayeredSettings, register_settings
from commonUtils.configuration.settings import settings_path
from commonUtils.filesystem.links import is_junction
from commonUtils.persistence.publication import rename_exclusive
from services.personal_preferences import preferences_path

LEGACY_SETTINGS_MIGRATIONS = ('feature-enable-v1', 'feature-overrides-v2', 'blender-release-files-v1', 'text-editor-v1', 'git-options-v1')


def migration_ledger(store=None):
    from commonUtils.configuration.migrations import MigrationLedger
    root = preferences_path().parent
    if store is not None:
        # Explicit test/external stores retain their own metadata location.
        root = next((parent.parent for parent in store.personal.parents if parent.name == 'configuration'),
                    store.personal.parent)
    return MigrationLedger(root / 'state' / 'settings-migrations.ini')


def settings_store(path):
    path = Path(path).resolve()
    root = Path(__file__).resolve().parents[1]
    if path == settings_path().resolve():
        name = Path('commonUtils') / 'settings.ini'
    else:
        try:
            name = path.relative_to(root)
        except ValueError:
            if path == root.parent / 'launch_config.ini':
                name = Path('launch_config.ini')
            else:
                # Feature-owned external configuration retains its own storage.
                return LayeredSettings(path, preferences_path().parent / 'configuration' / path.name)
    return register_settings(path, preferences_path().parent / 'configuration' / personal_name(name))


# Packaged defaults that moved into another feature, and the personal file
# people's saved settings already use for them (relative to configuration/).
KEPT_PERSONAL_NAMES = {
    'features/reading/config/config.ini': 'features/books/config.ini',  # Books joined Reading
}


def personal_name(name):
    """Personal file name for packaged defaults at ``name`` (relative to Python/).

    Feature defaults live in ``features/<id>/config/``; their personal files keep
    the names people's settings already use, ``features/<id>/<file>.ini``.
    A sub-feature's ``features/<id>/subfeatures/<name>/config/<file>.ini`` is
    kept as ``features/<id>/subfeatures/<name>/<file>.ini`` the same way.
    Defaults that moved to another feature keep their earlier personal name
    (``KEPT_PERSONAL_NAMES``).
    """
    kept = KEPT_PERSONAL_NAMES.get(Path(name).as_posix())
    if kept is not None:
        return Path(kept)
    parts = Path(name).parts
    if len(parts) == 4 and parts[0] == 'features' and parts[2] == 'config':
        return Path(*parts[:2], parts[3])
    if len(parts) == 6 and parts[0] == 'features' and parts[2] == 'subfeatures' and parts[4] == 'config':
        return Path(*parts[:4], parts[5])
    return Path(name)


def feature_of(path):
    """The feature id owning packaged defaults at ``path``, or None."""
    path = Path(path).resolve()
    features = Path(__file__).resolve().parents[1] / 'features'
    try:
        parts = path.relative_to(features).parts
    except ValueError:
        return None
    return parts[0] if len(parts) > 1 else None


def initialize_settings():
    root = Path(__file__).resolve().parents[1]
    paths = [settings_path(), root / 'configFile.ini', root / 'maintenance.ini', root.parent / 'launch_config.ini']
    paths += [path for pattern in ('*/config.ini', '*/config/config.ini', '*/subfeatures/[!_]*/config/config.ini')
              for path in (root / 'features').glob(pattern)
              if path.relative_to(root / 'features').parts[0] != 'emulation']
    for path in paths:
        settings_store(path)
    from features.blender.installation.releases import initialize_release_settings
    initialize_release_settings()


@contextmanager
def reset_personal_configuration():
    """Replace personal overrides; roll back if publication/runtime reset fails.

    Completion metadata stays in state/, independently of resettable overrides.
    Only configuration/ is replaced, never the user-data root.
    """
    from commonUtils.persistence import atomic_write_bytes
    root = preferences_path().parent / 'configuration'
    root.parent.mkdir(parents=True, exist_ok=True)
    if root.is_symlink() or is_junction(root) or (root.exists() and not root.is_dir()):
        raise ValueError('Personal configuration must be a regular folder to reset it')
    ledger = migration_ledger()
    ledger_snapshot = ledger.path.read_bytes() if ledger.path.exists() else None
    with TemporaryDirectory(prefix='.settings-reset-', dir=root.parent) as workspace:
        replacement = Path(workspace) / 'replacement'
        # Keep recovery outside the auto-cleaned staging directory: a failed
        # rollback must never erase the only remaining copy of the old settings.
        backup = root.with_name('configuration.reset-backup-' + uuid4().hex)
        replacement.mkdir(mode=0o700)
        if root.exists():
            for path in root.rglob('*'):
                if path.is_symlink() or is_junction(path):
                    raise ValueError('Personal configuration contains a link; inspect it before resetting')
        identity = replacement.stat()
        def validate_published_root():
            current = root.lstat()
            if (root.is_symlink() or is_junction(root)
                    or (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino)):
                raise OSError('Personal configuration directory changed during reset.')
        previous = root.exists()
        published = False
        if previous:
            rename_exclusive(root, backup)
        try:
            rename_exclusive(replacement, root)
            published = True
            from .migrations import migration_ids
            ledger.complete(*LEGACY_SETTINGS_MIGRATIONS, *migration_ids())
            yield root
            validate_published_root()
        except BaseException:
            try:
                if published and (root.exists() or root.is_symlink()):
                    validate_published_root()
                    shutil.rmtree(root)
                if previous:
                    rename_exclusive(backup, root)
            except OSError as error:
                recovery = f' Previous settings are kept at {backup}' if previous else ''
                raise OSError('Could not restore personal configuration.' + recovery) from error
            if published:
                try:
                    if ledger_snapshot is None:
                        ledger.path.unlink(missing_ok=True)
                    else:
                        atomic_write_bytes(ledger.path, ledger_snapshot)
                except OSError as error:
                    restored = (f'Personal configuration was restored at {root}.' if previous else
                                'The previous empty configuration state was restored.')
                    raise OSError(f'{restored} Could not restore settings migration metadata at {ledger.path}; '
                                  'the reset may still be marked complete.') from error
            raise
        else:
            if previous:
                try:
                    shutil.rmtree(backup)
                except OSError:
                    logging.warning('Personal settings reset; obsolete configuration backup could not be removed: %s', backup)


@dataclass(frozen=True)
class ResetOutcome:
    refresh_errors: tuple[str, ...] = ()


def reset_personal_preferences(*, refresh_callbacks=()):
    """Commit storage/feature reset, then notify tools and refresh retained views.

    Storage/activation failures roll back and propagate. A view failure after
    commit is reported separately; it cannot undo a successful preference reset.
    Pending application edits and user documents remain owned by their views.
    """
    from commonUtils.configuration.monitor import settings_monitor
    from feature_registry.application import registry
    with reset_personal_configuration():
        registry.reset_feature_defaults()
    settings_monitor().notify()
    errors = []
    for refresh in refresh_callbacks:
        try:
            if refresh() is False:
                raise ValueError('A settings view could not reload')
        except Exception as error:
            errors.append(str(error))
    return ResetOutcome(tuple(errors))


def validate_configuration(path, values):
    feature = feature_of(path)
    if feature == 'git':
        from features.git.config.settings import validate
        validate(values)
    elif feature == 'lm':
        from features.lm.config.settings import validate
        validate(values)
    elif feature == 'reading':
        from features.reading.epub.reader.themes import THEMES
        for key, low, high in (('line_spacing_int', 100, 220), ('reading_width_int', 480, 1400)):
            if not low <= int(values.get(('Reader', key), low)) <= high:
                raise ValueError(f'{key}: choose a value between {low} and {high}')
        if values.get(('Reader', 'theme_mode'), 'sepia') not in THEMES:
            raise ValueError('Choose a supported reading theme')
    elif feature == 'text_editor':
        if not 1 <= int(values.get(('Editor', 'indent_width_int'), 4)) <= 16:
            raise ValueError('Indentation width must be between 1 and 16')
