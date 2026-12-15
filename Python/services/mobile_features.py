"""Portable mobile feature catalogue and all-enabled preference baseline.

Mobile ships selected feature modules rather than desktop registration/UI hooks.
These device-local choices control admission, not packaging or stored data.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from importlib import import_module
from pathlib import PurePosixPath
import json

from services import sub_features as sub_feature_slots
from services.documents.mobile_formats import classify_document


@dataclass(frozen=True)
class MobileFeature:
    name: str
    label: str
    description: str
    members: tuple[str, ...] = ()

    @property
    def names(self):
        return self.members or (self.name,)


FEATURES = (
    MobileFeature('notes_library', 'Notes Library', 'Read, edit and organize local and LocalCrypt notes.'),
    MobileFeature('text_editor', 'Text Editor', 'Create, read and edit text, Markdown and source files.'),
    MobileFeature('notebooks', 'Notebooks', 'Create and draw in reMarkable (.rmdoc) notebooks.'),
    MobileFeature('reading', 'Reading', 'Read EPUB books, comic archives and PDFs and browse the Books & Comics library.'),
    MobileFeature('archives', 'Archives', 'Browse, create, edit and extract on-device archives.'),
    MobileFeature('images', 'Image Tools', 'View images and use Burst camera on supported devices.'),
    MobileFeature('video', 'Video Player', 'Play Local, LocalCrypt and remote/crypt video, including MP4, MKV and AVI.'),
    MobileFeature('lm', 'LM Chat', 'Conversations with your configured language-model server.'),
    MobileFeature('rclone', 'rclone', 'Cloud connections, network shares, encrypted storage and transfers. Local files remain available.'),
)
BY_NAME = {name: feature for feature in FEATURES for name in feature.names}
KIND_FEATURES = {'text': 'text_editor', 'markdown': 'text_editor', 'epub': 'reading',
                 'comic': 'reading', 'pdf': 'reading', 'notebook': 'notebooks', 'image': 'images', 'video': 'video'}
# Former feature ids a stored selection may still name: (old ids, new id). The new
# id is off only when every old id was off, so nobody loses a reader they used.
MERGED_FEATURES = ((('media',), 'video'), (('books', 'comics', 'pdf'), 'reading'))


def disabled_features(value):
    names = json.loads(value)
    if isinstance(names, list) and all(isinstance(name, str) for name in names) and len(names) == len(set(names)):
        names = merged_names(names)
    if (not isinstance(names, list) or any(not isinstance(name, str) or name not in BY_NAME for name in names)
            or len(names) != len(set(names))):
        raise ValueError('Invalid mobile feature selection.')
    return set(names)


def merged_names(names):
    """A stored list of switched-off ids with former ids replaced by the feature that holds them now."""
    names = list(names)
    for old, new in MERGED_FEATURES:
        present = [name for name in names if name in old]
        if present:
            names = [name for name in names if name not in old]
            if len(present) == len(old) and new not in names:
                names.append(new)
    return names


def selection_preferences(preferences):
    """Scene windows share feature selection while retaining their other settings."""
    return getattr(preferences, 'feature_preferences', preferences)


def enabled(preferences, name):
    if name not in BY_NAME:
        raise ValueError('Unknown mobile feature: ' + name)
    return name not in disabled_features(selection_preferences(preferences).values.get('disabled_features', '[]'))


def group_enabled(preferences, name):
    return all(enabled(preferences, member) for member in BY_NAME[name].names)


@dataclass(frozen=True)
class MobileSubFeature:
    """A part of a feature with its own switch, shown under "Sub-features"."""
    name: str
    label: str
    description: str


def sub_features(name):
    """The sub-features shipped for a mobile feature (and its group members)."""
    parts = []
    for member in BY_NAME[name].names:
        for feature_id in sub_feature_slots.discover(member):
            try:
                module = import_module(sub_feature_slots.module_name(feature_id))
            except Exception:
                continue
            label = getattr(module, 'FEATURE_LABEL', '') or feature_id.rsplit('.', 1)[-1].replace('_', ' ').title()
            parts.append(MobileSubFeature(feature_id, label, getattr(module, 'FEATURE_DESCRIPTION', '')))
    return tuple(parts)


def sub_feature_choices(value):
    """Stored sub-feature choices: ``{"<feature>.<name>": true|false}``, explicit only."""
    choices = json.loads(value)
    if (not isinstance(choices, dict) or any(sub_feature_slots.split_id(key) is None or type(choice) is not bool
                                             for key, choice in choices.items())):
        raise ValueError('Invalid mobile sub-feature selection.')
    return choices


def sub_feature_choice(preferences, feature_id):
    """The sub-feature's own choice: stored, else the packaged default (on unless declared off)."""
    values = selection_preferences(preferences).values
    choices = sub_feature_choices(values.get('sub_features', '{}'))
    if feature_id in choices:
        return choices[feature_id]
    return feature_id not in sub_feature_slots.packaged_default_disabled()


def sub_feature_stored(preferences, feature_id):
    return feature_id in sub_feature_choices(selection_preferences(preferences).values.get('sub_features', '{}'))


def sub_feature_enabled(preferences, feature_id):
    """On only while its parent feature is on and its own choice is on."""
    parent, _ = sub_feature_slots.split_id(feature_id)
    return (parent in BY_NAME and enabled(preferences, parent)
            and sub_feature_choice(preferences, feature_id))


def publish_sub_features(preferences):
    """Tell the portable sub-feature slots which shipped sub-features are on."""
    states = {}
    for feature in FEATURES:
        for member in feature.names:
            for feature_id in sub_feature_slots.discover(member):
                states[feature_id] = sub_feature_enabled(preferences, feature_id)
    sub_feature_slots.publish(states)
    return states


def document_feature(name='', kind=None):
    if kind == 'archive':
        return 'archives'
    document = classify_document(PurePosixPath(str(name)))
    if document.kind == 'zip':
        return 'reading'
    if document.kind in (None, 'text') and kind in KIND_FEATURES:
        return KIND_FEATURES[kind]
    return KIND_FEATURES.get(document.kind)


def session_enabled(preferences, session):
    opener = getattr(session, 'history_opener', None) or {}
    feature = ('notes_library' if getattr(session, 'provider', None) == 'notes-library'
               or opener.get('kind') == 'notes' else document_feature(session.title, session.kind))
    if feature is not None and not enabled(preferences, feature):
        return False
    source = (getattr(session, 'source', None) or getattr(session, 'history_source', None)
              or getattr(session, 'cache_source', None))
    return not (source and source.get('type') != 'local' and not enabled(preferences, 'rclone'))
