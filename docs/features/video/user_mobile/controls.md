# Mobile playback tools

Tap to reveal controls. Double-tap the left or right side to skip ten seconds, or the center to play/pause. **Lock controls** guards against accidental input. Use **Unlock controls** or Escape to unlock. Undo seek is desktop-only.

Timeline ticks mark embedded chapter starts. Open **Chapters** to jump to a named position or use **Previous chapter** and **Next chapter**. Within the first second of a chapter, **Previous chapter** jumps to the preceding chapter if there is one. After that it restarts the current chapter. **Next chapter** is unavailable in the final chapter. Jumps keep the current Play/Pause state.

On iPhone and iPad, the outer skip icons beside Play go to the previous or next video in the current folder's natural filename order. They appear when the folder contains an adjacent video. Open **Playback** for **Start over**, speed and autoplay. Android keeps **Go to time** and **Current folder** under **More playback options → Playback…**. **Show in folder** closes playback and selects the source. Reopening resumes at the saved position. See the [shared control guide](../user/controls.md).

Keyboard shortcuts include Space, Left/Right, M, F, G, P/N and Escape. **Subtitles and audio** browses the current provider for SRT, VTT, ASS and SSA up to 8 MiB. Set preferred languages, subtitle size and delay, or audio sync offset. Positive delay means later. Android font/language changes can briefly rebuffer. **Cache ≈** maps remote cached bytes to time approximately.

On iPhone or iPad, open **Subtitles → Subtitle brightness…** during playback, or find it in **Playback → Subtitles and audio…**. Choose **Dim**, **Default**, or **Bright**. The current cue updates in place. The choice is saved with the video. Bright uses extra brightness when the display has headroom. These controls are available when the player renders subtitles in a separate layer. Android and external playback use their native subtitle appearance.

On iOS 17.4 or later, **Playback → Video options… → Subtitle PiP (reopen video)** controls whether Picture in Picture includes subtitles. Reopen the video after changing the setting. Subtitle PiP uses the saved caption brightness and gives Bright extra headroom for HDR sources. See the [iOS pause presentation and physical checks](../development/hdr-play-pause.md).

## Watching on a TV with Android

Open **More playback options → Video output** and choose a connected display or a Cast receiver. A connected display shows the picture and subtitles while the phone or tablet keeps the controls. Choose **This device** to bring playback back. PiP uses the device's local video output.

## Watching on a TV with iPhone or iPad

1. Enable **Settings → Features → Video Player → Native AirPlay video** and open a local MP4, MOV, M4V or compatible MKV.
2. Tap **AirPlay** beside **Forward 10 seconds** and select the TV. Use the phone or tablet's normal timeline, play/pause and skip controls.
3. Select **iPhone** in the route picker to continue on device, including after a connection or seek failure.

One Logistics window at a time can choose a receiver or cast. In another
window, AirPlay and VLC Cast are disabled while the first window owns the
output. Playback in the other window pauses when the cast is reserved. Press
**Play** to watch that video locally with sound muted. When the cast ends,
use **Playback → Mute / unmute** to restore local
sound, or press **Play** from pause. Use **Playback → Stop Casting** in the
owning player before casting a different video.

**Next video**, **Previous video** and autoplay keep AirPlay: the next compatible
video starts on the same TV. If the TV is no longer selected after a few seconds,
press **Play** to continue on the device. A video that cannot use AirPlay opens on
the device as usual. During VLC Cast, stop casting before changing videos.

With Screen Mirroring already on, opening a compatible video starts it on the TV
through AirPlay without stopping mirroring first. Leaving the video returns the TV
to mirroring. Session-only video never plays on the TV; the mirrored screen stays
black for it.

With native AirPlay, use **Chapters** on the iPhone or iPad to jump to a named position or skip between chapters. Availability of chapters on the TV itself depends on the media and receiver.

Compatible MP4/MKV streams use H.264/HEVC and compatible AAC, AC-3, E-AC-3 or Opus audio. Opus converts to AAC. Embedded MP4 timed text and MKV SRT, WebVTT and ASS/SSA text are offered as TV subtitle tracks, together with discovered SRT/WebVTT sidecars. ASS styling and drawings are omitted; the TV controls subtitle appearance. Image subtitles such as PGS remain local-only. Session-only protection blocks AirPlay.

Once native AirPlay is playing on the TV, switching apps or locking the iPhone
keeps that session available, including pause/resume. Start a new AirPlay session
while the phone is unlocked. Playback still stops if source access is revoked or
the file becomes unreadable; session-only protection continues to block AirPlay.
If AirPlay stalls, Logistics can retry once from the last confirmed position
when the phone is active. If playback stops and the TV is still selected, press
**Play** to reconnect. Open **AirPlay** to change the output.

If the TV returns to its Home screen while the video is paused, press **Play**
on the phone. The player keeps your position while reconnecting to a still
selected TV. If it asks you to reselect the TV, use the **AirPlay** button.
To continue on the phone, choose **iPhone** in the picker if the TV is still
selected, then press **Play**.

On Apple TV, reveal the playback controls with the remote and open **Subtitles** to choose a track or **Off**, alongside the audio selector. Only compatible subtitle tracks appear. The phone's **Audio tracks** and **Subtitles** menus control the same selection and reflect TV changes when reopened. The player saves the available AirPlay audio and subtitle choices for each video. Switching between the device and the TV keeps the same audio stream when the other output offers it. Both menus name a stream the same way: its number, language, title, codec and channel layout, such as `#2 · French · Commentary · E-AC-3 · Stereo`. Opus audio is listed as AAC on the TV because it is converted for AirPlay. Subtitle selections stay separate for each output. MP4/MOV files outside the stream-copy profile use native playback, where available embedded Apple-compatible tracks remain selectable but sidecars are unavailable.

Closing the video player stops its AirPlay video, releases the playback item and closes its streaming server. If iOS keeps the TV selected as the system audio route, press **Play** when you reopen the video to start playback there. To switch the output back to the phone, choose **iPhone** in the AirPlay picker or Control Center. [Apple's explanation](https://developer.apple.com/forums/thread/810035)

iOS controls automatic AirPlay suggestions. To stop those suggestions while
keeping manual selection available, choose **Settings → General → AirPlay &
Continuity → Automatically AirPlay → Never** in the system Settings app.
See [Apple's AirPlay settings](https://support.apple.com/en-ca/102661).
Logistics does not request automatic route selection when opening the app or
session-only video, and protected video never creates a native AirPlay item.
