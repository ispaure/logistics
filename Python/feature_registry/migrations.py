"""Carry stored on/off choices across feature id changes.

When a feature becomes a sub-feature (``fuse`` → ``rclone.fuse``) or several
features are bundled, people keep their choices: the personal
``FeatureOverrides`` entry moves to the new id, and the application default
list (``FeatureDefaults`` ``disabled_list-str``) names the new id instead of the
old one. Each rename set runs once, recorded in the settings migration ledger,
so a later choice stored under a reused id (a bundle that keeps the old
feature's id) is never moved again.

When several features merge into one id (``books``, ``comics`` and ``pdf`` →
``reading``), or a feature joins one that keeps its id (``media`` → ``video``,
listed with ``video`` → ``video``), the merged feature stays on if any of them
was on: it is off by default only when all of them were off by default, and a
person who had stored a choice for any of them gets the merged result stored
for the new id.
"""

import json

# (migration id, {old feature id: new feature or sub-feature id}), oldest first.
# Renames apply in one step: a new id is never also an old id in the same set,
# except a feature that keeps its own id while others join it (``'video': 'video'``).
RENAMED_FEATURES: tuple[tuple[str, dict[str, str]], ...] = (
    ('fuse-sub-feature-v1', {'fuse': 'rclone.fuse'}),
    # System Tools became a bundle; its own old switch now belongs to Maintenance.
    ('system-tools-bundle-v1', {'system_tools': 'system_tools.maintenance',
                                'file_tools': 'system_tools.file_tools',
                                'bulk_rename': 'system_tools.bulk_rename'}),
    # Books, Comics and PDF became Reading; Calibre became its sub-feature.
    ('reading-bundle-v1', {'books': 'reading', 'comics': 'reading', 'pdf': 'reading',
                           'calibre': 'reading.calibre'}),
    # Media Tools joined the Video Player, which keeps its id.
    ('video-media-bundle-v1', {'media': 'video', 'video': 'video'}),
)

DISABLED = 'FeatureDefaults', 'disabled_list-str'


def override_key(name):
    return 'FeatureOverrides', name + '_bool'


def merged_ids(renames):
    """``{new id: [ids merged into it]}``, the members in declaration order."""
    if any(renames.get(new, new) != new for new in renames.values()):
        raise ValueError('Feature renames must not chain within one migration')
    groups = {}
    for old, new in renames.items():
        groups.setdefault(new, []).append(old)
    return groups


def rename_disabled(disabled, renames):
    """A set of switched-off ids after renames: a merged id is off only when all its members were off."""
    groups = merged_ids(renames)
    result = {name for name in disabled if name not in renames}
    for new, members in groups.items():
        if all(member in disabled for member in members):
            result.add(new)
    return result


def renamed_list(value, renames):
    """A stored JSON list of feature ids with old ids replaced, or None if unchanged or invalid."""
    try:
        names = json.loads(value)
    except (TypeError, ValueError):
        return None
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        return None
    renamed = sorted(rename_disabled(set(names), renames))
    return json.dumps(renamed) if renamed != sorted(set(names)) else None


def _parse(value):
    return str(value).strip().lower() == 'true'


def rename_choices(store, renames):
    """Move stored choices from old ids to new ids in both scopes; idempotent.

    A choice already stored under a new id that nothing merges into wins over the old one.
    """
    groups = merged_ids(renames)
    overrides = store.overrides()
    defaults = store.safe_values('application').get(DISABLED)
    try:
        default_off = set(json.loads(defaults)) if defaults is not None else set()
    except (TypeError, ValueError):
        default_off = set()
    changes = {}
    for new, members in groups.items():
        stored = [member for member in members if override_key(member) in overrides]
        if not stored:
            continue
        if override_key(new) not in overrides or new in members:
            if len(members) == 1:
                value = overrides[override_key(members[0])]
            else:
                on = any(_parse(overrides[override_key(member)]) if member in stored else member not in default_off
                         for member in members)
                value = 'true' if on else 'false'
            changes[override_key(new)] = value
        for member in stored:
            if member != new:
                changes[override_key(member)] = None
    # A personal copy of the default list exists only before 'feature-overrides-v2'.
    if DISABLED in overrides:
        renamed = renamed_list(overrides[DISABLED], renames)
        if renamed is not None:
            changes[DISABLED] = renamed
    if changes:
        store.save(changes)
    renamed = renamed_list(defaults, renames) if defaults is not None else None
    if renamed is not None:
        store.save({DISABLED: renamed}, scope='application')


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
