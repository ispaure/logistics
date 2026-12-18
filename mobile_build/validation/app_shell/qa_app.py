"""Reach an installed disposable QA app's process and private cache on an emulator or simulator."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path
import shlex
import subprocess

ANDROID_MAIN_ACTIVITY = '/org.beeware.android.MainActivity'


def run_captured(*arguments, check=True, stdin_bytes=None):
    """Run one device command with captured output and the shared 30-second timeout."""
    return subprocess.run(arguments, input=stdin_bytes, capture_output=True, check=check, timeout=30)


class EmulatorQaApp:
    """A debuggable QA app on an Android emulator; its cache is reached through ``adb run-as``."""

    platform = 'android'

    def __init__(self, adb, device, bundle):
        self.prefix = (adb, '-s', device)
        self.bundle = bundle

    def command(self, *arguments, check=True, stdin_bytes=None):
        """Run ``adb -s DEVICE ARGUMENTS...`` and return the completed process."""
        return run_captured(*self.prefix, *arguments, check=check, stdin_bytes=stdin_bytes)

    def read_cache(self, name):
        """Return a cache file's bytes; a missing file yields the empty or error output of ``cat``."""
        return self.command('exec-out', 'run-as', self.bundle, 'cat', 'cache/' + name, check=False).stdout

    def write_cache(self, name, text):
        """Write ``text`` to a cache file; stdin carries the data, the script names only the fixed file."""
        script = shlex.quote('cat > cache/' + name)
        self.command('shell', 'run-as', self.bundle, 'sh', '-c', script, stdin_bytes=text.encode())

    def remove_cache(self, *names, check=True):
        """Delete cache files with ``rm -f``."""
        self.command('shell', 'run-as', self.bundle, 'rm', '-f', *('cache/' + name for name in names), check=check)

    def stop(self):
        """Force-stop the QA app."""
        self.command('shell', 'am', 'force-stop', self.bundle)

    def launch(self):
        """Start the QA app's main activity."""
        self.command('shell', 'am', 'start', '-n', self.bundle + ANDROID_MAIN_ACTIVITY)

    def uninstall(self):
        """Remove the QA package from the emulator."""
        self.command('uninstall', self.bundle)


class SimulatorQaApp:
    """A QA app on an iOS simulator; its cache is the data container's ``Library/Caches`` folder."""

    platform = 'ios'

    def __init__(self, device, bundle):
        self.device = device
        self.bundle = bundle
        container = self.command('get_app_container', device, bundle, 'data').stdout.decode().strip()
        self.cache = Path(container) / 'Library/Caches'

    def command(self, *arguments, check=True):
        """Run ``xcrun simctl ARGUMENTS...`` and return the completed process."""
        return run_captured('xcrun', 'simctl', *arguments, check=check)

    def read_cache(self, name):
        """Return a cache file's bytes, or ``b''`` while it does not exist."""
        path = self.cache / name
        return path.read_bytes() if path.exists() else b''

    def write_cache(self, name, text):
        """Write ``text`` to a cache file."""
        (self.cache / name).write_text(text)

    def remove_cache(self, *names):
        """Delete cache files that exist."""
        for name in names:
            (self.cache / name).unlink(missing_ok=True)

    def stop(self):
        """Terminate the QA app if it is running."""
        self.command('terminate', self.device, self.bundle, check=False)

    def launch(self, *options):
        """Launch the QA app, passing ``options`` (such as ``--stdout=PATH``) to ``simctl launch``."""
        self.command('launch', *options, self.device, self.bundle)

    def uninstall(self):
        """Remove the QA app from the simulator."""
        self.command('uninstall', self.device, self.bundle)
