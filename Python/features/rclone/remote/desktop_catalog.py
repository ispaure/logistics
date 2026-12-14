"""Non-secret desktop session destinations; credentials remain memory-only."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from hashlib import sha256
from pathlib import Path

from commonUtils.persistence import atomic_write_json
from commonUtils.runtime.streams import read_up_to


def record_path(context):
    return Path(context).with_suffix('.session.json')


def read(context):
    value = _read(context)
    return (Path(value['package']), tuple(sorted(set(value['remotes'])))) if value else None


def _read(context):
    path = record_path(context)
    try:
        with path.open('rb') as stream:
            content = read_up_to(stream, 64 * 1024 + 1)
        if len(content) > 64 * 1024:
            return None
        value = json.loads(content)
        package, names = value['package'], value['remotes']
        if (value.get('schema') != 1 or not isinstance(package, str) or not Path(package).is_absolute()
                or not isinstance(names, list) or not 0 < len(names) <= 64
                or any(not isinstance(name, str) or not name or len(name) > 256 for name in names)):
            return None
        return value
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remember(context, package, names, *, state_identity=None, legacy_authority=None):
    path = record_path(context)
    package = str(Path(package).absolute())
    value = {'schema': 1, 'package': package, 'remotes': sorted(set(names))}
    authorities = {}
    if state_identity is not None:
        previous = _read(context) or {}
        if previous.get('package') != package:
            previous = {}
        pinned = previous.get('state_identity')
        if _digest(pinned):
            state_identity = pinned
        old = previous.get('state_authorities', {})
        if isinstance(old, dict):
            authorities = {name: identity for name, identity in old.items()
                           if 0 < len(name) <= 256 and _digest(identity)}
        for name in names:
            # An unchanged ZIP already has reader records under its legacy package hash.
            # Remotes added in later revisions get their own ID, scoped to this package.
            identity = (legacy_authority if not _digest(pinned) else
                        sha256(json.dumps([package, name]).encode()).hexdigest())
            authorities.setdefault(name, identity)
        active = set(names)
        # Prioritize active remotes while retaining recently removed names for reuse.
        retired = [(name, identity) for name, identity in authorities.items() if name not in active]
        authorities = dict(retired[-64:] + [(name, authorities[name]) for name in sorted(active)])
        value.update(state_identity=state_identity, state_authorities=authorities)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(path, value, max_bytes=64 * 1024)
    return state_identity, authorities


def _digest(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def contexts():
    from ..config.rclone_conf import get_rclone_config_dir
    return [path.with_suffix('') for path in sorted(get_rclone_config_dir().glob('*.session.json'))
            if read(path.with_suffix('')) is not None]


def forget(context):
    record_path(context).unlink(missing_ok=True)
