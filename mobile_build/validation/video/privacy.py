"""Run native privacy/call probes on disposable manager-owned mobile devices."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from hashlib import sha1
from io import BytesIO
import json
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import time
from uuid import uuid4
from zipfile import ZipFile, ZIP_DEFLATED

from build_manager.android_emulators import AndroidEmulator
from build_manager.apple_simulators import AppleSimulators
from logistics_build.build_retention import scratch
from mobile_build.deployment.android_deploy import (
    deployment_environment,
    tools_environment,
    build_tools,
)
from mobile_build.validation.video.probe import (
    CLOUD_FIXTURES,
    EMULATOR_IMAGE,
    EMULATOR_MODEL,
    MAIN_ACTIVITY,
    REPORT,
    ca_store_name,
    cloud_fixtures,
    mount_disposable_ca_store,
    prepare,
    sign_debug_apk,
)
from mobile_build.validation.app_shell.duo_pose import prepare as prepare_ios

BUNDLE = "io.github.ispaure.logisticsmobile"
IOS_BUNDLE = "io.github.ispaure.logisticsvideoprivacyqa"
ENTRY = (
    "from tests.logisticsmobile.video_privacy_probe import main\nmain().main_loop()\n"
)
ENTRYPOINTS = ("logisticsmobile/__main__.py", "tests/logisticsmobile/__main__.py")
CONTEXT_FILE = "tests/logisticsmobile/video-privacy-context.txt"
ACTION_REQUEST = "video-privacy-action.json"
ACTION_DONE = "video-privacy-action-done.json"
# The emulator's synthetic GSM modem places and answers calls for this number.
CALL_NUMBER = "5550100"
APP_SWITCH_SETTLE_SECONDS = 0.7


def write_privacy_apk(source, destination, context):
    """Copy a restaged APK so it starts the privacy probe with the selected context."""
    with ZipFile(source) as archive:
        payload = BytesIO()
        with (
            ZipFile(BytesIO(archive.read("assets/chaquopy/app.imy"))) as old,
            ZipFile(payload, "w", ZIP_DEFLATED) as new,
        ):
            for entry in old.infolist():
                new.writestr(
                    entry,
                    ENTRY
                    if entry.filename in ENTRYPOINTS
                    else old.read(entry.filename),
                )
            new.writestr(CONTEXT_FILE, context)
        build = json.loads(archive.read("assets/chaquopy/build.json"))
        build["assets"]["app.imy"] = sha1(payload.getvalue()).hexdigest()
        with ZipFile(destination, "w") as new:
            for entry in archive.infolist():
                new.writestr(
                    entry,
                    payload.getvalue()
                    if entry.filename == "assets/chaquopy/app.imy"
                    else json.dumps(build)
                    if entry.filename == "assets/chaquopy/build.json"
                    else archive.read(entry.filename),
                )


class AndroidPrivacyDevice:
    """An owned emulator running the debug-signed privacy APK, trusting the fixture CA."""

    bundle = BUNDLE

    def __init__(self, workspace, output, events, platform):
        self.workspace, self.output, self.events = workspace, output, events
        self.platform = platform
        self.emulator = None
        self.serial = None

    def start(self, binary, context, rclone):
        """Restage, sign and install the APK, trust the fixture CA, then launch the app."""
        env, _ = tools_environment(deployment_environment())
        tools = build_tools(env)
        unsigned = prepare(binary, self.workspace, cloud=True, rclone=rclone)
        rewritten = self.workspace / "privacy-unsigned.apk"
        write_privacy_apk(unsigned, rewritten, context)
        signed = sign_debug_apk(
            rewritten,
            self.workspace,
            env,
            tools,
            common_name="Disposable Video Privacy QA",
            signed_name="privacy.apk",
        )
        self.emulator = AndroidEmulator(
            env["ANDROID_HOME"], self.workspace / "device", environment=env
        )
        self.serial = self.emulator.start(EMULATOR_IMAGE, EMULATOR_MODEL)["serial"]
        self.adb("install", str(signed))
        self.restart_adb_as_root()
        ca = self.workspace / CLOUD_FIXTURES / "tls/ca.pem"
        mount_disposable_ca_store(self.adb, ca, ca_store_name(ca))
        self.launch()

    def adb(self, *args):
        """Run one adb command against the owned emulator and return its output."""
        return self.emulator.invoke("-s", self.serial, *args)

    def restart_adb_as_root(self):
        """Restart adbd as root, retrying twice while the emulator settles."""
        for attempt in range(3):
            try:
                self.adb("root")
                self.adb("wait-for-device")
                break
            except RuntimeError:
                if attempt == 2:
                    raise
                time.sleep(1)

    def read(self, name):
        """Return one JSON file from the app cache."""
        return json.loads(self.adb("shell", "run-as", self.bundle, "cat", "cache/" + name))

    def write(self, name, value):
        """Atomically replace one JSON file in the app cache."""
        response = self.workspace / "response.json"
        response.write_text(json.dumps(value))
        self.adb("push", str(response), "/data/local/tmp/response.json")
        self.adb(
            "shell",
            "run-as",
            self.bundle,
            "sh",
            "-c",
            "'cat /data/local/tmp/response.json > cache/"
            + name
            + ".tmp && mv cache/"
            + name
            + ".tmp cache/"
            + name
            + "'",
        )

    def launch(self):
        """Bring the app's main activity to the front."""
        self.adb("shell", "am", "start", "-W", "-n", self.bundle + MAIN_ACTIVITY)

    def perform(self, action, result):
        """Carry out one requested system transition; unknown actions do nothing."""
        handler = {
            "switch": self.switch_away_and_back,
            "sleep": self.sleep_and_wake,
            "call_begin": self.begin_call,
            "call_end": self.end_call,
            "call_answer": self.answer_call,
        }.get(action)
        if handler is not None:
            handler(result)

    def switch_away_and_back(self, result):
        self.adb("shell", "input", "keyevent", "KEYCODE_HOME")
        time.sleep(APP_SWITCH_SETTLE_SECONDS)
        self.launch()

    def sleep_and_wake(self, result):
        """Power the screen off, record the power state, then wake and relaunch."""
        self.adb("shell", "input", "keyevent", "KEYCODE_SLEEP")
        time.sleep(APP_SWITCH_SETTLE_SECONDS)
        result["power_off"] = self.adb("shell", "dumpsys", "power")[-3000:]
        self.adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        self.adb("shell", "wm", "dismiss-keyguard")
        self.launch()

    def begin_call(self, result):
        self.adb("emu", "gsm", "call", CALL_NUMBER)

    def end_call(self, result):
        self.adb("emu", "gsm", "cancel", CALL_NUMBER)
        self.launch()

    def answer_call(self, result):
        self.adb("emu", "gsm", "accept", CALL_NUMBER)

    def collect_evidence(self):
        """Save emulator logs, then always remove the emulator."""
        if self.emulator is None:
            return
        try:
            startup_log = self.emulator.workspace / "emulator.log"
            if startup_log.is_file():
                shutil.copy2(startup_log, self.output / "emulator.log")
            if self.serial is not None:
                (self.output / "logcat.txt").write_text(
                    self.emulator.invoke("-s", self.serial, "logcat", "-d", timeout=30)
                )
        finally:
            self.emulator.cleanup()
            (self.output / "cleanup.json").write_text(
                json.dumps(dict(device=self.serial, emulator_removed=True))
            )


class IosPrivacyDevice:
    """An owned simulator running a scratch privacy app, recorded across transitions."""

    bundle = IOS_BUNDLE

    def __init__(self, workspace, output, events, platform):
        self.workspace, self.output, self.events = workspace, output, events
        self.platform = platform
        self.label = "Build Manager Video Privacy " + uuid4().hex
        self.client = None
        self.device = None
        self.simulator = None
        self.cache = None
        self.recording = None

    def start(self, binary, context, rclone):
        """Stage the app, create and boot a simulator trusting the CA, then launch while recording."""
        app = self.stage_app(binary, context, rclone)
        self.client = AppleSimulators()
        runtime, model = next(
            (runtime, row["deviceTypeIdentifier"])
            for runtime, rows in self.client.devices()["devices"].items()
            for row in rows
            if row.get("isAvailable") and self.platform in row["name"]
        )
        from logistics_build.simulator_leases import Simulator

        # Under the Build Manager a shared simulator it lends booted and resets (the
        # keychain too, so the trusted CA goes); elsewhere an owned one.
        self.simulator = Simulator(self.client, self.label, model, runtime, purpose="Logistics video privacy")
        self.device = self.simulator.acquire()
        self.label = self.simulator.name
        (self.output / "lease.json").write_text(json.dumps(self.simulator.record(model=model)))
        self.simulator.boot()
        self.client.invoke(
            "keychain",
            self.device,
            "add-root-cert",
            str(self.workspace / CLOUD_FIXTURES / "tls/ca.pem"),
        )
        self.client.invoke("install", self.device, str(app))
        self.cache = (
            Path(self.client.invoke("get_app_container", self.device, self.bundle, "data"))
            / "Library/Caches"
        )
        # The simulator recording covers real app-switch transitions; it has no device audio track.
        self.recording = subprocess.Popen(
            [
                "xcrun",
                "simctl",
                "io",
                self.device,
                "recordVideo",
                "--codec=h264",
                str(self.output / "transitions.mov"),
            ],
            stdout=subprocess.DEVNULL,
            stderr=(self.output / "recording.log").open("w"),
        )
        self.launch()

    def stage_app(self, binary, context, rclone):
        """Return an ad-hoc signed scratch app that starts the privacy probe with cloud fixtures."""
        app = prepare_ios(binary, self.workspace / "build")
        (app / "app/logisticsmobile/__main__.py").write_text(ENTRY)
        (app / "app" / CONTEXT_FILE).write_text(context)
        (app / "app/tests/logisticsmobile/__main__.py").write_text(ENTRY)
        for bytecode in (app / "app/tests/logisticsmobile/__pycache__").glob(
            "__main__*.pyc"
        ):
            bytecode.unlink()
        shutil.copytree(
            cloud_fixtures(self.workspace, rclone=rclone),
            app / "app/tests/logisticsmobile" / CLOUD_FIXTURES,
        )
        for name in ("PlugIns", "Extensions"):
            shutil.rmtree(app / name, ignore_errors=True)
        info = plistlib.loads((app / "Info.plist").read_bytes())
        info["CFBundleIdentifier"] = self.bundle
        (app / "Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run(
            ["codesign", "--force", "--deep", "--sign", "-", str(app)],
            check=True,
            capture_output=True,
        )
        return app

    def locate(self, name):
        """Return the cached file's path, wherever the probe nested it."""
        paths = list(self.cache.rglob(name))
        return paths[0] if paths else self.cache / name

    def read(self, name):
        """Return one JSON file from the app cache."""
        return json.loads(self.locate(name).read_text())

    def write(self, name, value):
        """Atomically replace one JSON file beside the probe's action request."""
        target = self.locate(ACTION_REQUEST).with_name(name)
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(value))
        temp.replace(target)

    def launch(self):
        """Launch the app with logged output, retrying twice unless the shell crashed."""
        for attempt in range(3):
            try:
                self.client.invoke("launch", "--stdout=" + str(self.output / "app.stdout.log"),
                                   "--stderr=" + str(self.output / "app.stderr.log"), self.device, self.bundle)
                return
            except RuntimeError as error:
                # A shell crash may restart the app and reset the probe.
                # Never continue and mistake a second run for a valid transition.
                if "probably crashed" in str(error):
                    self.events.append(dict(action="simulator_shell_crash", error=str(error)))
                    raise
                self.events.append(
                    dict(
                        action="launch_retry",
                        attempt=attempt + 1,
                        error=str(error),
                    )
                )
                if attempt == 2:
                    raise
                time.sleep(1)

    def perform(self, action, result):
        """Carry out one requested transition; calls and unknown actions do nothing."""
        if action in ("switch", "sleep"):
            self.client.invoke("launch", self.device, "com.apple.Preferences")
            time.sleep(APP_SWITCH_SETTLE_SECONDS)
            self.launch()
        if action == "sleep":
            result["scope"] = (
                "Injected protected-data lock notification plus real app background/resume; not physical sleep"
            )

    def collect_evidence(self):
        """Stop the recording, save SpringBoard logs, then always remove the simulator."""
        if self.recording is not None:
            self.recording.send_signal(signal.SIGINT)
            try:
                self.recording.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.recording.terminate()
                self.recording.wait(timeout=10)
        if self.client is None or self.device is None:
            return
        try:
            (self.output / "springboard.log").write_text(
                self.client.invoke(
                    "spawn",
                    self.device,
                    "log",
                    "show",
                    "--last",
                    "2m",
                    "--style",
                    "compact",
                    "--predicate",
                    'process == "SpringBoard"',
                    timeout=30,
                )
            )
        except RuntimeError as error:
            (self.output / "diagnostics-error.txt").write_text(str(error))
        finally:
            self.simulator.release()
            (self.output / "cleanup.json").write_text(
                json.dumps(dict(device=self.device, simulator_removed=not self.simulator.shared,
                                simulator_returned=self.simulator.shared))
            )


def run_privacy_probe(platform, binary, output, *, context="all", rclone=None):
    """Run the native privacy/call probe on an owned emulator or simulator and save its evidence."""
    binary, output = Path(binary).resolve(), Path(output).resolve()
    output.mkdir(parents=True, exist_ok=False)
    events = []
    with scratch() as workspace:
        device_type = AndroidPrivacyDevice if platform == "android" else IosPrivacyDevice
        device = device_type(workspace, output, events, platform)
        try:
            device.start(binary, context, rclone)
            answer_privacy_actions(device, platform, output, events)
        finally:
            provenance = workspace / CLOUD_FIXTURES / "fixture-tool.json"
            if provenance.is_file():
                shutil.copy2(provenance, output / "fixture-tool.json")
            (output / "external-actions.json").write_text(json.dumps(events, indent=2))
            device.collect_evidence()


def read_or_none(device, name):
    """Return a cached JSON file, or None while it is absent or partly written."""
    try:
        return device.read(name)
    except (OSError, RuntimeError, ValueError):
        return None


def answer_privacy_actions(device, platform, output, events):
    """Perform each new action the probe requests until it reports, for up to 15 minutes."""
    deadline = time.monotonic() + 900
    last_sequence = 0
    while time.monotonic() < deadline:
        report = read_or_none(device, REPORT)
        if report is not None:
            report["external_actions"] = events
            (output / "result.json").write_text(json.dumps(report, indent=2))
            if not report["success"]:
                raise RuntimeError(report.get("error", "Native privacy probe failed"))
            print(
                json.dumps(dict(platform=platform, success=True, cases=len(report["cases"]))),
                flush=True,
            )
            return
        try:
            request = device.read(ACTION_REQUEST)
        except (OSError, RuntimeError, ValueError):
            time.sleep(0.1)
            continue
        if request["sequence"] == last_sequence:
            time.sleep(0.1)
            continue
        last_sequence = request["sequence"]
        result = dict(request, platform=platform)
        device.perform(request["action"], result)
        result["completed"] = True
        events.append(result)
        (output / "live-actions.json").write_text(json.dumps(events, indent=2))
        device.write(ACTION_DONE, result)
    raise TimeoutError("Native privacy probe timed out")


def main():
    """Run the privacy probe from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("platform", choices=("android", "iPhone", "iPad"))
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rclone", type=Path, help="Pinned host rclone for synthetic fixtures when absent from a frozen source snapshot")
    parser.add_argument(
        "--context", choices=("all", "remote", "crypt", "localcrypt", "scope"), default="all"
    )
    args = parser.parse_args()
    run_privacy_probe(
        args.platform,
        args.binary.resolve(),
        args.output.resolve(),
        context=args.context,
        rclone=args.rclone,
    )


if __name__ == "__main__":
    main()
