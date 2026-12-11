# Local validation artifacts

## Find an output

| If you ran checks through | Where to look |
| --- | --- |
| `dev.py test` | The **Timing report** path printed by the runner |
| Build Deployment Manager | **Project History**, then the matching result and artifact list |
| GitHub Actions | The workflow's exact attempt and uploaded artifacts |

Write new local evidence under `tmp/evidence/<run-id>/` and throwaway files under
`tmp/scratch/`. Build Deployment Manager owns `tmp/build-manager/` and describes
it in `tmp/build-manager/README.md`. Use the path
recorded by the original run for older results. When changing an evidence
writer, verify that failed-run output remains available through the
runner, Project History, CI artifacts and retention.

### Output paths

| Output | Paths used by existing producers and receipts |
| --- | --- |
| Disposable scratch | `tmp/runs/scratch/` |
| Rebuildable probe compiler cache | `tmp/cache/compiler/` |
| Managed mobile device build workspaces | `tmp/build/mobile/` |
| Standalone widget and video API reports | `tmp/evidence/widgets/` and `tmp/evidence/media/` |
| Standalone mobile navigation reports | `tmp/evidence/navigation/`, one directory per run unless `--output` is supplied |
| Standalone host timing | `tmp/evidence/test-timings/` |
| Desktop platform checks | `tmp/evidence/desktop-<run-id>/` or the supplied `--results-dir`. Hosted desktop jobs use the GitHub run ID and attempt. |
| Hosted native mobile test evidence | `tmp/evidence/native-<run-id>-<attempt>/`. The device job artifact also carries Briefcase diagnostics. |
| Local Manager mobile test evidence | `tmp/evidence/emulator-<run-id>/` and `tmp/evidence/simulators-<run-id>/` |
| Manager history | Fresh runs use `tmp/build-manager/runs/`. History also lists the earlier `test-results/build-manager/` and `tmp/test-results/build-manager/` roots. |
| Mobile deployment diagnostics | `mobile_build/logs/` |

Use the path recorded by the producer for overrides and older runs. Before this
layout, producers wrote to `tmp/test-results/` and `test-results/`; those
folders stay readable for history, standalone evidence and cleanup. The
descriptor declares `tmp/build-manager/runs` as the results location, so new
incoming mobile acceptance plans use it without a registration change. The Manager resumes older runs at their recorded paths.
Retention recognizes owned scratch, compiler caches and device workspaces at
both generations of paths. See [automatic storage retention](../build-release/build-manager.md#automatic-storage-retention).

## Find a completed test run

For direct tests, open the path printed after **Timing report**. To find an
earlier report, match the checkout and test selection and check `complete` and
`finished_at` in its JSON. The runner can update an in-progress report.

For managed tests, use **Project History** or run
`python -m build_manager.cli history --project Logistics` in the Manager
environment, substituting the registered name if it differs. Open the matching
run's `result.json` and check its source, backend, status and finish time. Each
retained artifact is listed with its kind and hash.

For a local Android or iOS native phase, open its original phase log or the
native result JSON to find the attempt's diagnostics directory. A retry gets
its own directory. Each directory holds the Briefcase native log and any
diagnostics the runner captured before disposing of the test device.

## Read Manager host timing

Managed Python regression phases retain the timing JSON and JUnit they produce
under the run's `artifacts/` directory. Find each file by its declared kind and
hash in `result.json`. A cache hit copies both reports into the current run and
records `reused: true` and the original run, phase, timestamps and elapsed time
under `reuse`. Read the timing JSON as a measurement of that original execution.
The cache hit's phase time is recorded as zero.

On failure, inspect the phase log and any retained JUnit or timing checkpoint.
The Manager retains freshly written timing JSON even if JUnit is missing or
invalid. JUnit supplies the authoritative case inventory. A signed hosted proof
records the original attested result and its scope.

For Manager CLI event capture, add `--events --event-format compact` to
`start`, `run` or `resume`. Compact streams send live case deltas and periodic
checkpoints. For unattended runs, omit `--events` unless a live consumer needs
it. The Manager retains the result and JUnit for final outcomes.

Local Android runtime validation stages its testbed payload in managed scratch.
It removes that payload when the phase exits and keeps the runtime log and
verified report at the run's recorded paths.

## Run an isolated probe

Run `python -m logistics_build.build_retention --scratch COMMAND ...`.
`{workspace}` expands to the disposable working directory. Use absolute script
paths. The command receives private `COMMONUTILS_STORAGE_ROOT`. Direct
`scratch()` callers must set it before app imports. Redirect mutable preferences
and credentials to fixtures and save needed evidence before cleanup.

## Historical evidence

Registered standalone raw logs, screenshots and recordings expire after 14
days during Build Manager maintenance. The report stays at its recorded path.
Successful disposable mobile storage probes and iOS file-drag tests register
their named raw files under `tmp/evidence/` when they finish. Failed
probes keep their diagnostics for investigation.

For a completed local probe, register a retained JSON or XML report followed by
the exact raw files you reviewed. This also works for eligible historical
standalone runs beneath `tmp/test-results/` and `test-results/`.

```sh
python -m logistics_build.build_retention --register-standalone-evidence REPORT RAW_FILE
python -m logistics_build.build_retention --standalone-evidence
python -m logistics_build.build_retention --standalone-evidence --apply
```

Keep needed visuals with their recorded report by placing `.keep` in the run
directory. The policy preserves release records, Manager run history, pinned
files, work under a hold, unregistered evidence and changed files. It requires
the registered report to match at cleanup time.

Preserve other historical evidence in `test-results/` and `mobile_build/logs/` at its recorded location.
The local archive is `test-results/mobile-evidence/`. Releases and offline help
exclude evidence, including legacy wiki copies. Keep reusable drivers and
fixtures with their test owners.
