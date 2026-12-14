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

Run native `validation/ui_tools.py` from `mobile_build` with the prepared mobile interpreter. `deployment_paths` separates private settings and signing from generated workspaces.

## Signed local coverage in hosted releases

Enroll the local Ed25519 signer once:

```sh
.venv/bin/python -m logistics_build.release_test_evidence enroll --repository ispaure/logistics
```

Review and commit only `.github/local-test-signers`. The private key stays in the manager's private configuration. The reviewed combined release can publish recent passing exact-source host receipts under `refs/notes/build-manager-tests` before the tag. Hosted checks validate the signature, committed allowlist, source, interpreter/toolchain inputs and 24-hour limits. Missing or mismatched proof runs fresh. Native coverage uses its platform gates.

`testing.reuse_verified_results=local-off` forces fresh local execution; `off` also suppresses signed export and hosted reuse. A new release records the latter as immutable `Build-Manager-Reuse: off` tag metadata.

## Android runtime evidence transport

`logistics_build/android_runtime_hosted.py` collects the bounded private `mobile_runtime_smoke` receipt from its owned emulator before teardown. The full gate requires the exact source manifest, runtime identity, every declared case, zero skips, and successful cleanup before publishing canonical results. Retain raw receipts and best-effort logs for failed attempts. Portable tests cover receipt transport; hosted acceptance requires the actual testbed.
