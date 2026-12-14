# Feature and application infrastructure ownership

`Python/feature_registry/` loads the optional packages in `Python/features/`
and is never a feature itself. `application.registry` owns the live
`FeatureRegistry` (`registry.py`). `discovery.py` enumerates the public direct
packages of `features/` and reports failed imports. `contributions.py` declares
the host contract features fill in. See [feature organization](features.md).

`python3 dev.py architecture` treats the registry as infrastructure: any
feature may import it, and its own imports of a shell or a feature are
reviewed edges in `logistics_build/dev/architecture.json` like a feature's.

## Registry runtime ownership

`{preferences,dependencies,activation,catalog}.py` own migrations,
dependency order, once-per-owner initialization and category validation.
The registry caches declarations by module and keeps weak observers. Startup,
settings projections and feature toggles each use one discovered roster.
Independent registry tests inject loader, settings and discovery providers. commonUtils file types remain
process-owned. Check `test_feature_runtime.py`, `test_feature_registry.py` and
`test_feature_preferences.py`.

Run `python3 dev.py architecture` for static import and literal deferred factory
checks. Review new edges in `logistics_build/dev/architecture.json`. Mobile features accept
injected host services. Desktop presentation exceptions apply to declared owners.

`feature_registry.settings` registers configuration layers, validates them and resets
personal configuration. `preferences` loads feature selections, including
the legacy `preferences.ini` list; `services.personal_preferences` names that
file and the personal folder around it. `dependencies` accepts
identity and dependency accessors and computes the graph independently of
discovery or settings. The catalog wraps entries with their registered owner.
Activation validates hooks before any startup side effects and tracks completed
initializers per registry. Rejected enablement restores the active type rules.

## Trace a feature toggle

Start at `FeatureRegistry.set_feature_enabled` in `feature_registry/registry.py`.
The registry resolves the selected feature group and checks hard dependencies.
`FeatureActivation.activate` validates its startup hooks and registers formats
before calling any initializer. `PreferenceState.save` writes the personal
choice. The registry restores the previous selection and format enablement if
the change fails, and notifies page observers after a successful save.
