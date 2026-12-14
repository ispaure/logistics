# Audio playback and capture privacy

Mobile video and read-aloud share one output owner. Ordinary playback bypasses
Bluetooth approvals. In a protected process, approve the selected output under
**Settings → Privacy & Security → Protected audio outputs**, then explicitly Play.
Unknown identities fail closed. Approval is device-local and binds a hashed
port identity/profile. Route changes, interruption and loss follow the
[privacy policy](access-privacy.md).

`services/audio_output.py` owns consent state. `mobile/system/audio_output.py` owns
route generation, Play and monitor lifetime. Native probes use
`mobile/system/audio_output_native.py` and Android `AudioOutputs.java`. Video checks during
playback, speech before each utterance. iOS uses scene capture reports and
shields above modals. Android uses secure-window protection and queries anticipated
media outputs where available. Ambiguous external routes fail protected consent.

Protected Play binds to the selected output before audio activation. A video
opening also carries that selection across provider reads and presentation.
If a fresh query observes a different output, returning to the original
headset requires another Play, even when both headsets have approval.

Read-aloud owns the app's speech media session. Losing protected output
consent withdraws iOS Now Playing and the Android media session and notification,
including for an already-paused passage. Each update, including a sleep timer
tick, rechecks consent and publishes the current privacy-safe title with the
timer. For protected speech, lock screens, Apple Watch and car displays can
receive **Read aloud**, the app label or sleep timer, and transport state.
The adapters omit filenames, passage text, source author, artwork and queue
entries. The mobile VLC video surfaces keep their titles and folder queues in
the player. Protected Notes video embeds and provider Markdown video embeds
open the native player, where the same audio consent rules apply. Ordinary
iOS AirPlay uses a separate AVKit player item with a title. Entering protection
detaches that item during the audio pause callback. The Notes viewer unloads
any inline media and revokes pending inline Play gestures on the same transition.

OS rerouting may precede notification and receivers can retain buffered audio.
iOS general still screenshots and external cameras remain outside app shielding.
Desktop capture protection is best effort. Mobile owns Bluetooth consent.

On desktop, Qt reports changes to the default audio output. Losing that
output pauses video and locks a protected player, including one already
paused. A newly identifiable default also locks protected video. A change
stops read-aloud in session-only document windows, or throughout the app while
session-only credentials are loaded. Stopping also cancels pending playlist
speech. Ordinary narration continues when its output changes.

Run `python3 dev.py test mobile test_audio_output.py` for route, consent and
lifetime behavior. Actual Bluetooth and iPhone Mirroring require physical checks.
[Hardware acceptance](../../features/video/development/hardware-acceptance.md)

Protected output approval can be presented over native fullscreen video.
If iOS dismisses the controller and its prompt, Play or Settings can ask again.
The output name is a label. When Android cannot query the selected route,
admit an unambiguous enumerated output or internal-only speaker/receiver
combination. Unknown Bluetooth identities are refused under protection.
Android keeps device callbacks registered while the app is idle. Play queries
the selected route synchronously. While video or speech is playing or preparing
to submit audio, the shared owner enables one 100 ms fallback for route changes
among already connected outputs. The fallback stops when playback settles or
the app retires. A protected video opening is monitored across provider reads
so a detected route change can invalidate its Play gesture before playback starts.

`audio_hardware_probe.py` opens native read-aloud Settings and logs transitions.
`video_hardware_probe.py` covers ordinary and protected audio plus a missing
Wi-Fi waiver. Rebuild both native adapters and Python for those probes.
`mobile_build.validation.video_native` exercises native compilation.
`mobile_build.validation.video_probe_tools --audio-route-counters` measures
scheduled route queries in a disposable Android emulator. Supply a local test
APK from Build Manager and an output directory. The probe generates its own clip
and passage.

## Disposable read-aloud playback acceptance

With the [pinned mobile wheels](../build-release/mobile-device-deployment.md)
available, run from root:

Use a fresh run identifier for `RUN_ID`.

```sh
mobile_build/.venv/bin/python -m mobile_build.validation.document_storage_tools ios \
  --probe speech-playback --output tmp/evidence/RUN_ID/speech-playback
```

Expect voice fallback and native start, word-progress and completion on the
owned simulator. Use a physical probe for acoustic playback.
