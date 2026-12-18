# Build and deployment ownership

| Owner | Responsibility |
| --- | --- |
| Build Deployment Manager | Plan review/execution, locks, leases, artifact hashing, continuation, transport and provider APIs |
| Logistics `logistics_build/` | Adapter, source selection, suites, evidence, guest policy, retention and delivery checks |
| Logistics `mobile_build/` | Briefcase payload, native app/bridge, signing and provisioning, device and tester destination policy |
| commonUtils | Shared portable mechanisms and their API contracts |

Declare project inputs and gates through the manager API. Use its `native_commands`, `dependency_sources`, `guest_workload` and provider clients for reusable mechanics. Run cross-consumer acceptance with explicit repositories and interpreters.

## Logistics tooling map

| Work | Owner |
| --- | --- |
| Select payload and verify source | `mobile_build/tools.py` |
| Compose Briefcase project and build bridge | `mobile_build/cloud_build.py`, `build_support/` |
| Device, Firebase and TestFlight policy | `mobile_build/deployment/` |
| Verify prepared artifacts and journal writes | `logistics_build/distribute_prepared.py` |
| Guest workload and recovery | `vm_backend.py`, `windows_backend.py`, `guest_results.py` |
| Reusable transport/signing | SDK `guest_tools`, `app_store_connect`, `firebase` |
| Native validation and reports | `mobile_build/validation/`, `native_tests/` |
| Host regressions | Each feature's `tests/mobile/`, plus `mobile_build/tests/` grouped by owner ([test folders](../testing/runner-reference.md#test-folders)) |
| Contributor checks behind `dev.py` | `logistics_build/dev/` |

### Native validation layout

`mobile_build/validation/` holds the host-side drivers for native QA probes. Each driver builds or restages a disposable QA app, borrows a [shared simulator](build-manager.md#shared-simulators) from the Manager (or owns one outside it), leases an emulator, or uses an explicit physical Android device, then drives the probe through files in the app cache. It collects evidence and always cleans up. The drivers are grouped by area:

| Package | Owns |
| --- | --- |
| `probe_runner/` | The shared build, run and observe driver for probe apps (`python -m mobile_build.validation.probe_runner PLATFORM --probe NAME`), its probe catalogue, expected evidence and the loader for a frozen revision's runner |
| `native_suite/` | The native UI suite that CI runs by path (`validation/native_suite/runner.py`). Its report checks, prebuilt app checks, simulator selection, progress, stall and failure diagnostics, evidence retention and timing reports each have their own module |
| `app_shell/` | App-wide checks: lifecycle, navigation, toolbars, lock screen, clipboard, drawers, widgets and Duo poses. `qa_app.py` drives a QA app on an emulator or simulator, and `staged_probe.py` launches a staged probe through the probe runner |
| `file_sharing/` | File sharing acceptance. `incoming/` holds the sender builds, case tables, receiver checks and suites for Android and iOS; `outbound/` shares from the app to a generated receiver |
| `documents/` | Document drag and drop, download recovery and reader resume |
| `notes/` | Notes row performance, Markdown checks and the app review sample |
| `notebooks/` | Notebook templates, image passwords, Pencil input and the reMarkable SSH workflow. `frozen_workspace.py` prepares a committed revision's workspace for these tools |
| `video/` | Video probes, the player chrome, privacy, PiP, HDR, AirPlay remux and remote resume, with Objective-C checks in `video/native_checks/`. `android_qa_shell.py` builds and drives the Android QA shell they share |
| `fixture_generators/` | Encrypted fixtures that probes stage, such as localcrypt folders and comics |

Drivers that build from a committed revision pass `source_root=` to the probe runner instead of changing module state. A tool that loads an older revision's runner uses `probe_runner.frozen.load_frozen_probe_runner()`, which reads both this layout and the earlier single-module one.

For plan review and delivery, use the [operator workflows](operator/workflows.md).
Reconcile ambiguous attempt receipts before another provider write.

## Storage lifecycle

`build_retention.py` owns [retention](build-manager.md#automatic-storage-retention). `storage_extras.py` owns explicit path/token adoption and simulator lease recovery. Verify exact ownership and preserve active writers. Collect reports before cleanup. Compiler intermediates can retire independently of held packages and receipts. Keep private SDKs, personal simulators and evidence intact. Portable ownership fixtures and native cleanup evidence verify separate contracts.

## Deployment commands and paths

Run module diagnostics from the root:

```sh
mobile_build/.venv/bin/python -m mobile_build.deployment.device_tools --help
mobile_build/.venv/bin/python -m mobile_build.deployment.testflight_tools --help
python3 dev.py test mobile test_native_report.py
python3 dev.py test mobile 'test_reader_*.py'
```

Run native `validation/native_suite/runner.py` from `mobile_build` with the prepared mobile interpreter. `deployment_paths` separates private settings and signing from generated workspaces.

## Signed local coverage in hosted releases

Enroll the local Ed25519 signer once:

```sh
.venv/bin/python -m logistics_build.release_test_evidence enroll --repository ispaure/logistics
```

Review and commit only `.github/local-test-signers`. The private key stays in the manager's private configuration. The reviewed combined release can publish recent passing exact-source host receipts under `refs/notes/build-manager-tests` before the tag. Hosted checks validate the signature, committed allowlist, source, interpreter/toolchain inputs and 24-hour limits. Missing or mismatched proof runs fresh. Native coverage uses its platform gates.

`testing.reuse_verified_results=local-off` forces fresh local execution; `off` also suppresses signed export and hosted reuse. A new release records the latter as immutable `Build-Manager-Reuse: off` tag metadata.

## Android runtime evidence transport

`logistics_build/android_runtime_hosted.py` collects the bounded private `mobile_runtime_smoke` receipt from its owned emulator before teardown. The full gate requires the exact source manifest, runtime identity, every declared case, zero skips, and successful cleanup before publishing canonical results. Retain raw receipts and best-effort logs for failed attempts. Portable tests cover receipt transport; hosted acceptance requires the actual testbed.
