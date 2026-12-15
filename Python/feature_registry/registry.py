"""
Feature discovery, dependency handling, initialization, and contribution aggregation for Logistics.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
import weakref
from dataclasses import dataclass, replace
from pathlib import Path
from types import ModuleType

from commonUtils.runtime.diagnostics import Severity, log
from commonUtils.ui.features import Feature as CommonFeature
from feature_registry.contributions import (
    BrowserExtensionContribution,
    DebugActionContribution,
    DocumentLauncherContribution,
    FolderFeatureContribution,
    LocalFolderSourceContribution,
    PageContribution,
    RegisteredContribution,
    RemoteFolderSourceContribution,
    SettingsContribution,
    WorkflowContribution,
)


from .discovery import (FEATURES_PACKAGE, FEATURES_PATH, SUB_FEATURES_FOLDER, get_feature_names as discover_feature_names,
                        load_named_features, load_sub_features)
from . import dependencies
from .activation import FeatureActivation
from .catalog import ContributionCatalog
from .preferences import PreferenceState


@dataclass(frozen=True)
class FeatureState:
    name: str
    label: str
    available: bool
    enabled: bool
    dependencies: tuple[str, ...]
    dependents: tuple[str, ...]
    members: tuple[str, ...] = ()
    error: str = ''
    description: str = ''
    # Sub-features: their parent's id, or the parent's sub-feature states.
    parent: str = ''
    sub_features: tuple['FeatureState', ...] = ()


@dataclass(frozen=True)
class _FeatureSelection:
    """Desired preferences, registration states and activation for one change."""

    disabled: set[str]
    registrations: dict[str, bool]
    activation_order: tuple[ModuleType, ...] = ()
    initialize_discovered: bool = False
    # None clears all personal feature overrides on save.
    overrides: dict[str, bool | None] | None = None


class FeatureRegistry:
    """Feature activation, preferences, declaration cache and observers per runtime.

    Optional loader/settings providers allow isolated registries without replacing
    application globals. Shared file-type machinery remains process-owned.
    """

    def __init__(self, *, feature_loader=None, settings_provider=None, features_path=None):
        self._features_path = features_path or (lambda: FEATURES_PATH)
        self._feature_loader = feature_loader
        self._settings_provider = settings_provider
        self.preferences = PreferenceState(lambda: self.feature_settings_store())
        self.activation = FeatureActivation()
        self.catalog = ContributionCatalog()
        self._listeners = []
        self._definitions = weakref.WeakKeyDictionary()

    @property
    def feature_root(self):
        """Physical application feature root used for discovery and owned guides."""
        return Path(self._features_path())

    def feature_settings_store(self):
        if self._settings_provider is not None:
            return self._settings_provider()
        from .settings import settings_store
        return settings_store(Path(__file__).resolve().parents[1] / 'configFile.ini')

    def default_disabled_features(self):
        return self.preferences.default_disabled_features()

    def set_feature_default(self, name, enabled):
        feature_map = self._get_feature_map()
        members = self._group_members(name, feature_map)
        disabled = self.default_disabled_features()
        if enabled:
            disabled.difference_update(self._required_features(members, feature_map))
        else:
            dependents = self._dependent_features(members, feature_map, feature_map.keys() - disabled)
            if dependents:
                raise ValueError('Disable these default dependent features first: ' + ', '.join(dependents))
            disabled.update(members)
        self.feature_settings_store().save(
            {('FeatureDefaults', 'disabled_list-str'): json.dumps(sorted(disabled))},
            scope='application',
        )
        self._notify_changed()

    def load_feature_preferences(self, path=None):
        self.preferences.load_feature_preferences(path)

    def feature_overrides(self):
        return self.preferences.feature_overrides()

    def reset_feature_defaults(self):
        """Remove personal choices and restore software defaults atomically."""
        feature_map = self._get_feature_map()
        defaults = self.default_disabled_features() if self.preferences.layered else set()
        selection = _FeatureSelection(
            disabled=defaults,
            registrations=self._registration_states(feature_map, defaults),
            initialize_discovered=True,
        )
        self._apply_feature_selection(feature_map, selection)

    def get_feature_names(self):
        return discover_feature_names(self._features_path())

    def load_features(self) -> list[ModuleType]:
        """Features, then the sub-features in each feature's ``subfeatures/`` folder."""
        if self._feature_loader is not None:
            return list(self._feature_loader())
        names = self.get_feature_names()
        return (load_named_features(names, FEATURES_PACKAGE)
                + load_sub_features(names, self._features_path(), FEATURES_PACKAGE))

    @staticmethod
    def sub_feature_parent(feature) -> str | None:
        """The parent feature id of a sub-feature module, or None for a feature."""
        parts = feature.__name__.split('.')
        if len(parts) == 4 and parts[0] == FEATURES_PACKAGE and parts[2] == SUB_FEATURES_FOLDER:
            return parts[1]
        return None

    def feature_path(self, name):
        """The folder of a feature or sub-feature id."""
        parent, separator, sub = name.partition('.')
        return self.feature_root / parent / SUB_FEATURES_FOLDER / sub if separator else self.feature_root / name

    def get_feature_definition(self, feature):
        """Return the cached register() declaration, or None for a module without one."""
        if isinstance(feature, str):
            feature = self._get_feature_map().get(feature)
            if feature is None:
                raise ValueError('Unknown feature')
        register = getattr(feature, 'register', None)
        if register is None:
            return None
        if not callable(register):
            raise TypeError(f"Feature '{feature.__name__}' register must be callable")
        if feature not in self._definitions:
            definition = register()
            if not isinstance(definition, CommonFeature):
                raise TypeError(f"Feature '{feature.__name__}' register() must return Feature")
            parent = self.sub_feature_parent(feature)
            if parent is not None:
                expected = f"{parent}.{feature.__name__.rsplit('.', 1)[-1]}"
                if definition.id != expected:
                    raise ValueError(f"Sub-feature '{feature.__name__}' must declare id '{expected}'")
            self._definitions[feature] = definition
        return self._definitions[feature]

    def _get_feature_name(self, feature: ModuleType) -> str:
        """Return the stable feature name for a feature module."""

        definition = self.get_feature_definition(feature)
        if definition is not None:
            return definition.id
        parent = self.sub_feature_parent(feature)
        name = feature.__name__.rsplit('.', 1)[-1]
        return f'{parent}.{name}' if parent is not None else name

    def _get_feature_label(self, feature: ModuleType) -> str:
        """Return the human-readable feature label used for grouping contributions."""

        definition = self.get_feature_definition(feature)
        if definition is not None:
            return definition.label
        label = getattr(feature, 'FEATURE_LABEL', None)
        return label if isinstance(label, str) and label else \
            self._get_feature_name(feature).rsplit('.', 1)[-1].replace('_', ' ').title()

    def _get_dependency_names(self, feature: ModuleType, attribute_name: str) -> tuple[str, ...]:
        """Return and validate one dependency metadata tuple from a feature."""

        dependency_names = getattr(feature, attribute_name, ())

        if not isinstance(dependency_names, (tuple, list)):
            raise TypeError(
                f"Feature '{feature.__name__}' {attribute_name} must be a tuple/list of feature names."
            )

        for dependency_name in dependency_names:
            if not isinstance(dependency_name, str) or not dependency_name:
                raise TypeError(
                    f"Feature '{feature.__name__}' {attribute_name} contains an invalid feature name."
                )

        return tuple(dependency_names)

    def get_feature_dependencies(self, feature: ModuleType) -> tuple[str, ...]:
        """Return hard dependencies declared by a feature; a sub-feature also needs its parent."""

        definition = self.get_feature_definition(feature)
        declared = definition.requires if definition is not None else self._get_dependency_names(feature, 'FEATURE_DEPENDENCIES')
        parent = self.sub_feature_parent(feature)
        return tuple(dict.fromkeys((parent, *declared))) if parent is not None else declared

    def get_feature_optional_dependencies(self, feature: ModuleType) -> tuple[str, ...]:
        """Return optional dependencies declared by a feature."""

        definition = self.get_feature_definition(feature)
        return definition.optional_requires if definition is not None else self._get_dependency_names(feature, 'FEATURE_OPTIONAL_DEPENDENCIES')

    def _get_feature_map(self) -> dict[str, ModuleType]:
        """Return loaded features indexed by stable feature ID."""

        feature_map = {}

        for feature in self.load_features():
            feature_name = self._get_feature_name(feature)

            if feature_name in feature_map:
                raise ValueError(f'Duplicate Logistics feature name: {feature_name}')

            feature_map[feature_name] = feature

        return feature_map

    def _is_feature_available(self, feature_name, feature_map):
        return dependencies.is_available(feature_name, feature_map, self.get_feature_dependencies)

    def is_feature_available(self, feature_name: str) -> bool:
        """
        Return whether a feature exists and all of its hard dependencies are available.

        Optional dependencies do not affect feature availability.
        """

        return self._is_feature_available(feature_name, self._get_feature_map())

    def get_available_features(self) -> list[ModuleType]:
        """Return features whose hard dependencies are all available."""

        return self._get_available_features(self._get_feature_map())

    def _get_available_features(self, feature_map) -> list[ModuleType]:
        """Filter one discovered roster without discovering features again."""

        return [
            feature
            for feature in feature_map.values()
            if self._is_feature_available(self._get_feature_name(feature), feature_map)
        ]

    def _log_unavailable_features(self, feature_map) -> None:
        """Log features skipped because one or more hard dependencies are unavailable."""
        for feature_name, feature in feature_map.items():
            if self._is_feature_available(feature_name, feature_map):
                continue

            dependencies = self.get_feature_dependencies(feature)
            missing = [
                dependency_name
                for dependency_name in dependencies
                if not self._is_feature_available(dependency_name, feature_map)
            ]

            log(
                Severity.WARNING,
                'Feature Registry',
                f'Skipping feature "{feature_name}". Missing hard dependencies: {", ".join(missing)}'
            )

    def _get_initialization_order(self, features: list[ModuleType]) -> list[ModuleType]:
        return dependencies.initialization_order(features, self._get_feature_name, self.get_feature_dependencies)

    def initialize_features(self) -> list[ModuleType]:
        """Register enabled types before initializing dependencies, once per session."""
        return self._initialize_discovered_features(self._get_feature_map())

    def _initialize_discovered_features(self, feature_map):
        self._log_unavailable_features(feature_map)
        available = self._get_available_features(feature_map)
        features = self._get_initialization_order(self._get_enabled_features(available))
        self._publish_sub_feature_states(feature_map, {self._get_feature_name(feature) for feature in features})
        self._activate_features(features)
        return features

    def _activate_features(self, features):
        return self.activation.activate(features, name_of=self._get_feature_name,
                                        definition_of=self.get_feature_definition)

    def get_enabled_features(self):
        return self._get_enabled_features(self.get_available_features())

    def _get_enabled_features(self, available, disabled=None):
        """Filter one available roster by preferences and enabled dependencies.

        A sub-feature is on only while its parent is on: the parent is one of its
        hard dependencies.
        """
        feature_map = {self._get_feature_name(feature): feature for feature in available}
        enabled = set(feature_map) - (self.preferences.disabled if disabled is None else disabled)
        # Remove consumers of disabled dependencies, including transitive consumers.
        while True:
            filtered = {name for name in enabled if all(dep in enabled for dep in
                        self.get_feature_dependencies(feature_map[name]))}
            if filtered == enabled:
                return [feature for feature in available if self._get_feature_name(feature) in enabled]
            enabled = filtered

    def is_feature_enabled(self, name):
        return any(self._get_feature_name(feature) == name for feature in self.get_enabled_features())

    def _sub_feature_names(self, members, feature_map):
        """The sub-features of ``members``, in discovery order."""
        return [name for name, feature in feature_map.items()
                if self.sub_feature_parent(feature) in members and name not in members]

    def _feature_groups(self, feature_map):
        """Present grouped engines together while preserving their runtime identities."""
        leaders = {}
        for name, feature in feature_map.items():
            group = getattr(feature, 'FEATURE_GROUP', None)
            if group is not None and (not isinstance(group, str) or not group):
                raise TypeError(f'{name} FEATURE_GROUP must be a feature name')
            leaders[name] = group if group in feature_map else name
        groups = {}
        for name, leader in leaders.items():
            if leaders[leader] != leader:
                raise ValueError('Feature groups must point directly to their visible leader')
            groups.setdefault(leader, []).append(name)
        return leaders, groups

    def get_feature_states(self):
        """Visible features; each lists its sub-features' states in ``sub_features``."""
        feature_map = self._get_feature_map()
        available = self._get_available_features(feature_map)
        enabled = {self._get_feature_name(feature) for feature in self._get_enabled_features(available)}
        leaders, groups = self._feature_groups(feature_map)
        states = {}
        for name, members in groups.items():
            parent = self.sub_feature_parent(feature_map[name]) or ''
            dependencies = tuple(dict.fromkeys(leaders.get(dependency, dependency)
                for member in members for dependency in self.get_feature_dependencies(feature_map[member])
                if dependency not in members and dependency != parent))
            dependents = tuple(dict.fromkeys(
                leaders[other] for other in self._dependent_features(members, feature_map, enabled)
            ))
            states[name] = FeatureState(name, self._get_feature_label(feature_map[name]),
                all(self._is_feature_available(member, feature_map) for member in members),
                all(member in enabled for member in members), dependencies, dependents, tuple(members),
                "; ".join(getattr(feature_map[member], 'FEATURE_LOAD_ERROR', '') for member in members).strip('; '),
                getattr(feature_map[name], 'FEATURE_DESCRIPTION', ''), parent)
        result = []
        for name, state in states.items():
            if state.parent:
                continue
            subs = tuple(states[sub] for sub in self._sub_feature_names(state.members, feature_map) if sub in states)
            result.append(replace(state, sub_features=subs) if subs else state)
        return result

    def subscribe(self, callback):
        """Observe session state changes without retaining UI instances."""
        reference = weakref.WeakMethod(callback) if getattr(callback, '__self__', None) is not None else weakref.ref(callback)
        self._listeners.append(reference)
        def unsubscribe(*args):
            if reference in self._listeners:
                self._listeners.remove(reference)
        return unsubscribe

    def _notify_changed(self):
        for reference in tuple(self._listeners):
            callback = reference()
            if callback is None:
                self._listeners.remove(reference)
            else:
                try:
                    callback()
                except Exception as error:
                    log(Severity.ERROR, 'Feature Registry', f'Cannot update a feature observer: {error}')

    def set_feature_enabled(self, name, enabled):
        """Persist an explicit choice, even when it matches the software default."""
        feature_map = self._get_feature_map()
        members = self._group_members(name, feature_map)
        selection = self._plan_feature_choice(name, enabled, feature_map, members)
        self._apply_feature_selection(feature_map, selection)

    def _plan_feature_choice(self, name, enabled, feature_map, members, *, defaults=None) -> _FeatureSelection | None:
        """Resolve a group choice against the current selection and dependency graph."""
        inherit = defaults is not None
        available = self._get_available_features(feature_map)
        available_names = {self._get_feature_name(feature) for feature in available}
        enabled_names = {self._get_feature_name(feature) for feature in self._get_enabled_features(available)}
        if not self.preferences.layered and all((member in enabled_names) == enabled for member in members):
            return None

        before = self.preferences.disabled
        overrides = dict.fromkeys(members, None if inherit else enabled)
        next_disabled = before.copy()
        required = set()
        available_group = all(member in available_names for member in members)
        if enabled and not (inherit and not available_group):
            if not available_group:
                raise ValueError(f'{name} has missing required dependencies')
            required = self._required_features(members, feature_map)
            next_disabled.difference_update(required)
            overrides.update({item: True for item in required & before if item not in members})
        else:
            dependents = self._dependent_features(members, feature_map, enabled_names)
            if dependents:
                leaders, _ = self._feature_groups(feature_map)
                labels = dict.fromkeys(self._get_feature_label(feature_map[leaders[item]]) for item in dependents)
                raise ValueError(f'Disable these dependent features first: {", ".join(labels)}')
            next_disabled.update(members)
            if inherit:
                next_disabled.difference_update(set(members) - defaults)

        # Sub-features follow their parent without changing their own stored choice.
        after = {self._get_feature_name(feature) for feature in self._get_enabled_features(available, next_disabled)}
        starting = required | (after - enabled_names)
        activation_order = tuple(self._get_initialization_order(
            [feature for item, feature in feature_map.items() if item in starting])) if starting else ()
        return _FeatureSelection(
            disabled=next_disabled,
            registrations={item: item in after for item in (after ^ enabled_names) | set(members) | required},
            activation_order=activation_order,
            initialize_discovered=inherit,
            overrides=overrides,
        )

    def _apply_feature_selection(self, feature_map, selection: _FeatureSelection | None):
        if selection is None:
            return

        before = self.preferences.disabled.copy()
        try:
            self.preferences.disabled.clear()
            self.preferences.disabled.update(selection.disabled)
            self._set_registrations(feature_map, selection.registrations)
            if selection.activation_order:
                self._activate_features(selection.activation_order)
            if selection.initialize_discovered:
                self._initialize_discovered_features(feature_map)
            self.preferences.save(selection.overrides)
        except Exception:
            self._restore_feature_selection(before, feature_map)
            raise
        self._notify_changed()

    def reset_feature_override(self, name):
        """Remove this visible feature's explicit choices; keep other overrides."""
        feature_map = self._get_feature_map()
        members = self._group_members(name, feature_map)
        defaults = self.default_disabled_features()
        enabled = all(member not in defaults for member in members)
        selection = self._plan_feature_choice(name, enabled, feature_map, members, defaults=defaults)
        self._apply_feature_selection(feature_map, selection)

    def _group_members(self, name, feature_map):
        if name not in feature_map:
            raise ValueError(f'Unknown feature: {name}')
        leaders, groups = self._feature_groups(feature_map)
        return groups[leaders[name]]

    def _required_features(self, members, feature_map):
        return dependencies.required_names(members, feature_map, self.get_feature_dependencies)

    def _dependent_features(self, members, feature_map, candidates):
        """Enabled features that need ``members``; their own sub-features simply follow them."""
        return [
            name for name, feature in feature_map.items()
            if name in candidates and name not in members
            and self.sub_feature_parent(feature) not in members
            and any(dependency in members for dependency in self.get_feature_dependencies(feature))
        ]

    def _set_registration_enabled(self, name, feature, enabled):
        definition = self.get_feature_definition(feature)
        if definition is not None:
            definition.set_enabled(enabled)
        else:
            from commonUtils.formats.registry import file_types
            file_types.set_owner_enabled(name, enabled)
        if self.sub_feature_parent(feature) is not None:
            from services import sub_features
            sub_features.set_enabled(name, enabled)

    def _registration_states(self, feature_map, disabled):
        enabled = {self._get_feature_name(feature)
                   for feature in self._get_enabled_features(self._get_available_features(feature_map), disabled)}
        return {name: name in enabled for name in feature_map}

    def _set_registrations(self, feature_map, registrations):
        for name, enabled in registrations.items():
            self._set_registration_enabled(name, feature_map[name], enabled)

    def _publish_sub_feature_states(self, feature_map, enabled):
        """Tell the portable sub-feature slots which sub-features are on."""
        from services import sub_features
        sub_features.publish({name: name in enabled for name, feature in feature_map.items()
                              if self.sub_feature_parent(feature) is not None})

    def _restore_feature_selection(self, disabled, feature_map):
        self.preferences.disabled.clear()
        self.preferences.disabled.update(disabled)
        self._set_registrations(feature_map, self._registration_states(feature_map, disabled))

    def get_feature_contributions(self):
        return self.catalog.get(self.get_enabled_features(), self.get_feature_definition)

    def _collect_contributions(self, attribute_name):
        return self.catalog.collect(self.get_feature_contributions(), attribute_name,
                                    self._get_feature_name, self._get_feature_label)

    def get_local_folder_sources(self) -> list[RegisteredContribution[LocalFolderSourceContribution]]:
        """Return all local-folder source contributions in deterministic order."""

        sources = self._collect_contributions('local_folder_sources')

        return sorted(
            sources,
            key=lambda registered: (
                registered.contribution.order,
                registered.contribution.name.casefold()
            )
        )

    def get_remote_folder_sources(self) -> list[RegisteredContribution[RemoteFolderSourceContribution]]:
        """Return all remote-folder source contributions in deterministic order."""

        sources = self._collect_contributions('remote_folder_sources')

        return sorted(
            sources,
            key=lambda registered: (
                registered.contribution.order,
                registered.contribution.name.casefold()
            )
        )

    def get_folder_features(self) -> list[RegisteredContribution[FolderFeatureContribution]]:
        """Return all folder-feature contributions."""

        return self._collect_contributions('folder_features')

    def get_debug_actions(self) -> list[RegisteredContribution[DebugActionContribution]]:
        """Return all debug-action contributions."""

        return self._collect_contributions('debug_actions')

    def get_workflows(self) -> list[RegisteredContribution[WorkflowContribution]]:
        """Return all contributed UI workflows."""

        return self._collect_contributions('workflows')

    def get_workflow(self, workflow_id: str) -> RegisteredContribution[WorkflowContribution]:
        """Return one contributed workflow and enforce globally unique workflow IDs."""

        matches = [
            registered
            for registered in self.get_workflows()
            if registered.contribution.workflow_id == workflow_id
        ]

        if not matches:
            raise ValueError(f'Unknown UI workflow: {workflow_id}')

        if len(matches) > 1:
            feature_names = ', '.join(
                sorted(registered.feature_name for registered in matches)
            )
            raise ValueError(
                f'Duplicate UI workflow ID "{workflow_id}" contributed by: {feature_names}'
            )

        return matches[0]

    def get_pages(self) -> list[RegisteredContribution[PageContribution]]:

        """Return all standalone page contributions, ordered by page order then name."""

        pages = self._collect_contributions('pages')

        return sorted(
            pages,
            key=lambda registered: (
                registered.contribution.order,
                registered.contribution.name.casefold()
            )
        )

    def get_browser_extensions(self) -> list[RegisteredContribution[BrowserExtensionContribution]]:
        """Return extensions installed into each Logistics browser host."""
        features = self.get_enabled_features()
        contributions = self.catalog.get(features, self.get_feature_definition)
        extensions = self.catalog.collect(contributions, 'browser_extensions',
                                          self._get_feature_name, self._get_feature_label)
        for feature in features:
            definition = self.get_feature_definition(feature)
            if definition is not None and definition.browser is not None:
                extensions.append(RegisteredContribution(definition.id, definition.label,
                    BrowserExtensionContribution(lambda host, definition=definition:
                        definition.install_browser(host.file_browser, host=host))))
        return extensions

    def get_settings(self):
        """Return lazy feature settings, with stable identities within each feature."""
        entries = self._collect_contributions('settings')
        seen = set()
        for entry in entries:
            key = (entry.feature_name, entry.contribution.settings_id)
            if key in seen:
                raise ValueError(f'Duplicate settings ID for {entry.feature_name}: {key[1]}')
            seen.add(key)
        return sorted(entries, key=lambda entry: (entry.contribution.order, entry.contribution.name.casefold()))

    def get_document_launchers(self) -> list[RegisteredContribution[DocumentLauncherContribution]]:
        """Return enabled editor categories and their lazy openers in navigation order."""
        return sorted(self._collect_contributions('document_launchers'),
                      key=lambda entry: (entry.contribution.order, entry.contribution.name.casefold()))


