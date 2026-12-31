// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package io.github.ispaure.logisticsmobile;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.database.ContentObserver;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import androidx.core.content.ContextCompat;

/** Delivers calendar, contrast and motion preference changes on the UI thread while snow is enabled. */
public final class SnowSignals {
    private final Context context;
    private Runnable changed;
    private final BroadcastReceiver clock = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            notifyChanged();
        }
    };
    private final ContentObserver accessibility = new ContentObserver(new Handler(Looper.getMainLooper())) {
        @Override public void onChange(boolean selfChange) {
            notifyChanged();
        }
    };

    public SnowSignals(Context context, Runnable changed) {
        this.context = context;
        this.changed = changed;
        IntentFilter filter = new IntentFilter(Intent.ACTION_TIME_CHANGED);
        filter.addAction(Intent.ACTION_TIMEZONE_CHANGED);
        ContextCompat.registerReceiver(context, clock, filter, ContextCompat.RECEIVER_NOT_EXPORTED);
        try {
            context.getContentResolver().registerContentObserver(
                Settings.Secure.getUriFor("high_text_contrast_enabled"), false, accessibility);
            context.getContentResolver().registerContentObserver(
                Settings.Global.getUriFor(Settings.Global.ANIMATOR_DURATION_SCALE), false, accessibility);
        } catch (RuntimeException failure) {
            context.unregisterReceiver(clock);
            context.getContentResolver().unregisterContentObserver(accessibility);
            throw failure;
        }
    }

    private void notifyChanged() {
        if (changed != null) changed.run();
    }

    public void close() {
        if (changed == null) return;
        changed = null;
        try {
            context.unregisterReceiver(clock);
        } finally {
            context.getContentResolver().unregisterContentObserver(accessibility);
        }
    }
}
