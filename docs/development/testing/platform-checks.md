# Cross-platform archive checks

`.github/workflows/archive-platform-checks.yml` validates macOS, Windows and
Fedora userspace in a container hosted on Ubuntu. It runs shared and Logistics
suites plus historical compression parity, keeping reports for 14 days.
[test-environments.json](../../../test-environments.json?checkout) pins environments.
Local macOS desktop runs require macOS 27. GitHub desktop runs use `macos-26`
and require macOS 26. Older profiles and profiles with a blank local macOS
major use the hosted major for both checks.
On GitHub-hosted macOS, the offscreen WebEngine regressions use software
rendering because Chromium can lose its GPU context while drawing PDF cards.
The hosted Windows gate uses native x64 Python on Windows Server 2025
(`windows-2025`). Local Windows client coverage uses the dedicated Windows
11 ARM64 guest and its separately configured ARM64 Python.

Run from a recursive clone with the project Python 3.12.2 environment.

```sh
python Python/tests/run_platform_checks.py
python Python/tests/compare_comic_zip_versions.py
```

The second command runs parity alone. For the platform runner, add `--install` to
provision pinned dependencies and rclone in the test environment. Use a fresh
`--results-dir` for repeats. To select the checkout interpreter explicitly, run
`.venv/bin/python Python/tests/run_platform_checks.py` on macOS/Linux or
`.venv/Scripts/python.exe Python/tests/run_platform_checks.py` on Windows.

Shallow clones may need Logistics `51b610ed3f0d55e94bd9b179621545fe867ccb38` and
commonUtils `d5c42ffd4306c010d9625b8a9bae57cdf097a567`. The 24 disposable runs compare
old plain, current plain and current AES-256 within each OS by path, size and
SHA-256. Unsupported legacy encrypted compression must preserve its input.
On Windows, the harness records the pristine baseline's read-only `fsync`
failure and uses `r+b` for the legacy flush in the parity run. It checks that the
pristine run preserves its input and yields the same staging result.

## Native Windows pointer checks

Inspect the dedicated guest's signed-in desktop before reproducing hover or popup
failures with the native Qt backend. A Windows Security firewall prompt can
cover active test windows and make Qt's global hit test return no widget.
Choose **Cancel** if the prompt asks for inbound access for the disposable
Python interpreter, then verify the desktop is clear and rerun the local
UI fixture.

## Fedora environment preparation

`Python/tests/platform/fedora.Containerfile` defines the shared hosted/local
rootless-VM image. Run `fedora.sh` inside that image. Inspect
`fedora-setup.log` in the run's `tmp/evidence/` directory for interpreter, manager and dependency
deadlines. The 150-minute job includes preparation, the 90-minute platform
deadline, release-tooling checks and uploads. Both suites report even after failure.

## Stalled tests

Isolated files report progress every 60 seconds and time out after 300 seconds.
`build-tests.json` sets 1,800-second suite deadlines for shared and Logistics checks.
`logistics_build/validation_plans.py` raises the Logistics suite minimum to 3,600
seconds on Windows and 2,400 on macOS. Inspect logs, checkpoints and native crash reports.

```sh
python3 dev.py test desktop
PYTHONPATH=Python .venv/bin/python Python/tests/run_regressions.py Python/commonUtils/tests --isolate-modules
```

On native iOS stalls, inspect bounded WebKit traces and targeted process samples.
Manual `ios_object_diagnostics` enables zombie/allocation diagnostics on disposable
simulators. Hosted prebuilt iOS can retry once on its leased simulator after the
first process exits, with exact source and fresh evidence of an attached WebView
stuck at 10%, no live/provisional WebContent and Screen Time RPCs blocking at
least one distinct Swift worker per host CPU. The original report and sample are
retained. Each attempt uses the
same render deadline, binary and full suite. Ordinary assertions, source mismatches
and native faults fail the gate.

## Parallel native iOS validation

`.github/workflows/mobile-build.yml` builds one Briefcase test-mode app. Independent
iPhone, Duo and iPad jobs restore it and run `ui_tools.py run ios --no-update`.
iPhone/iPad use runtime 27.0 and Duo uses 27.1 with its required rotation matrix.
iPad must pass independent-window checks. Android runs independently. The native
attempt limits are 30 minutes per iOS device and 40 minutes on Android.
The hosted iOS step closes both ends of its WebKit log stream on exit, including
when the simulator stops responding. The runner preserves the bounded log and
the original native test result for diagnosis.

If hosted CoreSimulator stops answering during boot, the gate observes the same
leased simulator for up to 150 additional seconds. It requires a successful
`bootstatus` before app launch and retains the timeout evidence. A missing or
shut-down simulator still fails startup.

Local Build Manager validation allows two minutes for the app launch call once
Briefcase reaches it. After that call stalls and the original simulator is
cleaned up, the Manager preserves the first attempt and retries once on a
fresh owned simulator of the same profile. Once the app starts, the complete
native suite runs under its normal budget.

The gate requires exact source and complete reports from all selected jobs.
Failed, cancelled and required skipped jobs fail, as do unhandled native callback
errors even with passing cases. A complete stdout report takes precedence. If
stdout lacks a report, iOS needs a fresh cache result. A structured stdout failure
fails the gate. An exact-source failed iOS report keeps its exception summary
even when the process exit marker is lost. The independent-window dialog check
requires the alert to detach from its presenter and its window before the test
answers it. Capture device diagnostics before always-run cleanup of leased simulators.

Check local workflow changes with `test_parallel_ios_workflow.py`,
`test_native_report.py` and actionlint with the `xcode-27` runner label.
Hosted native execution and capacity require a hosted run.

## Native iOS crash diagnostics

For an iOS rotation lifetime investigation, the opt-in `rotation-crash` probe
runs the complete native journey in a disposable QA app:

Use a fresh run identifier for `RUN_ID`.

```sh
python -m mobile_build.validation.probe_runner ios --probe rotation-crash \
  --family iPhone --output tmp/evidence/RUN_ID/rotation-crash
```

The existing manager scratch and simulator cleanup own its temporary resources.
Before cleanup, the driver saves `logistics-native-ui-rotation-trace.jsonl` with
request/acknowledgement events, scalar scene/controller addresses, presentation
state, main-thread checks and Python rotation-owner collection. Collection does
not establish native deallocation: UIKit can retain a copied callback separately.
The probe preserves the original orientation predicates, case inventory and
geometry assertions. It adds no waits, retries or forced collection, but native
getters and trace output still change timing. A passing diagnostic attempt does
not demonstrate a fix. Keep allocator diagnostics in separately labelled runs,
and compare original crash signatures, image UUIDs, source manifests and toolchain
receipts before attributing failures to one cause.

For allocation/free history, use `MallocStackLoggingNoCompact=1` with
`MallocStackLogging` **absent**, not empty. When both are set,
`MallocStackLogging` takes precedence; `1` selects live-allocation-only lite mode
on current tooling, and `full` can still compact adjacent allocation/free pairs.
For a simulator, use the manager-selected Xcode to invoke its runtime reader:
`xcrun simctl spawn DEVICE /usr/bin/malloc_history PID -fullStacks ADDRESS`.
Keep full logs in owned scratch or the disposable app's cache. Verify a known
allocation/free pair after app initialization by its requested size and stack,
since a recycled address may have unrelated older history. A stop at `main` can
be too early for the reader, even when debugger expressions can allocate memory.
Save fault registers, all threads,
relevant allocation/free stacks and needed raw logs before owned cleanup.
Classify termination signals from cleanup separately from application faults.

## Native suite timings

Summarize a report or `logistics-native-ui-timings.json`:

```sh
python -m mobile_build.validation.native_suite.timing_report path/to/report.json
```

`LOGISTICS_NATIVE_TIMING` emits full events. Use `self_s` for exclusive time and
compare rotation request, settling, geometry and screenshot costs separately.
