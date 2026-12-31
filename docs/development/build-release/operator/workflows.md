# Validating and delivering Logistics

Use the standalone manager to run checks, build an artifact or deliver it.
A **preset** saves choices. A **plan** captures source and actions. A **run**
records the work and evidence.

## Use the guided flow

1. Add or select the trusted Logistics checkout. For setup and repair, see
   [Using the Logistics build manager](setup.md).
2. Choose **Run checks**, **Build only**, or **Prepare and deliver**. Choose
   platforms and hosts. A GitHub host dispatches hosted checks even without
   a GitHub release destination.
3. For delivery, choose the destinations explicitly. Firebase needs the
   Android gate. TestFlight needs the iOS gate, including iPhone, Duo and iPad.
   GitHub source publication needs the desktop gates and its hosted release
   policy. It publishes a source ZIP separately from tester artifacts.
4. Choose **Current files** for a captured local snapshot, including local
   Logistics and commonUtils edits. Choose **Latest commit** to exclude edits.
   Hosted checks require committed source. GitHub publication also requires a
   clean matching checkout and an unused release tag.
5. In **Review plan**, inspect the exact source, gates, recipients, signing and
   destinations. Fresh GUI **Start** authorizes selected tester uploads and GitHub
   actions after their gates pass. Device installs still pause for review.
   CLI and retained plans use their own declared review requirements.

A failed branch blocks work that depends on it. Independent Android and iOS
steps can overlap. A waiting card names the resource it needs, such as shared
build capacity or signing. Resume verifies retained artifacts before reuse.
Reconcile an uncertain upload or install before trying again.

## Build without tests or delivery

Choose **Build only**, then a supported local iOS or Android host. This creates
a simulator app or test APK. Use a delivery flow for installing or submitting it.
From the CLI, `build-manager plan --project Logistics --operation Build --target ios
--backend "This Mac" --output PLAN` (or `--target android`) prepares these same local
build plans. Presets live in Build Manager, not in `build-project.json`.

## GitHub account

Choose the GitHub account in **Project settings** from those listed under
**Manager settings → Accounts**. The account's login method comes with it.
With no account chosen, the Manager tries `GH_TOKEN`, then the Git credential
helper. Hosted workflows use repository secrets; local credentials are never
copied to them.

## Publish GitHub without testing

Advanced **Release → GitHub** prepares a source release without local gates.
Keep **Run GitHub validation** on for normal hosted checks. When explicitly
publishing without those checks, turn it off and review the new plan. The
release records the opt-out. Independent push-triggered CI can still run.
Use the full preset with the appropriate validation settings for a tested
release. GitHub publication requires a clean committed checkout.

## Tester messages and development devices

A nonempty tester message applies to both selected tester services. Leaving it
blank uses each service's saved notes. Groups stay separate.

In **Delivery → Development**, choose exact Android recipients or paired iPhone
or iPad IDs. No target is selected by default. For an offline device choose
whether to try once or wait for reconnection. The manager never substitutes a
recipient. Verify the package and recipient before approving an install.
Signing and version conflicts stop the install without removing the installed
app or clearing data.

iOS device builds sign through the Manager's shared Apple signing: Xcode
updates development profiles and registers the selected devices with the
Manager's App Store Connect key. The Debug build and the Release export for
devices are then checked with the Manager's signing helper, as well as
Logistics' own launcher, plist and keychain checks, before any install.
Every bundle, framework and library must be signed with the one Apple
Development certificate the Manager signs with, the team's newest; a build
signed with another stops before installing. Each prepared package keeps the
helper's report as `signing-verified.json` in its device workspace.
TestFlight packages use the same Apple signing with each bundle's App Store
profile, chosen by the Manager; see [the TestFlight
workflow](../mobile-testflight.md#app-store-signing-in-the-manager).

## Mobile release preset without GitHub

If saved, open **Full Testing, Release & Build (Mobile, excl. GitHub)**.
Confirm local iOS and Android hosts, the intended source and recipients, and
your test reuse choice. The preset carries choices. Review the new plan before
starting.

## CLI: local Android validation and Boox deployment

From the manager checkout, use `list` to find the Logistics registration ID
and `inputs --project REGISTRATION_ID` to confirm the hardware ID. Substitute
the exact plan and step identities returned by the commands. `run` without
`--output` creates a fresh run folder under Logistics' `tmp/build-manager/runs/`,
where History and storage cleanup find it, and prints its path; use that
`RUN_DIRECTORY` for review and resume. Keep the reviewed plan and any other
ad hoc evidence under Logistics' `tmp/evidence/RUN_ID/`; `LOGISTICS` below is
the Logistics checkout path. A Manager without the default needs
`--output LOGISTICS/tmp/build-manager/runs/RUN_ID-boox`.

Use a fresh run identifier for `RUN_ID`.

```sh
.venv/bin/python -m build_manager.cli journey --project REGISTRATION_ID \
  --goal deliver --platform android --destination android-devices \
  --execution 'android=This Mac — Android Emulator' --revision working-tree \
  --run-value 'devices.android=["HARDWARE_ID"]' \
  --run-value 'devices.android_connections={"HARDWARE_ID":"ADB_SERIAL"}' \
  --run-value devices.android_signing=beta \
  --run-value devices.android_variant=debug --output LOGISTICS/tmp/evidence/RUN_ID/boox-plan.json
.venv/bin/python -m build_manager.cli show-plan LOGISTICS/tmp/evidence/RUN_ID/boox-plan.json
.venv/bin/python -m build_manager.cli run LOGISTICS/tmp/evidence/RUN_ID/boox-plan.json --project REGISTRATION_ID \
  --expect-identity PLAN_SHA256 --events --event-format compact
.venv/bin/python -m build_manager.cli review RUN_DIRECTORY
.venv/bin/python -m build_manager.cli resume RUN_DIRECTORY \
  --confirm --expect-identity PLAN_SHA256 --approval-identity STEP=REVIEW_SHA256
```

Exit 3 means a prepared action awaits review. Use `status RUN_DIRECTORY` and
`logs RUN_DIRECTORY --step STEP` for evidence. Use `devices.android_connections`
only for a specific selected device and transport. Wi-Fi installs verify the
same hardware identity. Use the signing mode and certificate for the package
already installed on that recipient. After Boox testing, remove temporary QA
packages while keeping the main Logistics app and data.

## Shared builds and device variants

**Debug** uses a development package. **Release** can reuse the Android
Firebase APK or export a device app from the iOS Release archive. A
device-only iOS run omits TestFlight export and upload. Release devices keep
the local native and runtime gates. Installation always requires approval of
the exact package and recipient.

## Scope a saved release and retry in Manager

For an existing preset, list its destinations before planning. On Manager
versions that support per-run exclusions, pass the same `--exclude-destination`
options to `plan --preset` and `start --preset`. The selected platform gates
remain in the plan. The start operation records the preset name in History.
Save the reviewed destination list and any exclusions with the plan identity
in the run evidence. If you execute the exact exported plan with `run`, the
evidence records its preset provenance even on versions whose History row
leaves that field blank.

If workspace admission fails, wait for the owning run and resume the reviewed
run in Manager. For a new recipient or a changed destination, use a retained
delivery plan or prepare a new device-only Manager run. Reconcile the exact
recipient, artifact and any uncertain provider receipt before retrying. A
successful tester upload does not need to run again to recover an independent
GitHub publication.
