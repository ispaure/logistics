// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT
package io.github.ispaure.logistics.video;

import android.os.Handler;
import android.os.SystemClock;
import org.videolan.libvlc.LibVLC;
import org.videolan.libvlc.RendererDiscoverer;
import org.videolan.libvlc.RendererItem;

public final class CastDiscoveryProbe {
    private static void check(boolean condition, String observation) {
        if (!condition) throw new AssertionError(observation);
    }

    public static void main(String[] args) {
        Handler queue = new Handler();
        int[] changes = {0}, disconnects = {0};
        RendererItem[] active = {null};
        CastDiscovery[] owner = {null};
        LibVLC vlc = new LibVLC();
        owner[0] = new CastDiscovery(vlc, queue, () -> changes[0]++, item -> {
            if (active[0] != item) return;
            disconnects[0]++;
            active[0] = null;
            owner[0].casting(false);
        });
        CastDiscovery discovery = owner[0];
        check(RendererDiscoverer.starts == 0 && queue.pending == null, "idle before first open");
        discovery.open();
        RendererDiscoverer.EventListener old = RendererDiscoverer.worker.listener;
        RendererItem first = new RendererItem();
        old.onEvent(new RendererDiscoverer.Event(1, first));
        old.onEvent(new RendererDiscoverer.Event(1, first));
        check(first.retains == 1 && discovery.contains(first), "one retained item per receiver");
        discovery.dismiss();
        check(queue.when == 10_000, "deadline from dismissal");
        Runnable cancelled = queue.pending;
        queue.advance(9_999);
        discovery.open();
        queue.advance(10_000);
        cancelled.run();
        check(RendererDiscoverer.starts == 1 && RendererDiscoverer.stops == 0 && discovery.contains(first), "quick reopen reuses scan");
        discovery.dismiss();
        discovery.dismiss();
        queue.advance(19_999);
        check(discovery.contains(first), "scan alive before deadline");
        RendererDiscoverer oldWorker = RendererDiscoverer.worker;
        RendererItem queued = new RendererItem(10);
        queued.retain(); // The native event runnable holds its own reference.
        queue.post(() -> {
            if (oldWorker.listener != null) {
                oldWorker.listener.onEvent(new RendererDiscoverer.Event(1, queued));
                queued.release();
            }
        });
        queue.advance(20_000);
        check(RendererDiscoverer.stops == 1 && first.releases == 1 && discovery.items().isEmpty(), "one stop and release at deadline");
        discovery.open();
        queue.drain();
        check(queued.retains == 1 && queued.releases == 1 && !discovery.contains(queued), "queued native event released without changing next scan");
        RendererDiscoverer.EventListener current = RendererDiscoverer.worker.listener;
        RendererItem selected = new RendererItem(22);
        RendererItem alias = new RendererItem(22);
        current.onEvent(new RendererDiscoverer.Event(1, selected));
        current.onEvent(new RendererDiscoverer.Event(1, alias));
        check(discovery.items().size() == 1 && alias.retains == 0, "equal wrappers share one row");
        int before = changes[0];
        old.onEvent(new RendererDiscoverer.Event(1, first));
        old.onEvent(new RendererDiscoverer.Event(2, selected));
        check(discovery.contains(selected) && !discovery.contains(first) && changes[0] == before, "late events cannot change the next picker");
        active[0] = selected;
        discovery.casting(true);
        discovery.dismiss();
        queue.advance(80_000);
        check(queue.pending == null && RendererDiscoverer.stops == 1, "established cast keeps route-loss listener");
        current.onEvent(new RendererDiscoverer.Event(2, alias));
        current.onEvent(new RendererDiscoverer.Event(2, selected));
        check(disconnects[0] == 1 && selected.releases == 1 && queue.when == 90_000, "receiver loss returns local once and arms grace");
        SystemClock.now = 90_000; // Deadline is due, but the Handler has not dispatched it.
        discovery.open();
        check(RendererDiscoverer.starts == 3 && RendererDiscoverer.stops == 2, "reopen at deadline starts fresh");
        RendererDiscoverer.EventListener revoked = RendererDiscoverer.worker.listener;
        discovery.stop();
        discovery.stop();
        discovery.dismiss();
        revoked.onEvent(new RendererDiscoverer.Event(1, selected));
        check(queue.pending == null && discovery.items().isEmpty() && RendererDiscoverer.stops == 3, "revoke during picker");
        discovery.open();
        discovery.dismiss();
        discovery.stop();
        discovery.stop();
        queue.advance(110_000);
        vlc.release(); // The closing player drops its hold before the queued cleanup.
        check(vlc.refs == 3, "retiring worker groups keep the native instance alive");
        queue.drain();
        check(vlc.refs == 0, "queued cleanup released the native instance");
        check(RendererDiscoverer.starts == 4 && RendererDiscoverer.stops == 4 && RendererDiscoverer.releases == 8,
            "close during grace; four retired workers and four failed starts released once");
        System.out.println("Android generated receivers: 4 starts, 4 stops, 4 releases, 4 failed starts released, 1 route loss");
    }
}
