// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT
package io.github.ispaure.logistics.video;

import android.os.Handler;
import android.os.SystemClock;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.function.Consumer;
import org.videolan.libvlc.LibVLC;
import org.videolan.libvlc.RendererDiscoverer;
import org.videolan.libvlc.RendererItem;

/** Main-thread owner of the VLC scan and its receiver references. */
final class CastDiscovery {
    private static final long REOPEN_GRACE_MS = 10_000;
    private final LibVLC vlc;
    private final Handler handler;
    private final Runnable changed;
    private final Consumer<RendererItem> removed;
    private Scan scan;
    private boolean pickerOpen, casting;
    private long deadline;
    private final Runnable expire = () -> {
        if (deadline != 0 && SystemClock.uptimeMillis() >= deadline) stop();
    };

    private static final class Scan {
        final ArrayList<RendererDiscoverer> discoverers = new ArrayList<>();
        // LibVLC 3.7.5 compares RendererItems by native ref in equals() but
        // inherits Object.hashCode(). Keep lookups on the equality path.
        final ArrayList<RendererItem> items = new ArrayList<>();
    }

    CastDiscovery(LibVLC vlc, Handler handler, Runnable changed, Consumer<RendererItem> removed) {
        this.vlc = vlc;
        this.handler = handler;
        this.changed = changed;
        this.removed = removed;
    }

    void open() {
        // A queued UI action can arrive before a due Handler callback.
        expire.run();
        cancelDeadline();
        pickerOpen = true;
        if (scan != null) return;
        Scan started = scan = new Scan();
        RendererDiscoverer.Description[] services = RendererDiscoverer.list(vlc);
        if (services == null) services = new RendererDiscoverer.Description[0];
        for (RendererDiscoverer.Description description : services) {
            RendererDiscoverer discoverer = new RendererDiscoverer(vlc, description.name);
            discoverer.setEventListener(event -> {
                if (started == scan && started.discoverers.contains(discoverer)) receive(started, event);
            });
            if (discoverer.start()) started.discoverers.add(discoverer);
            else discoverer.release();
        }
        android.util.Log.d("VideoCastDiscovery", "start workers=" + started.discoverers.size());
    }

    void dismiss() {
        if (!pickerOpen) return;
        pickerOpen = false;
        scheduleExpiry();
    }

    void casting(boolean active) {
        if (casting == active) return;
        casting = active;
        if (active) cancelDeadline();
        else scheduleExpiry();
    }

    private void scheduleExpiry() {
        if (scan == null || pickerOpen || casting || deadline != 0) return;
        deadline = SystemClock.uptimeMillis() + REOPEN_GRACE_MS;
        handler.postAtTime(expire, deadline);
    }

    private void cancelDeadline() {
        deadline = 0;
        handler.removeCallbacks(expire);
    }

    List<RendererItem> items() {
        return scan == null ? Collections.emptyList() : new ArrayList<>(scan.items);
    }

    boolean contains(RendererItem item) {
        return scan != null && scan.items.contains(item);
    }

    private void receive(Scan source, RendererDiscoverer.Event event) {
        RendererItem item = event.getItem();
        if (item == null) return;
        if (event.type == RendererDiscoverer.Event.ItemAdded) {
            if (!source.items.contains(item) && item.retain()) source.items.add(item);
        } else if (event.type == RendererDiscoverer.Event.ItemDeleted) {
            int index = source.items.indexOf(item);
            if (index >= 0) {
                RendererItem retained = source.items.remove(index);
                try {
                    removed.accept(retained);
                } finally {
                    retained.release();
                }
            }
        }
        changed.run();
    }

    void stop() {
        cancelDeadline();
        pickerOpen = false;
        Scan retired = scan;
        scan = null;
        if (retired == null) return;
        for (RendererDiscoverer discoverer : retired.discoverers) discoverer.stop();
        for (RendererItem item : retired.items) item.release();
        retired.items.clear();
        android.util.Log.d("VideoCastDiscovery", "stop workers=" + retired.discoverers.size());
        if (retired.discoverers.isEmpty()) return;
        // VLCObject.release() cancels its Handler callbacks. Let already queued
        // events reach the generation guard so VLC can release their item refs.
        // Hold the instance through this turn even if the player closes now.
        vlc.retain();
        handler.post(() -> {
            try {
                for (RendererDiscoverer discoverer : retired.discoverers) discoverer.release();
                retired.discoverers.clear();
            } finally {
                vlc.release();
            }
        });
    }
}
