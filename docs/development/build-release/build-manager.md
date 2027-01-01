# Logistics build manager integration

Use the [operator guide](operator/setup.md) for installation and plan review. Logistics pins the external SDK in `build-manager-dependency.json`. [Install the pin in each tooling environment](operator/setup.md#external-manager-installation-adapter-api-1). Its `logistics_build/build_project.py` adapter owns app source, suites, backends, signing and release policy. The SDK owns execution, locks, transports, artifact verification and review UI. See [ownership](build-tooling.md).

## Dedicated test-machine settings

The manager uses a private profile per checkout. First Save copies legacy local values into it. CLI tools honor `LOGISTICS_MANAGER_PROFILE`. Explicit machine selectors win. For empty Fedora/Windows selectors the bridge verifies the manager's ownership receipt and Parallels registration without starting the VM. Save records the detected UUID. Resolve missing/conflicting ownership in Manager settings → Test machines.

## Implemented operations and extension points

| Operation | Contract |
| --- | --- |
| Local checks | Selected backend required. Native app plans inspect pinned Briefcase, pip, Go and the verified langdetect wheel before build/test work. Interpreter-only plans require pip. Inspection reports repairs. |
| Build only | Android development APK or iOS simulator app without test or install phases. |
| Prepare and deliver | Source-bound validation, signed artifact and reviewed destination. Mobile branches may progress independently, with per-destination gates and all selected desktop checks retained. |
| GitHub validation | Verify published source, record accepted dispatch, then observe that exact run. Resume observation after transport failure. Reconcile ambiguous dispatch before another write. |
| GitHub release | Publish shared source before project source and a new immutable tag, or tag an exact already-published commit. Observe the gated workflow. |

The [journey adapter](build-manager-journeys.md) builds dependency graphs. The descriptor declares optional adapter actions. Generic SDK APIs belong in the manager wiki. Projects declare structured plans, backends and optional settings or verification actions through `build_manager.adapter_sdk`.

## Plan, result and source contracts

Schema 1 binds source, backend, workspace and effects to ordered phases with structured argv, cwd, timeouts, environment overrides, dependencies and cleanup flags. Treat plans as trusted executable configuration. Inherit provider secrets through protected references/environment. Run a reviewed plan with `build-manager run PLAN.json --project NAME`; without `--output` the Manager creates the run in `tmp/build-manager/runs/`, where History and storage cleanup find it. Presets use `build-manager start --preset NAME`. A Manager that requires `--output` gets a fresh folder under `tmp/build-manager/runs/`. Effects also require `--confirm`.

For a saved preset, use `build-manager start --project Logistics --preset "Full Release"`
or replace the name with the intended mobile preset. Check the saved recipients
and destinations before confirming. Running a separately reviewed plan also uses
the Manager, though its History row can have an empty preset name. If a workspace
is busy, wait for its owner to finish and check the saved run before retrying.
Reconcile uncertain deliveries before starting another one.

The bridge includes the selected Logistics revision as `source.commit` for
Manager History and Fleet. It keeps `source.logistics_commit`, the shared
revision, dirty flag and snapshot fingerprint. Connection verification does
not report a build. Older records may lack `source.commit`, so **Latest changes**
can say **Never built** until a new run passes. Check individual delivery steps
for publication status. A passed test can update **Latest changes** on its own.

The executor publishes atomic `result.json`, redacted logs and artifact hashes. Failed dependencies skip consumers. Required skips and timeouts fail the result. Independent diagnostics and owned cleanup can still run. Older saved plans retain their original commands and approval requirements.

`build_snapshots.py` captures either a committed revision with its commonUtils gitlink, or current files in both trees including nonignored additions, deletions and executable modes. Capture records both identities and rechecks content before reuse. Private settings, SDKs, external links and root `tmp/` outputs stay outside the capture. A root `tmp/` entry in the index or retained Git history blocks guest transfer. Local Debug and signed mobile preparation can capture edits. Signed preparation binds native/runtime proof to the exact capture. GitHub publication requires committed clean source. Staging embeds and verifies the capture fingerprint.

## Validation and local outputs

Integration contracts live in `Python/tests/tooling/` and `mobile_build/tests/tooling/`. Full scopes retain both owners' complete inventories as applicable. Qualify SDK changes separately with `python -m build_manager.contracts` in the SDK environment. See [platform checks](../testing/platform-checks.md) for native acceptance. Store new repository-local plans and receipts under ignored `tmp/evidence/<run-id>/`. Snapshots and counters use `mobile_build/.tools/build-manager/`. Keep signing material and personal settings private.

## Local macOS acceptance

Select macOS → This Mac. Use the locked desktop environment (`python dev.py setup desktop`). Preflight records Python, OS and architecture, loads Qt and verifies pinned rclone and genuine LocalCrypt fixtures. The plan runs shared/app checks, compression parity and release tooling. GitHub's macOS-only selector supports diagnosis. Release requires the complete desktop matrix.

## Parallels Linux backend

Select authorized Fedora by name or UUID in `vm.fedora`. Fedora is the Linux release gate. The guest needs Parallels Tools, Git, venv support and native Qt/WebEngine libraries from `Python/tests/platform/fedora.Containerfile`, including NSS, NSPR, GTK3 and Fedora 44's `minizip-ng-compat`. Provide these through dedicated guest setup and preserve the normal-user browser sandbox. Cold preparation can download public tools.

The manager transfers a hashed allowlist and runs under the selected normal account. Collect reports before token-checked cleanup. Resolve encrypted-disk boot prompts in the guest. `vm.shutdown_after_run` defaults off. When enabled, the adapter stops only a VM this run started from stopped and records the command outcome and observed state. Preserve a failed or ambiguous attempt and [reconcile owned guest work](build-manager-journeys.md#retried-guest-validation). Idempotent staging/reads and owned cleanup may retry known transport errors. Test execution needs a new reviewed attempt.

### Explicit Fedora container mode

Set `vm.fedora_mode=container-on-ubuntu` and `vm.fedora_container_host` to an authorized Ubuntu guest with normal-user rootless Podman. The adapter hashes the Containerfile, selects the configured Fedora image, runs by immutable image ID and removes the labelled run container. Fedora version and CPU architecture are evidence inputs.

## Parallels Windows backend

Select the dedicated Windows 11 guest. **Test machines → Allow Windows filesystem tests…** enables the required normal-user symlink capability. WinError 1314 blocks full acceptance. Validate with the entire suite after the symlink probe. The portable Git/uv catalog is `logistics_build/build_manager_tools.json`. An explicit `vm.windows_prepared_reference` can reuse verified tools. The backend collects logs before removing owned workspaces and records actual process exits. Use the [setup reconciliation command](build-manager-journeys.md#retried-guest-validation) for incomplete attempts.

Local Windows checks and explicit tool preparation also retry cleanup of
disposable tool installations left by earlier Logistics runs on the selected
guest. After one day, retention can remove the Python environment, dependency
cache, portable tools and downloads from a workspace with a recorded disposable
preparation and matching guest ownership. It keeps source, reports, receipts,
active workspaces, pinned workspaces and separately prepared reusable tools.
Files left before this retention record was introduced require separate review.

## Local guest setup with unpublished manager pins

Set `tools.manager_checkout` to an explicitly reviewed local checkout containing the exact manager pin and its pinned commonUtils. Transfer selects committed objects without resetting the branch. Clear an obsolete selector to use published-pin installation. A verified owned tooling cache can restore missing objects locally from the installed exact SDK. Unrecognized or dirty caches require tooling repair. After dependency sync the guest reinstalls the transferred SDK. Hosted desktop setup likewise verifies and reinstalls the exact `LOGISTICS_MANAGER_CHECKOUT` after sync.

### Testing uncommitted manager changes locally

For local validation choose **Current local manager edits (tests only)** or pass `--run-value testing.manager_source=working-tree-local`. The base manager and shared pin must still match. Transfer verifies the exact public-tree fingerprint at capture, transfer and guest install. Use the results as local development evidence.

## Sequential local iOS validation

Choose **This Mac — iOS Simulators**. Install the configured SDK and iPhone/Duo runtimes; full delivery and multi-platform validation also require iPad independent-window proof. A standalone run may select iPad. The backend builds one test app per verified source/toolchain and runs the iPhone, Duo and optional iPad checks in order, each on its own simulator. Each keeps its full inventory, rotations and family-specific checks. Retained bundle reuse verifies the staged manifest, test entry and full content/permissions digest.

### Shared simulators

Under the Manager, Logistics borrows simulators from the Manager's shared pool instead of creating one per run. That covers the native, runtime and incoming-sharing phases and the iOS probes in `mobile_build/validation/`. `logistics_build/simulator_leases.py` runs `"$BUILD_MANAGER_CLI" simulator lease --hold` on the family's pinned model and runtime. The Manager lends a booted device for as long as the probe keeps the pipe open. Afterwards it uninstalls every app, resets the keychain and shuts the device down. If the probe dies, the pipe closes and the Manager still takes the device back.

- Probes that change device-wide settings (appearance, content size, contrast, keyboard defaults, Duo poses, comic fixtures) ask for a fresh lease. It is erased before and after, so no other project inherits those settings.
- Lease files record `shared: true`. Cleanup phases and storage recovery never delete a shared device. A result counts as cleaned up when its owned simulator was removed (`owned_simulator_removed`) or its shared one was returned (`shared_simulator_returned`).
- On GitHub Actions, with `LOGISTICS_OWNED_SIMULATORS=1`, or without `BUILD_MANAGER_CLI`, each run creates, labels and removes its own simulator, as before. `runner.py ios-device --owned` and `ios-cleanup` remain the hosted path.
- By hand, `python validation/native_suite/runner.py run ios [--family ipad|duo]` without `--device` borrows one when `BUILD_MANAGER_CLI` points at the Manager's `.venv/bin/build-manager`. Do not run Logistics on Xcode's default simulators. `runner.py ios-device` without `--owned` can still return one, so treat it as a last resort.

## Local Android native and runtime validation

On Apple Silicon choose **This Mac — Android Emulator**. Configure the complete SDK, Java 17, explicit ARM64 image and model. The backend requires acceleration, verifies AVD ownership against its serial, records actual ABI/API and retires the disposable AVD. The APK verifier checks exact source, toolchain, test payload and hash. Runtime uses a separate pinned CPython 3.14.7 cross-build and staged manifest. Every declared runtime case must pass with zero skips. Prepare public SDK/NDK/image/compiler dependencies before disconnected work.

`test-environments.json` is the tracked source of runner labels, Python, iOS runtime families and Android API/model/ABI. Edit it in **Test environments (local and GitHub)**. Private machine paths and signing stay in the profile. Local ARM64 and hosted x86_64 Android results carry their actual identities. A changed toolchain invalidates affected evidence.

For a dedicated Windows 11 ARM64 VM, select ARM64 Python in **Project settings** and record the absolute guest path and SHA-256 of a locally built PySide6 WebEngine wheel. The wheel must match the locked WebEngine version. In **Test environments (local and GitHub)**, the independent **Windows x64 GitHub runner** setting defaults to `windows-2025` (Windows Server 2025) with native x64 Python.

## Guided manager suites and tester acceptance

`build-tests.json` owns suite roots and predecessors. The descriptor declares selectables such as `portable.contracts`, `desktop.ui`, platform `.native`, `.runtime`, `.incoming` and `release.acceptance`. See [suite file responsibilities](../testing/adding-tests.md#decide-which-files-to-update). Host patterns intersect named host suites. Native/release suites reject focused patterns. Named selection is local. `python3 dev.py test-map` distinguishes discovered files, declared sources/drivers and registered case IDs.

Reviewed tester delivery requires tooling, desktop UI, mobile host, full native and actual runtime acceptance before signed preparation. Verify source and dependency IDs, platform, case inventory, device families and teardown. `ios.runtime` uses a separate disposable iPhone testbed without Duo/iPad UI checks. Runtime adapters delegate compiler/setup to the pinned SDK and retain Logistics pins and gate verification in `mobile_runtime_tools.json`. Incoming-file suites use the actual system menus and disposable sender/receiver apps. See [incoming files](../architecture/mobile-file-storage.md#incoming-files-and-inbox).

`python -m logistics_build.suite_structure --check` validates the captured structure before tests. Declared smoke phases run fresh before broad regression. A verified exact-input host receipt can satisfy the later phase. See [execution stages](../testing/testing.md#execution-stages-and-failure-policy). A focused native diagnostic can use `mobile_build.validation.probe_runner` with `--probe native-suite`.

## Independent mobile validation and shared resources

Android and iOS branches share host mobile-build capacity (one by default) and serialize runtime work under `mobile-runtime.lock`. Native/device, workspace, keychain and provider resources remain scoped. Cleanup can run as soon as its branch is eligible. Prepare a fresh plan to pick up graph changes.

Debug development-device plans may select zero test platforms. Release-device preparation requires its target's acceptance. Explicit recipients still require package, signature, hardware and hash checks. Android `devices.android_connections` maps selected saved hardware IDs to explicit ADB serials for one run, preserving stored endpoints and hardware verification. Resolve uncertain installs through reviewed recovery.

## Automatic storage retention

`logistics_build/build_retention.py` defines project ownership. Plan preparation, TestFlight mutations and Firebase builds apply retention. A read-only TestFlight plan only inspects.

| Owned group | Automatic retention |
| --- | --- |
| Numbered provider builds | Three newest plus one day, 1 GiB soft budget per provider |
| Source snapshots | Three newest plus one day, 4 GiB soft budget |
| Device recipes | Three newest plus one day, 3 GiB per platform across both workspace roots |
| Compiler caches | 3 GiB shared budget, one day |
| Compiler output of newly completed device preparations | Retired at the next maintenance pass once the signed app package matches the preparation receipt |
| Metadata-identified Xcode DerivedData | Three newest plus one day, 4 GiB soft budget |
| Enrolled legacy build outputs | Three newest plus five days |
| Verified legacy Android runtime staging | Seven days after staging, once the emulator lease is closed and the source manifest matches the retained test report |
| Registered standalone raw evidence | Fourteen days after it was written, with its matching report and file identity still present |

Budget pressure can retire the oldest eligible entries after one hour. Active
leases and `.keep` pins win. Durable workflow holds protect their source and
artifacts. Rebuildable compiler caches have independent retention. Xcode
ownership uses `info.plist` WorkspacePath and active process checks. An open
Xcode window protects Xcode caches and snapshots with generated Xcode projects.
Android intermediates remain eligible while Xcode is open.
Firebase removes its temporary aligned APK after the signing step. The signed
package and its preparation receipt remain available for delivery.

The `storage_inventory` action reports each owned entry with its protection
reason but no size. The Manager measures and caches sizes in its own storage
index. One inventory call reads the process table once and scans each tree for
`.keep` pins once. `delete_storage` and retention still recheck ownership,
locks, pins and native activity at removal time.

The provider, snapshot, recipe and compiler budgets total 15 GiB. Minimum
counts, pins and holds can take generated storage over that total. The
directory size also includes installed SDKs, tools, local evidence and
unclassified legacy outputs. Review those separately. Xcode DerivedData
has its own budget in the user's Xcode cache directory.

For the registered Manager results layouts on macOS, post-run maintenance
shares disk blocks between the staging APK and its exact archived copy once
the workflow is complete. It verifies both files against the APK hash in the
run receipt. Both paths remain independently writable. For older runs outside
those layouts, preview with `python -m logistics_build.build_retention --coalesce-test-apks RUN_DIRECTORY`.
Add `--apply` to coalesce the verified copies. Different packages, active runs,
pinned runs and files on volumes without clone support keep their existing storage.

New device recipes of every signing mode, including shared-release and mixed-signing groups, use `tmp/build/mobile/<platform>/`. Source snapshots use `tmp/build/snapshots/`, run workspaces `tmp/build/workspaces/` and verification copies `tmp/build/verification/`. Old iOS runners can build in snapshots. Nothing new is written under the legacy `mobile_build/.tools/build-manager/snapshots/` or `workspaces/` roots; retention still reads and retires anything found there. Legacy snapshots and Android emulator runs get no three-newest slot, because nothing new lands there; they expire by age and budget once their pins and workflow holds allow it. Known compiler caches also use `tmp/cache/compiler/` and marked legacy roots. Keep artifact references with their actual workspace. Replan expired inputs.

From the repository root:

```sh
python -m logistics_build.build_retention
python -m logistics_build.build_retention --apply
```

Save recovery material first. Explicitly enroll reviewed disposable directories directly under `mobile_build/build/` with `--enroll-output old-disposable-probe`. Enrollment marks the path and starts a five-day window. Producers hold `build_manager.retention.lease(path)`. Temporary probes use `scratch(root)` or:

```sh
python -m logistics_build.build_retention --scratch /absolute/path/to/python /absolute/path/to/probe.py --output '{workspace}'
```

Copy needed evidence to ignored `tmp/evidence/<run-id>/` before exit. New marked scratch runs live in `tmp/runs/scratch/`; marked legacy runs keep their original paths. Use explicit path/token or UUID adoption for legacy probes and simulators.

### Project-owned native prerequisite setup

After `python3 dev.py setup desktop` and `python3 dev.py setup mobile`, choose **Project tooling → Update project tooling…** or run `python -m build_manager.cli tooling --project NAME --update --confirm`. On supported hosts this prepares verified Go 1.26.9 and the pure langdetect 1.0.9 wheel from `native_tooling.json`. Xcode/SDK, Java and signing have separate setup.

Re-downloadable toolchains live outside the checkout, in the per-user cache the Manager assigns to the project: `~/Library/Caches/BuildDeploymentManager/tools/io.github.ispaure.logistics/` on macOS, `$XDG_CACHE_HOME/BuildDeploymentManager/tools/…` on Linux and `%LOCALAPPDATA%\Cache\BuildDeploymentManager\tools\…` on Windows. It holds Go (`go/`), the wheel (`release-wheels/`), the Firebase CLI (`firebase`), the mobile CPython runtime caches (`cpython-*`). The Android SDK is shared with other projects, so it stays at the standard `~/Library/Android/sdk` and is selected through the `tools.android_sdk` setting. Worktrees share it, and `logistics_build/locations.py` resolves it; `LOGISTICS_TOOLS_DIRECTORY` overrides it for tests. The operating system may clear caches under storage pressure, so a missing toolchain is reinstalled by the tooling update. Counters and records such as `ios-build.json`, `profile.json`, `test-devices.json` and `android-sdk.json` stay in the checkout's `mobile_build/.tools/`. Preserve an exact existing Go selection. Move conflicting Go or unverified legacy wheel contents aside under the guarded tooling lock before repair. Use [tooling readiness and repair](operator/setup.md#project-tooling-readiness-and-repair) for environment recovery.

To preserve a legacy unverified wheel folder from an older checkout layout, run the guarded move from the root. On Windows change the child interpreter to `mobile_build/.venv/Scripts/python.exe`. Then rerun the tooling update.

```sh
python3 -m logistics_build.tooling_bootstrap sync --venv mobile_build/.venv -- \
  mobile_build/.venv/bin/python -c '
from pathlib import Path
from uuid import uuid4
from logistics_build.tooling_bootstrap import owned_path
root = Path.cwd().resolve()
source = root / "mobile_build/.tools/release-wheels"  # legacy in-checkout location
target = root / "tmp" / ("native-wheels-preserved-" + uuid4().hex)
if not all(owned_path(root, path) for path in (source, target)) or not source.is_dir():
    raise SystemExit("Preserve the existing linked or missing path separately; no changes made.")
target.parent.mkdir(parents=True, exist_ok=True)
source.rename(target)
print("Preserved legacy wheels:", target)
'
```

## Hosted release evidence

Hosted reuse requires authenticated successful workflow families for the exact source, all mandatory jobs and at most 24 hours of age. An owned beta or main tag can also reuse an entirely passing family from a published release of the same version and commit on an earlier channel. Families with unavailable runners or incomplete proof run again. Each tag still runs packaging and publication. [Signed local coverage](build-tooling.md#signed-local-coverage-in-hosted-releases) is a separate input-bound mechanism.

Build Manager can retry failed jobs once when GitHub confirms the assigned iOS
runners lost contact before returning native test verdicts. Each disconnected
runner needs its own GitHub annotation. The retry keeps the same tag and gates.
A recorded app or test failure still blocks publication.

### Reusing automatic hosted validation

With reuse enabled, one unambiguous branch-push run can satisfy matching validation. Verify repository/head repository, workflow contract, branch, commit, target coverage, creation time and exact attempt. Observe the immutable receipt. A matching failed run fails its gate; an ambiguous match needs review or explicit fresh dispatch. Cancelling an observer leaves an adopted shared run active.

## Retained source-publication recovery

New plans journal tag/write intent against the reviewed owner, repository, tag object, commit and gitlink. Resume an existing tag only with that exact receipt. Reconcile legacy or foreign attempts manually. Review the existing ZIP's digest and source/dependency manifests. Metadata repair changes reviewed title/body while preserving draft/prerelease state and assets.

`github_publication._owned_release_source` holds one receipt lock across retained-source
binding, owned tag publication and observation. Its private `_RetainedPublication`
owner shares that receipt state across the phases; each irreversible write keeps
its durable intent before the effect, and observation never starts outside the lock.

Completion requires valid assets and exact-attempt `evidence`, `package` and
`publish` success with terminal visible jobs. `logistics_build/release_workflow_contract.py`
checks job identities, dependencies and conditions in `release.yml` from the
captured commit. It also binds the parsed workflow settings and ordered steps.
YAML comments and formatting can change without another review. Hosted validation
is on by default. A reviewed `testing.github_validation=off` run records its
immutable bypass and publishes without hosted test credit.

One failed-jobs rerun is allowed for a proven artifact-service finalization failure with bounded logs and successful prior steps. Save intent before the POST. Reconcile ambiguous responses by GET for the exact attempt. Observation can resume from its receipt after cancellation or timeout.
