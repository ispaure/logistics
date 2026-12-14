// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package io.github.ispaure.logistics.audio;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Query anticipated media outputs, never the list of paired/nearby devices. */
public final class AudioOutputs {
    public interface Listener { void changed(); void lost(); }
    private final AudioManager audio;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private Listener listener;
    private String previous;
    private boolean polling, pollScheduled;
    private final AudioDeviceCallback devices = new AudioDeviceCallback() {
        @Override public void onAudioDevicesAdded(AudioDeviceInfo[] values) { notifyChange(); }
        @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] values) {
            for (AudioDeviceInfo device : values) {
                if (device.isSink()) {
                    Listener value = listener;
                    if (value != null) value.lost();
                    break;
                }
            }
            notifyChange();
        }
    };
    private final Runnable poll = new Runnable() {
        @Override public void run() {
            pollScheduled = false;
            if (!polling) return;
            notifyChange();
            schedulePoll();
        }
    };
    public AudioOutputs(Context context, Listener value) {
        audio = (AudioManager)context.getSystemService(Context.AUDIO_SERVICE);
        listener = value;
        previous = outputs();
        audio.registerAudioDeviceCallback(devices, handler);
    }
    public void setPolling(boolean active) {
        polling = active && listener != null;
        if (polling) {
            schedulePoll();
        } else if (pollScheduled) {
            handler.removeCallbacks(poll);
            pollScheduled = false;
        }
    }
    private void schedulePoll() {
        if (polling && !pollScheduled) pollScheduled = handler.postDelayed(poll, 100);
    }
    public String refreshOutputs() {
        return previous = outputs();
    }
    private void notifyChange() {
        if (listener == null) return;
        String next = outputs();
        if (!next.equals(previous)) {
            previous = next;
            Listener value = listener;
            if (value != null) value.changed();
        }
    }
    public boolean inCall() {
        int mode = audio.getMode();
        return mode == AudioManager.MODE_IN_CALL || mode == AudioManager.MODE_IN_COMMUNICATION || mode == AudioManager.MODE_RINGTONE;
    }
    public String outputs() {
        try {
            List<AudioDeviceInfo> selected = Collections.emptyList();
            if (Build.VERSION.SDK_INT >= 33) {
                try {
                    selected = audio.getAudioDevicesForAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build());
                } catch (SecurityException ignored) {
                    // Some devices restrict the selected-route query.
                }
            }
            if (selected.isEmpty()) selected = unambiguousOutputs();
            if (selected.isEmpty()) return "null";
            JSONArray rows = new JSONArray();
            for (AudioDeviceInfo device : selected) {
                int type = device.getType();
                if (type == AudioDeviceInfo.TYPE_UNKNOWN) return "null";
                boolean bluetooth = type == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP || type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                    type == AudioDeviceInfo.TYPE_HEARING_AID ||
                    (Build.VERSION.SDK_INT >= 31 && (type == AudioDeviceInfo.TYPE_BLE_HEADSET || type == AudioDeviceInfo.TYPE_BLE_SPEAKER)) ||
                    (Build.VERSION.SDK_INT >= 33 && type == AudioDeviceInfo.TYPE_BLE_BROADCAST);
                String id = bluetooth ? (Build.VERSION.SDK_INT >= 28 ? device.getAddress() : null)
                    : Integer.toString(device.getId());
                if (bluetooth && (id == null || id.isEmpty() || "02:00:00:00:00:00".equals(id))) return "null";
                CharSequence name = device.getProductName();
                rows.put(new JSONObject().put("id", id).put("type", type).put("bluetooth", bluetooth)
                    .put("name", name == null ? "" : name.toString()));
            }
            return rows.toString();
        } catch (Exception error) {
            return "null"; // Missing permission/identity is never an approved speaker.
        }
    }
    private List<AudioDeviceInfo> unambiguousOutputs() {
        AudioDeviceInfo[] connected = audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS);
        if (connected.length == 1) return Collections.singletonList(connected[0]);
        List<AudioDeviceInfo> speakers = new ArrayList<>();
        for (AudioDeviceInfo device : connected) {
            int type = device.getType();
            if (type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER || type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER_SAFE)
                speakers.add(device);
            else if (type != AudioDeviceInfo.TYPE_BUILTIN_EARPIECE) return Collections.emptyList();
        }
        // The receiver and speaker can both be enumerated on a phone with no
        // connected accessories. Neither physical output needs approval.
        return speakers;
    }
    public void close() {
        listener = null;
        setPolling(false);
        audio.unregisterAudioDeviceCallback(devices);
    }
}
