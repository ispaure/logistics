# Logistics mobile build and deployment commands

Use the [mobile handbook](mobile-handbook.md) for host setup and Briefcase builds. Start operator checks and releases in [Build Deployment Manager](operator/setup.md). The legacy shortcuts and deployment window are retired. Direct commands below support diagnostics; full release gates run through reviewed manager plans.

## Android device helper

Authorize USB debugging or pair Wireless debugging first. Select the saved recipient in the manager. For low-level diagnostics from the root:

```sh
mobile_build/.venv/bin/python -m mobile_build.deployment.android_deploy --device SERIAL
mobile_build/.venv/bin/python -m mobile_build.deployment.android_deploy --build-only
```

The helper recognizes `ANDROID_HOME`, `ANDROID_SDK_ROOT` and `BRIEFCASE_HOME`. It stages local Logistics/commonUtils, refreshes Briefcase requirements, builds the Go bridge and verifies the APK/target before in-place installation. An explicit `--skip-tests` skips Go bridge tests. The next version code exceeds installed codes and saved Firebase/local reservations. If the installed app uses the saved Beta key, the helper signs and verifies a matching deployment copy. Unknown signing identities stop the install. Allow up to 90 seconds for first launch; logs land in `mobile_build/logs/android-*.log`. See [wireless discovery](mobile-device-deployment.md#wireless-android-discovery-and-recovery).

## Firebase setup and counter compatibility

Select Firebase delivery for the signed APK and configured Friends group. Configure app and destination in `mobile_build/firebase-distribution.json`. The helper installs the official CLI in the [per-user tools cache](build-manager.md#project-owned-native-prerequisite-setup), checks existing package identity and resolves the group alias. From the root:

```sh
mobile_build/.venv/bin/python -m mobile_build.deployment.firebase_deploy --login
mobile_build/.venv/bin/python -m mobile_build.deployment.firebase_deploy --check
mobile_build/.venv/bin/python -m mobile_build.deployment.firebase_deploy --build-only
```

Use the project owner's Google account. The direct helper builds from current local files; `--build-only` retains the aligned, signed and verified APK under `mobile_build/build/firebase/<number>/`. Upload requires artifact/destination review. Keep the durable PKCS12 key, password, legacy `build.json` and manager-format counter in a secure backup of `mobile_build/.android-beta/`. Both counters and local debug reservations feed future allocation. Preview reserves nothing. Preserve the key for future updates. Avoid concurrent direct beta and device builds against the same generated project/payload.

## Google Play testing alongside Firebase

Google Play is a separate Android tester destination; Firebase is unchanged. Select **Google Play · Android testers** in a delivery journey, or the **Prepare Google Play** and **Reviewed Google Play workflow** operations on the `android` target. Preparation builds and signs a release bundle (AAB) with the Play upload key; the reviewed upload releases that exact bundle to the configured track. Configure package and track in `mobile_build/play-distribution.json` and the service account key in **Settings → Google Play**. From the root, for diagnostics:

```sh
PYTHONPATH=Python mobile_build/.venv/bin/python -m mobile_build.deployment.play_deploy --check
PYTHONPATH=Python mobile_build/.venv/bin/python -m mobile_build.deployment.play_deploy --build-only
```

Upload an app's first bundle in Play Console by hand; the API cannot create a first release. Bundles land in `mobile_build/build/play/<number>/` and share the Firebase version counter. Back up the upload key under the manager's credentials folder with the Beta key. Until the pinned manager includes `build_manager.google_play`, the helpers load it from the running manager checkout (or `BUILD_MANAGER_PYTHONPATH`).

## Prepare a native build

Complete [tooling readiness](operator/setup.md#project-tooling-readiness-and-repair). Use the [platform recipes](mobile-handbook.md#run-in-an-iphone-simulator-and-open-xcode) and [prepared wheel cache](mobile-device-deployment.md). Source staging defaults to committed inputs; `--allow-dirty` supports development. Normal app artifacts precede the separate Briefcase test build. The [artwork installer](mobile-preparation.md#launcher-artwork) runs during native composition.

## Native navigation foundation checks

With the test-mode app on an owned virtual device, run from `mobile_build`:

```sh
python validation/app_shell/navigation.py --adb /path/to/android-sdk/platform-tools/adb --device emulator-5554
python validation/app_shell/navigation.py --ios --device SIMULATOR_UUID --output logs/navigation/apple-lifecycle
```

Android verifies keyboard insets, resize, Activity recreation and process restoration, then resets size/density. Apple checks scene rotation, backgrounding and restoration. The test fixture owns its synthetic draft. Use independent suites for picker permissions, folds, iPad window independence and physical Boox behavior.

## Open the app in Xcode

From `mobile_build` with the wheel cache exposed and a compatible Xcode selected:

```sh
python -m briefcase update iOS --no-input &&
python -m briefcase build iOS --no-input &&
python -m briefcase open iOS
```

Choose the normal app scheme and simulator. The build restores the normal launcher after a test-mode run. Reconfigure signing before a direct physical build.

## Build and deploy to a paired iPhone over Wi-Fi

Sign into Xcode, pair the phone or iPad by USB and trust the computer. Enable Developer Mode, restart as prompted and finish Xcode preparation. Put both devices on the same Wi-Fi and unplug USB. From the root:

```sh
mobile_build/.venv/bin/python -m mobile_build.deployment.device_tools configure --team TEAM_ID --device DEVICE_UDID
mobile_build/.venv/bin/python -m mobile_build.deployment.device_tools status
mobile_build/.venv/bin/python -m mobile_build.deployment.device_tools deploy --device DEVICE_UDID
```

Use the existing team; the helper records its identity privately in `mobile_build/.device.json`. Manager runs take the team from the Manager's Apple signing section instead, and refuse one that differs from the team saved here. Status should show `localNetwork` or `wireless`. Use `--allow-wired` to permit USB. `build` prepares without installing. `deploy-all --allow-wired` uses the saved target list. First launch may require developer trust in Settings → General → VPN & Device Management; rerun `launch` afterward. See [identity checks and recovery](mobile-device-deployment.md).

These direct commands, like the Android helper above, build the Go bridge with the project's pinned Go. Prepare it once with **Update project tooling** in Build Manager. The bridge build then puts that toolchain first on `PATH`, so no shell setup is needed. Without a prepared toolchain the build uses any `go` already on `PATH` and stops with "Install the pinned Go 1.26.9 toolchain first" if there is none.

## Host validation

From the repository root with the [development environments](../testing/testing.md#run-everyday-checks) prepared:

```sh
python3 dev.py test desktop 'test_mobile_*.py'
python3 dev.py test mobile
PYTHONPATH=Python:Python/tests:Python/tests/mobile_runtime .venv/bin/python -m mobile_runtime_smoke --target host
```

On Windows use `py` and set `$env:PYTHONPATH = "Python;Python/tests;Python/tests/mobile_runtime"` for the smoke command using `.venv/Scripts/python.exe`. The Toga dummy backend verifies host behavior. Use [platform checks](../testing/platform-checks.md) for native UI and embedded runtime evidence.

## Hosted builds and runtime checks

[Native builds](../../../.github/workflows/mobile-build.yml?checkout) test development APKs and simulator apps. [Runtime checks](../../../.github/workflows/mobile-runtime.yml?checkout) test pinned CPython on Android/iOS. Both have platform-selectable diagnostics and source-bound result verification; full releases require both platforms. For signed Apple distribution, see [TestFlight and Friends](mobile-testflight.md#automatic-distribution-to-friends).
