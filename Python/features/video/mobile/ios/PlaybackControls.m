// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

#import <math.h>
// Feature-owned controls layered over the decoder/lifecycle controller.
@interface LGVideoCachedRanges : UIView
@property(nonatomic, strong) NSArray *ranges;
@end
@implementation LGVideoCachedRanges
- (void)drawRect:(CGRect)rect {
    CGFloat width = MAX(0, self.bounds.size.width);
    [[UIColor colorWithWhite:.48 alpha:.80] setFill];
    UIRectFill(CGRectMake(0, 0, width, self.bounds.size.height));
    [UIColor.systemGreenColor setFill];
    for (NSArray *range in self.ranges) {
        if (![range isKindOfClass:NSArray.class] || range.count != 2) continue;
        if (![range[0] respondsToSelector:@selector(doubleValue)] || ![range[1] respondsToSelector:@selector(doubleValue)]) continue;
        CGFloat rawStart = [range[0] doubleValue], rawStop = [range[1] doubleValue];
        if (!isfinite(rawStart) || !isfinite(rawStop) || rawStop < rawStart) continue;
        CGFloat start = MAX(0, MIN(1, rawStart));
        CGFloat stop = MAX(start, MIN(1, rawStop));
        UIRectFill(CGRectMake(start * width, 0, MAX(0, (stop-start) * width), self.bounds.size.height));
    }
}
@end

@interface LGVideoController (AirPlayPlaybackOptions)
- (float)requestedPlaybackRate;
- (void)applyAirPlayPlaybackOptions;
- (void)playAirPlayAtRequestedRate;
@end

@implementation LGVideoController (AirPlayPlaybackOptions)
- (float)requestedPlaybackRate {
    float rate = [[self playbackOptions][@"rate"] floatValue];
    return isfinite(rate) && rate >= .5f && rate <= 2.f ? rate : 1.f;
}
- (void)applyAirPlayPlaybackOptions {
    AVPlayer *player = self.airPlayPlayer;
    if (!player || self.retired) return;
    float rate = [self requestedPlaybackRate];
    if (rate < 1.f && player.currentItem.status == AVPlayerItemStatusReadyToPlay &&
        !player.currentItem.canPlaySlowForward) rate = 1.f;
    if (@available(iOS 16.0, *)) player.defaultRate = rate;
    player.currentItem.audioTimePitchAlgorithm = AVAudioTimePitchAlgorithmTimeDomain;
    UIButtonConfiguration *speed = self.portraitSpeedButton.configuration;
    speed.title = [NSString stringWithFormat:@"%g×", rate];
    self.portraitSpeedButton.configuration = speed;
    // Route transitions and a pending seek suppress output independently of the user's
    // mute preference, which also survives the handoff back to VLC.
    player.muted = !player.externalPlaybackActive || self.airPlaySeekTarget >= 0 || self.resumeMuted;
    // A settings refresh must not undo a pause from the TV before the next
    // timeline tick has observed it, or start playback during a seek.
    if (self.playRequested && self.airPlaySeekTarget < 0 && [self allowsAirPlay] && [self canPlay:NO] &&
        player.timeControlStatus != AVPlayerTimeControlStatusPaused && fabsf(player.rate - rate) > .001f)
        player.rate = rate;
}
- (void)playAirPlayAtRequestedRate {
    [self applyAirPlayPlaybackOptions];
    if (@available(iOS 16.0, *)) [self.airPlayPlayer play];
    else {
        float rate = [self requestedPlaybackRate];
        if (rate < 1.f && !self.airPlayPlayer.currentItem.canPlaySlowForward) rate = 1.f;
        self.airPlayPlayer.rate = rate;
    }
}
@end

@implementation LGVideoController (PlaybackControls)
- (void)presentPlaybackDialog:(UIAlertController *)dialog {
    if (objc_getAssociatedObject(dialog, &LGVideoCastMenuKey) &&
        (dialog != self.castMenu || ![self canPlay:YES])) {
        [self playbackDialogDismissed:dialog];
        return;
    }
    if (self.retired || self.lockHidden || ![self canPlay:NO]) {
        [self playbackDialogDismissed:dialog];
        return;
    }
    if (self.portraitTabletop) { [self presentPortraitMenu:dialog]; return; }
    UIViewController *presented = self.presentedViewController;
    if (presented) {
        if (![presented isKindOfClass:UIAlertController.class]) {
            [self playbackDialogDismissed:dialog];
            return;
        }
        [self playbackDialogDismissed:presented];
        [presented dismissViewControllerAnimated:NO completion:^{ [self presentPlaybackDialog:dialog]; }];
    } else {
        [self.menuOutsideTap.view removeGestureRecognizer:self.menuOutsideTap];
        self.menuOutsideTap = nil;
        [self presentViewController:dialog animated:YES completion:^{
            // Text-entry dialogs retain explicit Apply/Cancel. Selection menus
            // dismiss from the backdrop, including compact scrollable alerts.
            if (dialog.textFields.count || self.presentedViewController != dialog) return;
            self.menuOutsideTap = [[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(dismissPlaybackMenu:)];
            self.menuOutsideTap.delegate = self;
            self.menuOutsideTap.cancelsTouchesInView = NO;
            [dialog.presentationController.containerView addGestureRecognizer:self.menuOutsideTap];
        }];
    }
}
- (void)dismissPlaybackMenu:(id)sender {
    [self.menuOutsideTap.view removeGestureRecognizer:self.menuOutsideTap];
    self.menuOutsideTap = nil;
    [self playbackDialogDismissed:self.presentedViewController];
    [self.presentedViewController dismissViewControllerAnimated:YES completion:^{ [self scheduleControls]; }];
}
- (void)emitCommand:(NSString *)name value:(NSString *)value {
    if (!self.retired && !self.lockHidden && [self canPlay:NO] && self.command) self.command(name, value ?: @"");
}
- (NSDictionary *)playbackOptions {
    NSData *data = [self.optionsJSON dataUsingEncoding:NSUTF8StringEncoding];
    id value = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    return [value isKindOfClass:NSDictionary.class] ? value : @{};
}
static NSArray<NSString *> *LGCaptionPictureOptions(void) {
    return @[@"subtitle_brightness", @"subtitle_delay_ms", @"subtitle_scale"];
}
- (void)configurePlayback:(NSString *)settings queue:(NSString *)queue {
    NSDictionary *previous = self.captionPiP ? [self playbackOptions] : nil;
    self.optionsJSON = settings;
    if (![self.queueJSON isEqualToString:queue]) {
        self.queueJSON = queue;
        NSData *data = [queue dataUsingEncoding:NSUTF8StringEncoding];
        NSArray *rows = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
        self.hasPreviousVideo = self.hasNextVideo = NO;
        NSUInteger index = 0;
        for (NSDictionary *row in rows) {
            if ([row[@"current"] boolValue]) {
                self.hasPreviousVideo = index > 0;
                self.hasNextVideo = index + 1 < rows.count;
                break;
            }
            index++;
        }
        [self updateVideoSkipButtons];
    }
    [self applyPlaybackOptions];
    [self updateInlineSubtitleBrightness];
    if (previous) {
        NSDictionary *current = [self playbackOptions];
        for (NSString *key in LGCaptionPictureOptions()) {
            if (previous[key] == current[key] || [previous[key] isEqual:current[key]]) continue;
            [self.captionPiP requestFrame];
            break;
        }
    }
    [self updateVideoHeader];
    [self refreshVisibleTimeline];
}
- (void)applyPlaybackOptions {
    if (!self.player || self.retired) return;
    NSDictionary *options = [self playbackOptions];
    float rate = [self requestedPlaybackRate];
    UIButtonConfiguration *speed = self.portraitSpeedButton.configuration;
    speed.title = [NSString stringWithFormat:@"%g×", rate];
    self.portraitSpeedButton.configuration = speed;
    if ([self hasAirPlay]) {
        [self applyAirPlayPlaybackOptions];
        [self applyPictureSize];
        return;
    }
    if ([options[@"subtitle_track"] isKindOfClass:NSNumber.class]) {
        self.pendingSubtitleURL = nil;
        self.subtitleTracksBeforeAttachment = nil;
    }
    if (self.pendingSubtitleURL.length) [self attachSubtitleURL:self.pendingSubtitleURL];
    self.player.currentVideoSubTitleDelay = [options[@"subtitle_delay_ms"] longLongValue] * 1000;
    self.player.currentAudioPlaybackDelay = [options[@"audio_delay_ms"] longLongValue] * 1000;
    // VLCKit uses a relative font scale. Preserve the established baseline.
    float configuredScale = options[@"subtitle_scale"] ? [options[@"subtitle_scale"] floatValue] : 1.f;
    if (!isfinite(configuredScale) || configuredScale <= 0) configuredScale = 1.f;
    self.player.currentSubTitleFontScale = MAX(.5f, MIN(3.f, configuredScale * (20.f / 22.f)));
    [self.view setNeedsLayout];
    [self.view layoutIfNeeded];
    [self applyPictureSize];
    NSString *audio = options[@"audio_language"] ?: @"";
    NSString *subtitle = [options[@"subtitle_file"] length] ? @"" : (options[@"subtitle_language"] ?: @"");
    NSString *signature = [NSString stringWithFormat:@"%@:%@:%lu:%lu", audio, subtitle, (unsigned long)self.player.audioTracks.count, (unsigned long)self.player.textTracks.count];
    if (![self.languageSignature isEqualToString:signature]) {
        self.languageSignature = signature;
        for (NSArray *entry in @[@[audio, self.player.audioTracks ?: @[]], @[subtitle, self.player.textTracks ?: @[]]]) {
            NSString *preferred = entry[0];
            if (!preferred.length) continue;
            for (VLCMediaPlayerTrack *track in entry[1])
                if (track.language.length && [track.language caseInsensitiveCompare:preferred] == NSOrderedSame) {
                    if (track.audio) [self switchAudioTrack:track]; else track.selectedExclusively = YES;
                    break;
                }
        }
    }
    for (NSString *key in @[@"audio_track", @"subtitle_track"]) {
        NSNumber *selected = options[key];
        if (![selected isKindOfClass:NSNumber.class]) continue;
        BOOL text = [key isEqualToString:@"subtitle_track"];
        NSArray *tracks = text ? self.player.textTracks : self.player.audioTracks;
        NSInteger index = selected.integerValue;
        if (text && index == -1) [self.player deselectAllTextTracks];
        else {
            NSString *identity = options[[key stringByAppendingString:@"_key"]];
            VLCMediaPlayerTrack *match = nil;
            if ([identity isKindOfClass:NSString.class] && identity.length) {
                for (VLCMediaPlayerTrack *track in tracks) {
                    if (![[self trackKey:track] isEqualToString:identity]) continue;
                    if (match) { match = nil; break; }
                    match = track;
                }
            } else if (index >= 0 && index < (NSInteger)tracks.count) match = tracks[index];
            if (match && !match.isSelected) {
                if (text) match.selectedExclusively = YES; else [self switchAudioTrack:match];
            }
        }
    }
    if (self.subtitleTracksBeforeAttachment) {
        VLCMediaPlayerTrack *external = nil;
        for (VLCMediaPlayerTrack *track in self.player.textTracks) {
            if (!track.trackId.length || [self.subtitleTracksBeforeAttachment containsObject:track.trackId]) continue;
            if (external) { external = nil; break; }
            external = track;
        }
        if (external) {
            external.selectedExclusively = YES;
            self.subtitleTracksBeforeAttachment = nil;
        }
    }
    // Apply requested speed after the other output and track preferences.
    [self applyPlaybackRate];
}
- (void)applyPlaybackRate {
    if ([self hasAirPlay]) { [self applyAirPlayPlaybackOptions]; return; }
    if (!self.player || self.retired || self.rateChangePending) return;
    float rate = [[self playbackOptions][@"rate"] floatValue];
    if (rate < .5 || rate > 2. || !isfinite(rate) || fabsf(self.player.rate - rate) < .001f) return;
    if (self.player.state == VLCMediaPlayerStatePaused && !self.player.isPlaying) {
        int64_t position = [self positionMilliseconds];
        self.player.rate = rate;
        // Discard pictures/audio queued at the previous rate without moving
        // the user's timeline checkpoint or changing the seek destination.
        if (position >= 0 && self.player.isSeekable) {
            self.startMilliseconds = position;
            self.resumeSeekSubmitted = YES;
            self.player.time = [VLCTime timeWithNumber:@(position)];
        }
    } else if (self.player.isPlaying) {
        // A live request can update VLCKit's rate getter without changing its
        // clock. Apply after native Pause acknowledges it, then reconcile the
        // latest Play intent. User/OS Pause cancels that automatic resume.
        self.rateChangePending = YES;
        if (!self.pausePending) {
            self.pausePending = YES;
            [self.player pause];
        }
    }
    // Opening/Stopped inputs receive the preference from the Playing callback.
}
- (void)applyPictureSize {
    if (!self.player || !self.movie) return;
    BOOL fill = [[self playbackOptions][@"aspect"] isEqualToString:@"fill"];
    NSString *label = fill ? @"Fit view" : @"Fill view";
    if (![self.pictureButton.accessibilityLabel isEqualToString:label]) [self updateItem:self.pictureButton label:label];
    if ([self hasAirPlay]) {
        self.airPlayPlayer.externalPlaybackVideoGravity = fill ? AVLayerVideoGravityResizeAspectFill : AVLayerVideoGravityResizeAspect;
        return;
    }
    NSString *aspect = fill && !self.externalVideoHost ? @"fill" : @"fit";
    CGRect bounds = self.movie.bounds;
    NSString *geometry = [NSString stringWithFormat:@"%@:%g:%g", aspect, bounds.size.width, bounds.size.height];
    if ([self.pictureGeometry isEqualToString:geometry]) return;
    self.pictureGeometry = geometry;
    [self configureVideoDynamicRange:self.movie.layer];
    self.player.scaleFactor = 0.f;
    if ([aspect isEqualToString:@"fill"] && bounds.size.width > 0 && bounds.size.height > 0)
        [self.player setCropRatioWithNumerator:(unsigned)bounds.size.width denominator:(unsigned)bounds.size.height];
    else [self.player setCropRatioWithNumerator:0 denominator:0];
    [self.captionPiP requestFrame];
}
- (void)setting:(NSString *)key value:(id)value {
    if (self.controlsLocked || ![self canPlay:NO]) return;
    NSMutableDictionary *options = [[self playbackOptions] mutableCopy];
    BOOL captionChanged = self.captionPiP && [LGCaptionPictureOptions() containsObject:key] && ![options[key] isEqual:value];
    options[key] = value;
    NSData *data = [NSJSONSerialization dataWithJSONObject:options options:0 error:nil];
    self.optionsJSON = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
    if ([key isEqualToString:@"subtitle_brightness"]) [self updateInlineSubtitleBrightness];
    else if (![key isEqualToString:@"pip_subtitles"] && ![key isEqualToString:@"autoplay_next"]) [self applyPlaybackOptions];
    if (captionChanged) [self.captionPiP requestFrame];
    NSData *update = [NSJSONSerialization dataWithJSONObject:@{key: value} options:0 error:nil];
    [self emitCommand:@"settings" value:[[NSString alloc] initWithData:update encoding:NSUTF8StringEncoding]];
}
- (void)promptValue:(NSString *)title key:(NSString *)key numeric:(BOOL)numeric {
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:title message:nil preferredStyle:UIAlertControllerStyleAlert];
    [alert addTextFieldWithConfigurationHandler:^(UITextField *field) {
        field.text = [[self playbackOptions][key] description];
        if (numeric) field.keyboardType = UIKeyboardTypeNumbersAndPunctuation;
    }];
    UITextField *input = alert.textFields.firstObject;
    [alert lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:nil]];
    [alert lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Apply" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        NSString *text = input.text ?: @"";
        if (numeric) {
            NSScanner *scan = [NSScanner scannerWithString:text]; long long value;
            if (![scan scanLongLong:&value] || !scan.isAtEnd || llabs(value) > 600000) { [self showStatus:@"Enter a delay within ±600000 ms."]; return; }
            [self setting:key value:@(value)];
        } else [self setting:key value:text];
    }]];
    [self presentPlaybackDialog:alert];
}
- (void)goToTime:(id)sender {
    if (![self canPlay:NO] || self.controlsLocked) return;
    UIAlertController *alert = [UIAlertController alertControllerWithTitle:@"Go to time" message:@"Seconds, MM:SS or HH:MM:SS" preferredStyle:UIAlertControllerStyleAlert];
    [alert addTextFieldWithConfigurationHandler:^(UITextField *field) { field.placeholder = @"12:34"; field.keyboardType = UIKeyboardTypeNumbersAndPunctuation; }];
    UITextField *input = alert.textFields.firstObject;
    [alert lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Cancel" style:UIAlertActionStyleCancel handler:nil]];
    [alert lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Go" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self emitCommand:@"seek" value:input.text]; }]];
    [self presentPlaybackDialog:alert];
}

- (void)toggleMute:(id)sender {
    if (![self canPlay:NO] || self.controlsLocked) return;
    if ([self hasAirPlay]) {
        self.resumeMuted = !self.resumeMuted;
        [self applyAirPlayPlaybackOptions];
        [self showStatus:self.resumeMuted ? @"Muted" : @"Sound on"];
        return;
    }
    if ([self castIsBlocked]) {
        [self showStatus:LGCastLocalMute];
        return;
    }
    BOOL restoreAudio = self.siblingCastMuted;
    self.resumeMuted = !restoreAudio && !self.resumeMuted;
    self.siblingCastMuted = NO;
    if (restoreAudio && self.playRequested && self.videoOnlyInput) {
        [self pause];
        [self startByUser];
        if (!self.playRequested) return; // The existing route policy may hold Play.
    }
    [self updateLocalMute];
    [self showStatus:self.resumeMuted ? @"Muted" : @"Sound on"];
}
- (void)toggleControlLock:(id)sender {
    if (![self canPlay:NO]) return;
    self.controlsLocked = !self.controlsLocked;
    self.unlockButton.hidden = !self.controlsLocked;
    self.seek.enabled = !self.controlsLocked;
    [self updateVideoSkipButtons];
    [self setControlsShown:!self.controlsLocked];
    [self.view bringSubviewToFront:self.unlockButton];
}
- (void)doubleTapVideo:(UITapGestureRecognizer *)tap {
    if (self.controlsLocked || ![self canPlay:NO]) return;
    CGFloat x = [tap locationInView:self.inlineMovie].x, width = self.inlineMovie.bounds.size.width;
    if (x < width * .4) [self skipMilliseconds:-10000];
    else if (x > width * .6) [self skipMilliseconds:10000];
    else [self togglePlay:tap];
}
- (BOOL)canBecomeFirstResponder { return YES; }
- (NSArray<UIKeyCommand *> *)keyCommands {
    NSMutableArray *result = [NSMutableArray array];
    for (NSArray *entry in @[@[@" ", @"togglePlay:"], @[UIKeyInputLeftArrow, @"back:"],
        @[UIKeyInputRightArrow, @"forward:"], @[@"m", @"toggleMute:"], @[@"f", @"toggleFullscreen:"],
        @[@"g", @"goToTime:"], @[@"n", @"nextVideo:"], @[@"p", @"previousVideo:"],
        @[UIKeyInputEscape, @"escapePlayback:"]]) {
        if (self.controlsLocked && ![entry[1] isEqualToString:@"escapePlayback:"]) continue;
        [result addObject:[UIKeyCommand keyCommandWithInput:entry[0] modifierFlags:0 action:NSSelectorFromString(entry[1])]];
    }
    return result;
}
- (void)escapePlayback:(id)sender {
    if (self.controlsLocked) [self toggleControlLock:sender];
    else if (self.fullscreen) [self toggleFullscreen:sender];
}
- (void)nextVideo:(id)sender {
    if (!self.controlsLocked && self.hasNextVideo) [self emitCommand:@"next" value:@""];
}
- (void)previousVideo:(id)sender {
    if (!self.controlsLocked && self.hasPreviousVideo) [self emitCommand:@"previous" value:@""];
}
- (void)updateVideoSkipButtons {
    BOOL hidden = !self.hasPreviousVideo && !self.hasNextVideo;
    if (self.previousVideoButton.hidden != hidden) {
        self.previousVideoButton.hidden = self.nextVideoButton.hidden = hidden;
        [self.view setNeedsLayout];
    }
    BOOL enabled = !hidden && !self.controlsLocked && [self canPlay:NO];
    self.previousVideoButton.enabled = enabled && self.hasPreviousVideo;
    self.nextVideoButton.enabled = enabled && self.hasNextVideo;
}
- (void)togglePictureSize:(id)sender {
    BOOL filled = [[self playbackOptions][@"aspect"] isEqualToString:@"fill"];
    [self setting:@"aspect" value:filled ? @"fit" : @"fill"];
}
- (void)speedOptions:(id)sender {
    if (![self canPlay:NO] || self.controlsLocked) return;
    if ([self hasAirPlay] && self.airPlayPlayer.currentItem.status != AVPlayerItemStatusReadyToPlay) {
        [self showStatus:@"AirPlay is connecting. Try changing speed once it is ready."];
        return;
    }
    UIAlertController *menu = [self menu:@"Speed · pitch preserved" sender:sender];
    for (NSNumber *rate in @[@.5,@.75,@1.,@1.25,@1.5,@1.75,@2.]) {
        if ([self hasAirPlay] && rate.floatValue < 1.f && !self.airPlayPlayer.currentItem.canPlaySlowForward) continue;
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:[NSString stringWithFormat:@"%@×",rate] style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self setting:@"rate" value:rate]; }]];
    }
    [self presentPlaybackDialog:menu];
}
- (void)subtitleOptions:(id)sender {
    if ([self hasAirPlay]) {
        UIAlertController *menu = [self menu:@"TV subtitles and audio" sender:sender];
        menu.message = @"Choose tracks here or in the TV’s playback controls. Subtitle appearance is controlled by the TV. Audio and subtitle delays apply to playback on this device.";
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Audio tracks…" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self showAirPlayTracks:sender subtitles:NO]; }]];
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Subtitles…" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self showAirPlayTracks:sender subtitles:YES]; }]];
        [self presentPlaybackDialog:menu];
        return;
    }
    UIAlertController *menu = [self menu:@"Subtitles and audio" sender:sender];
    [self addSubtitleBrightnessToMenu:menu sender:sender];
    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Subtitle size…" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [self subtitleSizeOptions:sender];
    }]];
    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Choose subtitle file…" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self emitCommand:@"subtitleBrowse" value:@""]; }]];
    if (self.casting || self.externalVideoHost) {
        menu.message = @"Subtitle brightness is unavailable over Cast or on a connected display.";
    } else if (![self canAdjustInlineSubtitleBrightness]) {
        menu.message = @"Subtitle brightness requires a separate subtitle layer. Start playback and try again.";
    }
    for (NSArray *entry in @[@[@"Subtitle delay (ms; positive = later)", @"subtitle_delay_ms"], @[@"Audio delay (ms; positive = later)", @"audio_delay_ms"], @[@"Preferred audio language (e.g. fr)", @"audio_language"], @[@"Preferred subtitle language (e.g. en)", @"subtitle_language"]])
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:entry[0] style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self promptValue:entry[0] key:entry[1] numeric:[entry[1] hasSuffix:@"_ms"]]; }]];
    [self presentPlaybackDialog:menu];
}
- (void)addSubtitleBrightnessToMenu:(UIAlertController *)menu sender:(id)sender {
    if (![self canAdjustInlineSubtitleBrightness]) return;
    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Subtitle brightness…" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [self subtitleBrightnessOptions:sender];
    }]];
}
- (void)subtitleBrightnessOptions:(id)sender {
    if (self.controlsLocked || ![self canPlay:NO] || ![self canAdjustInlineSubtitleBrightness]) return;
    UIAlertController *menu = [self menu:@"Subtitle brightness" sender:sender];
    menu.message = @"Changes apply immediately. Bright uses extra display brightness when available.";
    NSString *current = [self playbackOptions][@"subtitle_brightness"] ?: @"default";
    for (NSArray<NSString *> *choice in @[@[@"Dim", @"dim"], @[@"Default", @"default"], @[@"Bright", @"bright"]]) {
        NSString *title = [choice[1] isEqualToString:current] ? [@"✓ " stringByAppendingString:choice[0]] : choice[0];
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:title style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            if ([self canAdjustInlineSubtitleBrightness]) [self setting:@"subtitle_brightness" value:choice[1]];
        }]];
    }
    [self presentPlaybackDialog:menu];
}
- (void)subtitleSizeOptions:(id)sender {
    if ([self hasAirPlay]) { [self showStatus:@"Change subtitle appearance in the TV’s accessibility settings."]; return; }
    UIAlertController *menu = [self menu:@"Subtitle size" sender:sender];
    for (NSNumber *scale in @[@.75,@1.,@1.25,@1.5,@2.]) {
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:[NSString stringWithFormat:@"Subtitle size %@×",scale] style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            [self setting:@"subtitle_scale" value:scale];
        }]];
    }
    [self presentPlaybackDialog:menu];
}
- (void)hdrDisplayOptions:(id)sender {
    if (![self canPlay:NO]) return;
    if ([self hasAirPlay]) { [self showStatus:@"HDR output is controlled by the TV’s video settings."]; return; }
    UIAlertController *menu = [self menu:@"HDR display mode (session)" sender:sender];
    if (@available(iOS 26.0, *)) {
        BOOL forced = self.forceMaximumHDR;
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:forced ? @"System-managed HDR" : @"✓ System-managed HDR"
            style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
                [self setForcedMaximumHDRForSession:NO];
                [self showStatus:@"HDR: system-managed (session)"];
            }]];
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:forced ? @"✓ Maximum HDR (previous behavior)" : @"Maximum HDR (previous behavior)"
            style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
                [self setForcedMaximumHDRForSession:YES];
                [self showStatus:@"HDR: maximum (session)"];
            }]];
    } else {
        menu.message = @"This iOS version does not support the system-managed HDR selector. The existing HDR output remains enabled.";
    }
    [self presentPlaybackDialog:menu];
}
- (void)playbackTools:(id)sender {
    if (![self canPlay:NO] || self.controlsLocked) return;
    UIAlertController *menu = [self menu:@"Playback" sender:sender];
    if (self.airPlayCastToken || self.casting || self.pendingRenderer || self.externalVideoHost) {
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Stop Casting" style:UIAlertActionStyleDefault
            handler:^(UIAlertAction *action) { [self stopCasting]; }]];
    }
    for (NSArray *entry in @[@[@"Speed…", @"speedOptions:"], @[@"Subtitles and audio…", @"subtitleOptions:"],
        @[@"Video options…", @"videoOptions:"], @[@"Show in folder", @"showInFolder:"], @[@"Favourite file", @"favouriteFile:"],
        @[@"Mute / unmute", @"toggleMute:"], @[@"Lock controls", @"toggleControlLock:"]]) {
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:entry[0] style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
            SEL selector = NSSelectorFromString(entry[1]);
            void (*invoke)(id, SEL, id) = (void (*)(id, SEL, id))[self methodForSelector:selector]; invoke(self,selector,sender);
        }]];
    }
    if (self.navigationItem.prompt.length) {
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Document location…"
            style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self presentVideoLocation]; }]];
    }
    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"Start over" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self seekToMilliseconds:0]; }]];
    BOOL autoNext = [[self playbackOptions][@"autoplay_next"] boolValue];
    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:autoNext ? @"✓ Play next automatically" : @"Play next automatically" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self setting:@"autoplay_next" value:autoNext ? @NO : @YES]; }]];
    [self presentPlaybackDialog:menu];
}
- (void)videoOptions:(id)sender {
    if (self.controlsLocked || ![self canPlay:NO]) return;
    UIAlertController *menu = [self menu:@"Video options" sender:sender];
    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"HDR display mode…" style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
        [self hdrDisplayOptions:sender];
    }]];
    if (@available(iOS 17.4, *)) {
        BOOL subtitles = [[self playbackOptions][@"pip_subtitles"] boolValue];
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:subtitles ? @"✓ Subtitle PiP (reopen video)" : @"Subtitle PiP (reopen video)"
            style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) {
                [self setting:@"pip_subtitles" value:subtitles ? @NO : @YES];
                [self showStatus:@"Reopen this video to apply the picture-in-picture mode."];
            }]];
    }
    [self presentPlaybackDialog:menu];
}
- (void)attachSubtitleURL:(NSString *)url {
    self.pendingSubtitleURL = url;
    if (![self canPlay:NO] || !self.player.isPlaying) return;
    NSMutableSet<NSString *> *before = [NSMutableSet set];
    for (VLCMediaPlayerTrack *track in self.player.textTracks) {
        if (track.trackId.length) [before addObject:track.trackId];
    }
    if ([self.player addPlaybackSlave:[NSURL URLWithString:url] type:VLCMediaPlaybackSlaveTypeSubtitle enforce:YES] == 0) {
        self.pendingSubtitleURL = nil;
        // VLC can attach the sidecar while leaving the previous embedded
        // stream selected. Select the uniquely added track once it appears.
        self.subtitleTracksBeforeAttachment = before;
    }
}
- (void)showSubtitleBrowser:(NSString *)json {
    if (![self canPlay:NO]) return;
    NSArray *rows = [NSJSONSerialization JSONObjectWithData:[json dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    UIAlertController *menu = [self menu:@"Choose subtitles · current source" sender:self.playButton];
    for (NSDictionary *row in rows) {
        NSString *label = [NSString stringWithFormat:@"%@%@", [row[@"directory"] boolValue] ? @"▸ " : @"", row[@"name"]];
        [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:label style:UIAlertActionStyleDefault handler:^(UIAlertAction *action) { [self emitCommand:[row[@"directory"] boolValue] ? @"subtitleBrowse" : @"subtitleAttach" value:row[@"path"]]; }]];
    }
    [self presentPlaybackDialog:menu];
}
- (void)showCachedRanges:(NSString *)json {
    if (![self cacheRangesVisible] || ![self canPlay:NO]) return;
    NSDictionary *value = [NSJSONSerialization JSONObjectWithData:[json dataUsingEncoding:NSUTF8StringEncoding] options:0 error:nil];
    if (![value isKindOfClass:NSDictionary.class] || [value[@"local"] boolValue]) return;
    LGVideoCachedRanges *strip = (LGVideoCachedRanges *)self.cacheStrip;
    NSArray *ranges = value[@"ranges"];
    BOOL approximate = [value[@"approximate"] boolValue];
    if (![ranges isKindOfClass:NSArray.class] ||
        (self.cacheApproximate == approximate && [strip.ranges isEqualToArray:ranges])) return;
    self.cacheApproximate = approximate;
    strip.ranges = ranges;
    strip.accessibilityLabel = approximate ? @"Approximate cached file ranges" : @"Timestamp indexed cached ranges";
    self.cacheUpdates++;
    [strip setNeedsDisplay];
    [self updateTimeline];
}
- (void)showInFolder:(id)sender { [self emitCommand:@"showInFolder" value:@""]; }
- (void)favouriteFile:(id)sender { [self emitCommand:@"favourite" value:@""]; }
- (void)updateVideoHeader {
    NSDictionary *options = [self playbackOptions];
    self.videoTitle.text = options[@"video_title"] ?: @"";
    self.sourceLabel.text = options[@"source_label"] ?: @"";
    self.sourceIcon.image = [UIImage systemImageNamed:[options[@"source_remote"] boolValue] ? @"cloud" : @"internaldrive"];
    self.sourceIcon.accessibilityLabel = self.sourceLabel.text;
    self.cacheStrip.hidden = ![options[@"source_remote"] boolValue];
    if (self.cacheStrip.hidden) self.cacheApproximate = NO;
}
- (void)showVideoLocation:(UILongPressGestureRecognizer *)gesture {
    if (gesture.state == UIGestureRecognizerStateBegan) [self presentVideoLocation];
}
- (void)presentVideoLocation {
    if (![self canPlay:NO]) return;
    UIAlertController *dialog = [UIAlertController alertControllerWithTitle:@"Document location"
        message:[self playbackOptions][@"video_path"] preferredStyle:UIAlertControllerStyleAlert];
    [dialog lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:@"OK" style:UIAlertActionStyleDefault handler:nil]];
    [self presentPlaybackDialog:dialog];
}
- (void)installPlaybackTools {
    UIVisualEffect *effect;
    if (@available(iOS 26.0, *)) effect = [UIGlassEffect effectWithStyle:UIGlassEffectStyleRegular];
    else effect = [UIBlurEffect effectWithStyle:UIBlurEffectStyleSystemThinMaterialDark];
    UIVisualEffectView *header = [[UIVisualEffectView alloc] initWithEffect:effect];
    header.frame = CGRectMake(0, 0, 320, 48);
    [header addGestureRecognizer:[[UILongPressGestureRecognizer alloc] initWithTarget:self action:@selector(showVideoLocation:)]];
    header.overrideUserInterfaceStyle = UIUserInterfaceStyleDark;
    header.layer.cornerRadius = 16;
    header.clipsToBounds = YES;
    self.videoHeader = header;
    self.deckHeaderHeight = [header.heightAnchor constraintEqualToConstant:44];
    UIStackView *identity = [[UIStackView alloc] init];
    self.videoIdentity = identity;
    identity.axis = UILayoutConstraintAxisVertical;
    identity.alignment = UIStackViewAlignmentCenter;
    identity.spacing = 2;
    identity.translatesAutoresizingMaskIntoConstraints = NO;
    [header.contentView addSubview:identity];
    [NSLayoutConstraint activateConstraints:@[
        [identity.leadingAnchor constraintEqualToAnchor:header.contentView.leadingAnchor constant:12],
        [identity.trailingAnchor constraintEqualToAnchor:header.contentView.trailingAnchor constant:-12],
        [identity.centerYAnchor constraintEqualToAnchor:header.contentView.centerYAnchor]]];
    Class titleClass = NSClassFromString(@"CommonUtilsPanningTitle") ?: UILabel.class;
    self.videoTitle = [[titleClass alloc] init];
    self.videoTitle.textColor = UIColor.whiteColor;
    self.videoTitle.font = [UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    self.videoTitle.adjustsFontForContentSizeCategory = YES;
    self.videoTitle.lineBreakMode = NSLineBreakByTruncatingMiddle;
    self.videoTitle.textAlignment = NSTextAlignmentCenter;
    [identity addArrangedSubview:self.videoTitle];
    [self.videoTitle.widthAnchor constraintLessThanOrEqualToAnchor:identity.widthAnchor].active = YES;
    self.sourceIcon = [[UIImageView alloc] init];
    self.sourceIcon.tintColor = UIColor.whiteColor;
    self.sourceIcon.contentMode = UIViewContentModeScaleAspectFit;
    [self.sourceIcon.widthAnchor constraintEqualToConstant:18].active = YES;
    [self.sourceIcon.heightAnchor constraintEqualToConstant:18].active = YES;
    self.sourceIcon.isAccessibilityElement = NO;
    self.sourceLabel = [[UILabel alloc] init];
    self.sourceLabel.textColor = UIColor.whiteColor;
    self.sourceLabel.font = [UIFont preferredFontForTextStyle:UIFontTextStyleCaption1];
    self.sourceLabel.adjustsFontForContentSizeCategory = YES;
    UIStackView *source = [[UIStackView alloc] initWithArrangedSubviews:@[self.sourceIcon, self.sourceLabel]];
    source.spacing = 6;
    source.alignment = UIStackViewAlignmentCenter;
    [identity addArrangedSubview:source];
    self.navigationItem.titleView = header;
    [self updateVideoHeader];
    LGVideoCachedRanges *strip = [[LGVideoCachedRanges alloc] init];
    strip.backgroundColor = UIColor.clearColor;
    strip.userInteractionEnabled = NO;
    strip.isAccessibilityElement = YES;
    strip.accessibilityLabel = @"Approximate cached byte ranges; variable bitrate can shift time mapping";
    self.cacheStrip = strip;
    strip.hidden = ![[self playbackOptions][@"source_remote"] boolValue];
    [self.seek insertSubview:strip atIndex:0];

    self.unlockButton = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.unlockButton setTitle:@"Unlock controls" forState:UIControlStateNormal];
    self.unlockButton.backgroundColor = [UIColor colorWithWhite:0 alpha:.8];
    self.unlockButton.translatesAutoresizingMaskIntoConstraints = NO;
    [self.unlockButton addTarget:self action:@selector(toggleControlLock:) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:self.unlockButton];
    [NSLayoutConstraint activateConstraints:@[
        [self.unlockButton.trailingAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.trailingAnchor constant:-16],
        [self.unlockButton.bottomAnchor constraintEqualToAnchor:self.view.safeAreaLayoutGuide.bottomAnchor constant:-12],
        [self.unlockButton.heightAnchor constraintGreaterThanOrEqualToConstant:48],
        [self.unlockButton.widthAnchor constraintGreaterThanOrEqualToConstant:140]]];
    self.unlockButton.hidden = YES;
    UITapGestureRecognizer *doubleTap = [[UITapGestureRecognizer alloc] initWithTarget:self action:@selector(doubleTapVideo:)];
    doubleTap.numberOfTapsRequired = 2; doubleTap.delegate = self;
    for (UIGestureRecognizer *gesture in self.view.gestureRecognizers)
        if ([gesture isKindOfClass:UITapGestureRecognizer.class]) [gesture requireGestureRecognizerToFail:doubleTap];
    [self.view addGestureRecognizer:doubleTap];

}
- (void)layoutPlaybackTools {
    // The centre of the thumb (not its edge) defines the timeline endpoints.
    // UIKit's trackRect and thumbRect incorporate the platform's thumb inset.
    CGRect track = [self.seek trackRectForBounds:self.seek.bounds];
    CGRect low = [self.seek thumbRectForBounds:self.seek.bounds trackRect:track value:self.seek.minimumValue];
    CGRect high = [self.seek thumbRectForBounds:self.seek.bounds trackRect:track value:self.seek.maximumValue];
    CGFloat left = CGRectGetMidX(low), right = CGRectGetMidX(high);
    if (right <= left) { left = CGRectGetMinX(track); right = CGRectGetMaxX(track); }
    // Remain inside the UISlider bounds (rather than drawing below and risking clipping).
    CGFloat y = MIN(MAX(0, CGRectGetMaxY(track) + 3), MAX(0, self.seek.bounds.size.height - 4));
    CGRect stripFrame = CGRectMake(left, y, MAX(0, right-left), 4);
    if (!CGRectEqualToRect(self.cacheStrip.frame, stripFrame)) {
        self.cacheStrip.frame = stripFrame;
        [self.cacheStrip setNeedsDisplay];
    }
    // Keep the same two-line identity on compact devices: title, then source
    // icon and label. A prompt flattens these into an ambiguous single line.
    self.navigationItem.prompt = nil;
    if (self.portraitTabletop) return;
    if (self.tabletop) {
        // Keep the upper display for video. Identity belongs with the controls
        // on the lower panel, independent of the hidden navigation rail's inset.
        if (self.videoHeader.superview != self.controls) {
            self.navigationItem.titleView = nil;
            [self.videoHeader removeFromSuperview];
            self.videoHeader.translatesAutoresizingMaskIntoConstraints = NO;
            [self.controls insertArrangedSubview:self.videoHeader atIndex:0];
            self.deckHeaderHeight.active = YES;
        }
        return;
    }
    if (self.videoHeader.superview == self.controls) {
        [self.controls removeArrangedSubview:self.videoHeader];
        [self.videoHeader removeFromSuperview];
        self.deckHeaderHeight.active = NO;
        self.videoHeader.translatesAutoresizingMaskIntoConstraints = YES;
        self.videoHeader.frame = CGRectMake(0, 0, 320, 48);
    }
    UINavigationBar *bar = self.navigationController.navigationBar;
    BOOL compact = self.view.safeAreaLayoutGuide.layoutFrame.size.width < 500 ||
        self.traitCollection.verticalSizeClass == UIUserInterfaceSizeClassCompact;
    if (compact) {
        // The compact system bar can omit a custom title entirely when its
        // controls collapse into overflow. Give the two-line identity its own
        // top row, following the safe area rather than flattening it to a prompt.
        self.navigationItem.titleView = nil;
        if (self.videoHeader.superview != self.view) {
            [self.videoHeader removeFromSuperview];
            [self.view addSubview:self.videoHeader];
        }
        self.videoHeader.translatesAutoresizingMaskIntoConstraints = YES;
        CGRect safe = self.view.safeAreaLayoutGuide.layoutFrame;
        CGFloat width = MAX(44, MIN(360, safe.size.width - 24));
        self.videoHeader.frame = CGRectMake(CGRectGetMidX(safe) - width / 2, CGRectGetMinY(safe) + 6, width, 48);
        return;
    }
    if (self.navigationItem.titleView != self.videoHeader) {
        [self.videoHeader removeFromSuperview];
        self.videoHeader.frame = CGRectMake(0, 0, 320, 48);
        self.navigationItem.titleView = self.videoHeader;
    }
    if (bar.bounds.size.height > bar.bounds.size.width && self.videoHeader.superview && self.view.window) {
        // A side rail still leaves a horizontal title area above the movie.
        // Align it to the top row, as for the other mobile document viewers.
        UIWindow *window = self.view.window;
        CGPoint center = [self.videoHeader.superview convertPoint:
            CGPointMake(CGRectGetMidX(window.bounds), window.safeAreaInsets.top + 6 + self.videoHeader.bounds.size.height / 2)
            fromView:window];
        self.videoHeader.center = CGPointMake(self.videoHeader.center.x, center.y);
    }
}
@end
