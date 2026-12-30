# Test runner reference

Use [Testing Logistics](testing.md) to choose and run the smallest useful check.
This page explains execution details for broader runs, fixture work and CI.
Commands run from the checkout root; substitute `py` for `python3` on Windows.

## Selection and environments

`dev.py test desktop` discovers `Python/tests/` and every feature's
`tests/desktop/`; `dev.py test mobile` discovers `mobile_build/tests/` and every
feature's `tests/mobile/`. `test-structure.json` declares which central root
also runs which platform's feature tests (`"feature_tests"`), so direct runners,
CI and Build Manager select the same files. Linked features from other
repositories are skipped. Both recurse through their folders. Omit the filename
for the full selection, quote filename globs, or use repeatable
`--exact-file` repository-relative POSIX paths. A pattern and exact files cannot
be combined. Unknown paths, duplicate paths and empty selections fail.

Desktop uses root `.venv` and offscreen Qt. Mobile host tests use
`mobile_build/.venv` and `TOGA_BACKEND=toga_dummy`. On Windows, each environment's interpreter is under
`Scripts/python.exe` inside that environment. `--python PATH` overrides
the selected interpreter.
`--dry-run` prints the command and environment without executing tests.

## Stages, isolation and failure policy

Declare a file's default `TEST_STAGE = TestStage.REGRESSION` with
`commonUtils.testing.stages`; use `@stage(TestStage.SMOKE)` for class or method
overrides. Method overrides win. Embedded and non-Python sources use stage
comments. Keep ordered native journeys in one stage.

`test-structure.json` declares classified roots.
`python3 dev.py test-structure --inventory` lists source declarations.
`dev.py test desktop --inventory` and
`dev.py test bridge --profile smoke --inventory` select without runtime discovery.
The bridge inventory lists each Go test with its file's declared stage, and the
bridge runner uses those same cases for the selected profile.
Direct runners also accept repeated `--stage`.

Each Python file-stage runs in a fresh process, ordered by stage and path by
default, with a 300-second per-file deadline. Native acceptance preserves its
ordered journeys. The [profile table](testing.md#execution-stages-and-failure-policy)
explains smoke, daily and full selections.

Diagnostic mode continues independent work. Fast mode gates later stages on
smoke, stops on discovery failure and stops later owner environments after a
failed one. `--fail-fast` also stops at the first failure inside a file. Cleanup
still runs. JSON records unrun cases and JUnit marks them skipped with reasons.
`coverage_complete` describes execution of the selected scope; assess it together
with case outcomes and exit status.

## Parallel regressions and shared host budgets

Direct runs default to serial file-stage processes. Windows, Linux and macOS
can use 1, 2, 4 or 8 workers for the reviewed portable files in
`Python/tests/parallel_regressions.py`. macOS also runs the reviewed offscreen
Qt groups in parallel. Windows also admits reviewed commonUtils directory index
and browser files and Logistics Git and editor files.

```sh
python3 dev.py test shared --workers 4
# macOS host fixtures
python3 dev.py test mobile --workers 4
```

The direct runner accepts `--isolate-modules --workers 4`. With default ordering
in diagnostic mode, reviewed files run together within each stage, followed by
exclusive files in plan order. Fast mode, fail-fast, explicit ordering and
historical timing order retain their admission order. JSON and JUnit always
retain plan order. Audit fixture isolation and cancellation before adding files.
WebEngine, real media, provider integration, native windows, the shared Toga
replay and the Go bridge suite run exclusively. Cancellation gives a pooled
worker up to five seconds to retire supervised helpers before the runner cleans
up its Windows Job Object or POSIX process group.

Manager reservations coordinate participating processes across workflows. Defaults are
four slots per platform and half logical CPUs across the host, capped at eight.
Manager selects a tested pool within its reservation and the captured source's capabilities.
Direct pools require manual coordination. Hosted Windows, Fedora and macOS use
up to two workers, capped by available CPUs. Fedora pools the portable files.

On macOS the full desktop suite is two steps. `logistics-pooled` runs the
reviewed files with the reserved workers. `logistics` runs every other file one
at a time and reserves a single worker, so other platforms can use the rest.
Local plans let the two steps take turns; if one fails, the other still
reports. The steps select files with `--file-group pooled` and
`--file-group exclusive`. Older selected revisions keep one step.

On macOS, seven reviewed mobile-host files use workers with the dummy Toga
backend. They cover editor picking, notebook storage, Notes Library panels,
Android Back handling, reader opening and workspace navigation. Simulator and device tests retain their own gates.

## Shared-library test matrix

```sh
python3 dev.py test shared
python3 dev.py test shared test_streams.py
python3 dev.py test shared 'test_native*browser*.py' --dry-run
```

The full matrix runs commonUtils Qt/portable tests in `.venv` and replays selected
`tests/native/test_native*.py` in `mobile_build/.venv` with dummy Toga. Portable-only
selections need only desktop setup. `test_qt_mobile_host.py` stays in the Qt leg.
Use `--python PATH` for Qt and `--native-python PATH` for Toga. Required missing
toolkits fail. The replay overlaps Qt coverage.

Watcher tests need filesystem notifications. Loopback fixtures and Qt WebEngine need
host socket and process capabilities. Recheck permission-related failures with disposable
profiles and the required capabilities. Keep `PLAYWRIGHT_BROWSERS_PATH` consistent
between installation and testing because test caches are isolated. Full mobile release
plans require Node and Playwright before host tests. Configure the manager's Node,
Node modules and optional Chrome fields (or `LOGISTICS_NODE`, `NODE_PATH`,
`LOGISTICS_CHROME`). Leave Chrome empty for Playwright's installed Chromium.
The prepared plan captures these paths, and its prerequisite checks the existing
installation before running tests. Developer runs retain optional browser skips.

## Provider and feature prerequisites

`test_local_crypt*.py` covers synthetic encrypted resources. A missing pinned
rclone skips optional CLI cases. Any nonempty `LOGISTICS_REQUIRE_LOCALCRYPT_TESTS`
makes that prerequisite mandatory. The platform runner's `--install` provisions
pinned rclone with archive and executable hash checks. Daily covers standard
encrypted rename/batching and empty/populated startup; full adds alternate
encryption modes, exhaustive Help sweeps and packaged Help navigation.

Use `test_git_ui*.py` for Git UI and `test_git_watchers.py` for notifications.
LM attachment tests in `test_lm_ui.py` require localhost access; their behavior
and owner trace belong in the [LM developer guide](../../features/lm/development/development.md).
Check the feature guide for other prerequisites before treating a skip as
successful coverage.

## Timing reports and fixtures

Standalone Python regression runs save per-environment JSON in `tmp/evidence/test-timings/`.
The desktop platform runner puts these reports alongside the other evidence for its run.
Direct runners accept `--report PATH`; otherwise reports go to
`tmp/evidence/test-timings/`. File times include imports and fixture/process
overhead. Case times include case setup and cleanup. Every test, file and
not-run row carries an `owner` taken from where the file lives: the feature ID
for a feature's tests, or the root's owner and first folder for central tests
(`logistics/tooling`, `mobile-host/documents`). A run ends with time by owner:
file count, whole-file seconds and the slowest file. Build Manager's progress
tree groups files by folder, so a feature's files appear together under their
repository path. Reports checkpoint completed
work and reject missing or mismatched case evidence. `complete` describes runner
completion. Go bridge stage results appear on the console.

Use `python3 dev.py test <suite> [filename] --timings REPORT.json` to order one Python
leg using a previous report from the same root, interpreter, platform and backend.
Run shared legs separately when supplying history. Compare before/after IDs,
outcomes and file durations under matched conditions. Keep data-loss, encryption
and recovery coverage when reducing fixture cost. See [fixture selection](adding-tests.md).

## Test folders

A feature's tests live in `Python/features/<id>/tests/desktop/` and
`tests/mobile/` ([feature tests](../architecture/features.md#feature-tests)).
The central roots hold tests that no single feature owns, grouped by owner:

| Desktop suite, `Python/tests/` | Holds |
| --- | --- |
| `desktop_shell/` (`browser/`) | Main window, rail, tabs, document hosting and the folder browser |
| `documents/` | Document storage, protection, progress and reader state shared by features |
| `feature_registry/` | Registry, feature discovery and activation |
| `services/` | Host services: folder catalog and policy, directory index, location cache, sealing, licenses and updates |
| `ui_toolkit/` | Shared Qt controls, editor chrome, dialogs and drops |
| `mobile_host/` | Mobile host behavior checked in the desktop environment: workspace policy, browser columns and the Markdown WebView DOM checks |
| `mobile_runtime/` | The flat portable `test_mobile_*.py` contracts and fixtures that the embedded runtime smoke also runs |
| `support/` | Shared fixtures such as `local_crypt_fixture.py` |
| `tooling/` | Build, runner, documentation and policy checks |
| `platform/` | Platform check scripts |

| Mobile suite, `mobile_build/tests/` | Holds |
| --- | --- |
| `mobile_host/` (`browser/`, `documents/`, `editing/`, `native/`, `reading/`, `workspace/`) | The Toga host application |
| `documents/` | Document behavior shared by several mobile features |
| `mobile_storage/` | App storage, reset and private sessions |
| `tooling/` (`native/`) | Packaging, deployment and native acceptance tooling |
| `support/` | Shared Toga fixtures (`mobile_app()`) |

The runners (`run_regressions.py`, `parallel_regressions.py`,
`regression_timing.py`, `suite_roots.py`), `mobile_runtime_smoke.py`,
`native_ui_smoke.py` and the comparison scripts stay at the root of
`Python/tests/`. Desktop test packages import as `tests.<owner>` or
`features.<id>.tests.desktop`; mobile folders have no `__init__.py` and import
shared fixtures from `mobile_build.tests.support`.

`python3 dev.py architecture` skips the folders listed in `test_paths` of
`logistics_build/dev/architecture.json` (`features/*/tests`), so a test may
import its own feature, other features and the hosts. Product code keeps its
boundaries. Mobile source manifests reject test folders, so no test ships in
the app.

Check [staging](../../../mobile_build/tools.py?checkout) and
[runtime smoke](../../../Python/tests/mobile_runtime_smoke.py?checkout) before moving
the flat portable modules in `mobile_runtime/`: the testbed payload stores them
flat by name.
See the [shared test folder map](../../../Python/commonUtils/docs/development/reference/tests/tests.md?checkout)
for commonUtils.

## CI, release gates and advanced validation

Windows runs native Qt startup with the `windows` plugin before offscreen regressions.
Use physical hardware for mixed-DPI monitor crossings. See [platform checks](platform-checks.md)
for hosted deadlines and diagnostics. Manager runs fresh smoke before regression and extended
phases. Full mobile release plans also run architecture, toolchain, hygiene and lint on captured source.
[Source releases](../build-release/releasing.md) require all desktop platform and archive
checks, Android/iOS native acceptance and both embedded runtime gates. Each
managed mobile platform runs fresh smoke for its host suites before their
regression and extended stages. The platform's native and runtime gates still
depend on the complete host coverage. iOS and Android host receipts are scoped
to their respective platforms.
Hosted [runtime checks](../build-release/mobile-launchers.md#hosted-builds-and-runtime-checks)
require the pinned interpreter, exact source, complete cases and zero failures/skips.
Publish commonUtils revisions before Logistics commits that reference them.

For an isolated order audit:

Use a fresh run identifier for `RUN_ID`.

```sh
PYTHONPATH=Python:. .venv/bin/python Python/tests/run_regressions.py Python/tests --isolate-modules --order random --seed 7 --report tmp/evidence/RUN_ID/order-audit.json
```

Use `--order reverse` for a reverse audit. Both reorder within stages and preserve
class fixtures. Use fresh execution with evidence reuse disabled and dependencies
fixed. Use private fixtures for subprocess APIs that resolve OS home independently.

## Portable import matrix

Run `python dev.py test desktop test_portable_imports.py` and
`python dev.py test desktop test_architecture_contracts.py` after portable-owner
changes. Fresh children reject presentation imports even when caught.
Run `python dev.py test desktop test_document_architecture.py` for storage-boundary changes.
See the [portable owner policy](../architecture/extension-points.md#portable-owner-policy).
The external SDK's own suite runs separately with `python -m build_manager.contracts`
using its owning interpreter.
