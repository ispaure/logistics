"""Carry stored on/off choices across feature id changes.

When a feature becomes a sub-feature (``fuse`` → ``rclone.fuse``) or several
features are bundled, people keep their choices: the personal
``FeatureOverrides`` entry moves to the new id, and the application default
list (``FeatureDefaults`` ``disabled_list-str``) names the new id instead of the
old one. Each rename set runs once, recorded in the settings migration ledger,
so a later choice stored under a reused id (a bundle that keeps the old
feature's id) is never moved again.
"""

import json

# (migration id, {old feature id: new feature or sub-feature id}), oldest first.
# Renames apply in one step: a new id is never also an old id in the same set.
RENAMED_FEATURES: tuple[tuple[str, dict[str, str]], ...] = (
    ('fuse-sub-feature-v1', {'fuse': 'rclone.fuse'}),
    # System Tools became a bundle; its own old switch now belongs to Maintenance.
    ('system-tools-bundle-v1', {'system_tools': 'system_tools.maintenance',
                                'file_tools': 'system_tools.file_tools',
                                'bulk_rename': 'system_tools.bulk_rename'}),
)

DISABLED = 'FeatureDefaults', 'disabled_list-str'


def override_key(name):
    return 'FeatureOverrides', name + '_bool'


def renamed_list(value, renames):
    """A stored JSON list of feature ids with old ids replaced, or None if unchanged or invalid."""
    try:
        names = json.loads(value)
    except (TypeError, ValueError):
        return None
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        return None
    renamed = sorted({renames.get(name, name) for name in names})
    return json.dumps(renamed) if renamed != sorted(set(names)) else None


def rename_choices(store, renames):
    """Move stored choices from old ids to new ids in both scopes; idempotent.

    A choice already stored under the new id wins over the old one.
    """
    if set(renames) & set(renames.values()):
        raise ValueError('Feature renames must not chain within one migration')
    overrides = store.overrides()
    changes = {}
    for old, new in renames.items():
        if override_key(old) in overrides:
            if override_key(new) not in overrides:
                changes[override_key(new)] = overrides[override_key(old)]
            changes[override_key(old)] = None
    # A personal copy of the default list exists only before 'feature-overrides-v2'.
    if DISABLED in overrides:
        renamed = renamed_list(overrides[DISABLED], renames)
        if renamed is not None:
            changes[DISABLED] = renamed
    if changes:
        store.save(changes)
    defaults = store.safe_values('application').get(DISABLED)
    renamed = renamed_list(defaults, renames) if defaults is not None else None
    if renamed is not None:
        store.save({DISABLED: renamed}, scope='application')


def rename_disabled(disabled, renames):
    """The legacy unlayered selection (a set of disabled ids) after renames."""
    return {renames.get(name, name) for name in disabled}


def migrate_feature_ids(store, *, ledger=None, renamed=None):
    """Apply each pending rename set once; return the migration ids that ran."""
    from .settings import migration_ledger
    ledger = ledger or migration_ledger(store)
    ran = []
    for migration, renames in (RENAMED_FEATURES if renamed is None else renamed):
        if ledger.run(migration, lambda renames=renames: rename_choices(store, renames)):
            ran.append(migration)
    return ran


def migration_ids():
    return tuple(migration for migration, _ in RENAMED_FEATURES)
