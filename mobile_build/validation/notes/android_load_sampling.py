"""Read-only load measurements for controlled disposable Android comparisons."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import ctypes
from functools import lru_cache
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys

# Thresholds a load sample must meet before a measurement window may start,
# and the external CPU bound for the window itself. Recorded with each run.
POLICY = dict(stable_intervals=5, host_idle_min=.85, guest_idle_min=.75, external_host_busy_max=.20,
              host_available_min=4 * 1024 ** 3, guest_available_min=256 * 1024 ** 2, guest_iowait_max=.02,
              other_emulators=0, swapouts=0)
HOST_CPU_LOAD_INFO = 3


def proc_cpu(text):
    """Return the first eight aggregate ``cpu`` counters of a /proc/stat text."""
    line = next(line for line in text.splitlines() if line.startswith('cpu '))
    values = tuple(map(int, line.split()[1:9]))
    if len(values) != 8:
        raise ValueError('Incomplete /proc/stat CPU counters')
    return values


def cpu_idle(before, after, *, idle_index, bits=None):
    """Return the share of CPU ticks spent in counter ``idle_index`` between two readings.

    ``bits`` gives the width of counters that wrap around; None when nothing elapsed.
    """
    if len(before) != len(after):
        raise ValueError('CPU counter shape changed')
    deltas = [(new - old) & ((1 << bits) - 1) if bits else new - old for old, new in zip(before, after)]
    if any(delta < 0 for delta in deltas):
        raise ValueError('CPU counters moved backwards')
    total = sum(deltas)
    return deltas[idle_index] / total if total else None


@lru_cache(maxsize=1)
def mach_api():
    """Load libSystem with the Mach host statistics signatures declared."""
    lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib')
    lib.mach_host_self.restype = ctypes.c_uint32
    lib.host_statistics.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p,
                                   ctypes.POINTER(ctypes.c_uint32)]
    lib.host_statistics.restype = ctypes.c_int
    lib.mach_port_deallocate.argtypes = [ctypes.c_uint32, ctypes.c_uint32]
    return lib


def host_cpu():
    """Return host CPU counters, the index of the idle counter and the counter width (or None)."""
    if sys.platform == 'darwin':
        lib = mach_api()
        host = lib.mach_host_self()
        values, count = (ctypes.c_uint32 * 4)(), ctypes.c_uint32(4)
        try:
            if lib.host_statistics(host, HOST_CPU_LOAD_INFO, values, ctypes.byref(count)) != 0 or count.value != 4:
                raise RuntimeError('HOST_CPU_LOAD_INFO failed')
            return tuple(values), 2, 32
        finally:
            lib.mach_port_deallocate(ctypes.c_uint32.in_dll(lib, 'mach_task_self_').value, host)
    if sys.platform.startswith('linux'):
        return proc_cpu(Path('/proc/stat').read_text()), 3, None
    raise ValueError('Controlled host load capture currently supports macOS and Linux')


def host_memory():
    """Return the host's reclaimable memory in bytes and its cumulative swap-out count."""
    if sys.platform == 'darwin':
        text = subprocess.check_output(['vm_stat'], text=True, timeout=10)
        page = int(re.search(r'page size of (\d+) bytes', text)[1])
        def pages(name):
            return int(re.search(r'^' + re.escape(name) + r':\s+(\d+)', text, re.M)[1])
        return dict(available_bytes=page * sum(pages(x) for x in
                    ('Pages free', 'Pages inactive', 'Pages speculative')), swapouts=pages('Swapouts'))
    if sys.platform.startswith('linux'):
        memory = Path('/proc/meminfo').read_text()
        swap = Path('/proc/vmstat').read_text()
        return dict(available_bytes=int(re.search(r'^MemAvailable:\s+(\d+)', memory, re.M)[1]) * 1024,
                    swapouts=int(re.search(r'^pswpout\s+(\d+)', swap, re.M)[1]))
    raise ValueError('Unsupported controlled load host')


def emulator_processes():
    """List running emulator/QEMU processes with their pid and ``-avd`` name, ignoring shell text."""
    processes = []
    for line in subprocess.check_output(['ps', '-axo', 'pid=,command='], text=True, timeout=10).splitlines():
        pid, _, command = line.strip().partition(' ')
        try:
            argv = shlex.split(command)
        except ValueError:
            continue
        if argv and (Path(argv[0]).name == 'emulator' or Path(argv[0]).name.startswith('qemu-system-')):
            if '-avd' in argv and argv.index('-avd') + 1 < len(argv):
                processes.append(dict(pid=int(pid), avd=argv[argv.index('-avd') + 1]))
    return processes


def process_seconds(pid):
    """Return the CPU seconds ``ps`` reports for ``pid`` (``[days-]hh:mm:ss`` format)."""
    elapsed = subprocess.check_output(['ps', '-p', str(int(pid)), '-o', 'time='], text=True, timeout=10).strip()
    days, elapsed = elapsed.split('-', 1) if '-' in elapsed else ('0', elapsed)
    seconds = 0.0
    for field in elapsed.split(':'):
        seconds = seconds * 60 + float(field)
    return seconds + int(days) * 86400


def guest_stats(text):
    """Parse the guest's concatenated /proc/stat and /proc/meminfo output."""
    return dict(cpu=proc_cpu(text), available_bytes=int(re.search(r'^MemAvailable:\s+(\d+)', text, re.M)[1]) * 1024)


def eligible(sample):
    """Whether one load sample is quiet enough to count towards a stable pre-window run."""
    return (sample['owned_present'] and sample['other_emulators'] == POLICY['other_emulators']
        and sample['host_idle'] is not None and sample['host_idle'] >= POLICY['host_idle_min']
        and sample['guest_idle'] is not None and sample['guest_idle'] >= POLICY['guest_idle_min']
        and sample['guest_iowait'] is not None and sample['guest_iowait'] <= POLICY['guest_iowait_max']
        and sample['host_available_bytes'] >= POLICY['host_available_min']
        and sample['guest_available_bytes'] >= POLICY['guest_available_min']
        and sample['swapout_delta'] == POLICY['swapouts'])


def window_verdict(samples):
    """Accept or reject a measurement window from its samples; return ``(accepted, reason)``."""
    if not samples or any(not s['owned_present'] or s['other_emulators'] for s in samples):
        return False, 'Emulator isolation changed during the measurement'
    if any(s['swapout_delta'] for s in samples):
        return False, 'Host swapped during the measurement'
    timed = [s for s in samples if s['external_busy'] is not None and s['interval'] > 0]
    duration = sum(s['interval'] for s in timed)
    if not duration:
        return False, 'No host CPU interval captured'
    busy = sum(s['external_busy'] * s['interval'] for s in timed) / duration
    if busy > POLICY['external_host_busy_max']:
        return False, 'Other host CPU load exceeded 20 percent'
    return True, 'Isolated emulator, settled pre-window load, no swap and bounded external host CPU'


def normalized_external_busy(host_idle, emulator_cpu, interval):
    """Host CPU share busy outside the owned emulator over ``interval`` seconds, or None."""
    if host_idle is None or interval <= 0:
        return None
    return max(0.0, 1 - host_idle - emulator_cpu / (interval * (os.cpu_count() or 1)))
