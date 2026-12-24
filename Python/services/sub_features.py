"""Sub-features: optional parts of a feature that people can turn on or off on their own.

A sub-feature lives in ``features/<feature>/subfeatures/<name>/`` and has the
stable id ``<feature>.<name>``. Its ``__init__.py`` holds ``FEATURE_LABEL``,
``FEATURE_DESCRIPTION``, ``register()`` (its desktop declaration, the same
contribution types a feature uses) and, when it plugs behaviour into its
parent, ``install()``. A folder whose name starts with ``_`` is skipped, like a
feature, so renaming the folder hides the sub-feature everywhere.

This module is the portable half of the feature registry, shared by the
desktop and mobile apps:

* discovery of the sub-feature folders, without importing them;
* the published on/off state of each sub-feature, which the host sets (the
  desktop registry, or the mobile app from its preferences);
* ``ExtensionSlot``, the places a feature offers for its sub-features to fill.

A feature never imports its own sub-features. It asks one of its slots, and the
slot imports and installs each sub-feature that is present and on, once, the
first time it is asked. A sub-feature that is absent, hidden with ``_`` or off
contributes nothing, and the feature keeps working without it.
"""

from configparser import ConfigParser, Error
import importlib
from importlib.resources import files
import json
import logging
from pathlib import Path
import threading

FOLDER = 'subfeatures'
FEATURES_PACKAGE = 'features'
FEATURES_PATH = Path(__file__).resolve().parents[1] / FEATURES_PACKAGE
PACKAGED_DEFAULTS = FEATURES_PATH.parent / 'configFile.ini'

_lock = threading.RLock()
_states: dict[str, bool] = {}
_installed: set[str] = set()


def sub_feature_id(parent, name):
    """The stable id of sub-feature ``name`` of feature ``parent``."""
    return f'{parent}.{name}'


def split_id(feature_id):
    """``(parent, name)`` for a sub-feature id, or None for a feature id."""
    parent, separator, name = str(feature_id).partition('.')
    return (parent, name) if separator and parent and name and '.' not in name else None


def module_name(feature_id):
    parent, name = split_id(feature_id)
    return f'{FEATURES_PACKAGE}.{parent}.{FOLDER}.{name}'


def names(feature_path):
    """The sub-feature folder names of one feature, without importing them."""
    folder = Path(feature_path) / FOLDER
    if not folder.is_dir() or folder.is_symlink():
        return []
    return sorted(path.name for path in folder.iterdir()
                  if not path.name.startswith(('_', '.')) and path.is_dir() and not path.is_symlink()
                  and (path / '__init__.py').is_file())


def _packaged_names(folder):
    if not folder.is_dir():
        return []
    # Chaquopy keeps package code in the APK as bytecode. Its resource
    # reader can enumerate those packages without importing them.
    return sorted(path.name for path in folder.iterdir()
                  if not path.name.startswith(('_', '.')) and path.is_dir()
                  and any(path.joinpath(init).is_file() for init in ('__init__.py', '__init__.pyc')))


def discover(parent, features_path=None):
    """The ids of the sub-features present for ``parent``, in folder order."""
    if features_path is not None:
        parts = names(Path(features_path) / parent)
    else:
        root = files(FEATURES_PACKAGE)
        parts = (names(FEATURES_PATH / parent) if isinstance(root, Path)
                 else _packaged_names(root.joinpath(parent, FOLDER)))
    return [sub_feature_id(parent, name) for name in parts]


def packaged_default_disabled(path=None):
    """Sub-feature ids the packaged defaults turn off (``FeatureDefaults``)."""
    parser = ConfigParser(interpolation=None)
    try:
        with open(path or PACKAGED_DEFAULTS, encoding='utf-8') as stream:
            parser.read_file(stream)
        values = json.loads(parser.get('FeatureDefaults', 'disabled_list-str', fallback='[]'))
    except (OSError, UnicodeError, Error, ValueError):
        return set()
    if not isinstance(values, list):
        return set()
    return {value for value in values if isinstance(value, str) and split_id(value) is not None}


def set_enabled(feature_id, enabled):
    """Publish whether a sub-feature is on. The host calls this; unset means on."""
    with _lock:
        _states[feature_id] = bool(enabled)


def publish(states):
    """Publish several states at once: ``{sub-feature id: enabled}``."""
    with _lock:
        _states.update({name: bool(value) for name, value in states.items()})


def enabled(feature_id):
    with _lock:
        return _states.get(feature_id, True)


def reset_states():
    """Forget published states (tests and app reset); installed hooks stay."""
    with _lock:
        _states.clear()


def install(parent, features_path=None, *, include_off=False):
    """Install each present, enabled sub-feature of ``parent`` once.

    ``include_off`` also installs present sub-features that are off. Their slot
    values stay hidden from ordinary ``values()``; see ``ExtensionSlot``.
    """
    for feature_id in discover(parent, features_path):
        with _lock:
            if feature_id in _installed or not (include_off or enabled(feature_id)):
                continue
            _installed.add(feature_id)
        try:
            module = importlib.import_module(module_name(feature_id))
            hook = getattr(module, 'install', None)
            if callable(hook):
                hook()
        except Exception as error:
            # The parent keeps working without a sub-feature that cannot load.
            logging.warning('Sub-feature %s could not be installed: %s', feature_id, error)  # log-privacy: loading code, not content


class ExtensionSlot:
    """A place in a feature where its sub-features plug in behaviour.

    The feature creates the slot and asks it for ``values()``; a sub-feature's
    ``install()`` calls ``provide(owner, value)`` with its own id. Values of a
    sub-feature that is off are skipped, so turning it back on needs no restart.
    """

    def __init__(self, parent, name):
        self.parent = parent
        self.name = name
        self._entries = []

    def provide(self, owner, value):
        if split_id(owner) is None or split_id(owner)[0] != self.parent:
            raise ValueError(f'{owner} is not a sub-feature of {self.parent}')
        with _lock:
            if not any(entry == (owner, value) for entry in self._entries):
                self._entries.append((owner, value))

    def values(self, *, include_off=False):
        """Values of the sub-features that are on.

        ``include_off`` also returns those of present sub-features that are
        off, for checks that keep data whole (never to add behaviour).
        """
        install(self.parent, include_off=include_off)
        with _lock:
            return tuple(value for owner, value in self._entries if include_off or enabled(owner))

    def first(self, default=None):
        values = self.values()
        return values[0] if values else default

    def __repr__(self):
        return f'ExtensionSlot({self.parent!r}, {self.name!r})'
