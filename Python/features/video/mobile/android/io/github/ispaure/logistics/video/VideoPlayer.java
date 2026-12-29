// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

package io.github.ispaure.logistics.video;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.PictureInPictureParams;
import android.app.PendingIntent;
import android.app.RemoteAction;
import android.graphics.drawable.Icon;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Paint;
import android.graphics.Rect;
import android.hardware.display.DisplayManager;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.content.res.ColorStateList;
import android.media.AudioAttributes;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioFocusRequest;
import android.media.AudioManager;
import android.net.Uri;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.view.Gravity;
import android.view.Display;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.accessibility.AccessibilityManager;
import android.widget.ImageButton;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.SeekBar;
import android.widget.TextView;
import android.widget.ScrollView;
import android.widget.PopupMenu;
import org.json.JSONArray;
import org.json.JSONObject;
import org.videolan.libvlc.LibVLC;
import org.videolan.libvlc.Media;
import org.videolan.libvlc.MediaPlayer;
import org.videolan.libvlc.RendererItem;
import org.videolan.libvlc.interfaces.IMedia;
import org.videolan.libvlc.util.VLCVideoLayout;
import java.util.ArrayList;
import java.util.TreeMap;

/** In-process VLC surface. No file intents, storage permissions or plaintext files. */
public final class VideoPlayer {
    private static final long SEEK_TIMEOUT_MS = 20000;
    private static final long CHAPTER_RESTART_MS = 1000;
    private static final String CHAPTER_HINT = ". Open Chapters for named positions and chapter skips.";
    private static final long EARLY_END_MARGIN_MS = 1500;
    private static final String AUDIO_PENDING_OUTPUT = "Audio has not started at this position. Video continues.";
    private enum Tail { NONE, AUDIO, VIDEO }
    public interface Listener {
        String controlInsets(String metrics);
        boolean allowed(boolean external);
        default boolean seekAllowed() { return allowed(false); }
        boolean requestPlay();
        default void outputActive(boolean active) {}
        void closed();
        void command(String name, String value);
    }

    final Activity activity;
    private final String sourceURL;
    private final FoldGeometry folds;
    private String transportFailure;
    private final TreeMap<Long, String> chapterStarts = new TreeMap<>();
    private int chapterTitle = -1;
    private boolean chaptersInvalidated;
    private AlertDialog chapterDialog;
    private long nextChapterLookup;
    private long openDeadline;
    private boolean aviFromBeginning;
    private boolean playbackFailed, optionsReloadPending;
    Listener listener;
    private final boolean restricted;

    /** Playback timing is about a private session when the video is restricted: never logged then. */
    private void trace(String message) {
        if (!restricted) android.util.Log.d("VideoPlayback", message);
    }
    private final LibVLC vlc;
    final MediaPlayer player;
    private final InlineSubtitles inlineSubtitles;
    final FrameLayout root;
    final VLCVideoLayout video;
    final LinearLayout controls;
    private final ScrollView controlsScroll;
    private final LinearLayout videoHeader;
    private final TextView videoTitle, sourceLabel;
    private Boolean chromeShown;
    private LinearLayout buttonGroups, transportButtons, utilityButtons;
    private boolean controlsArranged, controlsWide;
    private final TextView message;
    private final LinearLayout bufferingOverlay;
    private final TextView bufferingLabel;
    private boolean buffering;
    private AudioTrackSwitch audioTrackSwitch;
    private long audioSwitchBegan, audioSwitchFrames, audioSwitchDecoded;
    private boolean audioSwitchPrerollPending;
    private boolean networkWaiting, networkResumePending, playRequested;
    private long bufferPosition, observedClock = -1, observedFrames, observedAudio, lastAudioProgress, lastPlaybackProgress, lastFrameProgress, lastRenderedClock;
    private final TextView timeLabel;
    final SeekBar seek;
    private final ImageButton play;
    private final ImageButton fullscreenButton;
    private ImageButton previousChapterButton, nextChapterButton;
    private boolean chapterButtonsShown;
    private boolean dividedFullscreen, compactTransport;
    boolean fullscreen, controlsVisible = true, wasPip;
    private int previousSystemUi, previousBarBehavior, previousVisibleBars;
    private final Runnable hideControls = new Runnable() {
        @Override public void run() {
            AccessibilityManager accessibility = (AccessibilityManager) activity.getSystemService(Context.ACCESSIBILITY_SERVICE);
            if (fullscreen && attached && !buffering && audioTrackSwitch == null && observedFrames > 0 && resume < 0 && player.isPlaying() && !seek.isPressed()
                    && (openDialog == null || !openDialog.isShowing()) && !accessibility.isTouchExplorationEnabled())
                setControlsVisible(false);
            else if (fullscreen && attached) scheduleControls();
        }
    };
    final Handler handler = new Handler(Looper.getMainLooper());
    private int pipActionState = -1;
    private final String pipAction = "io.github.ispaure.logistics.video.PIP." + java.util.UUID.randomUUID();
    String pendingSubtitleURL;
    private String selectedSubtitleURL;
    private final JSONArray subtitles;
    private final CastDiscovery castDiscovery;
    private ExternalVideoDisplay externalDisplay;
    private RendererItem activeRenderer;
    private AlertDialog outputDialog;
    private android.widget.ArrayAdapter<String> outputLabels;
    private final ArrayList<Runnable> outputActions = new ArrayList<>();
    private final DisplayManager.DisplayListener outputDisplays = new DisplayManager.DisplayListener() {
        public void onDisplayAdded(int id) { updateOutputChoices(); }
        public void onDisplayRemoved(int id) { updateOutputChoices(); }
        public void onDisplayChanged(int id) { updateOutputChoices(); }
    };
    private boolean done, ended, attached, casting, wasSecure;
    private boolean seekAtEnd;
    private long seekBookmark = -1;
    private long resume, lastPosition, progressSeek = -1;
    private long pausedConfirmedPosition = -1, pausedSeekDeadline;
    private int playbackWatchCallbacks, timelineCallbacks, cacheUpdates;
    private boolean watchScheduled;
    private long startupVideoSeek = -1;
    private boolean inputWithoutVideo;
    private boolean audioOnlyTail;
    private int lastAudioOnlyTrack = -1;
    private boolean liveVideoOutput, confirmingStartupVideoSeek, startupSeekReset, startupSeekBuffered;
    private long startupSeekClock = -1;
    private long seekIssuedAt = -1, framesAtSeek, audioAtSeek, audioAtClock, framesAtClock, lastClockProgress;
    private long knownDuration;
    private boolean mediaStartsAtResume, resumeSeekSubmitted, inputHasVideoAndAudio, inputPlayedAudio, inputDisplayedVideo;
    private Tail tail = Tail.NONE;
    private int reopenAudioTrack = -1, reopenSubtitleTrack = -1, videoTailAudioPreference = -1;
    private int resumeVolume = 100;
    private boolean audioSuppressed;
    private int previousCapturePolicy = -1;
    private AlertDialog openDialog;
    private PopupMenu optionsMenu;
    private PlaybackControls tools;
    private PausePresentation pausePresentation;
    private final AudioManager audio;
    private AudioFocusRequest focusRequest;
    private boolean focusHeld, manualResumeRequired, pausePending, lockHidden, playbackActive;
    private boolean reloadVideoAfterBackground;
    private final AudioManager.OnAudioFocusChangeListener focusListener = change -> {
        if (change != AudioManager.AUDIOFOCUS_GAIN) {
            focusHeld = false;
            pause();
        }
        // Gaining focus never grants permission to auto-resume.
    };
    private final AudioDeviceCallback deviceCallback = new AudioDeviceCallback() {
        @Override public void onAudioDevicesAdded(AudioDeviceInfo[] devices) {
            if (restricted && hasExternalAudio()) pause();
        }
        @Override public void onAudioDevicesRemoved(AudioDeviceInfo[] devices) {
            for (AudioDeviceInfo device : devices) {
                if (device.isSink()) { pause(); break; }
            }
        }
    };

    public VideoPlayer(Activity activity, String url, long start, boolean restricted,
                       String subtitles, Listener listener) {
        this.activity = activity;
        this.sourceURL = url;
        audio = (AudioManager) activity.getSystemService(Context.AUDIO_SERVICE);
        activity.setVolumeControlStream(android.media.AudioManager.STREAM_MUSIC);
        this.listener = listener;
        this.restricted = restricted;
        restrictAudioCapture();
        this.resume = start;
        this.lastPosition = start;
        try { this.subtitles = new JSONArray(subtitles); }
        catch (Exception error) { throw new IllegalArgumentException("Invalid subtitle list", error); }
        vlc = createVlc();
        player = new MediaPlayer(vlc);
        castDiscovery = new CastDiscovery(vlc, handler, this::updateOutputChoices, this::castReceiverRemoved);

        root = createRoot();
        video = new VLCVideoLayout(activity);
        root.addView(video, new FrameLayout.LayoutParams(-1, -1));
        View tapSurface = addTapSurface();
        bufferingOverlay = new LinearLayout(activity);
        bufferingLabel = addBufferingOverlay();
        controls = new LinearLayout(activity);
        controlsScroll = addControlDeck();
        inlineSubtitles = new InlineSubtitles(this, handler, controlsScroll, () ->
            attached && liveVideoOutput && !done && !lockHidden && !casting && externalDisplay == null && !restricted &&
            root.getWindowVisibility() == View.VISIBLE &&
            !activity.isInPictureInPictureMode() &&
            (activity.getWindow().getAttributes().flags & WindowManager.LayoutParams.FLAG_SECURE) == 0);
        videoHeader = createHeaderContainer();
        videoTitle = new TextView(activity);
        sourceLabel = addVideoHeader();
        root.setOnApplyWindowInsetsListener(this::applyControlInsets);

        message = addStatusMessage();
        timeLabel = new TextView(activity);
        seek = addTimeline();
        addControlRows();
        play = addTransportButtons();
        fullscreenButton = addUtilityButtons();
        arrangeControls(activity.getResources().getDisplayMetrics().widthPixels);
        folds = new FoldGeometry(activity, root, root::requestApplyInsets);

        player.setEventListener(this::onPlayerEvent);
        pausePresentation = new PausePresentation(this);
        tools = new PlaybackControls(this, tapSurface);
        installMedia();
        registerPlaybackCallbacks();
    }

    private LibVLC createVlc() {
        ArrayList<String> options = new ArrayList<>();
        options.add("--no-video-title-show");
        options.add("--no-snapshot-preview");
        options.add("--stats");
        options.add("--quiet");
        return new LibVLC(activity, options);
    }

    private FrameLayout createRoot() {
        FrameLayout root = new FrameLayout(activity) {
            @Override public void onWindowFocusChanged(boolean focused) {
                super.onWindowFocusChanged(focused);
                if (focused && fullscreen) updateChrome();
            }
            @Override protected void onWindowVisibilityChanged(int visibility) {
                super.onWindowVisibilityChanged(visibility);
                if (inlineSubtitles != null) inlineSubtitles.refresh();
                if (attached && visibility == View.VISIBLE) refreshVisibleTimeline();
            }
            @Override protected void onSizeChanged(int width, int height, int oldWidth, int oldHeight) {
                super.onSizeChanged(width, height, oldWidth, oldHeight);
                // Insets can arrive before rotation updates our bounds. Repeat
                // their calculation after layout so old landscape dimensions
                // cannot collapse the portrait controls to zero width.
                if (width > 0 && height > 0) post(this::requestApplyInsets);
            }
            @Override protected void onMeasure(int widthSpec, int heightSpec) {
                // Choose the rows before children are measured. A change during
                // layout would place stale full-width rows side by side.
                FrameLayout.LayoutParams frame = (FrameLayout.LayoutParams) controlsScroll.getLayoutParams();
                arrangeControls(View.MeasureSpec.getSize(widthSpec) - frame.leftMargin - frame.rightMargin);
                super.onMeasure(widthSpec, heightSpec);
            }
        };
        root.setBackgroundColor(Color.BLACK);
        root.setClickable(true);
        return root;
    }

    private View addTapSurface() {
        View tapSurface = new View(activity);
        tapSurface.setContentDescription("Show or hide video controls");
        tapSurface.setOnClickListener(view -> {
            if (!fullscreen) setFullscreen(true);
            else setControlsVisible(!controlsVisible);
        });
        root.addView(tapSurface, new FrameLayout.LayoutParams(-1, -1));
        return tapSurface;
    }

    private TextView addBufferingOverlay() {
        bufferingOverlay.setOrientation(LinearLayout.VERTICAL);
        bufferingOverlay.setGravity(Gravity.CENTER);
        bufferingOverlay.addView(new android.widget.ProgressBar(activity));
        TextView bufferingLabel = new TextView(activity);
        bufferingLabel.setTextColor(Color.WHITE);
        bufferingLabel.setText("Switching audio…");
        bufferingLabel.setVisibility(View.GONE);
        bufferingOverlay.setContentDescription("Buffering video");
        bufferingOverlay.addView(bufferingLabel);
        bufferingOverlay.setVisibility(View.GONE);
        root.addView(bufferingOverlay, new FrameLayout.LayoutParams(-2, -2, Gravity.CENTER));
        return bufferingLabel;
    }

    private ScrollView addControlDeck() {
        controls.setOrientation(LinearLayout.VERTICAL);
        controls.setBackground(rounded(0xed181818, 20));
        controls.setPadding(dp(8), dp(6), dp(8), dp(4));
        ScrollView controlsScroll = new ScrollView(activity);
        controlsScroll.setFillViewport(false);
        controlsScroll.setOnTouchListener((view, event) -> {
            if (event.getActionMasked() == android.view.MotionEvent.ACTION_DOWN) handler.removeCallbacks(hideControls);
            if (event.getActionMasked() == android.view.MotionEvent.ACTION_UP
                    || event.getActionMasked() == android.view.MotionEvent.ACTION_CANCEL) scheduleControls();
            return false;
        });
        controlsScroll.addView(controls, new ScrollView.LayoutParams(-1, -2));
        FrameLayout.LayoutParams bottom = new FrameLayout.LayoutParams(-1, -2, Gravity.BOTTOM);
        root.addView(controlsScroll, bottom);
        return controlsScroll;
    }

    private LinearLayout createHeaderContainer() {
        LinearLayout videoHeader = new LinearLayout(activity);
        videoHeader.setOrientation(LinearLayout.VERTICAL);
        videoHeader.setBackgroundColor(0xa6000000);
        videoHeader.setPadding(dp(12), dp(8), dp(12), dp(8));
        return videoHeader;
    }

    private TextView addVideoHeader() {
        videoTitle.setTextColor(Color.WHITE);
        videoTitle.setTextSize(18);
        videoTitle.setTypeface(null, android.graphics.Typeface.BOLD);
        videoTitle.setSingleLine(true);
        videoTitle.setEllipsize(android.text.TextUtils.TruncateAt.MIDDLE);
        videoHeader.addView(videoTitle);
        TextView sourceLabel = new TextView(activity);
        sourceLabel.setTextColor(Color.WHITE);
        sourceLabel.setTextSize(12);
        videoHeader.addView(sourceLabel);
        root.addView(videoHeader, new FrameLayout.LayoutParams(-1, -2, Gravity.TOP));
        return sourceLabel;
    }

    private WindowInsets applyControlInsets(View view, WindowInsets insets) {
        // AppCompat can consume insets before they reach this decor overlay.
        // Read the window's insets so a transient bar or tablet taskbar still
        // reserves space for the controls even when the video runs behind it.
        WindowInsets windowInsets = view.getRootWindowInsets();
        if (windowInsets == null) windowInsets = insets;
        FrameLayout.LayoutParams frame = (FrameLayout.LayoutParams) controlsScroll.getLayoutParams();
        int margin = dp(12), extent = dp(48);
        JSONObject layout = tools == null ? null : tools.settings.optJSONObject("reader_layout");
        if (layout != null) { margin = dp(layout.optInt("margin", 12)); extent = dp(layout.optInt("extent", 48)); }
        int left = windowInsets.getSystemWindowInsetLeft(), top = windowInsets.getSystemWindowInsetTop();
        int right = windowInsets.getSystemWindowInsetRight(), bottomInset = windowInsets.getSystemWindowInsetBottom();
        if (Build.VERSION.SDK_INT >= 30) {
            int types = WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()
                | WindowInsets.Type.tappableElement() | WindowInsets.Type.mandatorySystemGestures();
            Insets safe = fullscreen ? windowInsets.getInsetsIgnoringVisibility(types) : windowInsets.getInsets(types);
            left = safe.left; top = safe.top; right = safe.right; bottomInset = safe.bottom;
        } else if (fullscreen) {
            left = Math.max(left, windowInsets.getStableInsetLeft());
            top = Math.max(top, windowInsets.getStableInsetTop());
            right = Math.max(right, windowInsets.getStableInsetRight());
            bottomInset = Math.max(bottomInset, windowInsets.getStableInsetBottom());
        }
        frame.setMargins(left + margin, top + margin, right + margin, bottomInset + dp(6));
        try {
            JSONObject metrics = new JSONObject();
            metrics.put("width", root.getWidth()); metrics.put("height", root.getHeight());
            metrics.put("safe", new JSONArray(new int[]{left, top, right, bottomInset + dp(6)}));
            metrics.put("margin", margin); metrics.put("extent", extent);
            JSONArray corners = new JSONArray();
            if (Build.VERSION.SDK_INT >= 31) {
                for (int position = 0; position < 4; position++) {
                    android.view.RoundedCorner corner = windowInsets.getRoundedCorner(position);
                    if (corner == null) continue;
                    corners.put(new JSONArray().put(position == 1 || position == 2).put(position >= 2)
                        .put(corner.getCenter().x).put(corner.getCenter().y).put(corner.getRadius()));
                }
            }
            metrics.put("corners", corners);
            JSONArray fitted = new JSONArray(listener.controlInsets(metrics.toString()));
            frame.setMargins((int)Math.ceil(fitted.getDouble(0)), (int)Math.ceil(fitted.getDouble(1)),
                (int)Math.ceil(fitted.getDouble(2)), (int)Math.ceil(fitted.getDouble(3)));
        } catch (Exception ignored) { /* System safe insets remain the fallback. */ }
        if (tools != null) tools.layoutUnlock(frame);
        layoutForWindow(frame);
        return insets;
    }

    private void layoutForWindow(FrameLayout.LayoutParams frame) {
        int width = root.getWidth(), height = root.getHeight();
        int safeLeft = frame.leftMargin, safeRight = frame.rightMargin;
        int safeTop = frame.topMargin;
        int pictureLeft = 0, pictureRight = width, pictureBottom = height;
        Rect fold = fullscreen && !activity.isInPictureInPictureMode() ? folds.boundsIn(root) : null;
        boolean split = false;
        if (fold != null && fold.width() >= fold.height() && fold.left <= 1 && fold.right >= width - 1
                && fold.top >= dp(120) && height - fold.bottom - frame.bottomMargin >= dp(156)) {
            pictureBottom = fold.top;
            frame.topMargin = Math.max(safeTop, fold.bottom + dp(8));
            split = true;
        } else if (fold != null && fold.height() > fold.width() && fold.top <= 1 && fold.bottom >= height - 1
                && fold.left - safeLeft >= dp(240) && width - safeRight - fold.right >= dp(240)) {
            if (fold.left >= width - fold.right) {
                pictureRight = fold.left;
                frame.leftMargin = fold.right + dp(8);
            } else {
                pictureLeft = fold.right;
                frame.rightMargin = width - fold.left + dp(8);
            }
            split = true;
        }
        int excess = width - frame.leftMargin - frame.rightMargin - dp(760);
        if (excess > 0) {
            frame.leftMargin += excess / 2;
            frame.rightMargin += excess - excess / 2;
        }
        controlsScroll.setLayoutParams(frame);
        FrameLayout.LayoutParams picture = (FrameLayout.LayoutParams) video.getLayoutParams();
        picture.setMargins(pictureLeft, 0, width - pictureRight, height - pictureBottom);
        video.setLayoutParams(picture);
        FrameLayout.LayoutParams loading = (FrameLayout.LayoutParams) bufferingOverlay.getLayoutParams();
        loading.setMargins(picture.leftMargin, 0, picture.rightMargin, picture.bottomMargin);
        bufferingOverlay.setLayoutParams(loading);
        FrameLayout.LayoutParams header = (FrameLayout.LayoutParams) videoHeader.getLayoutParams();
        header.setMargins(Math.max(safeLeft, pictureLeft + (pictureLeft > 0 ? dp(8) : 0)), safeTop,
            Math.max(safeRight, width - pictureRight + (pictureRight < width ? dp(8) : 0)), 0);
        videoHeader.setLayoutParams(header);
        if (dividedFullscreen != split) {
            dividedFullscreen = split;
            if (split) setControlsVisible(true);
            else scheduleControls();
        }
    }

    private TextView addStatusMessage() {
        TextView message = new TextView(activity);
        message.setTextColor(Color.WHITE);
        message.setVisibility(View.GONE);
        controls.addView(message);
        return message;
    }

    private SeekBar addTimeline() {
        timeLabel.setTextColor(Color.WHITE);
        // Keep contrast local to the label, including bright HDR frames.
        timeLabel.setGravity(Gravity.CENTER);
        timeLabel.setTypeface(android.graphics.Typeface.MONOSPACE);
        timeLabel.setPadding(dp(6), dp(2), dp(6), dp(2));
        timeLabel.setText("0:00 / 0:00");
        timeLabel.setContentDescription("Playback time");
        controls.addView(timeLabel);
        SeekBar seek = new SeekBar(activity) {
            private final Paint markers = new Paint(Paint.ANTI_ALIAS_FLAG);

            @Override protected synchronized void onDraw(Canvas canvas) {
                super.onDraw(canvas);
                long duration = declaredDuration > 0 ? declaredDuration : knownDuration;
                if (duration <= 0 || chapterStarts.isEmpty()) return;
                markers.setColor(Color.WHITE);
                float left = getPaddingLeft();
                float width = getWidth() - left - getPaddingRight();
                float height = Math.min(dp(5), getHeight() / 4f);
                float y = Math.min(getHeight() / 2f + dp(7), getHeight() - height);
                for (long start : chapterStarts.headMap(duration).keySet()) {
                    float fraction = (float) start / duration;
                    if (getLayoutDirection() == View.LAYOUT_DIRECTION_RTL) fraction = 1 - fraction;
                    float x = left + fraction * width;
                    canvas.drawRect(x - dp(1), y, x + dp(1), y + height, markers);
                }
            }
        };
        seek.setMax(10000);
        seek.setContentDescription("Video position");
        seek.setMinimumHeight(dp(48));
        seek.setProgressTintList(android.content.res.ColorStateList.valueOf(Color.WHITE));
        seek.setProgressBackgroundTintList(android.content.res.ColorStateList.valueOf(0xffaaaaaa));
        seek.setThumbTintList(android.content.res.ColorStateList.valueOf(Color.WHITE));
        seek.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            public void onStartTrackingTouch(SeekBar bar) { handler.removeCallbacks(hideControls); }
            public void onProgressChanged(SeekBar bar, int value, boolean user) { }
            public void onStopTrackingTouch(SeekBar bar) {
                seekTo(Math.round(durationMilliseconds() * bar.getProgress() / 10000d));
                scheduleControls();
            }
        });
        controls.addView(seek);
        return seek;
    }

    private void addControlRows() {
        buttonGroups = new LinearLayout(activity);
        buttonGroups.setBaselineAligned(false);
        controls.addView(buttonGroups, new LinearLayout.LayoutParams(-1, -2));
        transportButtons = new LinearLayout(activity);
        transportButtons.setGravity(Gravity.CENTER);
        utilityButtons = new LinearLayout(activity);
        utilityButtons.setGravity(Gravity.CENTER_VERTICAL);
        buttonGroups.addView(transportButtons);
        buttonGroups.addView(utilityButtons);
    }

    private ImageButton addTransportButtons() {
        previousChapterButton = button(transportButtons, "chapter-back", "Previous chapter", () -> skipChapter(false), 48);
        previousChapterButton.setVisibility(View.GONE);
        button(transportButtons, "back", "Back 10 seconds", () -> seekTo(position() - 10000), 48);
        ImageButton play = button(transportButtons, "play", "Play", this::togglePlayback, 56);
        button(transportButtons, "forward", "Forward 10 seconds", () -> seekTo(position() + 10000), 48);
        nextChapterButton = button(transportButtons, "chapter-next", "Next chapter", () -> skipChapter(true), 48);
        nextChapterButton.setVisibility(View.GONE);
        return play;
    }

    private ImageButton addUtilityButtons() {
        button(utilityButtons, "audio", "Audio tracks", () -> tracks(false), 0);
        button(utilityButtons, "captions", "Subtitles", () -> tracks(true), 0);
        button(utilityButtons, "chapters", "Chapters", this::chapters, 0);
        ImageButton fullscreenButton = button(utilityButtons, "fullscreen", "Fullscreen", () -> setFullscreen(!fullscreen), 0);
        addOptionsButton();
        button(utilityButtons, "close", "Close video player", listener::closed, 0);
        return fullscreenButton;
    }

    private void addOptionsButton() {
        ImageButton more = button(utilityButtons, "options", "More playback options", () -> { }, 0);
        more.setOnClickListener(view -> {
            PopupMenu menu = optionsMenu = new PopupMenu(activity, more);
            menu.getMenu().add("Show in folder").setOnMenuItemClickListener(item -> { tools.emit("showInFolder", ""); return true; });
            menu.getMenu().add("Favourite file").setOnMenuItemClickListener(item -> { tools.emit("favourite", ""); return true; });
            menu.getMenu().add("Playback…").setOnMenuItemClickListener(item -> { tools.show(); return true; });
            if (!restricted) menu.getMenu().add("Picture in picture").setOnMenuItemClickListener(item -> { pip(); return true; });
            if (!restricted) menu.getMenu().add("Video output…").setOnMenuItemClickListener(item -> { cast(); return true; });
            menu.setOnDismissListener(value -> { optionsMenu = null; scheduleControls(); });
            handler.removeCallbacks(hideControls);
            menu.show();
        });
    }

    boolean allowed(boolean external) {
        if (done || (external && restricted) || (restricted && (lockHidden || hasExternalAudio()))) return false;
        if (audio.getMode() == AudioManager.MODE_IN_CALL || audio.getMode() == AudioManager.MODE_IN_COMMUNICATION ||
                audio.getMode() == AudioManager.MODE_RINGTONE) return false;
        PowerManager power = (PowerManager) activity.getSystemService(Context.POWER_SERVICE);
        return power.isInteractive() && listener.allowed(external);
    }

    private boolean canSelectPosition() {
        if (done || lockHidden || (tools != null && tools.locked) || listener == null) return false;
        PowerManager power = (PowerManager) activity.getSystemService(Context.POWER_SERVICE);
        return power.isInteractive() && listener.seekAllowed();
    }

    private boolean hasExternalAudio() {
        for (AudioDeviceInfo device : audio.getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
            int type = device.getType();
            if (type == AudioDeviceInfo.TYPE_HDMI || type == AudioDeviceInfo.TYPE_HDMI_ARC ||
                    (Build.VERSION.SDK_INT >= 31 && type == AudioDeviceInfo.TYPE_HDMI_EARC) ||
                    type == AudioDeviceInfo.TYPE_REMOTE_SUBMIX) return true;
        }
        return false;
    }

    int dp(int value) { return Math.round(value * activity.getResources().getDisplayMetrics().density); }

    private void arrangeControls(int width) {
        if (buttonGroups == null) return;
        boolean wide = width >= dp(chapterButtonsShown ? 660 : 560);
        boolean compact = width < dp(284);
        if (controlsArranged && controlsWide == wide && compactTransport == compact) return;
        controlsArranged = true;
        controlsWide = wide;
        compactTransport = compact;
        buttonGroups.setOrientation(wide ? LinearLayout.HORIZONTAL : LinearLayout.VERTICAL);
        int transportWeight = chapterButtonsShown ? 6 : 4;
        buttonGroups.setWeightSum(wide ? transportWeight + utilityButtons.getChildCount() : 0);
        transportButtons.setLayoutParams(new LinearLayout.LayoutParams(wide ? 0 : -1, -2,
            wide ? transportWeight : 0));
        utilityButtons.setLayoutParams(new LinearLayout.LayoutParams(wide ? 0 : -1, -2, wide ? utilityButtons.getChildCount() : 0));
        for (int i = 0; i < transportButtons.getChildCount(); i++) {
            View button = transportButtons.getChildAt(i);
            int size = button.getLayoutParams().height;
            LinearLayout.LayoutParams target = new LinearLayout.LayoutParams(compact ? 0 : size, size,
                compact ? 1 : 0);
            target.setMarginStart(dp(2));
            target.setMarginEnd(dp(2));
            button.setLayoutParams(target);
        }
    }

    private GradientDrawable rounded(int color, int radius) {
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(color);
        shape.setCornerRadius(dp(radius));
        return shape;
    }

    private ImageButton button(LinearLayout row, String icon, String label, Runnable action, int size) {
        ImageButton button = new ImageButton(activity);
        boolean primary = size == 56;
        int fill = primary ? Color.WHITE : size > 0 ? 0xff383838 : Color.TRANSPARENT;
        button.setBackground(new RippleDrawable(ColorStateList.valueOf(0x60888888),
            rounded(fill, 28), rounded(Color.WHITE, 28)));
        button.setPadding(0, 0, 0, 0);
        button.setScaleType(android.widget.ImageView.ScaleType.CENTER);
        buttonIcon(button, icon, label, primary);
        button.setOnClickListener(view -> { action.run(); scheduleControls(); });
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(dp(size), dp(size > 0 ? size : 48), size == 0 ? 1 : 0);
        if (size > 0) {
            params.setMarginStart(dp(2));
            params.setMarginEnd(dp(2));
        }
        row.addView(button, params);
        return button;
    }

    private void buttonIcon(ImageButton button, String icon, String label, boolean primary) {
        if (!label.contentEquals(button.getContentDescription() == null ? "" : button.getContentDescription())) {
            button.setImageDrawable(new PlaybackIcon(icon, dp(primary ? 30 : 24), primary ? Color.BLACK : Color.WHITE));
            button.setContentDescription(label);
            if (Build.VERSION.SDK_INT >= 26) button.setTooltipText(label);
        }
    }

    private void updatePlayIcon() {
        buttonIcon(play, playRequested ? "pause" : "play", playRequested ? "Pause" : "Play", true);
    }

    public void setFullscreen(boolean value) {
        setFullscreen(value, !value);
    }

    public void enterFullscreenWithControls() {
        setFullscreen(true, true);
    }

    private void setFullscreen(boolean value, boolean showControls) {
        fullscreen = value;
        buttonIcon(fullscreenButton, value ? "exit" : "fullscreen", value ? "Exit fullscreen" : "Fullscreen", false);
        setControlsVisible(showControls);
        root.requestApplyInsets();
    }

    void setControlsVisible(boolean visible) {
        if (tools != null && tools.locked) visible = false;
        controlsVisible = visible;
        updateChrome();
        if (visible) refreshVisibleTimeline();
        scheduleControls();
    }

    private void scheduleControls() {
        handler.removeCallbacks(hideControls);
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        if (fullscreen && !dividedFullscreen && controlsVisible && attached && !buffering && audioTrackSwitch == null &&
                observedFrames > 0 && resume < 0 && player.isPlaying() && !pip)
            handler.postDelayed(hideControls, 3000);
    }

    private void updateChrome() {
        if (!attached) return;
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        boolean shown = controlsVisible && !pip;
        boolean immediate = pip || lockHidden || done;
        if (chromeShown == null || chromeShown != shown || immediate) {
            chromeShown = shown;
            fadeChrome(controlsScroll, shown, immediate);
            fadeChrome(videoHeader, shown, immediate);
            inlineSubtitles.refresh();
        }
        View decor = activity.getWindow().getDecorView();
        updateBufferingOverlay();
        boolean immersive = fullscreen && !pip;
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController controller = decor.getWindowInsetsController();
            if (controller != null) {
                controller.setSystemBarsBehavior(immersive ? WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE : previousBarBehavior);
                if (immersive) controller.hide(WindowInsets.Type.systemBars());
                else {
                    controller.show(previousVisibleBars);
                    controller.hide(WindowInsets.Type.systemBars() & ~previousVisibleBars);
                }
            }
        } else {
            decor.setSystemUiVisibility(immersive ? previousSystemUi | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION : previousSystemUi);
        }
    }

    public TextView getTitleLabel() { return videoTitle; }

    void setVideoHeader(String title, String path, String label, boolean remote) {
        videoTitle.setOnLongClickListener(view -> {
            showPlaybackDialog(new AlertDialog.Builder(activity).setTitle("Document location")
                .setMessage(path).setPositiveButton("OK", null).create());
            return true;
        });
        if (!android.text.TextUtils.equals(videoTitle.getText(), title)) videoTitle.setText(title);
        sourceLabel.setText(label);
        sourceLabel.setCompoundDrawablesWithIntrinsicBounds(new SourceIcon(remote), null, null, null);
        sourceLabel.setCompoundDrawablePadding(dp(6));
    }

    private final class SourceIcon extends android.graphics.drawable.Drawable {
        final boolean remote;
        final android.graphics.Paint paint = new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        SourceIcon(boolean remote) { this.remote = remote; paint.setColor(Color.WHITE); }
        @Override public int getIntrinsicWidth() { return dp(18); }
        @Override public int getIntrinsicHeight() { return dp(18); }
        @Override public void draw(android.graphics.Canvas canvas) {
            canvas.save();
            canvas.translate(getBounds().left, getBounds().top);
            canvas.scale(getBounds().width() / 24f, getBounds().height() / 24f);
            paint.setStyle(android.graphics.Paint.Style.STROKE); paint.setStrokeWidth(1.6f);
            if (remote) {
                android.graphics.Path path = new android.graphics.Path();
                path.moveTo(6, 19); path.cubicTo(0, 19, 0, 10, 6, 10);
                path.cubicTo(6, 2, 18, 2, 19, 10); path.cubicTo(25, 10, 25, 19, 19, 19);
                path.close(); canvas.drawPath(path, paint);
            } else {
                canvas.drawRoundRect(3, 4, 21, 20, 2, 2, paint);
                canvas.drawLine(3, 14, 21, 14, paint);
                canvas.drawCircle(17, 17, .7f, paint);
            }
            canvas.restore();
        }
        @Override public void setAlpha(int alpha) { paint.setAlpha(alpha); }
        @Override public void setColorFilter(android.graphics.ColorFilter filter) { paint.setColorFilter(filter); }
        @Override public int getOpacity() { return android.graphics.PixelFormat.TRANSLUCENT; }
    }

    private void fadeChrome(View view, boolean shown, boolean immediate) {
        view.animate().cancel();
        view.setImportantForAccessibility(shown ? View.IMPORTANT_FOR_ACCESSIBILITY_AUTO : View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        if (shown) view.setVisibility(View.VISIBLE);
        // System privacy/PiP transitions conceal immediately. Animator duration
        // scale also honors the device's reduced-animation preference.
        view.animate().alpha(shown ? 1f : 0f).setDuration(immediate ? 0 : 200)
            .withEndAction(() -> {
                if (!shown) view.setVisibility(View.INVISIBLE);
                if (view == controlsScroll) inlineSubtitles.refresh();
            }).start();
    }

    private void restoreChrome() {
        handler.removeCallbacks(hideControls);
        inlineSubtitles.reset();
        View decor = activity.getWindow().getDecorView();
        decor.setSystemUiVisibility(previousSystemUi);
        if (Build.VERSION.SDK_INT >= 30 && decor.getWindowInsetsController() != null) {
            WindowInsetsController controller = decor.getWindowInsetsController();
            controller.setSystemBarsBehavior(previousBarBehavior);
            controller.show(previousVisibleBars);
            controller.hide(WindowInsets.Type.systemBars() & ~previousVisibleBars);
        }
    }

    private final BroadcastReceiver screenOff = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (restricted) hide(); else pause(); // Includes receiver and PiP playback.
        }
    };

    private final BroadcastReceiver noisy = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) { pause(); }
    };

    private void registerPlaybackCallbacks() {
        activity.registerReceiver(screenOff, new IntentFilter(Intent.ACTION_SCREEN_OFF));
        activity.registerReceiver(noisy, new IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY));
        if (Build.VERSION.SDK_INT >= 33)
            activity.registerReceiver(pipControls, new IntentFilter(pipAction), Context.RECEIVER_NOT_EXPORTED);
        else activity.registerReceiver(pipControls, new IntentFilter(pipAction));
        audio.registerAudioDeviceCallback(deviceCallback, handler);
    }

    private void unregisterPlaybackCallbacks() {
        activity.unregisterReceiver(screenOff);
        activity.unregisterReceiver(noisy);
        activity.unregisterReceiver(pipControls);
        audio.unregisterAudioDeviceCallback(deviceCallback);
    }

    private void restrictAudioCapture() {
        if (restricted && Build.VERSION.SDK_INT >= 29) {
            previousCapturePolicy = audio.getAllowedCapturePolicy();
            audio.setAllowedCapturePolicy(AudioAttributes.ALLOW_CAPTURE_BY_NONE);
        }
    }

    private void restoreAudioCapturePolicy() {
        if (Build.VERSION.SDK_INT >= 29 && previousCapturePolicy != -1 &&
                audio.getAllowedCapturePolicy() == AudioAttributes.ALLOW_CAPTURE_BY_NONE) {
            audio.setAllowedCapturePolicy(previousCapturePolicy);
        }
    }

    private boolean requestFocus() {
        if (Build.VERSION.SDK_INT >= 26) {
            if (focusRequest == null) focusRequest = new AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
                .setAudioAttributes(new AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_MOVIE).build())
                .setWillPauseWhenDucked(true).setOnAudioFocusChangeListener(focusListener, handler).build();
            return audio.requestAudioFocus(focusRequest) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
        }
        return audio.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC,
            AudioManager.AUDIOFOCUS_GAIN) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED;
    }


    void togglePlayback() {
        if (tools != null && tools.locked) return;
        if (playRequested) pause(); else startByUser();
    }
    void toggleMute() {
        if (!allowed(false)) return;
        int volume = audioSuppressed ? resumeVolume : player.getVolume();
        int next = volume == 0 ? 100 : 0;
        if (audioSuppressed) resumeVolume = next; else player.setVolume(next);
        status(next == 0 ? "Muted" : "Sound on");
    }
    void showPlaybackDialog(AlertDialog dialog) {
        if (!allowed(false)) return;
        if (openDialog != null) openDialog.dismiss();
        openDialog = dialog;
        handler.removeCallbacks(hideControls);
        dialog.setOnDismissListener(value -> { if (openDialog == dialog) openDialog = null; scheduleControls(); });
        dialog.show();
    }
    private long declaredDuration = -1, declaredVideoEnd = -1, declaredAudioEnd = -1;

    private static long declaredTrackEnd(JSONObject bounds, String kind) {
        JSONArray tracks = bounds == null ? null : bounds.optJSONArray(kind);
        long end = -1;
        if (tracks != null) for (int index = 0; index < tracks.length(); index++) {
            JSONObject track = tracks.optJSONObject(index);
            long value = track == null ? -1 : track.optLong("end_ms", -1);
            if (value <= 0) return -1;
            end = Math.max(end, value);
        }
        return end;
    }

    public void configurePlayback(String options, String queue) {
        if (done) return;
        try {
            org.json.JSONObject bounds = new org.json.JSONObject(options).optJSONObject("media_bounds");
            declaredDuration = bounds == null ? -1 : bounds.optLong("end_ms", -1);
            declaredVideoEnd = declaredTrackEnd(bounds, "video");
            declaredAudioEnd = declaredTrackEnd(bounds, "audio");
        } catch (org.json.JSONException error) { declaredDuration = declaredVideoEnd = declaredAudioEnd = -1; }
        boolean staleTarget = declaredDuration > 0 && (resume >= declaredDuration || progressSeek >= declaredDuration);
        if (staleTarget) {
            // Remote metadata can arrive after opening a checkpoint written
            // when the muxer still reported a longer subtitle-only span.
            cancelAudioTrackSwitch();
            resume = lastPosition = progressSeek = declaredDuration - 1;
            seekIssuedAt = -1;
            tail = Tail.NONE;
            playbackFailed = true;
        }
        tools.configure(options, queue);
        if (staleTarget && playbackFailed && playRequested && !manualResumeRequired && allowed(false)) startByUser();
        refreshVisibleTimeline();
        root.requestApplyInsets();
    }
    public void showSubtitleBrowser(String json) { if (!done) tools.browser(json); }
    public void showCachedRanges(String json) {
        if (cacheRangesVisible() && allowed(false) && tools.cached(json)) {
            cacheUpdates++;
            updateTimeline();
        }
    }
    public boolean cacheRangesVisible() { return presentationVisible() && tools.settings.optBoolean("source_remote"); }
    public int timelineCallbacks() { return timelineCallbacks; }
    public int cacheUpdates() { return cacheUpdates; }
    public int playbackWatchCallbacks() { return playbackWatchCallbacks; }
    public int subtitleCopyRequests() { return inlineSubtitles.copyRequests(); }
    boolean inlineSubtitlePlaybackActive() { return playRequested && player.isPlaying(); }

    private static boolean isSrt(Uri uri) {
        String path = uri.getPath();
        return path != null && path.toLowerCase(java.util.Locale.ROOT).endsWith(".srt");
    }

    public void attachSubtitleURL(String url) {
        selectedSubtitleURL = url;
        pendingSubtitleURL = tail == Tail.AUDIO ? null : url;
        if (pendingSubtitleURL == null) return;
        if (!allowed(false) || !player.isPlaying()) return;
        Uri uri = Uri.parse(url);
        boolean srt = isSrt(uri);
        MediaPlayer.TrackDescription[] before = srt ? player.getSpuTracks() : null;
        if (player.addSlave(Media.Slave.Type.Subtitle, uri, true)) {
            pendingSubtitleURL = null;
            inlineSubtitles.attachedSubtitle(srt, before);
        }
    }
    void selectSubtitleTrack(int track) {
        selectedSubtitleURL = pendingSubtitleURL = null;
        reopenSubtitleTrack = track;
        if (player.getSpuTrack() == track) return;
        long current = position();
        if (tail != Tail.AUDIO && player.setSpuTrack(track) && track >= 0 &&
                audioTrackSwitch == null && progressSeek < 0 && player.isSeekable() && allowed(false)) {
            // VLC can leave the active cue blank after off/on until the next
            // cue boundary. Re-decode this position without changing play intent.
            seekPlayback(current, false);
        }
    }

    boolean selectAudioTrack(int track, boolean manual) {
        if (lockHidden || (playbackFailed && !manual) || !allowed(false)) return false;
        if (tail == Tail.VIDEO) {
            if (declaredTail(position()) == Tail.VIDEO) {
                // Every declared audio track has finished here. Remember the
                // chosen language for a rewind without restarting silent audio.
                if (manual || videoTailAudioPreference < 0) videoTailAudioPreference = track;
                if (manual && track >= 0) status("This audio track has ended. Seek back to hear it.");
                return true;
            }
            if (!manual || track < 0) return track < 0;
            // Another language can have more audio than the exhausted one.
            // Give it a fresh input at the current position without autoplay.
            reopenAudioTrack = track;
            prepareFullSeek(position());
            return true;
        }
        if (audioTrackSwitch != null) {
            // Native events carry no request ID. Finish the in-flight cycle
            // before issuing the latest replacement; never reassign its queued
            // 0/100/time callbacks to a newer operation.
            if (audioTrackSwitch.requestedTrack() != track)
                audioTrackSwitch.request(track, audioTrackSwitch.requestedPosition());
            return true;
        }
        if (player.getAudioTrack() == track) return true;
        return selectAudioTrackAt(track, manual, progressSeek >= 0 ? progressSeek : position());
    }

    private boolean selectAudioTrackAt(int track, boolean manual, long current) {
        if (track >= 0 && !player.isSeekable()) {
            if (manual) status("Audio tracks can only be switched when this video supports seeking.");
            return false;
        }
        IMedia.Stats before = track >= 0 ? playbackStats() : null;
        if (!player.setAudioTrack(track)) {
            if (manual) status("This audio track could not be selected.");
            return false;
        }
        pausedSeekDeadline = 0;
        schedulePlaybackWatch();
        if (track < 0 && inputWithoutVideo) lastAudioOnlyTrack = -1;
        if (track >= 0) {
            audioTrackSwitch = new AudioTrackSwitch(track);
            audioSwitchBegan = android.os.SystemClock.elapsedRealtime();
            audioSwitchFrames = before == null ? 0 : before.displayedPictures;
            audioSwitchDecoded = before == null ? 0 : before.decodedAudio;
            audioSwitchPrerollPending = false;
            // A same-track user seek may emit no new ESSelected. All events
            // belonging to the previous operation have already been consumed.
            audioTrackSwitch.selected(player.getAudioTrack());
            seekPlayback(current, false);
            setControlsVisible(true);
        }
        return true;
    }

    private void cancelAudioTrackSwitch() {
        if (audioTrackSwitch == null) return;
        audioTrackSwitch = null;
        updateBufferingOverlay();
    }

    private void updateBufferingOverlay() {
        boolean switching = audioTrackSwitch != null && playRequested;
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        bufferingLabel.setVisibility(switching ? View.VISIBLE : View.GONE);
        bufferingOverlay.setContentDescription(switching ? "Switching audio" : "Buffering video");
        bufferingOverlay.setVisibility((buffering || switching) && !pip && !lockHidden ? View.VISIBLE : View.GONE);
    }

    private IMedia.Stats playbackStats() {
        IMedia media = player.getMedia();
        try { return media == null ? null : media.getStats(); }
        finally { if (media != null) media.release(); }
    }

    private void failAudioTrackSwitch() {
        long target = audioTrackSwitch.requestedPosition();
        cancelAudioTrackSwitch();
        playbackFailed = true;
        pause();
        resume = target;
        progressSeek = -1;
        status(transportFailure != null ? transportFailure :
            "The audio track did not become ready. Press Play to retry from this position.");
    }

    void reloadPlaybackOptions() {
        if (done) return;
        boolean requested = playRequested;
        long position = position();
        optionsReloadPending = true;
        player.stop(); resume = position; installMedia();
        if (requested && !manualResumeRequired && allowed(false)) startByUser();
    }

    private void onPlayerEvent(MediaPlayer.Event event) {
        if (done) return;
        int type = event.type;
        if (optionsReloadPending && (type == MediaPlayer.Event.Stopped || type == MediaPlayer.Event.EndReached)) return;

        switch (type) {
            case MediaPlayer.Event.Vout:
                liveVideoOutput = event.getVoutCount() > 0;
                inlineSubtitles.refresh();
                break;
            case MediaPlayer.Event.ESAdded:
            case MediaPlayer.Event.ESDeleted:
            case MediaPlayer.Event.ESSelected:
                handleTrackEvent(event);
                break;
            case MediaPlayer.Event.Buffering:
                handleBufferingEvent(event);
                break;
            case MediaPlayer.Event.TimeChanged:
                handleTimeChanged(event);
                break;
            case MediaPlayer.Event.Paused:
                handlePaused();
                break;
            case MediaPlayer.Event.Playing:
                if (!handlePlaying()) return;
                updateScreenAwake();
                break;
            case MediaPlayer.Event.SeekableChanged:
                if (event.getSeekable() && tools != null) tools.apply();
                break;
            case MediaPlayer.Event.LengthChanged:
                updateTimeline();
                break;
            case MediaPlayer.Event.EndReached:
                if (!handleEndReached()) return;
                break;
            case MediaPlayer.Event.Stopped:
                if (!handleStopped()) return;
                break;
            case MediaPlayer.Event.EncounteredError:
                handlePlaybackFailure();
                break;
        }

        // Tail recovery returns above to preserve the replacement input's state.
        if (type == MediaPlayer.Event.Paused || type == MediaPlayer.Event.Stopped ||
                type == MediaPlayer.Event.EndReached || type == MediaPlayer.Event.EncounteredError)
            finishPlaybackEvent(type);
        schedulePlaybackWatch();
    }

    private void handleTrackEvent(MediaPlayer.Event event) {
        int trackType = event.getEsChangedType();
        if (trackType == IMedia.Track.Type.Text) inlineSubtitles.rendererChanged();
        if (audioTrackSwitch != null && event.type == MediaPlayer.Event.ESSelected && trackType == IMedia.Track.Type.Audio)
            audioTrackSwitch.selected(event.getEsChangedID());
        if (event.type == MediaPlayer.Event.ESAdded && tools != null) tools.apply();
    }

    private void handleBufferingEvent(MediaPlayer.Event event) {
        // Ordinary network-buffering UI is driven by observed playback stalls.
        if (!confirmingStartupVideoSeek && audioTrackSwitch == null) return;
        float percent = event.getBuffering();
        if (confirmingStartupVideoSeek) {
            if (percent == 0f) {
                startupSeekReset = true;
                startupSeekBuffered = false;
                startupSeekClock = -1;
            } else if (percent >= 100f && startupSeekReset) {
                startupSeekBuffered = true;
            }
        }
        if (audioTrackSwitch == null) return;
        IMedia.Stats stats = percent >= 100f ? playbackStats() : null;
        if (percent == 0f) audioSwitchPrerollPending = true;
        else if (percent >= 100f && audioSwitchPrerollPending && stats != null) {
            audioSwitchFrames = stats.displayedPictures;
            audioSwitchDecoded = stats.decodedAudio;
            audioSwitchPrerollPending = false;
        }
        audioTrackSwitch.buffering(percent, stats == null ? 0 : stats.playedAbuffers);
    }

    private void handleTimeChanged(MediaPlayer.Event event) {
        if (confirmingStartupVideoSeek && startupSeekBuffered) startupSeekClock = event.getTimeChanged();
        if (audioTrackSwitch != null) audioTrackSwitch.timeChanged(event.getTimeChanged());
    }

    private void handlePaused() {
        pausePending = false;
        if (playRequested && !manualResumeRequired && !networkResumePending && focusHeld && allowed(casting ||
                (Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode()))) player.play();
    }

    private boolean handlePlaying() {
        optionsReloadPending = false;
        playbackActive = true;
        ended = false;
        if (!playRequested || manualResumeRequired || !focusHeld || !allowed(false)) {
            pause();
            return false;
        }
        if (resume >= 0) {
            // A fresh input already has a demux seek queued by :start-time.
            if (!mediaStartsAtResume && startupVideoSeek < 0 && audioTrackSwitch == null &&
                    Math.abs(player.getTime() - resume) >= 1500)
                player.setTime(resume);
            resumeSeekSubmitted = true;
        }
        mediaStartsAtResume = false;
        if (progressSeek >= 0 && seekIssuedAt < 0) beginProgressSeek();
        if (tools != null) tools.apply();
        scheduleControls();
        inlineSubtitles.rendererChanged();
        return true;
    }

    private boolean handleEndReached() {
        if (ended) return false;
        IMedia.Stats stats = playbackStats();
        long clock = Math.max(observedClock, player.getTime());
        if (playRequested && !casting && aviVideoFailed(stats)) {
            failOpening("The video track could not be decoded. Try another copy or a supported video codec.");
            return false;
        }
        if (playRequested && !casting && openDeadline != 0 && !hasDecodedMedia(stats)) {
            failOpening(false);
            return false;
        }
        if (recoverTerminalTail(clock, stats)) return false;
        if (playRequested && progressSeek >= 0 && durationMilliseconds() - progressSeek > EARLY_END_MARGIN_MS) {
            failProgressSeek();
            return false;
        }
        cancelAudioTrackSwitch();
        progressSeek = seekIssuedAt = -1;
        ended = true;
        setPlayRequested(false);
        lastPosition = 0;
        setControlsVisible(true);
        if (tools != null) tools.emit("ended", "");
        return true;
    }

    private boolean handleStopped() {
        pausePending = false;
        if (playbackActive && playRequested && !ended) {
            if (recoverTerminalTail(Math.max(observedClock, player.getTime()), playbackStats())) return false;
            handlePlaybackFailure();
        }
        return true;
    }

    private void handlePlaybackFailure() {
        if (audioTrackSwitch != null) failAudioTrackSwitch();
        else if (progressSeek >= 0) failProgressSeek();
        else if (playRequested && !casting && openDeadline != 0) failOpening(false);
        else {
            playbackFailed = true;
            long position = Math.max(0, lastPosition);
            pause();
            resume = position;
            status(transportFailure != null ? transportFailure :
                "Playback stopped unexpectedly. Press Play to retry from this position.");
        }
    }

    private void finishPlaybackEvent(int type) {
        if (type == MediaPlayer.Event.Paused) inlineSubtitles.rendererChanged();
        else inlineSubtitles.reset();
        playbackActive = false;
        if (type == MediaPlayer.Event.Stopped) cancelAudioTrackSwitch();
        if (!playRequested || type != MediaPlayer.Event.Paused) {
            buffering = false;
            updateBufferingOverlay();
        }
        root.setKeepScreenOn(false);
    }

    private boolean hasDecodedMedia(IMedia.Stats stats) {
        return inputDisplayedVideo || inputPlayedAudio || (stats != null &&
                (stats.decodedVideo > 0 || stats.decodedAudio > 0));
    }

    private boolean aviVideoFailed(IMedia.Stats stats) {
        if (!aviFromBeginning || inputWithoutVideo || inputDisplayedVideo || stats == null ||
                stats.decodedVideo > 0 || stats.decodedAudio <= 0) return false;
        IMedia media = player.getMedia();
        if (media == null) return false;
        try {
            for (int index = 0; index < media.getTrackCount(); index++)
                if (media.getTrack(index) instanceof IMedia.VideoTrack) return true;
            return false;
        } finally { media.release(); }
    }

    private void failOpening(boolean timedOut) {
        String failure;
        if (timedOut) failure = networkWaiting
                ? "The video source did not respond in time. Check the connection and press Play to retry."
                : "Playback did not start in time. Press Play to retry or open another copy.";
        else failure = durationMilliseconds() > 0
                ? "No playable audio or video was found. Try a supported codec or another copy."
                : "Could not open this video. Its container or codecs may be unsupported, or the file may be damaged.";
        failOpening(failure);
    }

    private void failOpening(String failure) {
        playbackFailed = true;
        pause();
        status(transportFailure != null ? transportFailure : failure);
    }

    private void installMedia() {
        cancelAudioTrackSwitch();
        boolean restoringVideo = inputWithoutVideo && tail == Tail.NONE && resume >= 0;
        inputWithoutVideo = tail == Tail.AUDIO;
        liveVideoOutput = false;
        confirmingStartupVideoSeek = false;
        if (tools != null && !tools.settings.isNull("subtitle_track")) selectedSubtitleURL = null;
        pendingSubtitleURL = tail == Tail.AUDIO ? null : selectedSubtitleURL;
        inlineSubtitles.inputChanged(pendingSubtitleURL != null && isSrt(Uri.parse(pendingSubtitleURL)));
        Uri source = Uri.parse(sourceURL);
        Media media = new Media(vlc, source);
        String path = source.getPath();
        aviFromBeginning = resume <= 0 && path != null && path.toLowerCase(java.util.Locale.ROOT).endsWith(".avi");
        inputHasVideoAndAudio = inputPlayedAudio = inputDisplayedVideo = false;
        observedClock = -1;
        observedFrames = observedAudio = audioAtClock = framesAtClock = framesAtSeek = 0;
        lastPlaybackProgress = lastFrameProgress = lastAudioProgress = lastClockProgress = android.os.SystemClock.elapsedRealtime();
        resumeSeekSubmitted = false;
        seekIssuedAt = -1;
        mediaStartsAtResume = resume >= 0;
        // The subtitle decoder needs a live video output before the seek
        // can deliver a cue at the target. Do one seek after the first picture.
        boolean waitForPicture = restoringVideo || (tail == Tail.VIDEO && declaredTail(resume) == Tail.VIDEO);
        startupVideoSeek = waitForPicture ? resume : -1;
        if (resume > 0 || restoringVideo) {
            progressSeek = resume;
            if (startupVideoSeek < 0)
                media.addOption(String.format(java.util.Locale.ROOT, ":start-time=%.3f", resume / 1000.0));
        }
        if (declaredDuration > 0) {
            media.addOption(String.format(java.util.Locale.ROOT, ":stop-time=%.3f", declaredDuration / 1000.0));
        }
        if (inputWithoutVideo) {
            media.addOption(":no-video");
            audioOnlyTail = true;
            root.setKeepScreenOn(false);
        }
        if (tail == Tail.VIDEO) media.addOption(":no-audio");
        if (reopenAudioTrack >= 0) {
            media.addOption(":audio-track-id=" + reopenAudioTrack);
            reopenAudioTrack = -1;
        }
        if (tail != Tail.AUDIO) {
            if (selectedSubtitleURL != null) {
                media.addOption(":sub-file=" + selectedSubtitleURL);
                pendingSubtitleURL = null;
            } else if (reopenSubtitleTrack >= 0) {
                media.addOption(":sub-track-id=" + reopenSubtitleTrack);
            }
            reopenSubtitleTrack = -1;
        }
        media.setHWDecoderEnabled(true, false);
        media.addOption(":network-caching=6000");
        media.addOption(":file-caching=1500");
        if (tools != null) tools.mediaOptions(media);
        player.setMedia(media);
        media.release();
    }

    private void restartInput() {
        optionsReloadPending = true;
        playbackActive = false;
        // Keep the enabled tracks through initial preroll. Selecting a cue
        // decoder later can miss a subtitle that already spans the target.
        if (reopenAudioTrack < 0 && tail != Tail.VIDEO) {
            reopenAudioTrack = player.getAudioTrack();
            if (reopenAudioTrack < 0 && inputWithoutVideo) reopenAudioTrack = lastAudioOnlyTrack;
        }
        int currentSubtitleTrack = player.getSpuTrack();
        if (currentSubtitleTrack >= 0) reopenSubtitleTrack = currentSubtitleTrack;
        player.stop();
        installMedia();
        playbackFailed = false;
    }

    private boolean recoverTerminalTail(long clock, IMedia.Stats stats) {
        // A longer subtitle track can inflate the container duration. A
        // normal terminal event is insufficient without a regressed seek.
        if (progressSeek < 0 || progressSeek - clock <= 500) return false;
        boolean audio = inputPlayedAudio || (stats != null && stats.playedAbuffers > 0);
        boolean pictures = inputDisplayedVideo || (stats != null && stats.displayedPictures > 0);
        if (audio && (!pictures || lastAudioProgress >= lastFrameProgress)) return recoverTail(clock, Tail.AUDIO);
        return pictures && recoverTail(clock, Tail.VIDEO);
    }

    private boolean recoverTail(long clock, Tail continuing) {
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        // Audio switching seeks through a new preroll cycle. Pictures can
        // arrive before the selected audio and clock are ready.
        if (tail != Tail.NONE || casting || pip || !playRequested || manualResumeRequired ||
                pausePending || !focusHeld || audioTrackSwitch != null ||
                networkWaiting || transportFailure != null || lockHidden ||
                !inputHasVideoAndAudio || !allowed(false)) return false;
        long duration = durationMilliseconds();
        long target = progressSeek >= 0 ? progressSeek : clock;
        if (clock < 0 || duration - clock <= EARLY_END_MARGIN_MS || duration - target <= EARLY_END_MARGIN_MS)
            return false;
        // VLC can pin its clock to the shorter stream even as the other one
        // outputs samples. Retry once with only the continuing decoder.
        if (continuing == Tail.VIDEO) videoTailAudioPreference = player.getAudioTrack();
        tail = continuing;
        resume = lastPosition = progressSeek = target;
        restartInput();
        if (allowed(false) && focusHeld) {
            player.play();
            status(continuing == Tail.AUDIO ? "Continuing audio. Seek back to restore video." :
                "Continuing video. Seek back to restore audio.");
        } else pause();
        return true;
    }

    private void failProgressSeek() {
        long target = progressSeek;
        cancelAudioTrackSwitch();
        playbackFailed = true;
        pause();
        resume = target;
        progressSeek = seekIssuedAt = -1;
        status(transportFailure != null ? transportFailure :
            "Playback could not reach this position. Seek to another position or press Play to retry.");
    }

    public void setTransportFailure(String value) { transportFailure = value; }

    public void seekTo(long target) {
        if (!canSelectPosition()) return;
        long duration = durationMilliseconds();
        if (duration <= 0 && !player.isSeekable()) return;
        seekAtEnd = duration > 0 && target >= duration;
        seekBookmark = Math.max(0, target);
        if (tools != null) tools.emit("seekSelected", "");
        target = Math.max(0, duration > 0 ? Math.min(target, duration - 1) : target);
        if (target > 0) aviFromBeginning = false;
        Tail targetTail = declaredTail(target);
        if (!allowed(false)) {
            prepareSeek(target, targetTail);
            updateTimeline();
            return;
        }
        if (startupVideoSeek >= 0 && tail == Tail.NONE && targetTail == Tail.NONE) {
            // A scrub during video restoration replaces the held target.
            startupVideoSeek = resume = lastPosition = progressSeek = target;
            beginProgressSeek();
            return;
        }
        if (targetTail != Tail.NONE || tail != Tail.NONE || !player.isSeekable()) {
            if (duration <= 0) return;
            reopenAudioTrack = -1;
            prepareSeek(target, targetTail);
            return;
        }
        if (audioTrackSwitch != null) {
            audioTrackSwitch.request(audioTrackSwitch.requestedTrack(), target);
            progressSeek = target;
            return;
        }
        seekPlayback(target, true);
        updateTimeline();
    }

    private void prepareFullSeek(long target) {
        prepareSeek(target, Tail.NONE);
    }

    private Tail declaredTail(long position) {
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        if (casting || pip || networkWaiting || declaredDuration <= 0 ||
                declaredVideoEnd <= 0 || declaredAudioEnd <= 0) return Tail.NONE;
        if (position >= declaredVideoEnd && position < declaredAudioEnd &&
                (tools == null || tools.settings.optInt("audio_track", 0) != -1)) return Tail.AUDIO;
        if (position >= declaredAudioEnd && position < declaredVideoEnd) return Tail.VIDEO;
        return Tail.NONE;
    }

    private void prepareSeek(long target, Tail targetTail) {
        if (tail == Tail.VIDEO && targetTail != Tail.VIDEO && reopenAudioTrack < 0)
            reopenAudioTrack = videoTailAudioPreference;
        if (tail != Tail.VIDEO && targetTail == Tail.VIDEO) videoTailAudioPreference = player.getAudioTrack();
        tail = targetTail;
        startupVideoSeek = -1;
        boolean canSeekDecoder = allowed(false);
        boolean requested = canSeekDecoder && playRequested && !manualResumeRequired;
        cancelAudioTrackSwitch();
        ended = false;
        pausedConfirmedPosition = -1;
        pausedSeekDeadline = 0;
        resume = lastPosition = progressSeek = target;
        seekIssuedAt = -1;
        playbackFailed = true;
        if (requested) startByUser();
        else status(canSeekDecoder ? "Position selected. Press Play to retry." :
                                    "Position selected. Press Play to continue.");
    }

    private void seekPlayback(long target, boolean recordProgress) {
        target = Math.max(0, target);
        if (durationMilliseconds() > 0) target = Math.min(target, durationMilliseconds() - 1);
        ended = false;
        startupVideoSeek = -1;
        confirmingStartupVideoSeek = false;
        lastPlaybackProgress = lastFrameProgress = android.os.SystemClock.elapsedRealtime();
        lastRenderedClock = target;
        if (networkResumePending) bufferPosition = target;
        if (AUDIO_PENDING_OUTPUT.contentEquals(message.getText())) status("");
        resume = playRequested ? -1 : target;
        resumeSeekSubmitted = false;
        if (recordProgress) {
            pausedConfirmedPosition = -1;
            progressSeek = target;
        }
        if (progressSeek == target) beginProgressSeek();
        if (!playRequested && recordProgress) {
            pausedSeekDeadline = lastPlaybackProgress + 2500;
            schedulePlaybackWatch();
        }
        if (audioTrackSwitch != null) {
            audioTrackSwitch.seek(target);
            audioTrackSwitch.playing(playRequested, lastPlaybackProgress);
            buffering = false;
            updateBufferingOverlay();
        }
        player.setTime(target);
        inlineSubtitles.seekChanged();
    }

    private void refreshChapters() {
        if (chaptersInvalidated || done || !allowed(false)) return;
        int title = player.getTitle();
        if (title != chapterTitle) {
            chapterStarts.clear();
            chapterTitle = title;
            nextChapterLookup = 0;
            seek.invalidate();
        }
        long now = android.os.SystemClock.uptimeMillis();
        if (!chapterStarts.isEmpty() || now < nextChapterLookup) return;
        nextChapterLookup = now + 1000;
        MediaPlayer.Chapter[] rows = player.getChapters(title);
        if (rows == null || rows.length == 0) return;
        for (int i = 0; i < rows.length; i++) {
            if (rows[i].timeOffset < 0) continue;
            String name = rows[i].name;
            chapterStarts.put((long) rows[i].timeOffset,
                    name == null || name.trim().isEmpty() ? "Chapter " + (i + 1) : name);
        }
        seek.invalidate();
    }

    public void invalidateChapters() {
        chaptersInvalidated = true;
        chapterStarts.clear();
        if (chapterDialog != null) chapterDialog.dismiss();
        seek.invalidate();
        updateChapterButtons();
    }

    private Long chapterTarget(boolean next) {
        long duration = durationMilliseconds();
        long time = ended ? duration : position();
        if (next) {
            Long target = chapterStarts.higherKey(time);
            return target != null && target < duration ? target : null;
        }
        Long current = chapterStarts.headMap(duration, false).floorKey(time);
        return current != null && time - current < CHAPTER_RESTART_MS ? chapterStarts.lowerKey(current) : current;
    }

    private void seekChapter(long target) {
        refreshChapters();
        if (!chaptersInvalidated && chapterStarts.containsKey(target) && target < durationMilliseconds())
            seekTo(target);
    }

    private void skipChapter(boolean next) {
        refreshChapters();
        Long target = chapterTarget(next);
        if (target != null) seekChapter(target);
    }

    private void updateChapterButtons() {
        boolean shown = !chaptersInvalidated && !chapterStarts.headMap(durationMilliseconds()).isEmpty();
        if (shown != chapterButtonsShown) {
            chapterButtonsShown = shown;
            previousChapterButton.setVisibility(shown ? View.VISIBLE : View.GONE);
            nextChapterButton.setVisibility(shown ? View.VISIBLE : View.GONE);
            controlsArranged = false;
            root.requestLayout();
        }
        boolean enabled = shown && (tools == null || !tools.locked) && allowed(false);
        previousChapterButton.setEnabled(enabled && chapterTarget(false) != null);
        nextChapterButton.setEnabled(enabled && chapterTarget(true) != null);
        previousChapterButton.setAlpha(previousChapterButton.isEnabled() ? 1f : .4f);
        nextChapterButton.setAlpha(nextChapterButton.isEnabled() ? 1f : .4f);
    }

    private void chapters() {
        if (!allowed(false) || (tools != null && tools.locked)) return;
        handler.removeCallbacks(hideControls);
        refreshChapters();
        long duration = durationMilliseconds();
        ArrayList<Long> starts = new ArrayList<>(chapterStarts.headMap(duration).keySet());
        AlertDialog.Builder dialog = new AlertDialog.Builder(activity).setTitle("Chapters");
        if (starts.isEmpty()) {
            String message = chaptersInvalidated ? "The video changed. Reopen it to see its chapters." :
                chapterStarts.isEmpty() ? "This video has no embedded chapters." :
                "Chapter positions are unavailable for the current timeline.";
            openDialog = dialog.setMessage(message).setPositiveButton("Done", null).create();
        } else {
            ArrayList<String> labels = new ArrayList<>();
            for (long start : starts) {
                labels.add(clock(start) + " · " + chapterStarts.get(start));
            }
            long current = ended ? duration : position();
            openDialog = dialog.setSingleChoiceItems(labels.toArray(new String[0]),
                    starts.indexOf(chapterStarts.headMap(duration, false).floorKey(current)), (list, index) -> {
                    seekChapter(starts.get(index));
                    list.dismiss();
                }).setNegativeButton("Cancel", null).create();
            // Disabled actions remain visible so the boundary is apparent.
            openDialog.setButton(AlertDialog.BUTTON_NEUTRAL, "Previous chapter", (window, which) -> skipChapter(false));
            openDialog.setButton(AlertDialog.BUTTON_POSITIVE, "Next chapter", (window, which) -> skipChapter(true));
        }
        chapterDialog = openDialog;
        openDialog.setOnDismissListener(window -> { chapterDialog = openDialog = null; scheduleControls(); });
        openDialog.show();
        if (!starts.isEmpty()) {
            openDialog.getButton(AlertDialog.BUTTON_NEUTRAL).setEnabled(chapterTarget(false) != null);
            openDialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(chapterTarget(true) != null);
        }
    }

    public void startByUser() {
        if (listener == null || !listener.requestPlay() || !allowed(false) || !requestFocus()) return;
        focusHeld = true;
        if (!allowed(false)) { pause(); return; } // Focus acquisition can change output.
        if (ended) {
            resume = 0;
            ended = seekAtEnd = false;
            seekBookmark = -1;
            tail = Tail.NONE;
            playbackFailed = true;
        }
        Tail initialTail = declaredTail(resume);
        if (tail == Tail.NONE && initialTail != Tail.NONE) {
            if (initialTail == Tail.VIDEO) videoTailAudioPreference = player.getAudioTrack();
            tail = initialTail;
            playbackFailed = true;
        }
        boolean restoreVideoSurface = reloadVideoAfterBackground && attached &&
            !player.getVLCVout().areViewsAttached();
        reloadVideoAfterBackground = false;
        if (restoreVideoSurface) {
            if (audioTrackSwitch != null) {
                reopenAudioTrack = audioTrackSwitch.requestedTrack();
                cancelAudioTrackSwitch();
            }
            // Restart the old decoder and bind the recreated surface before
            // resuming. Either operation alone can leave audio playing over
            // a frozen picture after Android destroys the SurfaceView.
            player.detachViews();
            restartInput();
            attachVideoOutput();
        } else if (playbackFailed) restartInput();
        transportFailure = null;
        message.setText("");
        message.setVisibility(View.GONE);
        manualResumeRequired = false;
        pausePending = false;
        setPlayRequested(true);
        if (audioSuppressed) { player.setVolume(resumeVolume); audioSuppressed = false; }
        pausedConfirmedPosition = -1;
        pausedSeekDeadline = 0;
        schedulePlaybackWatch();
        openDeadline = inputDisplayedVideo || inputPlayedAudio ? 0 : android.os.SystemClock.elapsedRealtime() + 20000;
        pausePresentation.clear();
        if (audioTrackSwitch == null && startupVideoSeek < 0 && resume >= 0 && player.isPlaying()) {
            player.setTime(resume);
            resumeSeekSubmitted = true;
        }
        if (progressSeek >= 0 && seekIssuedAt < 0) beginProgressSeek();
        lastPlaybackProgress = lastFrameProgress = android.os.SystemClock.elapsedRealtime();
        if (audioTrackSwitch != null) audioTrackSwitch.playing(true, lastPlaybackProgress);
        updatePlayIcon();
        networkResumePending = false;
        trace("play target=" + resume + " current=" + player.getTime());
        player.play();
    }

    public void setNetworkWaiting(boolean waiting) {
        if (done || networkWaiting == waiting) return;
        networkWaiting = waiting;
        // Network chunks are not a guarantee of decoded frames. Do not force
        // a pause, seek, or decoder restart when the read-ahead queue refills.
        trace("networkWait=" + waiting + " clock=" + player.getTime());
    }

    private void updatePlaybackProgress() {
        if (progressSeek < 0 && playRequested && declaredDuration > 0 && player.getTime() >= declaredDuration) {
            cancelAudioTrackSwitch();
            ended = true; setPlayRequested(false); resume = lastPosition = 0;
            player.stop(); setControlsVisible(true);
            if (tools != null) tools.emit("ended", "");
        }
        long now = android.os.SystemClock.elapsedRealtime(), clock = player.getTime();
        IMedia.Stats stats = playbackStats();
        long frames = stats == null ? 0 : stats.displayedPictures;
        long audio = stats == null ? 0 : stats.playedAbuffers;
        if (openDeadline != 0) {
            if (frames > 0 || audio > 0 || (liveVideoOutput && clock > 0)) openDeadline = 0;
            else if (playRequested && !casting && (transportFailure != null || now >= openDeadline)) {
                failOpening(true);
                return;
            }
        }
        if (inputWithoutVideo && audio > 0) {
            int track = player.getAudioTrack();
            if (track >= 0) lastAudioOnlyTrack = track;
        }
        // Some devices omit displayedPictures. The new input starts at zero,
        // so a live VOUT and clock movement also prove video startup.
        boolean videoOutputReady = frames > 0 || (liveVideoOutput && clock > 0);
        if (startupVideoSeek >= 0 && videoOutputReady && playRequested && !manualResumeRequired &&
                !pausePending && player.isSeekable() && allowed(false)) {
            long target = startupVideoSeek;
            startupVideoSeek = -1;
            beginProgressSeek();
            confirmingStartupVideoSeek = true;
            startupSeekReset = startupSeekBuffered = false;
            startupSeekClock = -1;
            player.setTime(target);
            return;
        }
        boolean newAudio = audio > observedAudio;
        if (newAudio) {
            lastAudioProgress = now;
            if (AUDIO_PENDING_OUTPUT.contentEquals(message.getText())) status("");
        }
        if (audio > 0) inputPlayedAudio = true;
        if (frames > 0) inputDisplayedVideo = true;
        if (!inputHasVideoAndAudio && tail == Tail.NONE)
            inputHasVideoAndAudio = player.getAudioTrack() >= 0 && player.getVideoTrack() >= 0;
        observedAudio = audio;
        boolean newFrame = frames > observedFrames;
        boolean statsReset = frames < observedFrames;
        if (newFrame) { lastRenderedClock = clock; lastFrameProgress = now; }
        if (clock != observedClock) {
            lastClockProgress = now;
            audioAtClock = audio;
            framesAtClock = frames;
        }
        if (newFrame || clock != observedClock) lastPlaybackProgress = now;
        if (statsReset) lastFrameProgress = now; // VLC stats reset on a new input.
        observedFrames = frames;
        observedClock = clock;
        if (now - lastClockProgress >= EARLY_END_MARGIN_MS) {
            if (newAudio && audio > audioAtClock && frames == framesAtClock && recoverTail(clock, Tail.AUDIO)) return;
            if (newFrame && frames > framesAtClock && audio == audioAtClock && recoverTail(clock, Tail.VIDEO)) return;
        }
        if (audioTrackSwitch != null) {
            int selected = player.getAudioTrack();
            boolean audioReady = audioTrackSwitch.ready(selected, stats == null ? -1 : audio, !casting);
            // An exhausted audio track can have no packets here. The same
            // native preroll plus fresh pictures and advancing video confirms
            // playback, while an absent audio packet remains a separate status.
            boolean videoReadyWithoutAudio = !audioReady && !casting && !networkWaiting && transportFailure == null &&
                playRequested && stats != null && frames > audioSwitchFrames && stats.decodedAudio <= audioSwitchDecoded &&
                now - audioSwitchBegan >= 1250 && clock - audioTrackSwitch.position >= 1250 &&
                audioTrackSwitch.ready(selected, audio, false);
            if (audioReady || videoReadyWithoutAudio) {
                AudioTrackSwitch completed = audioTrackSwitch;
                cancelAudioTrackSwitch();
                if (completed.hasReplacement() && allowed(false)) {
                    selectAudioTrackAt(completed.requestedTrack(), true, completed.requestedPosition());
                    return;
                }
                confirmProgressSeek(now, clock, frames, audio);
                lastPlaybackProgress = lastFrameProgress = now;
                if (videoReadyWithoutAudio) status(AUDIO_PENDING_OUTPUT);
                else scheduleControls();
            } else if (playRequested && (transportFailure != null || audioTrackSwitch.expired(now))) {
                failAudioTrackSwitch();
            }
            return;
        }
        confirmProgressSeek(now, clock, frames, audio);
        // The seek can be acknowledged by audio before a fresh picture.
        if (audioOnlyTail && !inputWithoutVideo && progressSeek < 0 && frames > framesAtSeek && player.isPlaying())
            audioOnlyTail = false;
        if (progressSeek >= 0 && seekIssuedAt >= 0 && playRequested && !networkWaiting &&
                now - seekIssuedAt >= SEEK_TIMEOUT_MS && allowed(false)) {
            failProgressSeek();
            return;
        }
        // Some devices never report displayedPictures: use a guarded fallback.
        boolean missingFrames = frames == 0 && observedFrames == 0;
        // Audio can outlast video in an otherwise playable file. Its native
        // output and clock progress must not become a false video-frame stall.
        boolean frameStall = !missingFrames && now - lastFrameProgress >= 2500 && now - lastAudioProgress >= 2500 &&
            (!inputPlayedAudio || now - lastPlaybackProgress >= 2500);
        boolean fallbackStall = missingFrames && now - lastAudioProgress >= 3000 &&
            (now - lastPlaybackProgress >= 3000 || (networkWaiting && now - lastFrameProgress >= 3000));
        boolean stalled = playRequested && !manualResumeRequired && !ended && !pausePending &&
            (frameStall || fallbackStall);
        if (stalled && transportFailure != null) {
            String failure = transportFailure;
            playbackFailed = true;
            pause();
            status(failure);
            return;
        }
        boolean changed = buffering != stalled;
        buffering = stalled;
        if (changed) updateBufferingOverlay();
        if (changed) {
            trace((stalled ? "stalled" : "recovered") +
                " clock=" + clock + " renderedClock=" + lastRenderedClock +
                " frames=" + frames + " waiting=" + networkWaiting);
            if (stalled) setControlsVisible(true); else scheduleControls();
        }
    }

    private void updateScreenAwake() {
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        root.setKeepScreenOn(attached && !done && !lockHidden && !manualResumeRequired
                && playRequested && !pausePending && !ended && !casting && externalDisplay == null && !pip
                && !audioOnlyTail);
    }

    public boolean progressActive() { return !done && !lockHidden && playRequested && !ended; }

    private boolean presentationVisible() {
        return attached && !done && !lockHidden && controlsVisible && root.getWindowVisibility() == View.VISIBLE
            && !(Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode());
    }

    private void refreshVisibleTimeline() {
        updateTimeline();
        if (cacheRangesVisible()) tools.emit("cacheVisible", "");
    }

    private void updateTimeline() {
        if (!presentationVisible()) return;
        timelineCallbacks++;
        long time = position(), length = durationMilliseconds();
        refreshChapters();
        updateChapterButtons();
        if (!seek.isPressed() && length > 0) seek.setProgress((int)(time * 10000 / length));
        seek.setVisibility(View.VISIBLE);
        seek.setEnabled(length > 0 && canSelectPosition());
        updatePlayIcon();
        timeLabel.setText(clock(time) + " / " + (length > 0 ? clock(length) : "Duration unknown")
            + (tools.cacheApproximate ? " · Cache ≈" : ""));
        seek.setContentDescription("Video position: " + timeLabel.getText() +
            (chapterStarts.headMap(length).isEmpty() ? "" : CHAPTER_HINT));
    }

    private void schedulePlaybackWatch() {
        boolean needed = !done && !lockHidden &&
            (playRequested || pausedSeekDeadline > 0 || externalDisplay != null || casting || wasPip);
        if (!needed && watchScheduled) {
            handler.removeCallbacks(tick);
            watchScheduled = false;
        } else if (needed && !watchScheduled) {
            watchScheduled = true;
            handler.postDelayed(tick, 500);
        }
    }

    private void checkPausedSeek() {
        long now = android.os.SystemClock.elapsedRealtime();
        long clock = player.getTime();
        IMedia.Stats stats = playbackStats();
        boolean landed = allowed(false) && !pausePending && clock >= 0 &&
            Math.abs(clock - progressSeek) <= 750 && stats != null &&
            (stats.displayedPictures > framesAtSeek || stats.playedAbuffers > audioAtSeek);
        if (landed || now >= pausedSeekDeadline) {
            pausedSeekDeadline = 0;
            inlineSubtitles.seekFinished();
        }
        if (landed) {
            pausedConfirmedPosition = clock;
            tools.emit("progress", Long.toString(clock));
        }
    }

    private final Runnable tick = () -> runPlaybackWatch();

    private void runPlaybackWatch() {
        watchScheduled = false;
        if (done || lockHidden) return;
        playbackWatchCallbacks++;
        if (externalDisplay != null && !listener.allowed(true)) {
            stopExternalDisplay(false);
            hide();
            return;
        }
        if (playRequested && !allowed(false)) pause();
        if (pausedSeekDeadline > 0) checkPausedSeek();
        if (playRequested) {
            updatePlaybackProgress();
            if (progressSeek < 0 && resumeSeekSubmitted && resume >= 0 &&
                    (observedFrames > 0 || observedAudio > 0) && player.isPlaying() &&
                    Math.abs(player.getTime() - resume) < 1500) {
                resume = -1;
                resumeSeekSubmitted = false;
            }
            long time = position();
            if (time >= 0 && !ended) lastPosition = time;
            if (playRequested) updateTimeline();
        }
        updateScreenAwake();
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        if (pip != wasPip) { wasPip = pip; root.requestApplyInsets(); setControlsVisible(true); }
        if (pip) updatePipActions();
        schedulePlaybackWatch();
    }

    private String clock(long milliseconds) {
        long seconds = Math.max(0, milliseconds / 1000);
        return String.format(java.util.Locale.ROOT, "%d:%02d:%02d", seconds / 3600, seconds / 60 % 60, seconds % 60);
    }

    static String compactCodec(String value) {
        if (value == null) return "";
        switch (value.toLowerCase(java.util.Locale.ROOT).replaceAll("[^a-z0-9]", "")) {
            case "a52": case "ac3": case "audiocoding3ac3": return "AC-3";
            case "eac3": case "a52baudioakaeac3": case "audiocoding3eac3": return "E-AC-3";
            case "trhd": case "truehd": case "dolbytruehd": return "TrueHD";
            case "mp4a": case "aac": case "mpegaacaudio": case "mpegaacaudiomp4a": case "mpeg4audioaac": return "AAC";
            case "dts": case "dtsc": case "dtsaudio": return "DTS";
            case "flac": return "FLAC";
            case "opus": return "Opus";
            default: return value.trim();
        }
    }

    static String audioLabel(int number, String[] names, String codec, int channels, int sampleRate) {
        codec = compactCodec(codec);
        ArrayList<String> parts = new ArrayList<>();
        parts.add("#" + number);
        java.util.HashSet<String> seen = new java.util.HashSet<>(java.util.Arrays.asList(
            "", "und", "unknown", "undefined", "audio", codec.toLowerCase(java.util.Locale.ROOT)));
        if (channels > 0) seen.addAll(java.util.Arrays.asList("surround", "stereo", "mono"));
        for (String raw : names) {
            String name = raw == null ? "" : raw.trim().replaceAll("\\s+", " ");
            String key = name.toLowerCase(java.util.Locale.ROOT);
            if (seen.contains(key) || compactCodec(name).equalsIgnoreCase(codec) || key.matches("(?:audio\\s*)?track\\s*\\d+")) continue;
            seen.add(key); parts.add(name);
        }
        if (!codec.isEmpty()) parts.add(codec);
        if (channels > 0) parts.add(channels == 1 ? "Mono" : channels == 2 ? "Stereo" : channels + " ch");
        if (sampleRate > 0 && sampleRate != 48000) parts.add(
            java.math.BigDecimal.valueOf(sampleRate, 3).stripTrailingZeros().toPlainString() + " kHz");
        if (parts.size() == 1) parts.add("Audio");
        return android.text.TextUtils.join(" · ", parts);
    }

    private String trackLabel(MediaPlayer.TrackDescription track, boolean text) {
        if (!text && track.id < 0) return "Audio off";
        int number = 0;
        MediaPlayer.TrackDescription[] audioTracks = player.getAudioTracks();
        if (!text && audioTracks != null) for (MediaPlayer.TrackDescription candidate : audioTracks) {
            if (candidate.id >= 0) number++;
            if (candidate.id == track.id) break;
        }
        java.util.LinkedHashSet<String> parts = new java.util.LinkedHashSet<>();
        if (track.name != null && !track.name.trim().isEmpty()) parts.add(track.name);
        org.videolan.libvlc.interfaces.IMedia media = player.getMedia();
        try {
            if (media != null) for (int index = 0; index < media.getTrackCount(); index++) {
                org.videolan.libvlc.interfaces.IMedia.Track info = media.getTrack(index);
                int type = text ? org.videolan.libvlc.interfaces.IMedia.Track.Type.Text
                                : org.videolan.libvlc.interfaces.IMedia.Track.Type.Audio;
                if (info == null || info.id != track.id || info.type != type) continue;
                if (!text && info instanceof org.videolan.libvlc.interfaces.IMedia.AudioTrack) {
                    org.videolan.libvlc.interfaces.IMedia.AudioTrack audio = (org.videolan.libvlc.interfaces.IMedia.AudioTrack) info;
                    String language = info.language == null || "und".equals(info.language) ? "" :
                        java.util.Locale.forLanguageTag(info.language.replace('_', '-')).getDisplayLanguage();
                    return audioLabel(number, new String[] {language, track.name, info.description}, info.codec, audio.channels, audio.rate);
                }
                if (info.language != null && !info.language.isEmpty() && !"und".equals(info.language)) {
                    java.util.Locale language = java.util.Locale.forLanguageTag(info.language.replace('_', '-'));
                    String name = language.getDisplayLanguage(java.util.Locale.getDefault());
                    parts.add(name.isEmpty() ? info.language : name);
                }
                if (info.description != null && !info.description.isEmpty()) parts.add(info.description);
                if (info.codec != null && !info.codec.isEmpty()) parts.add(info.codec);
            }
        } finally {
            if (media != null) media.release();
        }
        if (!text) return audioLabel(number, new String[] {track.name}, "", 0, 0);
        return parts.isEmpty() ? "Track " + track.id : android.text.TextUtils.join(" · ", parts);
    }

    String trackKey(MediaPlayer.TrackDescription track, boolean text) {
        org.videolan.libvlc.interfaces.IMedia media = player.getMedia();
        try {
            if (media != null) for (int index = 0; index < media.getTrackCount(); index++) {
                org.videolan.libvlc.interfaces.IMedia.Track info = media.getTrack(index);
                int type = text ? org.videolan.libvlc.interfaces.IMedia.Track.Type.Text
                                : org.videolan.libvlc.interfaces.IMedia.Track.Type.Audio;
                if (info == null || info.id != track.id || info.type != type) continue;
                return new JSONArray(java.util.Arrays.asList("android-vlc", info.language,
                    info.description, info.codec, track.name)).toString();
            }
        } finally {
            if (media != null) media.release();
        }
        return new JSONArray(java.util.Arrays.asList("android-vlc", track.name)).toString();
    }

    private void tracks(boolean subtitlesOnly) {
        if (!allowed(false)) return;
        ArrayList<String> labels = new ArrayList<>();
        ArrayList<Runnable> actions = new ArrayList<>();
        if (subtitlesOnly) { labels.add("Subtitles off"); actions.add(() -> { player.setSpuTrack(-1); tools.selectTrack("subtitle_track", -1, ""); }); }
        MediaPlayer.TrackDescription[] audio = player.getAudioTracks();
        if (!subtitlesOnly && audio != null) for (MediaPlayer.TrackDescription track : audio) {
            int selected = audioTrackSwitch != null ? audioTrackSwitch.requestedTrack() :
                tail == Tail.VIDEO ? videoTailAudioPreference : player.getAudioTrack();
            labels.add((selected == track.id ? "✓ " : "") + trackLabel(track, false));
            actions.add(() -> {
                if (selectAudioTrack(track.id, true)) tools.selectTrack("audio_track", track.id, trackKey(track, false));
            });
        }
        MediaPlayer.TrackDescription[] text = player.getSpuTracks();
        if (subtitlesOnly && text != null) for (MediaPlayer.TrackDescription track : text) {
            labels.add((player.getSpuTrack() == track.id ? "✓ " : "") + trackLabel(track, true));
            actions.add(() -> {
                selectSubtitleTrack(track.id);
                tools.selectTrack("subtitle_track", track.id, trackKey(track, true));
            });
        }
        for (int index = 0; subtitlesOnly && index < subtitles.length(); index++) {
            final int selected = index;
            labels.add("External: " + subtitles.optJSONObject(index).optString("name"));
            actions.add(() -> tools.emit("subtitleSelect", subtitles.optJSONObject(selected).optString("name")));
        }
        openDialog = new AlertDialog.Builder(activity).setTitle(subtitlesOnly ? "Subtitles" : "Audio tracks")
            .setItems(labels.toArray(new String[0]), (dialog, index) -> {
                if (allowed(false)) actions.get(index).run();
            }).setNegativeButton("Cancel", null).create();
        openDialog.show();
    }

    private final BroadcastReceiver pipControls = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (!pipAction.equals(intent.getAction()) || !allowed(true)) return;
            int action = intent.getIntExtra("control", 0);
            if (action == -1) seekTo(position() - 10000);
            else if (action == 1) seekTo(position() + 10000);
            else togglePlayback();
            updatePipActions();
        }
    };

    private RemoteAction pipControl(int action, int icon, String label) {
        Intent intent = new Intent(pipAction).setPackage(activity.getPackageName()).putExtra("control", action);
        PendingIntent pending = PendingIntent.getBroadcast(activity, action + 1, intent,
            PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new RemoteAction(Icon.createWithResource(activity, icon), label, label, pending);
    }

    private PictureInPictureParams pipParams() {
        java.util.List<RemoteAction> actions = new ArrayList<>();
        RemoteAction back = pipControl(-1, android.R.drawable.ic_media_rew, "Back 10 seconds");
        RemoteAction forward = pipControl(1, android.R.drawable.ic_media_ff, "Forward 10 seconds");
        back.setEnabled(durationMilliseconds() > 0 && !tools.locked);
        forward.setEnabled(durationMilliseconds() > 0 && !tools.locked);
        actions.add(back);
        RemoteAction playback = pipControl(0, player.isPlaying() ? android.R.drawable.ic_media_pause : android.R.drawable.ic_media_play,
            player.isPlaying() ? "Pause" : "Play");
        playback.setEnabled(!tools.locked);
        actions.add(playback);
        actions.add(forward);
        PictureInPictureParams.Builder params = new PictureInPictureParams.Builder().setActions(actions);
        Rect bounds = new Rect();
        if (!activity.isInPictureInPictureMode() && video.getGlobalVisibleRect(bounds) && !bounds.isEmpty())
            params.setSourceRectHint(bounds);
        return params.build();
    }

    private void updatePipActions() {
        if (Build.VERSION.SDK_INT < 26 || !activity.isInPictureInPictureMode() || done) return;
        int state = (player.isPlaying() ? 1 : 0) | (durationMilliseconds() > 0 ? 2 : 0) | (tools.locked ? 4 : 0);
        if (state == pipActionState) return;
        pipActionState = state;
        activity.setPictureInPictureParams(pipParams());
    }

    private void pip() {
        if (!allowed(true)) return;
        if (casting || externalDisplay != null) {
            status("Choose This device in Video output before opening Picture in picture.");
            return;
        }
        if (Build.VERSION.SDK_INT >= 26 && activity.getPackageManager().hasSystemFeature("android.software.picture_in_picture")) {
            inlineSubtitles.reset();
            if (!activity.enterPictureInPictureMode(pipParams())) inlineSubtitles.refresh();
        } else status("Picture in picture is unavailable on this device.");
    }

    private void cast() {
        if (!allowed(true)) return;
        if (activity.isInPictureInPictureMode()) {
            status("Close Picture in picture before changing video output.");
            return;
        }
        if (outputDialog != null) return;
        outputLabels = new android.widget.ArrayAdapter<>(activity, android.R.layout.simple_list_item_1);
        DisplayManager displays = (DisplayManager) activity.getSystemService(Context.DISPLAY_SERVICE);
        AlertDialog dialog = new AlertDialog.Builder(activity).setTitle("Video output")
            .setAdapter(outputLabels, (selectionDialog, index) -> {
                if (outputDialog != selectionDialog) return;
                if (!allowed(true)) { revokeCastDiscovery(); return; }
                if (index < outputActions.size()) outputActions.get(index).run();
            }).setNegativeButton("Cancel", null).create();
        dialog.setOnDismissListener(value -> outputPickerDismissed(dialog));
        openDialog = outputDialog = dialog;
        dialog.show();
        castDiscovery.open();
        updateOutputChoices();
        displays.registerDisplayListener(outputDisplays, handler);
    }

    private void outputPickerDismissed(AlertDialog dialog) {
        if (outputDialog != dialog) return;
        outputDialog = null;
        DisplayManager displays = (DisplayManager) activity.getSystemService(Context.DISPLAY_SERVICE);
        displays.unregisterDisplayListener(outputDisplays);
        outputLabels = null;
        outputActions.clear();
        if (openDialog == dialog) openDialog = null;
        castDiscovery.dismiss();
        scheduleControls();
    }

    private void closeOutputPicker() {
        AlertDialog dialog = outputDialog;
        if (dialog == null) return;
        outputPickerDismissed(dialog);
        dialog.dismiss();
    }

    private void revokeCastDiscovery() {
        castDiscovery.stop();
        closeOutputPicker();
    }

    private void castReceiverRemoved(RendererItem item) {
        if (activeRenderer != item) return;
        pause();
        selectRenderer(null);
        status("Cast receiver disconnected. Press Play to continue on this device.");
    }

    private void updateOutputChoices() {
        if (outputLabels == null) return;
        outputLabels.setNotifyOnChange(false);
        outputLabels.clear();
        outputActions.clear();
        outputLabels.add(!casting && externalDisplay == null ? "✓ This device" : "This device");
        outputActions.add(() -> {
            stopExternalDisplay(true);
            if (casting) selectRenderer(null);
        });
        for (Display display : ExternalVideoDisplay.available(activity)) {
            if (display.getDisplayId() == activity.getWindowManager().getDefaultDisplay().getDisplayId()) continue;
            outputLabels.add(display.getName() + " · Connected display");
            outputActions.add(() -> showExternalDisplay(display));
        }
        for (RendererItem renderer : castDiscovery.items()) {
            outputLabels.add(renderer.name + " · Cast");
            outputActions.add(() -> {
                if (!castDiscovery.contains(renderer)) return;
                stopExternalDisplay(true);
                selectRenderer(renderer);
            });
        }
        outputLabels.notifyDataSetChanged();
    }

    private void selectRenderer(RendererItem renderer) {
        if (activeRenderer == renderer) return;
        boolean wasPlaying = playRequested;
        resume = position();
        cancelAudioTrackSwitch();
        player.stop();
        player.setRenderer(renderer);
        activeRenderer = renderer;
        casting = renderer != null;
        castDiscovery.casting(casting);
        inlineSubtitles.refresh();
        if (wasPlaying) startByUser();
    }

    private void showExternalDisplay(Display display) {
        if (externalDisplay != null && externalDisplay.getDisplay().getDisplayId() == display.getDisplayId()) return;
        ExternalVideoDisplay presentation = new ExternalVideoDisplay(activity, display);
        try {
            presentation.showVideo();
        } catch (WindowManager.InvalidDisplayException unavailable) {
            presentation.dismiss();
            status("The connected display is no longer available.");
            return;
        }
        stopExternalDisplay(true);
        if (casting) selectRenderer(null);
        pausePresentation.clear();
        player.detachViews();
        externalDisplay = presentation;
        presentation.setOnDismissListener(value -> {
            if (externalDisplay == presentation) stopExternalDisplay(true);
        });
        attachVideoOutput();
        inlineSubtitles.reset();
        status("Video output: " + display.getName());
    }

    private void stopExternalDisplay(boolean restore) {
        ExternalVideoDisplay presentation = externalDisplay;
        if (presentation == null) return;
        externalDisplay = null;
        presentation.setOnDismissListener(null);
        player.detachViews();
        presentation.dismiss();
        if (restore && attached && !lockHidden && !done) {
            attachVideoOutput();
            inlineSubtitles.refresh();
            status("Video output returned to this device.");
        }
    }

    public void show() {
        if (done || attached) return;
        lockHidden = false;
        reloadVideoAfterBackground = false;
        attachRootToWindow();
        attachVideoOutput();
        setControlsVisible(true);
    }

    private void attachVideoOutput() {
        // MediaCodec must render directly to SurfaceView to preserve HDR buffers
        // and their color metadata. TextureView composites through an SDR path
        // on older Android versions and has limited HDR support on newer ones.
        player.attachViews(externalDisplay == null ? video : externalDisplay.video, null, true, false);
    }

    private void attachRootToWindow() {
        FrameLayout decor = (FrameLayout) activity.getWindow().getDecorView();
        previousSystemUi = decor.getSystemUiVisibility();
        if (Build.VERSION.SDK_INT >= 30) previousVisibleBars = WindowInsets.Type.systemBars();
        if (Build.VERSION.SDK_INT >= 30 && decor.getRootWindowInsets() != null && decor.getWindowInsetsController() != null) {
            previousBarBehavior = decor.getWindowInsetsController().getSystemBarsBehavior();
            WindowInsets insets = decor.getRootWindowInsets();
            previousVisibleBars = (insets.isVisible(WindowInsets.Type.statusBars()) ? WindowInsets.Type.statusBars() : 0)
                | (insets.isVisible(WindowInsets.Type.navigationBars()) ? WindowInsets.Type.navigationBars() : 0)
                | (insets.isVisible(WindowInsets.Type.captionBar()) ? WindowInsets.Type.captionBar() : 0);
        }
        decor.addView(root, new FrameLayout.LayoutParams(-1, -1));
        attached = true;
        root.requestApplyInsets();
        wasSecure = (activity.getWindow().getAttributes().flags & WindowManager.LayoutParams.FLAG_SECURE) != 0;
        if (restricted) activity.getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
    }

    public void hide() {
        pausePresentation.clear();
        if (done || lockHidden) return;
        lockHidden = true;
        pausedSeekDeadline = 0;
        revokeCastDiscovery();
        if (optionsMenu != null) optionsMenu.dismiss();
        if (openDialog != null) { openDialog.dismiss(); openDialog = null; }
        stopExternalDisplay(false);
        pause();
        cancelAudioTrackSwitch();
        resume = position();
        player.stop();  // Retire buffered private frames before the host lock.
        if (attached) {
            restoreChrome();
            player.detachViews();
            ((ViewGroup) root.getParent()).removeView(root);
            attached = false;
            if (restricted && !wasSecure) activity.getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);
        }
    }

    private void beginProgressSeek() {
        IMedia.Stats stats = playbackStats();
        framesAtSeek = stats == null ? 0 : stats.displayedPictures;
        audioAtSeek = stats == null ? 0 : stats.playedAbuffers;
        seekIssuedAt = playRequested ? android.os.SystemClock.elapsedRealtime() : -1;
    }

    private void confirmProgressSeek(long now, long clock, long frames, long audio) {
        if (startupVideoSeek >= 0 || progressSeek < 0 || seekIssuedAt < 0 || !playRequested || !player.isPlaying() ||
                now - seekIssuedAt < 500 || clock <= progressSeek + 100) return;
        boolean seekHasVideoOutput = confirmingStartupVideoSeek && liveVideoOutput && startupSeekClock > progressSeek + 100;
        if (!casting && frames <= framesAtSeek && audio <= audioAtSeek) {
            // A live VOUT can confirm a seek without picture counters only
            // when VLC completed a new buffering cycle and reported its clock.
            if (!seekHasVideoOutput) return;
            clock = startupSeekClock;
        }
        // A backwards seek can expose the prior clock until VLC handles it.
        long maxAdvance = (long)((now - seekIssuedAt) * Math.max(1f, player.getRate())) + 1500;
        if (clock - progressSeek > maxAdvance) return;
        if (audioOnlyTail && !inputWithoutVideo && frames == 0 && seekHasVideoOutput &&
                startupSeekClock - progressSeek <= maxAdvance)
            audioOnlyTail = false;
        progressSeek = seekIssuedAt = resume = -1;
        seekBookmark = -1;
        confirmingStartupVideoSeek = false;
        resumeSeekSubmitted = false;
        if (tools != null) tools.emit("progress", Long.toString(clock));
    }

    public long progressPosition() {
        if (ended) return 0;
        if (manualResumeRequired) return pausedConfirmedPosition;
        if (audioTrackSwitch != null || progressSeek >= 0 || networkResumePending || resumeSeekSubmitted || resume >= 0) return -1;
        return player.getTime();
    }

    public long checkpointPosition() {
        if (ended) return 0;
        return seekBookmark >= 0 ? seekBookmark : progressPosition();
    }

    public long position() {
        if (ended) return 0;
        if (audioTrackSwitch != null) return audioTrackSwitch.requestedPosition();
        if (progressSeek >= 0) return progressSeek;
        if (networkResumePending) return bufferPosition;
        if (resume >= 0) return resume;
        long value = player.getTime();
        return value >= 0 ? value : lastPosition;
    }
    public void setKnownDuration(long value) {
        knownDuration = Math.max(0, value);
        long time = position();
        if (knownDuration > 0) seek.setProgress((int)(time * 10000 / knownDuration));
        seek.setVisibility(View.VISIBLE);
        seek.setEnabled(knownDuration > 0 && canSelectPosition());
        timeLabel.setText(clock(time) + " / " + (knownDuration > 0 ? clock(knownDuration) : "Duration unknown"));
    }
    public long durationMilliseconds() {
        if (declaredDuration > 0) return declaredDuration;
        long duration = player.getLength();
        if (duration > 0) knownDuration = tail != Tail.NONE ? Math.max(knownDuration, duration) : duration;
        return knownDuration;
    }
    public boolean completed() { return ended || seekAtEnd; }
    private void setPlayRequested(boolean requested) {
        if (playRequested == requested) return;
        playRequested = requested;
        if (listener != null) listener.outputActive(requested);
    }

    public void pause() {
        if (done) return;
        boolean wasPlaying = playRequested;
        long confirmed = wasPlaying && !ended && allowed(false) ? progressPosition() : -1;
        openDeadline = 0;
        if (!audioSuppressed) {
            int current = player.getVolume();
            resumeVolume = current >= 0 ? current : 100;
            audioSuppressed = true;
        }
        player.setVolume(0); // Silence the decoder before updating the paused UI.
        if (resume < 0) {
            long target = position();
            long now = android.os.SystemClock.elapsedRealtime();
            if (progressSeek < 0 && observedFrames > 0 && now - lastFrameProgress >= 2000 &&
                    now - lastAudioProgress >= 2000 && (!inputPlayedAudio || now - lastPlaybackProgress >= 2000) &&
                    lastRenderedClock >= 0)
                target = lastRenderedClock;
            resume = Math.max(0, target);
            if (confirmed >= 0) pausedConfirmedPosition = target;
        }
        trace("pause target=" + resume + " waiting=" + networkWaiting);
        if (externalDisplay == null) pausePresentation.hold();
        root.setKeepScreenOn(false);
        manualResumeRequired = true;
        setPlayRequested(false);
        seekIssuedAt = -1;
        if (audioTrackSwitch != null) audioTrackSwitch.playing(false, 0);
        updatePlayIcon();
        if (networkResumePending) resume = bufferPosition;
        networkResumePending = false;
        buffering = false;
        updateBufferingOverlay();
        if (player.isPlaying() && !pausePending) {
            pausePending = true;
            player.pause(); // Guard and coalesce the native pause; never toggle OS state.
        }
        setControlsVisible(true);
        schedulePlaybackWatch();
        if (wasPlaying && !ended)
            tools.emit("paused", pausedConfirmedPosition < 0 ? "" : Long.toString(pausedConfirmedPosition));
    }
    public void background() {
        closeOutputPicker();
        pausePresentation.clear();
        root.setKeepScreenOn(false);
        boolean pip = Build.VERSION.SDK_INT >= 26 && activity.isInPictureInPictureMode();
        if (restricted) hide();
        else if (!pip && !casting && externalDisplay == null) {
            pause();
            reloadVideoAfterBackground = attached && inputDisplayedVideo && tail != Tail.AUDIO;
        }
        pausePresentation.clear();
    }
    public void status(String text) {
        message.setText(text);
        message.setVisibility(text.isEmpty() ? View.GONE : View.VISIBLE);
        setControlsVisible(true);
    }
    public void dispose() {
        pausePresentation.clear();
        if (done) return;
        hide();
        done = true;
        handler.removeCallbacks(tick);
        watchScheduled = false;
        unregisterPlaybackCallbacks();
        restoreAudioCapturePolicy();
        if (Build.VERSION.SDK_INT >= 26 && focusRequest != null) audio.abandonAudioFocusRequest(focusRequest);
        else audio.abandonAudioFocus(focusListener);
        castDiscovery.stop();
        player.setEventListener(null);
        player.stop(); player.release(); vlc.release();
        listener = null;
        controls.removeAllViews();
    }
}
