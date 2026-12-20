# Video storage and playback contracts

## Storage and privacy contract

Keep video and subtitles under retained provider access with bounded ranges.
LocalCrypt stays encrypted at rest, including resume state. Ordinary local
resume can use app-private storage. Read-only sources report when state is
process-only. Check source revision and credential scope during streaming.
Revocation retires the decoder and transport. See the
[shared reader-state contract](../../../development/architecture/reader-state.md).

Session-only access denies external display, Cast, PiP and desktop pop-out.
Enforce the policy in native actions and admission. Lock pauses and conceals
output. Unlock restores controls without autoplay. On iOS, ordinary retained local files
can continue their existing audio during background or device lock; foregrounding
restores the picture without issuing Play. Remote, private and session-only
sources retain their stricter policy. External playback retains its own route
and access checks. Remote
credentials stay with the provider and never appear in decoder URLs.
[Resume ownership](development.md#playback-tool-ownership)

## Per-video settings

`VideoSettingsStore` writes validated settings with progress under one lock.
Local fingerprints use size and up to three 64 KiB reads. Remote keys bind
resource/revision. Older path records can seed a checkpoint. Completion zeros
position and retains settings. Android embedded tracks use backend IDs.
iOS/desktop use ordered track indices.

## Subtitle brightness by renderer

The per-video preference defaults to `default` for older records. Changes
apply to the current cue without requesting a different track or seeking.

| Renderer or route | Caption composition and brightness |
| --- | --- |
| macOS automatic | Legacy libmpv OpenGL blends color-managed SDR subtitles after the video pass. The live `sub-color` setting changes unstyled text only. HDR source metadata (PQ or HLG) selects a reduced default gray and white at Bright. SDR keeps the original white default. The color and tone-mapping settings for the picture are independent. |
| Qt desktop fallback | Logistics draws sidecar SRT/VTT in a separate sRGB label. Dim changes the glyph color. Embedded subtitles stay with Qt. |
| Desktop VLC (macOS compatibility, Windows, Linux) | VLC blends subtitles into the decoded SDR picture before the app receives the frame. The receiver path uses VLC renderer discovery. |
| iOS inline | The sample-buffer output draws subtitles in a separate view. Logistics adjusts that view at cue redraw and preserves caption alpha. Dim uses 0.60 linear RGB gain. Bright uses 1.25 when the display supports extended range. Default uses the native view directly. OpenGL fallback blends subtitles into video and has no separate adjustment. |
| iOS connected display | The external scene reparents the drawable and uses VLC's native subtitle appearance. |
| iOS Subtitle PiP | Logistics composites captured subtitle pixels onto video in Core Image. Dim scales caption-only RGB by 0.60 in linear light. Bright uses 1.25 for PQ/HLG and unity for SDR. The default bypasses the filter. Source color tags and caption alpha are preserved. |
| iOS classic PiP and Android | Classic iOS PiP uses VLC's video layer. Android inline and PiP use VLC's subtitle surface where available, with the native compositor responsible for the video and caption colors. |
| Native AirPlay and VLC Cast | Native AirPlay uses AVPlayer with native or HLS text renditions. The TV controls appearance. VLC Cast hands output to the renderer without an app-owned caption layer. |

The Cocoa brightness test uses generated PQ and BT.709 files with light and
dark scenes, two subtitle tracks, and forced float headroom. It measures cue
changes and unchanged video samples before display tone mapping. The iOS inline
probe measures the current cue through Dim, Default and the connected-display
handoff while playback is paused. The native Subtitle PiP probe checks dark and
light backgrounds in the Core Image compositor and verifies caption delivery
and track switching. Physical HDR luminance and receiver behavior require the
corresponding hardware.

## Mobile PiP controls and captions

Android sends immutable package-local ten-second back/forward and play/pause
actions. Keep the subtitle surface attached and refresh the current seek when
reenabling a cue. Retire the receiver on disposal. iOS delegates bounded seeks
through the same lock/access policy as on-screen controls. On iOS 17.4+ the
captioned path composites VLC's video and subtitle planes at up to 30 fps,
720 pixels on the longest side and three volatile buffers. A settled pause
holds the last submitted picture and cue with the render timer off. A paused
seek waits for the native seek watcher, and caption or layout changes request
a replacement sample. Play resumes regular rendering. HDR uses tagged 10-bit
samples. Lock, access revocation, stop or close retires the timer and buffers. Earlier iOS uses
video-only VLC PiP. [Upstream Apple sample-buffer output](https://github.com/videolan/vlc/blob/master/modules/video_output/apple/VLCSampleBufferDisplay.m)

Run the module `mobile_build.validation.video.android_pip --output PATH`
for real Android action dispatch and caption pixels on an owned emulator. The
Build Manager **Test** suite **iOS Subtitle PiP checks** (`ios.video-pip`, on the
`ios` target with the **This Mac — iOS Simulators** backend) runs the seek and lock probe
and the SDR and 10-bit PQ caption probes sequentially on disposable iPad
simulators. The caption probes compare render attempts, frame captures and
Core Image composites over a two-second settled pause and check the displayed
picture, cue and HDR tags after updates. Physical display, sound and touch
remain separate.

## Desktop plugin lifetime

Keep one idle LibVLC core until process exit to avoid scanning the plugin bank
on each open. Configured players still release native resources, providers and
credentials at close.

## Audio track changes

VLC audio selection starts a decoder at the demuxer's read-ahead position.
The desktop and mobile adapters seek back to the current playback position
after selecting a different track, so VLC flushes and prerolls audio and video
together. The controls show **Switching audio…** during the transition. Choosing
a track while paused does not request playback. Nonseekable active inputs keep
the current selection and explain that switching is unavailable.

Selection acknowledgement and 100% buffering alone are not output readiness:
VLC reports buffer completion before waiting for decoders. Local playback also
requires fresh audio output statistics after the seek's buffering cycle. Cast
uses sender decoder/clock progress because receiver audio statistics are not
available; physical receiver sound still needs hardware acceptance. Native
AirPlay retains its separate AVPlayer selection and playback lifecycle.
Replacement selections, user seeks, pauses, failures and retirement invalidate
or restart the pending operation. A readiness deadline pauses playback and
reports a retryable error instead of claiming success.
On Android, the selected track's preroll owns recovery until the switch
finishes or fails. The unequal-stream fallback waits because pictures can
arrive while the audio and playback clock are still recovering from the seek.
On iOS, the timeline and saved checkpoint stay at the requested position
while a switch is pending. If VLC leaves audio deselected and picture playback
advances after preroll, Logistics pauses there and offers another track.

On iOS, local VLC playback uses its stereo mix when the built-in speaker is
the sole output. External routes use VLC's automatic mix, including Bluetooth
headphones that report two output channels. Route changes update the mix while
retaining the selected track and existing pause policy.

For physical iOS diagnostics, launch with `LOGISTICS_VIDEO_AUDIO_TRACE=1`.
The playback log samples the active track, output route, mix, audio counters,
and picture progression once per second. Compare these timestamps with
audible output on the device.

`video_chrome_tools --audio-switch` builds a two-language AAC fixture and checks
the production iOS controller on an owned disposable simulator: visible wait,
native audio output, simulated route changes, paused selection/resume, rapid replacement and stale
callbacks, nonseekable refusal, timeout and retirement. The receipt records the
selection timestamp alongside audio buffers, presented pictures and clock
samples. These counters measure native delivery. Check speaker audibility on
hardware.

## Unequal stream lengths and declared media bounds

A file's video, audio and subtitles can end at different times. A subtitle cue
must not extend the playable timeline. The bounded metadata reader in
`features.video.tracks.chapters` exposes per-track declared bounds separately from
unknown values; it never scans the whole media file to invent an endpoint.
MP4 track headers and supported edit lists use their proper timescales.
Matroska duration tags retain muxer provenance and a bounded first-block start
witness when the tag is a span. The overall cap is available only when every
A/V track has a known declared endpoint. Native track IDs and container IDs
are separate namespaces; bindings must not equate them.

VLC can reopen a continuing audio tail with video decoding disabled when its
exhausted picture track prevents seeking or clock progress. Captions resume
when a seek restores the original video input. A video-only tail keeps the
native picture and subtitle renderer; choosing an already-ended language
records the selection for playback after a backward seek without waiting for
nonexistent audio output. Playback intent and declared A/V bounds survive
these transitions.

The iOS adapter reads libVLC's actual clock for seek acknowledgment, since the
VLCKit time property can retain an optimistic target during preroll. Statistics
come from a retained native media descriptor with an initialized C struct and
a checked success result; unavailable counters never become output evidence.
Local audio-only VLC inputs use a 250 ms cache so short tails can advance
before demux reaches EOF. During VLC teardown, the controller retains the last
position if the native clock resets to zero before the Stopped notification.
`video_chrome_tools --audio-tail --resume 8500` checks the saved position
in a synthetic 10-second file, tracks audio through EOF and requires fresh
picture and audio after Replay. Run the same probe without `--resume` to cover
the 6-second entry, Pause, backward seek and natural transition.

## AirPlay unequal-stream remuxing

The stream-copy adapter retains its byte, read and deadline limits while
allowing a longer final audio tail after the final video keyframe. It extends
the last *presented* picture, which can differ from the last decoded B-frame.
The bounded final-fragment timing repair preserves every presentation
timestamp, compressed sample and sync flag; decode durations and signed
composition offsets account for the held picture. It does not replay a GOP.

A shorter audio rendition advertises its actual final sample interval,
followed by explicit HLS gaps. Split a partially populated final interval at
the declared audio endpoint: advertising absent audio as present misaligns
AVPlayer's later gap seeks. Opus conversion uses that same per-track endpoint
instead of padding the absent remainder of a video interval. Text renditions share the A/V timeline and clip
cues at its endpoint.

`video_chrome_tools --airplay-controls` exercises the production remuxer and
playlists with native AVPlayer: HEVC B-frames and EAC3, both unequal-stream
directions, natural transitions, legible tail captions, pause, backward and
near-end seeks, and actual end notifications with later subtitle cues. It
uses AVPlayer's ordinary buffering policy. Receiver hardware, physical TV
routing and speaker audibility remain separate acceptance checks.
