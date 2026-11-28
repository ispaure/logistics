# Mobile Video Player

Enable **Video Player**, then open a video from Local, unlocked LocalCrypt or Cloud. MP4, MKV, AVI, MOV, M4V, WebM, MPEG, TS/M2TS, WMV and OGV are accepted containers. Playback depends on the codecs in the file. Videos open directly and can be reopened from Recent. When access and audio allow, opening starts playback.

Tap for controls. Use Play/Pause, ten-second skips and the timeline. **Chapters** jumps to an embedded chapter without resuming a paused video. **Audio tracks** and **Subtitles** choose embedded tracks or matching sidecars. Use matching stems, such as `Movie.mkv`, `Movie.srt` and `Movie.en.srt`. Up to 32 sidecars of 8 MiB each are supported. See [playback tools](controls.md) for exact time, speed, sizing and touch controls.

When the player reports **Duration unknown**, the file can still play and show elapsed time. If the player cannot open the container or decode its tracks, close the video and try another copy or a version encoded with supported codecs.

Use **Fullscreen** or **Exit fullscreen** to switch layouts. With a supported horizontal fold and enough space, the picture sits above the hinge and controls sit below it. Android can also place them side by side across a vertical fold. Tap **Fill view** to crop or **Fit view** to restore the whole picture.

During supported inline playback, a text subtitle lifts above the controls when they cover it and returns to its original position after the fade. Positioned ASS and bitmap subtitles keep their authored placement.

**More playback options → Picture in picture** or **Video output** on Android is available for ordinary Local and saved-credential LocalCrypt when policy allows. Use [Native AirPlay video](controls.md#watching-on-a-tv-with-iphone-or-ipad) for compatible local files on iPhone or iPad. Session-only credentials block external playback and can conceal even ordinary video. Unlock with the credential password or an authorized trusted Wi-Fi resume, then press Play.

On iPhone and iPad, an ordinary local video keeps its audio playing when you switch apps or lock the device. Returning restores the picture; a video you paused stays paused. Private, remote and session-only sources retain their stricter background and lock rules. Android inline playback pauses in the background. Audio interruptions and loss of an audio output pause playback; press Play to resume. Visible video playback keeps the display awake, including while buffering. If the player switches to an audio-only tail, the display can sleep again. Seek back or replay to keep the display awake when the picture returns. Pausing or closing also releases the player's request.

Cloud startup and seeking may buffer or fail. Press Play to retry from the held position. Reopen a changed file or make a Local/LocalCrypt copy for persistent problems. Remote cache is limited to 128 MiB in memory per movie. Cloud resume is encrypted and there is no plaintext movie cache.

Emulator and simulator playback checks passed for the covered codec combinations and LocalCrypt. Physical casting, PiP, audio/video quality, fold behavior and lock timing remain under validation. See [implementation and acceptance](../development/development.md).
