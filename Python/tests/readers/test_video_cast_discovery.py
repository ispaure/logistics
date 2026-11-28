"""Exercise the mobile VLC discovery owners with generated receiver events."""

from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from commonUtils.testing.stages import TestStage
from logistics_build.build_retention import scratch

TEST_STAGE = TestStage.REGRESSION
ROOT = Path(__file__).resolve().parents[3]
VIDEO = ROOT / 'Python/features/video/mobile'
FIXTURES = Path(__file__).with_name('fixtures') / 'video'

ANDROID_STUBS = {
    'android/os/Handler.java': '''package android.os;
import java.util.ArrayDeque;
public class Handler {
    public Runnable pending;
    public long when;
    private final ArrayDeque<Runnable> posted = new ArrayDeque<>();
    public boolean post(Runnable run) { posted.add(run); return true; }
    public void drain() { while (!posted.isEmpty()) posted.remove().run(); }
    public boolean postAtTime(Runnable run, long when) { this.pending = run; this.when = when; return true; }
    public void removeCallbacks(Runnable run) { if (pending == run) pending = null; }
    public void advance(long now) {
        SystemClock.now = now;
        if (pending != null && when <= now) {
            Runnable due = pending;
            pending = null;
            due.run();
        }
    }
}''',
    'android/os/SystemClock.java': '''package android.os;
public class SystemClock {
    public static long now;
    public static long uptimeMillis() { return now; }
}''',
    'android/util/Log.java': '''package android.util;
public class Log {
    public static int d(String tag, String message) { System.out.println(tag + " " + message); return 0; }
}''',
    'org/videolan/libvlc/LibVLC.java': '''package org.videolan.libvlc;
public class LibVLC {
    public int refs = 1;
    public boolean retain() { if (refs == 0) throw new AssertionError("holding released VLC"); refs++; return true; }
    public void release() { if (--refs < 0) throw new AssertionError("duplicate VLC release"); }
}''',
    'org/videolan/libvlc/RendererItem.java': '''package org.videolan.libvlc;
public class RendererItem {
    public int retains, releases;
    private final int ref;
    public RendererItem() { this(1); }
    public RendererItem(int ref) { this.ref = ref; }
    @Override public boolean equals(Object other) {
        return other instanceof RendererItem && ref == ((RendererItem) other).ref;
    }
    public boolean retain() { retains++; return true; }
    public void release() { if (++releases > retains) throw new AssertionError("duplicate item release"); }
}''',
    'org/videolan/libvlc/RendererDiscoverer.java': '''package org.videolan.libvlc;
public class RendererDiscoverer {
    public static int starts, stops, releases;
    public static RendererDiscoverer worker;
    public static class Description {
        public String name;
        Description(String name) { this.name = name; }
    }
    public static class Event {
        public static final int ItemAdded = 1, ItemDeleted = 2;
        public final int type;
        private final RendererItem item;
        public Event(int type, RendererItem item) { this.type = type; this.item = item; }
        public RendererItem getItem() { return item; }
    }
    public interface EventListener { void onEvent(Event event); }
    public EventListener listener;
    private boolean released, active;
    private final boolean fail;
    public static Description[] list(LibVLC vlc) {
        return new Description[] { new Description("working"), new Description("failed") };
    }
    public RendererDiscoverer(LibVLC vlc, String name) { fail = name.equals("failed"); }
    public void setEventListener(EventListener listener) { this.listener = listener; }
    public boolean start() {
        if (fail) return false;
        worker = this;
        active = true;
        starts++;
        return true;
    }
    public void stop() {
        if (!active || listener == null) throw new AssertionError("stop order or duplicate stop");
        active = false;
        stops++;
    }
    public void release() {
        if (released || active) throw new AssertionError("release order or duplicate release");
        listener = null;
        released = true;
        releases++;
    }
}''',
}


class CastDiscoveryTests(unittest.TestCase):
    def run_probe(self, *args):
        run = subprocess.run(args, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        self.assertEqual(run.returncode, 0, run.stdout)
        print(run.stdout, end='')

    def test_android_discovery_lifecycle(self):
        java, javac = shutil.which('java'), shutil.which('javac')
        if not java or not javac or subprocess.run([javac, '-version'], capture_output=True).returncode:
            self.skipTest('Host JDK unavailable')
        with scratch() as folder:
            stubs = []
            for relative, content in ANDROID_STUBS.items():
                path = folder / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content)
                stubs.append(path)
            source = VIDEO / 'android/io/github/ispaure/logistics/video/CastDiscovery.java'
            self.run_probe(javac, '-d', folder, source, FIXTURES / 'CastDiscoveryProbe.java', *stubs)
            self.run_probe(java, '-cp', folder, 'io.github.ispaure.logistics.video.CastDiscoveryProbe')

    @unittest.skipUnless(sys.platform == 'darwin', 'Requires macOS Foundation')
    def test_ios_discovery_lifecycle(self):
        with scratch() as folder:
            probe = folder / 'cast-discovery'
            self.run_probe('clang', '-fobjc-arc', '-framework', 'Foundation', '-I', VIDEO / 'ios',
                           FIXTURES / 'cast_discovery.m', '-o', probe)
            self.run_probe(probe)
