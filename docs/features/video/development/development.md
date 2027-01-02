# Video Player development

Open a local video through **File Browser** on desktop or **Workspaces**
on Android/iOS. The same feature owns decoder selection, subtitles and resume.
For visual controls, start in `desktop/` on desktop or `mobile/` on the phone or tablet.
For file behavior, start with the portable modules.

## Change how a subtitle is found

Open a disposable local MP4 in File Browser. Load an SRT through the player's
Subtitles panel and close the video. Move the containing folder and reopen the
video. A saved subtitle choice can follow the file when the relative directory
changes and the subtitle basename still matches.

To change that fallback, edit
`Python/features/video/tracks/sidecars.py:discover_sidecars`. Desktop
`playback/desktop/player.py` and mobile `playback/mobile/player.py` call it. Use a synthetic
movie name and short caption fixture to exercise the old saved path and the new
location. Run the portable contracts from the repository root:

```sh
python3 dev.py test desktop --exact-file Python/features/video/tests/desktop/test_video_player.py
```

Expect the moved-folder check to admit `captions.srt`, and the range, revision,
authorization and subtitle-parser contracts to pass. The desktop host suite
opens loopback sockets and its LocalCrypt case needs the local rclone tool.
Check actual caption rendering with the existing native parity fixture when
changing a renderer.

## Find the owner

| Change | Start here |
| --- | --- |
| Enable, open or activate a video | `declaration.py` declares Video Player and `playback/formats.py` owns recognized types. The legacy mobile Media disable preference migrates to Video. |
| Desktop surface or controls | `decoders/desktop/backend.py`, `playback/desktop/player.py`, `playback/desktop/chrome.py`, `playback/desktop/panels.py`, `playback/desktop/presentation.py`; track menus and sidecars in `playback/desktop/tracks.py`, chapters in `playback/desktop/chapters.py` |
| Mobile playback or controls | `playback/mobile/player.py`, `playback/mobile/airplay.py`, `playback/mobile/controls.py`, `playback/mobile/ios.py`, `playback/mobile/android.py`; native `PlaybackControls`, `PausePresentation` and iOS `DuoDeck.m` |
| Android video view hierarchy and native events | In Android `VideoPlayer.java`, the view setup builds the overlay and controls, `applyControlInsets()` fits the controls to the safe area, `show()` attaches VLC to the mounted view, and `onPlayerEvent()` handles VLC events. |
| iOS video view hierarchy and layout | The `VideoChrome` category in `mobile/ios/VideoPlayer.m` builds the inline surface and controls, resolves the fold and safe-area geometry, and sizes the inline picture and control deck. |
| Provider admission, read-ahead or errors | `playback/content.py`, `playback/transport.py`, `playback/buffering.py` |
| Chapters and folder queue | `tracks/chapters.py` reads Matroska ChapterAtoms and MP4 chpl data. The desktop and native timelines use the existing seek paths for chapter jumps. `playback/session.py` orders the queue. |
| Resume or privacy | [Playback tool ownership](#playback-tool-ownership) and [storage policy](video-player.md) |

## Desktop playback

macOS prefers libmpv for color output. Windows/Linux use VLC. The VLC runtime
owner verifies the pinned archives and payloads on macOS/Windows. Linux uses
distribution LibVLC 3. `decoders/desktop/vlc/surface.py` paints bounded SDR memory frames with
aspect, padding and rotation correction. Captions can require software decoding
when VLC cannot blend on an opaque hardware surface. Font changes replace the
instance at its held position. `decoders/desktop/vlc/backend.py` keeps the
`VLCPlayer` state machine; its sibling modules own frame callbacks (`frames.py`),
tracks and chapters (`tracks.py`), audio switching (`audio_switching.py`),
unequal stream ends (`stream_tails.py`) and instance settings (`instance.py`).

Header, picture and footer have separate allocations. Settings sit beside
a wide picture and below a narrow one. Short windows use a compact category
selector. Fullscreen restores its original document slot on exit. Decoder
and provider leases remain active through control reparenting and close in
ownership order. External receiver admission rechecks source permission.

## macOS HDR and tone mapping

`decoders/desktop/mpv/binding.py` serializes libmpv commands and `decoders/desktop/mpv/surface.py` uses a
16-bit float Cocoa framebuffer. The renderer maps to BT.709/PQ at
203 × screen EDR headroom with BT.2390 and converts to extended sRGB in
`decoders/desktop/mpv/extended_srgb.glsl`. SDR caps at 203 nits. Reevaluate headroom on display
changes and explicitly repaint paused output. Free the render context while
its GL context is current, then stop the worker. Renderer handoff carries
position, Pause and fullscreen with a fresh provider lease.

`services/mpv_runtime.py` verifies the checksum-pinned IINA 1.5.0 universal
runtime and dependency hashes. Packaged Mach-O dependencies load before libmpv.
The source notice inventory records IINA dependencies and GPL references.
[IINA build recipes](https://github.com/iina/deps-buildscripts) ·
[mpv 0.41 rendering API](https://github.com/mpv-player/mpv/blob/v0.41.0/include/mpv/render.h)

Run `test_video_colour.py` for options and runtime receipts. The extended
`test_video_colour_native.py` needs Cocoa and `LOGISTICS_TEST_MPV_LIBRARY`
set to the verified runtime. It checks real PQ/HLG frames, paused repaint,
rendering transitions, captions and clocks. Forced headroom on SDR covers
the float pipeline. Physical luminance, Dolby Vision and HDR10+ require
separate evidence. Windows/Linux HDR is unavailable.

## Mobile playback and display

Mobile mounts the native controller only while the route and authorization
remain current. A replaced or concealed view rejects delayed presentation.
Fullscreen, fold changes and compact menus retain the active session and
clear the actual system reservations. iOS applies rates after Pause
acknowledgement and seeks to the held position before resuming. Mobile
preference writes serialize. See [iOS HDR pause and resume](hdr-play-pause.md)
and [PiP and captions](video-player.md#mobile-pip-controls-and-captions).

On iOS, a bounded read of a local AVI header checks for a video stream with
XVID in both its stream handler and compression fields. Those inputs prefer
VLC's FFmpeg AVI demuxer with the native AVI demuxer as fallback. This avoids
startup picture breakup reproduced when VLC's native AVI packetization
selected VideoToolbox for an older packed Xvid stream. The alternative
demuxer selected avcodec and retained the sample-buffer display and MP3
audio decoder in the simulator. Cloud opens skip the additional header read.

### VLC Cast discovery

Opening the VLC receiver picker starts a scan. After dismissal, local playback
keeps the scan and its results for up to ten seconds so reopening can show
receivers found while the picker was closed. Reopening after the deadline
starts a fresh scan. Closing the video or revoking access retires the scan
immediately and discards its results. An established Cast route retains the
scan until playback returns to the device so Android can still detect a receiver
disconnect. iOS shows the current results each time its picker opens.

`test_video_cast_discovery.py` supplies generated receiver events and a virtual
deadline to both native discovery owners. On an owned test device, open and
dismiss the picker and check the `VideoCastDiscovery` start and stop logs. Reopen
before and after the ten-second deadline to check reuse and a fresh scan.

Only one player across all live scenes may own an external output.
`casting/mobile/admission.py:CastAdmission` serializes claims per output
(`casting/mobile/contract.py` names the outputs and actions) and fences late native
callbacks from a retired player. The mobile scene manager
(`Python/mobile/platform/ios/window_scenes.py`) creates one admission per process, and each
player reads it from `app.scene_manager`. See `test_video_player.py` and
`test_external_scene_activation.py`.

### Inline subtitle clearance

The inline controllers compare the painted bounds of a supported text cue with
the laid-out control deck in window coordinates. A cue moves up just far enough
to clear an intersection and returns after the deck fades. A separate deck
leaves the cue at its original position. Video sizing, text styling, and the
decoder clock continue through the same rendering path.

iOS uses the transparent subpicture view of the pinned sample-buffer renderer.
Android uses the separate LibVLC subtitle surface when its pixels can be read.
A visible, intersecting deck and an eligible text track activate clearance.
iOS refreshes after subpicture redraws and relevant geometry or track changes.
Android uses a 50 ms polling interval on a usable surface during active
playback, with finite sampling windows after renderer changes or a paused seek. After
Pause settles, the last measured placement stays in effect until a refresh.
A sidecar whose codec is missing from Android's track metadata can qualify when
an explicit SRT attachment identifies one new track.
A renderer that blends captions into the video, a secure Android window,
unidentified tracks, positioned ASS, and bitmap tracks retain native placement.
If the full cue will not fit above the deck inside the picture, it retains
native placement there too. PiP and external playback use their own geometry.

Use `video_chrome_tools --inline-subtitles --orientation landscape` to check
an embedded multiline cue through playback, Pause, automatic hide and synthetic
external drawable handoff. Use
`--inline-subtitles --fold` in portrait with the Duo SDK to verify separate panes.
For scan counters, use `video_probe_tools --inline-subtitles AUTHORED_FIXTURES`
with a Manager-built simulator app or Debug APK and a folder containing
`positioned.ass` and `bitmap.sup`. The probe uses generated embedded and sidecar
SRT to exercise cue changes before measuring settled work. Android uses the
same VP8 and stereo AAC inputs as the idle playback probe and checks the painted
subtitle bounds independently of the production PixelCopy request counter.
Add `--inline-pre-seek` on Android to exercise fade, nonintersecting geometry,
track disable, and output retirement on the same paused-cue fixture.

### Dedicated iOS display output

`mobile.system.external_display` and the VLC controller reparent the live picture
and subtitles into the external scene using its bounds and display aspect.
Controls and audio remain with the device. Explicit Cast takes over and active
PiP delays the handoff. Revocation hides the picture, mutes/pauses and returns
it inline before asking for explicit playback. Ordinary output can continue
on a replacement route. Protected and Bluetooth route loss still pause.

Use `video_chrome_tools --external-display` for a synthetic viewport. On a
physical TV, capture `LOGISTICS_EXTERNAL_DISPLAY` with
`LOGISTICS_DISPLAY_DIAGNOSTICS=1`. Compare reported scene, mode and video
bounds to the visible picture in two aspect ratios. Exercise pause/seek,
rotation, captions, audio, connection before/during playback, exit and
revocation. Save logs under ignored test results.

### Native AirPlay video

The iOS-only `native_video_airplay` preference defaults off. Ordinary local
MP4, MOV, M4V and MKV files with a guarded path and an external-playback grant
have one native **AirPlay** picker in the VLC controller. The selected AirPlay
audio route starts preparation. The controller confirms external video with
AVPlayer and keeps the same deck and timeline. Each explicit cast creates its
own AVPlayer and source. Closing or abandoning the handoff retires the player
and releases any HLS server. A retry waits for closing requests to drain before
opening a fresh server. iOS owns the audio selection through its route picker
and Control Center, and owns automatic route suggestions through its
Automatically AirPlay preference.

Device lock preserves an established, authorized ordinary AirPlay session.
`hasEstablishedAirPlay` requires a retained player that has reached external
playback; `allowsAirPlay` still checks the current source grant and session
restriction. New handoffs and local playback remain denied while protected data
is unavailable. File protection is unchanged: an inaccessible source still fails
its access/read checks. Closing, revocation and session protection detach as before.

AVKit receiver controls can pause AVPlayer directly. Timeline polling accepts
that state during seeks, and seek completion rechecks the player before
restarting. The watchdog also honors interruptions, deliberate Pause, and EOF.
The `[VideoAirPlay]` trace records system rate and waiting reasons, item and
route state, clock progress, scene and protected-data notifications, and
interruption and error codes. HLS snapshots add counts and ages for requests,
completed responses, and fragment reads. These snapshots contain no filenames,
titles, stream URLs, or receiver identifiers.

Playback starts the receiver handoff while a saved-position seek is pending.
Output stays muted until the seek completes. Loading keeps the known-duration
timeline usable. Start has a 45-second deadline that requires forward media
time on the active route, and seeks have a separate 20-second deadline.
Established playback allows 15 seconds without progress and gives a transient
route break three seconds. When the app is active and a usable route remains,
it can replace the item once at the last confirmed position. After a
suspension it gives AVKit time to report progress before declaring a stall.
An item failure reported during lock is held until the app can retry. A later
end notification from that failed item cannot clear the resume point or turn
the failure into normal completion.
A failed recovery retires the player and leaves the confirmed position for an
explicit retry or local playback. If a paused receiver has already ended
external playback, an explicit Play retires the stale player and waits up to
eight seconds for its source and route before creating a new player at the
confirmed position. Returning from AirPlay flushes queued VLC audio at the held
position and preserves the user's mute setting.

The audio stream follows each handoff by its 1-based source audio number. HLS
renditions start with `#N · `, which matches VLC's audio track order and survives
filtering of unsupported codecs. Other AVKit assets use their audio option
position. `beginAirPlay` records the VLC selection, and the first group load
selects and saves the matching AirPlay key. A recovery reload keeps the saved
TV-side choice. `detachAirPlay` selects the TV's stream in VLC by position.
Both menus use one label layout: `features.video.tracks.audio.audio_label` for HLS
names and `LGVideoAudioLabel` on device. Both strip VLC's ` - [Language]`
suffix. The playlist keeps `DEFAULT=YES`; the menu labels omit a Default suffix.

The AirPlay AVPlayer sets `usesExternalPlaybackWhileExternalScreenIsActive`.
With it, Screen Mirroring switches to the movie and returns to mirroring when
the item is released. `IOSVideo.system_airplay` reports that state. The
external-display refresh then yields its window and detaches the VLC drawable
without revoking it, so the dedicated display resumes after AirPlay ends.

`_open_video` hands an AirPlay claim in `PREPARE` or `ACTIVE` to the next video.
It waits for full retirement and calls `IOSVideo.play_on_tv(wait=True)`.
`playOnSelectedTVWaiting:` waits up to eight seconds for the AirPlay route to
reappear. That wait never starts local sound; a video without AirPlay support
uses ordinary `startByUser`. While a mirrored display is
connected, an ordinary open uses `wait=False` and starts on the TV only when
the AirPlay route is present. VLC Cast still blocks replacement. Session-only
video has no AirPlay item and no dedicated-display output on any of these paths.

`video_chrome_tools --airplay-controls` checks the production controller with
real VLC audio state and simulated AVPlayer loading, interrupted and stale seek
completions, phone/receiver Pause, a ready item with a stationary playhead,
route loss, and explicit retry. It injects device-lock
availability and background notifications to check continued AirPlay, pause/resume,
denied new handoffs, source revocation, route loss and session protection.
It also injects the locked-device failure followed by an end notification and
checks the single retry at the confirmed position on wake.
Receiver Pause is checked during pending seeks, before polling and after repeated
background transitions. It also measures the system
route picker's alignment beside Forward and verifies HDR metadata with the
pinned iOS remuxer. This disposable simulator check does not establish physical
receiver compatibility.
It also exports real native MP4/MKV fragments, serves the production HLS
playlists over loopback and checks AVKit's legible options, selection, Off,
and emitted caption text after seeking across a subtitle boundary. Each native
media fragment is also decoded independently. The fixture includes MP4 timed text
and MKV SubRip/ASS, including style removal. Its simulator and scratch files are removed
after recording the result.

An iPad simulator smoke test verified local H.264/AAC and HEVC/AAC playback
from a saved seek position, pause and teardown, with external playback enabled.
On physical Apple TV, test H.264/AAC and HEVC/AAC separately. Confirm the
receiver shows the movie with Screen Mirroring disconnected, exercise Siri
Remote Play/Pause and seeking, and check the output refresh rate with a 24 fps
fixture and Match Frame Rate enabled. Check saved position when switching back
to VLC and verify TV output stops when the app enters session-only protection.
Also confirm that **Next video** continues on the TV with the same audio stream,
and that a video opened during Screen Mirroring plays on the TV and returns to
mirroring when closed. Opening a session-only video while mirroring must keep
the TV black.
Local playback and SDK compilation cannot establish receiver compatibility.

#### Process ownership across iOS windows

The scene manager owns one cast admission for its interactive workspaces.
Each claim identifies the live player and one attempt. AirPlay reserves before
route selection or preparation, promotes once AVKit is ready on the receiver,
and holds through pause and reconnect. VLC reserves before discovery and waits
for the asynchronous libVLC stop before clearing its renderer. The dedicated
external drawable stays bound to the owning player across a sibling focus
change. Retirement waits for native output, dismissal and AirPlay stream cleanup.

The native AirPlay picker is hidden and excluded from touch and accessibility
navigation in a blocked window. A disabled AirPlay control carries the reason.
The admission checks also run when starting preparation and binding native
output. While another player owns the cast, local playback pauses and newly
opened videos wait for Play. Local playback during the cast uses a VLC input
without audio. The user can restore sound after release.
Host tests cover races and teardown using stub receivers. Use the
[two-window hardware matrix](hardware-acceptance.md#two-window-video-casting)
to verify UIKit route presentation, VoiceOver and receiver behavior.

#### MKV and MP4 stream copy

The host validation driver exercises H.264/AAC and HEVC/AAC MKVs with 24 fps
video, B-frames and closed GOPs. It stream-copies both tracks into fragmented
MP4 HLS and checks that the compressed stream hashes match. It decodes each
fragment with only its initialization segment and verifies decode timestamp
continuity. A separate input-seek check starts near 12.5 seconds and compares
the resulting video packets with the third HLS fragment. The host stream-copy
driver rejects Opus because it exercises the copy path only.

Use a fresh run identifier for `RUN_ID`.

```sh
PYTHONPATH=Python:. mobile_build/.venv/bin/python -m mobile_build.validation.video.airplay_remux --output tmp/evidence/RUN_ID/mkv-remux.json
```

The driver uses host FFmpeg and ffprobe with synthetic media. Only the JSON
report survives the build manager's scratch lease.

On iOS, the same preference enables indexed local MKV and MP4/MOV with H.264 or HEVC
and separate AAC, AC-3 or E-AC-3 audio renditions. Mono, stereo or 5.1 Opus
tracks convert to AAC-LC. A master playlist exposes audio renditions and
plain-text WebVTT derived from embedded SubRip, WebVTT, ASS/SSA or MP4 timed text and ordinary local
SRT or WebVTT sidecars. Audio and subtitle menus select the AVPlayer media
options while on TV and read the current selection when reopened, including
changes initiated by the receiver. The master declares the output codecs,
video dimensions, frame rate and HDR range, and retains language, forced subtitle,
SDH and audio-description roles for native receiver menus. Commentary remains
manually selectable. A bounded stream-info probe resolves cadence and color
from the bitstream when the container omits them. HDR variants include both VIDEO-RANGE and
FRAME-RATE; Apple rejects an incomplete or incorrect HDR declaration.
Host tests cover these declarations and bounded HTTP requests; actual Apple TV
menu presentation and selection need receiver acceptance.
The subtitle codec is declared as `wvtt`; each VOD subtitle playlist covers the
whole video, including empty segments. The timestamp map includes the remuxer's
video presentation offset. ASS overrides/drawings and MP4 timed-text style boxes
are removed; text and line breaks remain. PGS and other bitmap tracks are omitted.
MOV sample indexes use decode timestamps, so the adapter resolves presentation
timestamps at selected keyframe boundaries before creating HLS segments. Opening
and per-fragment I/O remain bounded. MP4 retains its sample decode times and
durations rather than reconstructing them from average frame cadence; audio and
subtitle clocks include the same offset used to avoid negative initial DTS.
Unsupported MP4/MOV profiles fall back to
AVFoundation's file playback after rechecking access; that path exposes native
embedded tracks without sidecars. MKV still requires the remux profile.
Each fragment starts a fresh
decoder and encoder, using audio preroll and a shared AAC sample grid so
fragments can be generated out of order. The HEVC bitstream and color signaling
stay with the video. `MKVRemux.m` uses FFmpeg 9.0 headers
against the symbols in pinned VLCKit. It reads Matroska cues, validates the
random-access sample at each requested boundary, and stream-copies that range
into fragmented MP4. It bounds input I/O, fragment size and request time and
rejects unsupported streams and codec configuration changes. The HLS server
binds the Wi-Fi interface for receiver access and serves only the current
unpredictable capability URL. It keeps fragments in memory and rechecks
the source revision and external playback policy during each response.
Up to four responses hold request slots. A seek that overlaps older responses
waits up to ten seconds for a slot, rechecking access while it waits. Host
regressions cover uncached forward/backward video and audio requests, revocation
during that wait and the busy deadline; they do not establish physical receiver
behavior. Native fixtures also cover rapid forward skips, direction changes and
end-of-file clamping while the receiver loads or has a pending seek.
Failure diagnostics record fragment indices and track IDs or native error
domains/codes, without logging source filenames or capability URLs.
Closing the player stops the server and releases its file descriptor.
In `playback/mobile/airplay.py`, remux preparation recovers its worker result into a
provisional cleanup scope. Only an authorized, revision-checked native handoff moves
that stream into the player's retained `mkv_stream`. Rejected or cancelled
preparation drains provisional cleanup; detach drains retained-stream cleanup.
Retirement waits for native disposal, discovery and tracked control commands
before releasing streams, then finishes progress writes before closing content
and releasing protection. Host lifecycle tests cover cancellation during remux
and close, failed handoff/retry, and authorization checks on file fallback.
Selecting the phone in the same picker returns to
VLC within the same presentation. At open HEVC GOP boundaries, a fragment can
hold its final frame briefly across the gap left by dropping leading pictures
that depend on both sides of the boundary. For gaps longer than four frames,
the remuxer checks that the next CRA is followed by the expected number of
leading pictures. The native HLS fixture exercises a stream with eight.

Physical acceptance includes Dolby audio selection, HDR color and timing,
Apple TV retrieval of the playlist and segments, forward and backward remote
seeks, handoff to VLC and revocation during streaming. Test the fallback
when the receiver cannot access the phone over Wi-Fi. TrueHD/Atmos uses a
supported alternate track if available. Dolby Digital Plus Atmos and receiver
output have separate hardware acceptance.

## Cloud range playback

`playback/content.py` retains provider content and `playback/transport.py` serves bounded
loopback byte ranges with revision and credential checks. LocalCrypt, remote
and crypt sources supply decoded file bytes. Remote reads use bounded
read-ahead and retry from the held position. A failed range should expose
retry/close while preserving intent. `playback/buffering.py` owns thresholds. During
starvation, present a wait state, hold the clock, and resume only if the latest
intent allows it. Test slow headers, delayed body and recovery with
`test_video_stream_latency.py` and the native `video_stall_probe.py`.

The loopback and AirPlay HLS listeners share a blocking socket wait. Closing
either owner stops admission, wakes the listener, and interrupts client I/O.
Close waits for handlers and read-ahead workers to finish before provider or
remux resources are released. `test_video_http_listener.py` exercises both
listeners over loopback with generated bytes and a synthetic AirPlay remuxer.

Initial inline playback has a 20-second startup deadline while Play is
requested. Output can start before a duration is available. A provider read
failure takes precedence over a decoder error. VLC can report end of media
without decoding any tracks, so the desktop adapter classifies that as a
failed open. Desktop VLC can also report an AVI video track that yielded no
frames while its audio decoded. Generic decoder results can leave the exact
container, codec or corruption cause unknown. The focused desktop regressions
in `test_video_open.py` exercise the window, transport and decoder together.

## Playback tool ownership

`playback/session.py` validates times and preferences. `playback/progress.py` (`VideoProgress`)
adapts position and per-title settings to the shared document checkpoint. The
host keeps the file and key edges in `services/documents/`: `video_settings.py`
persists playback defaults, `video_migration.py` reads legacy state and
`video_state.py` binds encryption and credential lifetimes (desktop keys come
from `services/connection_credentials.py`, mobile keys from
`services/protected_vault.py`). These stay outside the feature because the
document-storage rules forbid their raw app-state I/O inside a document
package.
LocalCrypt writes through the encrypted provider. Session-only state uses the
credential ZIP password. Remote durable state requires its authenticated scope.
Identity and revision distinguish a moved movie from a replaced one.
Completion resets position; readable settings remain. See the
[storage and privacy contract](video-player.md#storage-and-privacy-contract).

The mobile decoder watchdog runs during playback or a pending native operation.
The timeline refreshes while its controls are visible and when they return.
The Python owner checks access separately and publishes changed remote cache
ranges while the strip is visible. Confirmed playback observations are
checkpointed within the existing five-second window and flushed on Pause,
End, background or close when access permits. A paused seek can briefly
monitor decoder output for confirmation. If the decoder has not confirmed the
position, the requested position remains available for the next Play.

## Verify playback changes

```sh
python3 dev.py test desktop 'test_video*.py'
python3 dev.py test mobile test_video_player.py
```

The desktop fixtures under `Python/features/video/tests/desktop/fixtures/video/` cover
MP4/MKV × AVC/HEVC × AAC/Opus with decoded picture/audio, pause, seek and
captions. Custom encoder tests use FFmpeg. The mobile host covers credentials,
mount/retirement, settings and native-source staging. Compile native adapters
with `mobile_build.validation.video.adapter_compile` for `android` or `ios` in the
project environment.

Run the generated chaptered and chapterless clips through the normal mobile open path on owned disposable devices. Replace
`RUN_ID` with a fresh run identifier.

```sh
python -m mobile_build.validation.probe_runner ios --probe video-chapters --output tmp/evidence/RUN_ID/ios-chapters
python -m mobile_build.validation.probe_runner android --probe video-chapters --output tmp/evidence/RUN_ID/android-chapters
```

Both probes check marker positions, accessible chapter labels, skips while paused and playing, and clearing markers when the stream changes.
Native AirPlay exposes source VLC chapters in the iOS player and tries the current AVAsset's timed metadata when VLC has no rows. Chapter skips use the active AVPlayer's seek and its completion handling. MKV and compatible MP4 served through the HLS remux use the source timeline on the phone. The sender's public AirPlay APIs have no contract for installing custom chapter markers or skip buttons on a receiver. Apple's navigation marker groups and custom transport menus belong to a tvOS app's player. Direct file metadata may be presented by a receiver. [AVAsset chapters](https://developer.apple.com/documentation/avfoundation/avasset/loadchaptermetadatagroups%28bestmatchingpreferredlanguages%3Acompletionhandler%3A%29?language=objc) · [AVPlayer seek](https://developer.apple.com/documentation/avfoundation/avplayer/seek%28to%3Atolerancebefore%3Atoleranceafter%3Acompletionhandler%3A%29?language=objc) · [tvOS navigation markers](https://developer.apple.com/documentation/avkit/presenting-navigation-markers)

Use `video_probe_tools` with a current video-enabled package for native
fullscreen, rotation and remote/crypt matrices. Its synthetic HTTPS/WebDAV
fixture retains TLS and disposable trust. `video_chrome_tools` checks iOS menus,
fade and geometry. `video_fold_probe.py` checks retained playback and hinge
exclusion. `video.remote_resume` checks a delayed MKV range at a saved
seek. `video_privacy_tools` checks app switching, concealment, callback
retirement and paused resume. For ordinary local iOS playback,
`video_chrome_tools --background-audio` compares a foreground pause with three
paused switches to Settings and back. Each explicit resume must advance the
clock and deliver fresh pictures and audio beyond the first second.
`video.android_audio_tail --background-resume` checks the same transition on
Android. When Android destroys VLC's inline surface in the background, the
next explicit Play reopens the decoder at the held position and binds the
surface again. Retained surfaces resume their existing input.
`video.android_audio_tail --captions --startup-control` checks ordinary
startup before testing caption restoration and Replay. `--stereo-aac` changes
only the audio tracks and `--avc-aac` changes both encodings while keeping the
stream endpoints. `--vp8-aac` supplies a second software-decodable fixture.
`video.android_audio_tail --wake-lease --avc-aac` and
`video_chrome_tools --audio-tail` also check the native video wake request.
They sample true picture output, a controlled buffering state, committed
audio-only playback, seek and Replay, Pause, the background handler, and Close.
The failed-restoration checks invoke the native failure handler before a
picture can confirm the seek. The iOS check takes a second shared lease, and
Android uses the decor view flag that transfer leases use.
Record real codec and clock observations and the
exact payload. Use [hardware acceptance](hardware-acceptance.md) for physical
touch, audible sync, route changes, Split View and receivers.

Run `video_probe_tools --idle-counters` with a managed `--apk` or `--ios-app`
and a fresh `--output` directory on an owned disposable test device. The Android
probe uses VP8 with two stereo AAC tracks in Matroska and host graphics on the
ARM64 emulator. The iOS probe uses AVC with two AAC tracks in MP4. The generated
clips exercise Pause, End, Replay, seek and checkpoint reopening. The recorded
deltas cover native watchdog and timeline callbacks,
cache updates and checkpoint dispatches. Cache invalidation uses a controlled
snapshot, while the separate cloud probe exercises the real range service.

## Further reading

- [Video storage and playback contracts](video-player.md)
- [iOS HDR pause and resume](hdr-play-pause.md)
- [Hardware acceptance](hardware-acceptance.md)
- [MKA chapter renaming (Media Tools)](media-tools.md)
- [Desktop controls](../user/user.md)
- [Mobile controls](../user_mobile/user_mobile.md)
