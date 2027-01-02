// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

#import <os/log.h>

static NSString *LGAirPlayTrackField(BOOL text) {
    return text ? @"airplay_subtitle_track_key" : @"airplay_audio_track_key";
}

static NSArray *LGAirPlayTrackMetadata(AVMediaSelectionOption *option) {
    return @[option.displayName ?: @"", option.extendedLanguageTag ?: option.locale.languageCode ?: @"",
             option.mediaSubTypes ?: @[]];
}

static NSString *LGAirPlayTrackKey(AVMediaSelectionOption *option, AVMediaSelectionGroup *group, BOOL text) {
    if (!option) return text && group.allowsEmptySelection ? @"off" : nil;
    NSArray *metadata = LGAirPlayTrackMetadata(option);
    // Identify the rendition without saving AVKit's transient asset URL or
    // confusing its filtered list with VLC's source track indexes.
    NSUInteger ordinal = 0;
    for (AVMediaSelectionOption *candidate in group.options) {
        if ([candidate isEqual:option]) {
            NSData *data = [NSJSONSerialization dataWithJSONObject:@[metadata, @(ordinal)] options:0 error:nil];
            NSString *key = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
            return key.length <= 1024 ? key : nil;
        }
        if ([LGAirPlayTrackMetadata(candidate) isEqual:metadata]) ordinal++;
    }
    return nil;
}

// MKV/HLS renditions are named "#N · …" after the source audio stream number,
// which is also VLC's audio track order. Other AVKit assets list the file's
// audio tracks in source order, so their position identifies the same stream.
static NSInteger LGAirPlayAudioNumber(AVMediaSelectionOption *option, AVMediaSelectionGroup *group) {
    if (!option) return 0;
    NSString *name = option.displayName ?: @"";
    NSRange marker = [name rangeOfString:@"^#[0-9]+ · " options:NSRegularExpressionSearch];
    if (marker.location != NSNotFound) return [[name substringWithRange:NSMakeRange(1, marker.length - 4)] integerValue];
    for (AVMediaSelectionOption *candidate in group.options)
        if ([candidate.displayName rangeOfString:@"^#[0-9]+ · " options:NSRegularExpressionSearch].location != NSNotFound)
            return 0; // Numbered group without a number: no reliable mapping.
    NSUInteger index = [group.options indexOfObject:option];
    return index == NSNotFound ? 0 : (NSInteger)index + 1;
}

static NSString * const LGAirPlaySelectedPrompt = @"TV selected. Press Play to watch on TV or choose iPhone in AirPlay.";
static NSString * const LGAirPlayReselectPrompt = @"Couldn’t reconnect to the TV. Choose it again in AirPlay, or select iPhone.";

@interface LGVideoRoutePicker : AVRoutePickerView
@property(nonatomic, copy) BOOL (^canOpen)(void);
@end

@implementation LGVideoRoutePicker
- (UIView *)hitTest:(CGPoint)point withEvent:(UIEvent *)event {
    return self.canOpen && self.canOpen() ? [super hitTest:point withEvent:event] : nil;
}
@end

// Keep the Logistics deck in front of AVKit so the phone and Siri Remote
// control the same playback clock during native AirPlay.
@implementation LGVideoController (AirPlay)
- (void)installAirPlayControls {
    LGVideoRoutePicker *picker = [[LGVideoRoutePicker alloc] initWithFrame:CGRectZero];
    __weak LGVideoController *owner = self;
    picker.canOpen = ^BOOL { return [owner canOpenAirPlayPicker]; };
    self.airPlayPicker = picker;
    self.airPlayPicker.prioritizesVideoDevices = YES;
    self.airPlayPicker.tintColor = UIColor.whiteColor;
    self.airPlayPicker.delegate = self;
    self.airPlayPicker.accessibilityIdentifier = @"video.AirPlay";
    self.airPlayPicker.accessibilityLabel = @"AirPlay";
    NSLayoutConstraint *pickerWidth = [self.airPlayPicker.widthAnchor constraintEqualToConstant:48];
    pickerWidth.priority = UILayoutPriorityRequired - 1;
    pickerWidth.active = YES;
    [self.airPlayPicker.heightAnchor constraintEqualToConstant:48].active = YES;
    [self.transport addArrangedSubview:self.airPlayPicker];
    self.airPlayDisabled = [UIButton buttonWithType:UIButtonTypeSystem];
    [self.airPlayDisabled setImage:[UIImage systemImageNamed:@"airplay.video"] forState:UIControlStateNormal];
    self.airPlayDisabled.tintColor = [UIColor colorWithWhite:1 alpha:.4];
    self.airPlayDisabled.enabled = NO;
    self.airPlayDisabled.isAccessibilityElement = YES;
    self.airPlayDisabled.accessibilityTraits = UIAccessibilityTraitButton | UIAccessibilityTraitNotEnabled;
    self.airPlayDisabled.accessibilityIdentifier = @"video.AirPlay.disabled";
    NSLayoutConstraint *disabledWidth = [self.airPlayDisabled.widthAnchor constraintEqualToConstant:48];
    disabledWidth.priority = UILayoutPriorityRequired - 1;
    disabledWidth.active = YES;
    [self.airPlayDisabled.heightAnchor constraintEqualToConstant:48].active = YES;
    [self.transport addArrangedSubview:self.airPlayDisabled];
    [self refreshAirPlayPicker];
}

- (BOOL)canOpenAirPlayPicker {
    return !self.airPlayPreparing && !self.airPlayRetiringToken && !self.pipActive &&
        [self castOutput:LGCastAirPlay action:LGCastCheck token:self.airPlayCastToken] && [self allowsAirPlay];
}

- (void)refreshAirPlayPicker {
    if (!self.airPlayPicker) return;
    BOOL enabled = [self canOpenAirPlayPicker];
    self.airPlayPicker.userInteractionEnabled = enabled;
    self.airPlayPicker.accessibilityElementsHidden = !enabled;
    self.airPlayPicker.hidden = !enabled;
    self.airPlayDisabled.hidden = enabled;
    self.airPlayDisabled.accessibilityLabel = [self castIsBlocked]
        ? [@"AirPlay. " stringByAppendingString:LGCastBlockedReason] : @"AirPlay";
    self.airPlayDisabled.accessibilityValue = [self castIsBlocked] ? nil :
        (self.airPlayPreparing ? @"Connecting to TV…" : @"AirPlay is unavailable.");
}

- (NSString *)airPlayAudioRoute {
    for (AVAudioSessionPortDescription *port in AVAudioSession.sharedInstance.currentRoute.outputs) {
        if ([port.portType isEqualToString:AVAudioSessionPortAirPlay]) return port.UID ?: port.portName;
    }
    return nil;
}

- (BOOL)hasAirPlayAudioRoute { return [self airPlayAudioRoute] != nil; }

- (BOOL)requestAirPlayOnSelectedRoute {
    if (self.airPlayPreparing) return YES;
    if (self.airPlayPickerOpen || self.controlsLocked || self.pipActive ||
        ![self allowsAirPlay] || UIApplication.sharedApplication.applicationState != UIApplicationStateActive ||
        ![self castOutput:LGCastAirPlay action:LGCastCheck token:self.airPlayCastToken] ||
        !self.requestPlay || !self.requestPlay() || ![self canPlay:NO] || ![self hasAirPlayAudioRoute]) return NO;
    if (!self.airPlayCastToken)
        self.airPlayCastToken = [self castOutput:LGCastAirPlay action:LGCastAcquire token:0];
    if (!self.airPlayCastToken ||
        ![self castOutput:LGCastAirPlay action:LGCastPrepare token:self.airPlayCastToken]) return NO;
    self.airPlayRouteDeadline = 0;
    self.airPlayHandoffPending = NO;
    self.airPlayPreparing = YES;
    [self refreshAirPlayPicker];
    [self showStatus:@"Connecting to TV…"];
    [self emitCommand:@"airplay" value:[NSString stringWithFormat:@"%llu", (unsigned long long)self.airPlayCastToken]];
    return YES;
}

- (BOOL)holdLocalPlayForAirPlayRequestingCast:(BOOL)requestCast {
    if (!self.airPlayAvailable || self.casting || [self castIsBlocked] || ![self hasAirPlayAudioRoute]) return NO;
    if (requestCast) {
        if ([self requestAirPlayOnSelectedRoute]) {
            self.airPlayResumeLocal = YES;
            return YES;
        }
        if (!self.airPlayCastToken && ![self castOutput:LGCastAirPlay action:LGCastCheck token:0] &&
            [self allowsAirPlay] && [self protectedDataAvailable] &&
            UIApplication.sharedApplication.applicationState == UIApplicationStateActive) {
            // The previous player has detached. Its source still owns the
            // claim until the stream closes, so hold this explicit Play.
            [self waitForSelectedAirPlayRoute];
        } else if (!self.airPlayPreparing) {
            [self showStatus:[self allowsAirPlay] ? LGAirPlayReselectPrompt : @"Choose iPhone in AirPlay to play here."];
        }
        return YES;
    }
    self.airPlayResumeLocal = YES;
    if (!self.airPlayPreparing)
        [self showStatus:[self allowsAirPlay] ? LGAirPlaySelectedPrompt : @"Choose iPhone in AirPlay to play here."];
    return YES;
}

- (void)playOnSelectedTVWaiting:(BOOL)wait {
    if (![self canPlay:YES]) return;
    if (!self.airPlayAvailable || self.casting || [self castIsBlocked] ||
        (!wait && ![self hasAirPlayAudioRoute])) { [self startByUser]; return; }
    if ([self hasAirPlayAudioRoute]) {
        self.airPlayHandoffPending = NO;
        [self startPlaybackRequestingAirPlay:YES];
        return;
    }
    // Closing the previous AVPlayer can briefly withdraw the AirPlay route.
    // Wait for it instead of starting sound on this device.
    [self waitForSelectedAirPlayRoute];
}

- (void)waitForSelectedAirPlayRoute {
    if (self.airPlayHandoffPending) return;
    self.airPlayHandoffPending = YES;
    self.airPlayResumeLocal = NO;
    self.airPlayPickerRoute = nil;
    self.airPlayRouteDeadline = NSProcessInfo.processInfo.systemUptime + 8;
    [self showStatus:@"Reconnecting to TV…"];
    [self startPlaybackMonitoring];
}

- (NSInteger)localAudioNumber {
    NSArray<VLCMediaPlayerTrack *> *tracks = self.player.audioTracks;
    for (NSUInteger index = 0; index < tracks.count; index++)
        if (tracks[index].isSelected) return (NSInteger)index + 1;
    NSNumber *saved = [self playbackOptions][@"audio_track"];
    return [saved isKindOfClass:NSNumber.class] && saved.integerValue >= 0 ? saved.integerValue + 1 : 0;
}

- (void)restoreLocalAudioNumber:(NSInteger)number {
    if (number <= 0 || self.retired) return;
    NSArray<VLCMediaPlayerTrack *> *tracks = self.player.audioTracks;
    if (tracks.count && number > (NSInteger)tracks.count) return;
    VLCMediaPlayerTrack *track = tracks.count ? tracks[number - 1] : nil;
    NSNumber *saved = [self playbackOptions][@"audio_track"];
    if (track ? track.isSelected : ([saved isKindOfClass:NSNumber.class] && saved.integerValue == number - 1)) return;
    // An unknown key restores by position once VLC discovers the tracks.
    [self selectTrack:@"audio_track" index:number - 1 key:track ? [self trackKey:track] : @""];
    [self applyPlaybackOptions];
}

- (void)routePickerViewWillBeginPresentingRoutes:(AVRoutePickerView *)picker {
    if (![self canOpenAirPlayPicker]) return;
    if (!self.airPlayCastToken)
        self.airPlayCastToken = [self castOutput:LGCastAirPlay action:LGCastAcquire token:0];
    if (!self.airPlayCastToken) return;
    self.airPlayPickerOpen = YES;
    self.airPlayHandoffPending = NO;
    self.airPlayPickerRoute = [self airPlayAudioRoute];
    self.airPlayRouteDeadline = 0;
    [self setControlsShown:YES];
}

- (void)routePickerViewDidEndPresentingRoutes:(AVRoutePickerView *)picker {
    if (!self.airPlayPickerOpen) return;
    self.airPlayPickerOpen = NO;
    if (self.airPlayRetiringToken) {
        [self completeAirPlayDetach];
        return;
    }
    if (self.retired) return;
    // Route notifications can arrive after the sheet closes.
    self.airPlayRouteDeadline = NSProcessInfo.processInfo.systemUptime + 3;
    [self startPlaybackMonitoring];
    if ([self hasAirPlay]) {
        [self updateAirPlay];
        return;
    }
    [self updateAirPlayRoute];
}

- (void)updateAirPlayRoute {
    if (!self.airPlayAvailable || self.retired || self.casting || self.pipActive) return;
    NSString *route = [self airPlayAudioRoute];
    BOOL external = route != nil;
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    if (self.airPlayHandoffPending) {
        if (now >= self.airPlayRouteDeadline) {
            self.airPlayHandoffPending = NO;
            self.airPlayRouteDeadline = 0;
            [self showStatus:external ? LGAirPlayReselectPrompt :
                @"The TV is no longer selected. Reconnect in AirPlay or press Play to continue on this device."];
        } else if (external && ![self castIsBlocked]) {
            [self requestAirPlayOnSelectedRoute];
        }
        return;
    }
    if ([self castIsBlocked]) return; // Sibling playback is already locally muted.
    if (external) self.localAudioNeedsRefresh = YES;
    if (external && self.playRequested) {
        [self pause];
        self.airPlayResumeLocal = YES;
    }
    if (!external && self.airPlayResumeLocal && !self.airPlayPickerOpen && !self.airPlayPreparing &&
        [self canPlay:NO]) {
        self.airPlayResumeLocal = NO;
        [self showStatus:@""];
        [self startByUser];
    }
    if (self.airPlayRouteDeadline <= 0) return;
    if (now > self.airPlayRouteDeadline) {
        self.airPlayRouteDeadline = 0;
        if (self.airPlayCastToken && !self.airPlayPreparing && !self.airPlayPickerOpen)
            [self detachAirPlay];
        return;
    }
    if (external && ![route isEqualToString:self.airPlayPickerRoute])
        [self requestAirPlayOnSelectedRoute];
}

- (void)airPlayPreparationFailed:(NSString *)message {
    if (self.retired || self.lockHidden) return;
    if (self.airPlayPreparing) [self detachAirPlay];
    if ([self hasAirPlayAudioRoute])
        message = [NSString stringWithFormat:@"%@ %@", message, LGAirPlaySelectedPrompt];
    [self showStatus:message];
    [self updateAirPlayRoute];
}

- (void)cancelAirPlayPreparation:(uint64_t)token {
    if (self.airPlayPreparing && self.airPlayCastToken == token) [self detachAirPlay];
}

- (BOOL)hasAirPlay { return self.airPlayPlayer != nil; }

- (BOOL)hasEstablishedAirPlay {
    return self.airPlayPlayer && (self.airPlayWasExternal || self.airPlayPlayer.externalPlaybackActive);
}

- (BOOL)allowsAirPlay {
    return !self.retired && !self.restricted && !self.lockHidden &&
        ([self protectedDataAvailable] || [self hasEstablishedAirPlay]) &&
        self.airPlayAllowed && self.airPlayAllowed() &&
        (![self hasAirPlay] || (self.airPlayCastToken &&
            [self castOutput:LGCastAirPlay action:LGCastCheck token:self.airPlayCastToken]));
}

- (int64_t)airPlayTime:(CMTime)time {
    double seconds = CMTimeGetSeconds(time);
    return isfinite(seconds) && seconds >= 0 && seconds < 1e7 ? llround(seconds * 1000) : -1;
}

- (BOOL)beginAirPlay:(AVPlayer *)player URL:(NSURL *)url title:(NSString *)title {
    if (!self.airPlayPreparing || !self.airPlayCastToken ||
        ![self castOutput:LGCastAirPlay action:LGCastCheck token:self.airPlayCastToken] ||
        [self hasAirPlay] || ![self protectedDataAvailable] ||
        UIApplication.sharedApplication.applicationState != UIApplicationStateActive ||
        ![self allowsAirPlay] || ![self canPlay:NO] ||
        self.pipActive || self.casting || ![self hasAirPlayAudioRoute]) return NO;
    int64_t position = [self positionMilliseconds];
    self.airPlayChapters = [self chapterRows];
    self.airPlayRecovered = NO;
    self.airPlayResumeLocal |= self.playRequested;
    self.airPlayLocalAudioNumber = [self localAudioNumber];
    [self pause];  // Silence VLC before handing the same timeline to AVKit.
    [self moveVideoToExternalHost:nil];
    [self clearPausePresentation];
    self.movie.hidden = YES;
    self.ended = NO;
    AVMutableMetadataItem *name = [AVMutableMetadataItem new];
    name.identifier = AVMetadataCommonIdentifierTitle;
    name.value = title;
    self.airPlayPlayer = player;
    [self startPlaybackMonitoring];
    self.airPlayPlayer.allowsExternalPlayback = YES;
    // With Screen Mirroring active, AVKit otherwise leaves the movie in the
    // mirrored app and never starts external playback. It returns the TV to
    // mirroring when this player releases the route.
    self.airPlayPlayer.usesExternalPlaybackWhileExternalScreenIsActive = YES;
    if (@available(iOS 15.0, *)) self.airPlayPlayer.audiovisualBackgroundPlaybackPolicy =
        AVPlayerAudiovisualBackgroundPlaybackPolicyContinuesIfPossible;
    [self installAirPlayItemAtURL:url metadata:@[name] position:position];
    self.airPlayController = [AVPlayerViewController new];
    // The AVKit surface is concealed locally below; keep its system playback
    // controls enabled for native transport and media-selection integration.
    self.airPlayController.showsPlaybackControls = YES;
    self.airPlayController.allowsPictureInPicturePlayback = NO;
    self.airPlayController.player = player;
    [self addChildViewController:self.airPlayController];
    UIView *surface = self.airPlayController.view;
    surface.userInteractionEnabled = NO;
    surface.alpha = 0;
    surface.accessibilityElementsHidden = YES;
    surface.frame = self.inlineMovie.bounds;
    surface.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    [self.inlineMovie addSubview:surface];
    [self.airPlayController didMoveToParentViewController:self];

    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(airPlayRateChanged:)
        name:AVPlayerRateDidChangeNotification object:player];
    [self applyPictureSize];
    [self showStatus:@"Connecting to TV…"];
    [self startAirPlayPlayback];
    if (self.playRequested) {
        self.airPlayPreparing = NO;
        [self refreshAirPlayPicker];
        return YES;
    }
    [self detachAirPlay];
    [self revealSurface];
    return NO;
}

- (void)installAirPlayItemAtURL:(NSURL *)url metadata:(NSArray<AVMetadataItem *> *)metadata
                      position:(int64_t)position {
    self.airPlayStartPosition = self.airPlayConfirmedPosition = self.airPlayClock = position;
    self.airPlaySeekTarget = position > 0 ? position : -1;
    self.airPlaySeekDeadline = self.airPlayRouteLossDeadline = 0;
    self.airPlayStartDeadline = 0;
    self.airPlaySeekPending = self.airPlayChapterSeek = NO;
    self.airPlayItemFailed = self.airPlayLockPlaybackIntent = NO;
    self.airPlayAdvanced = self.airPlayWasExternal = self.airPlaySystemPaused = self.airPlaySawTransport = NO;
    self.airPlayLastProgress = self.airPlayLastPoll = NSProcessInfo.processInfo.systemUptime;
    self.airPlayStallGraceUntil = 0;
    self.airPlayTraceState = nil;
    AVURLAsset *asset = [AVURLAsset URLAssetWithURL:url
        options:@{AVURLAssetReferenceRestrictionsKey: @(AVAssetReferenceRestrictionForbidAll)}];
    AVPlayerItem *item = [AVPlayerItem playerItemWithAsset:asset];
    item.externalMetadata = metadata;
    self.airPlayPlayer.muted = YES;
    [self.airPlayPlayer replaceCurrentItemWithPlayerItem:item];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(airPlayEnded:)
        name:AVPlayerItemDidPlayToEndTimeNotification object:item];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(airPlayFailed:)
        name:AVPlayerItemFailedToPlayToEndTimeNotification object:item];
    [self loadAirPlayTrackGroups:item];
    if (!self.airPlayChapters.count && !self.chaptersInvalidated) {
        __weak LGVideoController *owner = self;
        __weak AVPlayerItem *routeItem = item;
        [asset loadChapterMetadataGroupsBestMatchingPreferredLanguages:NSLocale.preferredLanguages
            completionHandler:^(NSArray<AVTimedMetadataGroup *> *groups, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                AVPlayerItem *current = routeItem;
                LGVideoController *controller = owner;
                if (!current || controller.retired || controller.chaptersInvalidated ||
                    controller.airPlayPlayer.currentItem != current) return;
                NSMutableDictionary *chapters = [NSMutableDictionary dictionary];
                for (AVTimedMetadataGroup *group in groups) {
                    int64_t start = [controller airPlayTime:group.timeRange.start];
                    if (start < 0) continue;
                    NSString *title = [AVMetadataItem metadataItemsFromArray:group.items
                        filteredByIdentifier:AVMetadataCommonIdentifierTitle].firstObject.stringValue;
                    chapters[@(start)] = title.length ? title :
                        [NSString stringWithFormat:@"Chapter %lu", (unsigned long)chapters.count + 1];
                }
                controller.airPlayChapters = chapters;
                [controller updateChapterMarkers:[controller durationMilliseconds]];
            });
        }];
    }
}

- (void)removeAirPlayItemObservers {
    AVPlayerItem *item = self.airPlayPlayer.currentItem;
    if (!item) return;
    self.airPlaySeekGeneration++;
    [NSNotificationCenter.defaultCenter removeObserver:self name:AVPlayerItemDidPlayToEndTimeNotification object:item];
    [NSNotificationCenter.defaultCenter removeObserver:self name:AVPlayerItemFailedToPlayToEndTimeNotification object:item];
    [NSNotificationCenter.defaultCenter removeObserver:self name:AVPlayerItemMediaSelectionDidChangeNotification object:item];
    self.airPlayTrackGroups = nil;
    self.airPlayTrackSelections = nil;
    [item cancelPendingSeeks];
}

- (void)startAirPlayPlayback {
    if (self.controlsLocked || ![self allowsAirPlay] || ![self canPlay:NO] ||
        !self.requestPlay || !self.requestPlay() || ![self canPlay:NO]) return;
    if (self.airPlayWasExternal && !self.airPlayPlayer.externalPlaybackActive && !self.airPlayPickerOpen &&
        [self protectedDataAvailable] && UIApplication.sharedApplication.applicationState == UIApplicationStateActive) {
        // A retained item can outlive the TV's playback screen. Resume at its
        // last confirmed position through a new player after releasing it.
        [self detachAirPlay];
        [self revealSurface];
        [self waitForSelectedAirPlayRoute];
        return;
    }
    self.playRequested = YES;
    if (![self protectedDataAvailable]) self.airPlayLockPlaybackIntent = YES;
    self.airPlaySystemPaused = NO;
    self.airPlayLastProgress = NSProcessInfo.processInfo.systemUptime;
    if (!self.airPlayAdvanced) self.airPlayStartDeadline = self.airPlayLastProgress + 45;
    if (self.ended) {
        self.seekBookmark = -1;
        self.seekAtEnd = NO;
        [self seekAirPlay:0];
    }
    // Starting playback initiates the receiver handoff. Waiting for the resume
    // seek first can deadlock that handoff on large HLS inputs. Pending seeks
    // keep output muted until AVKit has positioned the receiver.
    [self playAirPlayAtRequestedRate];
    [self updatePlayButton];
}

- (void)seekAirPlay:(int64_t)target {
    [self seekAirPlay:target chapter:NO rememberPosition:NO];
}

- (void)seekAirPlay:(int64_t)target chapter:(BOOL)chapter rememberPosition:(BOOL)remember {
    if (self.controlsLocked || ![self allowsAirPlay] || ![self canPlay:NO]) return;
    int64_t duration = [self durationMilliseconds];
    if (remember) [self rememberSeek:target duration:duration];
    self.airPlaySeekTarget = duration > 0 ? MIN(MAX(0, target), duration - 1) : MAX(0, target);
    self.airPlayChapterSeek = chapter;
    if (!self.airPlayWasExternal) self.airPlayStartPosition = self.airPlaySeekTarget;
    self.ended = NO;
    self.airPlaySeekDeadline = NSProcessInfo.processInfo.systemUptime + 20;
    if (self.airPlayPlayer.currentItem.status == AVPlayerItemStatusReadyToPlay) {
        [self submitAirPlaySeek];
    } else if (self.airPlaySeekPending) {
        self.airPlaySeekGeneration++;
        self.airPlaySeekPending = NO;
        [self.airPlayPlayer.currentItem cancelPendingSeeks];
    }
    [self updateTimeline];
}

- (void)submitAirPlaySeek {
    int64_t target = self.airPlaySeekTarget;
    self.airPlaySeekPending = YES;
    if (self.airPlaySeekDeadline <= 0) self.airPlaySeekDeadline = NSProcessInfo.processInfo.systemUptime + 20;
    NSUInteger generation = ++self.airPlaySeekGeneration;
    __weak LGVideoController *owner = self;
    CMTime toleranceBefore = self.airPlayChapterSeek ? kCMTimeZero : CMTimeMake(250, 1000);
    [self.airPlayPlayer seekToTime:CMTimeMake(target, 1000) toleranceBefore:toleranceBefore
        toleranceAfter:CMTimeMake(250, 1000) completionHandler:^(BOOL finished) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!owner.airPlayPlayer || owner.airPlaySeekGeneration != generation) return;
            owner.airPlaySeekPending = NO;
            owner.airPlaySeekDeadline = 0;
            owner.airPlaySeekTarget = -1;
            // AVKit/receiver controls pause AVPlayer directly. A seek can finish
            // before the next timeline tick observes that pause; never replay it
            // from stale phone-side intent (including an interrupted seek).
            if (owner.airPlayPlayer.timeControlStatus == AVPlayerTimeControlStatusPaused &&
                !owner.airPlaySystemPaused)
                owner.playRequested = NO;
            if (!finished && owner.playRequested && owner.airPlayPlayer.externalPlaybackActive &&
                !owner.airPlayAdvanced && target == owner.airPlayStartPosition) {
                owner.airPlaySeekTarget = target;
                owner.airPlaySeekDeadline = NSProcessInfo.processInfo.systemUptime;
                [owner recoverAirPlay:@"initial-seek-failed"];
                return;
            }
            int64_t current = [owner airPlayTime:owner.airPlayPlayer.currentTime];
            if (finished && current >= 0) owner.airPlayConfirmedPosition = current;
            owner.airPlayClock = current;
            owner.airPlayLastProgress = NSProcessInfo.processInfo.systemUptime;
            [owner updateTimeline];
            if (finished && owner.airPlayStartDeadline > 0)
                owner.airPlayStartDeadline = MAX(owner.airPlayStartDeadline, owner.airPlayLastProgress + 15);
            if (!finished) [owner showStatus:@"The TV couldn’t seek to that position. Try the timeline again."];
            if (owner.playRequested && !owner.airPlaySystemPaused && [owner allowsAirPlay] && [owner canPlay:NO])
                [owner playAirPlayAtRequestedRate];
            [owner updatePlayButton];
        });
    }];
}

- (void)restoreAirPlayTrackGroup:(AVMediaSelectionGroup *)group item:(AVPlayerItem *)item subtitles:(BOOL)text {
    NSString *field = LGAirPlayTrackField(text);
    NSString *saved = [self playbackOptions][field];
    AVMediaSelectionOption *local = nil;
    if (!text && self.airPlayLocalAudioNumber > 0) {
        // Continue the stream that was playing on this device. Only the first
        // load uses it; a recovery keeps the TV-side choice saved below.
        NSInteger number = self.airPlayLocalAudioNumber;
        self.airPlayLocalAudioNumber = 0;
        for (AVMediaSelectionOption *option in [AVMediaSelectionGroup playableMediaSelectionOptionsFromArray:group.options])
            if (LGAirPlayAudioNumber(option, group) == number) { local = option; break; }
    }
    if (local) {
        [item selectMediaOption:local inMediaSelectionGroup:group];
        NSString *key = LGAirPlayTrackKey(local, group, NO);
        if (key && ![key isEqual:saved]) [self setting:field value:key];
    } else if ([saved isKindOfClass:NSString.class] && saved.length) {
        if (text && group.allowsEmptySelection && [saved isEqualToString:@"off"])
            [item selectMediaOption:nil inMediaSelectionGroup:group];
        else {
            for (AVMediaSelectionOption *option in [AVMediaSelectionGroup playableMediaSelectionOptionsFromArray:group.options]) {
                if (![saved isEqualToString:LGAirPlayTrackKey(option, group, text)]) continue;
                [item selectMediaOption:option inMediaSelectionGroup:group];
                break;
            }
        }
    }
    self.airPlayTrackGroups[field] = group;
    AVMediaSelectionOption *selected = [item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:group];
    self.airPlayTrackSelections[field] = LGAirPlayTrackKey(selected, group, text) ?: @"";
}

- (void)loadAirPlayTrackGroups:(AVPlayerItem *)item {
    self.airPlayTrackGroups = [NSMutableDictionary dictionary];
    self.airPlayTrackSelections = [NSMutableDictionary dictionary];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(airPlayTrackSelectionChanged:)
        name:AVPlayerItemMediaSelectionDidChangeNotification object:item];
    __weak LGVideoController *owner = self;
    __weak AVPlayerItem *pending = item;
    for (AVMediaCharacteristic characteristic in @[AVMediaCharacteristicAudible, AVMediaCharacteristicLegible]) {
        BOOL text = [characteristic isEqualToString:AVMediaCharacteristicLegible];
        [item.asset loadMediaSelectionGroupForMediaCharacteristic:characteristic
            completionHandler:^(AVMediaSelectionGroup *group, NSError *error) {
                dispatch_async(dispatch_get_main_queue(), ^{
                    LGVideoController *controller = owner;
                    AVPlayerItem *current = pending;
                    if (group && current && current == controller.airPlayPlayer.currentItem &&
                        [controller allowsAirPlay])
                        [controller restoreAirPlayTrackGroup:group item:current subtitles:text];
                });
            }];
    }
}

- (void)sampleAirPlayTrackSelection:(AVPlayerItem *)item publish:(BOOL)publish {
    for (NSNumber *textValue in @[@NO, @YES]) {
        BOOL text = textValue.boolValue;
        NSString *field = LGAirPlayTrackField(text);
        AVMediaSelectionGroup *group = self.airPlayTrackGroups[field];
        if (!group) continue;
        AVMediaSelectionOption *option = [item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:group];
        NSString *key = LGAirPlayTrackKey(option, group, text);
        if (!key || [key isEqualToString:self.airPlayTrackSelections[field]]) continue;
        self.airPlayTrackSelections[field] = key;
        if (publish && ![key isEqual:[self playbackOptions][field]]) [self setting:field value:key];
    }
}

- (void)airPlayTrackSelectionChanged:(NSNotification *)notification {
    __weak LGVideoController *owner = self;
    dispatch_async(dispatch_get_main_queue(), ^{
        LGVideoController *controller = owner;
        AVPlayerItem *item = notification.object;
        if (item == controller.airPlayPlayer.currentItem && controller.airPlayWasExternal &&
            controller.airPlayPlayer.externalPlaybackActive && !controller.controlsLocked &&
            [controller allowsAirPlay] && [controller canPlay:NO])
            [controller sampleAirPlayTrackSelection:item publish:YES];
    });
}

- (void)selectAirPlayTrack:(AVMediaSelectionOption *)option group:(AVMediaSelectionGroup *)group
                     item:(AVPlayerItem *)item subtitles:(BOOL)text {
    if (item != self.airPlayPlayer.currentItem || self.controlsLocked ||
        ![self allowsAirPlay] || ![self canPlay:NO]) return;
    [item selectMediaOption:option inMediaSelectionGroup:group];
    NSString *key = LGAirPlayTrackKey(option, group, text);
    if (key) [self setting:LGAirPlayTrackField(text) value:key];
}

- (void)showAirPlayTracks:(id)sender subtitles:(BOOL)text {
    if (self.controlsLocked || ![self allowsAirPlay] || ![self canPlay:NO]) return;
    AVPlayerItem *item = self.airPlayPlayer.currentItem;
    if (item.status != AVPlayerItemStatusReadyToPlay) {
        [self showStatus:@"AirPlay is loading tracks. Try again in a moment."];
        return;
    }
    [self setControlsShown:YES];
    AVMediaCharacteristic characteristic = text ? AVMediaCharacteristicLegible : AVMediaCharacteristicAudible;
    __weak LGVideoController *owner = self;
    [item.asset loadMediaSelectionGroupForMediaCharacteristic:characteristic
        completionHandler:^(AVMediaSelectionGroup *group, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                LGVideoController *controller = owner;
                if (!controller || item != controller.airPlayPlayer.currentItem ||
                    controller.controlsLocked || ![controller allowsAirPlay] || ![controller canPlay:NO]) return;
                UIAlertController *menu = [controller menu:text ? @"TV subtitles" : @"TV audio tracks" sender:sender];
                AVMediaSelectionOption *selected = group ? [item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:group] : nil;
                if (text && group.allowsEmptySelection) {
                    NSString *label = selected ? @"Subtitles off" : @"✓ Subtitles off";
                    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:label style:UIAlertActionStyleDefault
                        handler:^(UIAlertAction *action) {
                            [owner selectAirPlayTrack:nil group:group item:item subtitles:YES];
                        }]];
                }
                NSArray *playable = [AVMediaSelectionGroup playableMediaSelectionOptionsFromArray:group.options ?: @[]];
                NSUInteger number = 0;
                for (AVMediaSelectionOption *option in playable) {
                    number++;
                    NSString *label = option.displayName;
                    // MKV rendition names already include compact codec/channel
                    // details. Other AVKit assets expose language and subtype.
                    if (!text && [label rangeOfString:@"^#[0-9]+ · " options:NSRegularExpressionSearch].location == NSNotFound) {
                        NSString *code = option.extendedLanguageTag ?: option.locale.languageCode ?: @"";
                        NSString *language = code.length && ![code isEqualToString:@"und"] ?
                            ([NSLocale.currentLocale localizedStringForLanguageCode:code] ?: code) : @"";
                        uint32_t subtype = [option.mediaSubTypes.firstObject unsignedIntValue];
                        char fourcc[] = {(char)(subtype >> 24), (char)(subtype >> 16), (char)(subtype >> 8), (char)subtype, 0};
                        NSString *codec = subtype ? [NSString stringWithUTF8String:fourcc] : @"";
                        label = LGVideoAudioLabel(number, @[language, label ?: @""], codec, 0, 0);
                    }
                    if ([option isEqual:selected]) label = [@"✓ " stringByAppendingString:label];
                    [menu lg_videoAddAction:[UIAlertAction lg_videoActionWithTitle:label style:UIAlertActionStyleDefault
                        handler:^(UIAlertAction *action) {
                            [owner selectAirPlayTrack:option group:group item:item subtitles:text];
                        }]];
                }
                if (!playable.count) menu.message = error ? @"AirPlay couldn’t load the tracks." :
                    (text ? @"No compatible text subtitles are available for this video." : @"No alternate compatible audio tracks are available.");
                [controller presentPlaybackDialog:menu];
            });
        }];
}

- (void)traceAirPlay:(NSString *)event {
    AVPlayer *player = self.airPlayPlayer;
    if (!player) return;
    AVPlayerItem *item = player.currentItem;
    UIWindowScene *scene = self.viewIfLoaded.window.windowScene;
    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    NSString *state = [NSString stringWithFormat:
        @"control=%ld waiting=%@ item=%ld external=%d audioRoute=%d empty=%d likely=%d seeking=%d requested=%d app=%ld scene=%ld protectedData=%d",
        (long)player.timeControlStatus, player.reasonForWaitingToPlay ?: @"none", (long)item.status,
        player.externalPlaybackActive, [self hasAirPlayAudioRoute], item.playbackBufferEmpty,
        item.playbackLikelyToKeepUp, self.airPlaySeekTarget >= 0, self.playRequested,
        (long)UIApplication.sharedApplication.applicationState, scene ? (long)scene.activationState : -1L,
        [self protectedDataAvailable]];
    if (!event && [self.airPlayTraceState isEqualToString:state] && now - self.airPlayLastTrace < 30) return;
    self.airPlayTraceState = state;
    self.airPlayLastTrace = now;
    // These diagnostics contain playback state without media or receiver identifiers.
    os_log(OS_LOG_DEFAULT, "[VideoAirPlay] %{public}@ uptime=%.1f clock=%lld confirmed=%lld lastAdvanceAge=%.1f %{public}@",
        event ?: @"sample", now, [self airPlayTime:player.currentTime], self.airPlayConfirmedPosition,
        now - self.airPlayLastProgress, state);
    if (self.airPlaySourceTrace) self.airPlaySourceTrace();
}

- (void)logAirPlaySource:(NSString *)diagnostics {
    os_log(OS_LOG_DEFAULT, "[VideoAirPlay] HLS %{public}@", diagnostics);
}

- (void)airPlayRateChanged:(NSNotification *)note {
    AVPlayer *player = note.object;
    AVPlayerItem *item = player.currentItem;
    NSString *reason = note.userInfo[AVPlayerRateDidChangeReasonKey];
    dispatch_async(dispatch_get_main_queue(), ^{
        if (player != self.airPlayPlayer || item != player.currentItem) return;
        if ([reason isEqualToString:AVPlayerRateDidChangeReasonAppBackgrounded] ||
            [reason isEqualToString:AVPlayerRateDidChangeReasonSetRateFailed]) {
            self.airPlaySystemPaused = self.playRequested;
        } else if ([reason isEqualToString:AVPlayerRateDidChangeReasonSetRateCalled]) {
            self.airPlaySystemPaused = NO;
            if (player.externalPlaybackActive && player.timeControlStatus == AVPlayerTimeControlStatusPaused) {
                self.airPlaySawTransport = YES; // An explicit rate change can pause before the first frame.
                self.airPlayLockPlaybackIntent = NO;
            }
        }
        [self traceAirPlay:[@"rate-change " stringByAppendingString:reason ?: @"unspecified"]];
    });
}

- (void)airPlayEnded:(NSNotification *)note {
    dispatch_async(dispatch_get_main_queue(), ^{
        AVPlayerItem *item = self.airPlayPlayer.currentItem;
        if (note.object != item || self.airPlayItemFailed || item.status == AVPlayerItemStatusFailed) return;
        self.ended = YES;
        self.playRequested = NO;
        self.airPlayStartDeadline = 0;
        [self traceAirPlay:@"ended"];
        [self emitCommand:@"ended" value:@""];
        [self updateTimeline];
    });
}

- (void)airPlayFailed:(NSNotification *)note {
    dispatch_async(dispatch_get_main_queue(), ^{
        if (note.object != self.airPlayPlayer.currentItem) return;
        NSError *error = note.userInfo[AVPlayerItemFailedToPlayToEndTimeErrorKey];
        NSError *underlying = error.userInfo[NSUnderlyingErrorKey];
        NSLog(@"[VideoAirPlay] playback failed domain=%@ code=%ld underlying=%@/%ld",
            error.domain, (long)error.code, underlying.domain, (long)underlying.code);
        // AVKit can follow this failure with an end event while the item remains
        // ready. Keep the confirmed position and play intent until wake.
        self.airPlayItemFailed = YES;
        self.airPlaySeekGeneration++;
        if (![self protectedDataAvailable] && self.airPlayLockPlaybackIntent && !self.ended)
            self.playRequested = YES;
        [self recoverAirPlay:@"item-failed"];
    });
}

- (void)updateAirPlay {
    AVPlayer *player = self.airPlayPlayer;
    if (![self allowsAirPlay]) {
        [self stopAirPlayForAccessChange];
        return;
    }
    if (![self canPlay:NO]) {
        if (self.playRequested) [self pause];
        return;
    }
    if (self.airPlayItemFailed) {
        [self recoverAirPlay:@"item-failed"];
        return;
    }

    NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
    if (self.airPlayAdvanced && self.airPlayLastPoll > 0 && now - self.airPlayLastPoll > 3) {
        // AVKit may need a fresh sample after this process was suspended.
        self.airPlayStallGraceUntil = now + 5;
        self.airPlayRouteLossDeadline = 0;
    }
    self.airPlayLastPoll = now;
    BOOL external = player.externalPlaybackActive;
    BOOL audioRoute = [self hasAirPlayAudioRoute];
    [self traceAirPlay:nil];
    if (!external) {
        player.muted = YES;
        if (self.airPlayWasExternal && !audioRoute &&
            (self.airPlayPickerOpen || self.airPlayRouteDeadline > now)) {
            [self finishAirPlayWithMessage:nil]; // User switched to this device in the picker.
            return;
        }
        if (self.airPlayWasExternal || !audioRoute) {
            if (self.airPlayRouteLossDeadline <= 0) self.airPlayRouteLossDeadline = now + 3;
            if (now >= self.airPlayRouteLossDeadline) [self recoverAirPlay:@"route-lost"];
            return;
        }
    }
    self.airPlayRouteLossDeadline = 0;
    if (player.status == AVPlayerStatusFailed || player.currentItem.status == AVPlayerItemStatusFailed) {
        NSError *error = player.currentItem.error ?: player.error;
        NSLog(@"[VideoAirPlay] failed domain=%@ code=%ld", error.domain, (long)error.code);
        [self recoverAirPlay:@"player-or-item-failed"];
        return;
    }

    BOOL itemReady = player.currentItem.status == AVPlayerItemStatusReadyToPlay;
    BOOL ready = external && itemReady;
    if (ready && !self.airPlayWasExternal) {
        self.airPlayWasExternal = YES;
        [self castOutput:LGCastAirPlay action:LGCastActive token:self.airPlayCastToken];
        [self sampleAirPlayTrackSelection:player.currentItem publish:NO];
        [self applyAirPlayPlaybackOptions];
        if (self.airPlaySeekTarget < 0 &&
            llabs([self airPlayTime:player.currentTime] - self.airPlayStartPosition) > 250)
            [self seekAirPlay:self.airPlayStartPosition];
    }
    if (ready && !self.ended) {
        if (player.timeControlStatus == AVPlayerTimeControlStatusPaused) {
            if (!self.airPlaySystemPaused && self.airPlaySawTransport) {
                self.playRequested = NO;
                self.airPlayStartDeadline = 0;
            }
        } else {
            self.airPlaySawTransport = YES;
            self.airPlaySystemPaused = NO;
            if (!self.playRequested) {
                self.airPlayLastProgress = now;
                if (!self.airPlayAdvanced) self.airPlayStartDeadline = now + 45;
            }
            self.playRequested = YES;
        }
    } else if (ready && self.ended && player.timeControlStatus == AVPlayerTimeControlStatusPlaying &&
               [self airPlayTime:player.currentTime] < self.airPlayConfirmedPosition) {
        self.ended = NO; // Replay from the receiver's transport.
        self.playRequested = YES;
        self.airPlayLastProgress = now;
    }
    if (self.airPlaySeekDeadline > 0 && now >= self.airPlaySeekDeadline) {
        [self recoverAirPlay:@"seek-timeout"];
        return;
    }
    if (self.airPlaySeekTarget >= 0 && !self.airPlaySeekPending && itemReady) [self submitAirPlaySeek];

    if (ready && self.airPlaySeekTarget < 0 && self.playRequested &&
        player.timeControlStatus == AVPlayerTimeControlStatusPlaying) {
        int64_t current = [self airPlayTime:player.currentTime];
        if (current >= 0 && current > self.airPlayClock && self.airPlayClock >= 0) {
            if (!self.airPlayAdvanced) {
                self.airPlayPicker.accessibilityValue = @"Playing on TV";
                [self showStatus:@""];
            }
            self.airPlayAdvanced = YES;
            self.airPlayStartDeadline = 0;
            self.airPlayLastProgress = now;
            self.airPlayConfirmedPosition = current;
            self.seekBookmark = -1;
            if (![self protectedDataAvailable]) self.airPlayLockPlaybackIntent = YES;
        }
        if (current >= 0) self.airPlayClock = current;
    }
    if (self.playRequested && !self.ended && self.airPlaySeekTarget < 0 &&
        ((self.airPlayStartDeadline > 0 && now >= self.airPlayStartDeadline) ||
         (self.airPlayAdvanced && now - self.airPlayLastProgress >= 15 && now >= self.airPlayStallGraceUntil))) {
        [self recoverAirPlay:self.airPlayAdvanced ? @"playhead-stalled" : @"start-timeout"];
        return;
    }
    player.muted = !ready || self.airPlaySeekTarget >= 0 || self.resumeMuted;
    [self updatePlayButton];
}

- (void)stopAirPlayForAccessChange {
    [self traceAirPlay:@"access-revoked"];
    if (self.restricted) {
        [self suspendForLock];
    } else {
        [self detachAirPlay];
        [self revealSurface];
        [self showStatus:@"AirPlay access changed. Press Play to continue on this device."];
    }
}

- (void)recoverAirPlay:(NSString *)reason {
    if (![self allowsAirPlay]) {
        [self stopAirPlayForAccessChange];
        return;
    }
    // The OS can suspend the app. Keep the established item through a lock and
    // evaluate a new handoff when the app can present controls again.
    if ([self hasEstablishedAirPlay] && (self.airPlayItemFailed || self.airPlayPlayer.externalPlaybackActive || [self hasAirPlayAudioRoute]) &&
        (![self protectedDataAvailable] || UIApplication.sharedApplication.applicationState != UIApplicationStateActive)) return;

    [self traceAirPlay:reason];
    AVPlayer *player = self.airPlayPlayer;
    AVPlayerItem *item = player.currentItem;
    AVURLAsset *asset = [item.asset isKindOfClass:AVURLAsset.class] ? (AVURLAsset *)item.asset : nil;
    if (!self.airPlayRecovered && self.playRequested && !self.ended && !self.airPlayPickerOpen &&
        [self protectedDataAvailable] && UIApplication.sharedApplication.applicationState == UIApplicationStateActive &&
        [self canPlay:NO] && (player.externalPlaybackActive || [self hasAirPlayAudioRoute]) &&
        player.status != AVPlayerStatusFailed && asset.URL) {
        self.airPlayRecovered = YES;
        int64_t position = self.airPlayConfirmedPosition;
        [self removeAirPlayItemObservers];
        self.playRequested = NO;
        player.muted = YES;
        [player pause];
        // Keep the selected route and the authorized source alive for one
        // fresh item. An explicit retry after teardown also rebuilds the source.
        [self installAirPlayItemAtURL:asset.URL metadata:item.externalMetadata position:position];
        self.airPlayPicker.accessibilityValue = @"Connecting";
        [self showStatus:@"Reconnecting to TV…"];
        [self startAirPlayPlayback];
        if (self.playRequested) return;
    }
    [self finishAirPlayWithMessage:@"AirPlay stopped."];
}

- (void)finishAirPlayWithMessage:(NSString *)message {
    BOOL resume = !message && (self.airPlayWasExternal ? self.playRequested : self.airPlayResumeLocal);
    [self detachAirPlay];
    self.airPlayResumeLocal = resume;
    [self revealSurface];
    if ([self hasAirPlayAudioRoute]) {
        [self showStatus:message.length ? [NSString stringWithFormat:@"%@ %@", message, LGAirPlaySelectedPrompt] : LGAirPlaySelectedPrompt];
    } else {
        [self updateAirPlayRoute];
        if (message.length)
            [self showStatus:[message stringByAppendingString:@" Press Play to continue on this device."]];
    }
}

- (void)detachAirPlay {
    uint64_t token = self.airPlayCastToken;
    if (token) {
        self.airPlayRetiringToken = token;
        self.airPlayCastToken = 0;
        [self castOutput:LGCastAirPlay action:LGCastRetire token:token];
    }
    self.airPlayPreparing = NO;
    self.airPlayRouteDeadline = 0;
    self.airPlayResumeLocal = self.airPlayHandoffPending = NO;
    AVPlayer *player = self.airPlayPlayer;
    if (!player) {
        [self completeAirPlayDetach];
        return;
    }
    self.startMilliseconds = self.ended ? 0 : self.airPlayConfirmedPosition;
    self.lastPosition = self.startMilliseconds;
    AVMediaSelectionGroup *audioGroup = self.airPlayTrackGroups[LGAirPlayTrackField(NO)];
    NSInteger audioNumber = self.airPlayWasExternal && audioGroup ? LGAirPlayAudioNumber(
        [player.currentItem.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:audioGroup], audioGroup) : 0;
    [self removeAirPlayItemObservers];
    self.airPlaySeekPending = NO;
    self.airPlayItemFailed = self.airPlayLockPlaybackIntent = NO;
    self.airPlaySeekTarget = -1;
    self.airPlaySeekDeadline = self.airPlayStartDeadline = self.airPlayRouteLossDeadline = 0;
    [NSNotificationCenter.defaultCenter removeObserver:self name:AVPlayerRateDidChangeNotification object:player];
    player.muted = YES;
    [player pause];
    self.airPlayController.player = nil;
    [self.airPlayController willMoveToParentViewController:nil];
    [self.airPlayController.view removeFromSuperview];
    [self.airPlayController removeFromParentViewController];
    self.airPlayController = nil;
    player.allowsExternalPlayback = NO;
    [player replaceCurrentItemWithPlayerItem:nil];
    self.airPlayPlayer = nil;
    self.airPlayChapters = nil;
    self.airPlayPicker.accessibilityValue = nil;
    self.localAudioNeedsRefresh = YES;
    self.playRequested = NO;
    self.airPlayLocalAudioNumber = 0;
    if (!self.retired) {
        [self showStatus:@""];
        [self restoreLocalAudioNumber:audioNumber];
    }
    [self completeAirPlayDetach];
}

- (void)completeAirPlayDetach {
    uint64_t token = self.airPlayRetiringToken;
    if (!token || self.airPlayPickerOpen || self.retired) return;
    self.airPlayRetiringToken = 0;
    [self emitCommand:@"airplayDetached" value:[NSString stringWithFormat:@"%llu", (unsigned long long)token]];
}
@end
