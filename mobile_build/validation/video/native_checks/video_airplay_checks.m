// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

// Production controller with deterministic receiver events, plus real VLC audio.
// No physical route is changed by this simulator regression fixture.
@interface LGReceiverItem : AVPlayerItem
@property(nonatomic) AVPlayerItemStatus fixtureStatus;
@end
@implementation LGReceiverItem
- (AVPlayerItemStatus)status { return self.fixtureStatus; }
@end
@interface LGReceiverPlayer : AVPlayer
@property(nonatomic, strong) LGReceiverItem *fixtureItem;
@property(nonatomic) BOOL fixtureExternal;
@property(nonatomic) AVPlayerTimeControlStatus fixtureControl;
@property(nonatomic) NSUInteger playCalls;
@property(nonatomic, strong) NSMutableArray *seeks;
@property(nonatomic) CMTime lastSeekTime, lastSeekToleranceBefore;
@property(nonatomic) CMTime fixtureTime;
@end
@implementation LGReceiverPlayer
- (AVPlayerItem *)currentItem { return self.fixtureItem; }
- (AVPlayerStatus)status { return AVPlayerStatusReadyToPlay; }
- (BOOL)isExternalPlaybackActive { return self.fixtureExternal; }
- (AVPlayerTimeControlStatus)timeControlStatus { return self.fixtureControl; }
- (CMTime)currentTime { return self.fixtureTime; }
- (void)play { self.playCalls++; self.fixtureControl = AVPlayerTimeControlStatusWaitingToPlayAtSpecifiedRate; }
- (void)pause { self.fixtureControl = AVPlayerTimeControlStatusPaused; }
- (void)replaceCurrentItemWithPlayerItem:(AVPlayerItem *)item { self.fixtureItem = (id)item; }
- (void)seekToTime:(CMTime)time toleranceBefore:(CMTime)before toleranceAfter:(CMTime)after completionHandler:(void (^)(BOOL))completion {
    self.lastSeekTime = time;
    self.lastSeekToleranceBefore = before;
    [self.seeks addObject:[completion copy]];
}
@end
@interface LGVideoRouteProbe : LGVideoController
@property(nonatomic) BOOL fixtureRoute;
@property(nonatomic) BOOL fixtureDataUnavailable;
@end
@implementation LGVideoRouteProbe
- (NSString *)airPlayAudioRoute { return self.fixtureRoute ? @"fixture-route" : nil; }
- (BOOL)protectedDataAvailable { return !self.fixtureDataUnavailable; }
@end
@interface LGVideoAirPlayChecks : UIResponder <UIApplicationDelegate, UIWindowSceneDelegate, AVPlayerItemLegibleOutputPushDelegate>
@property(nonatomic, strong) UIWindow *window;
@property(nonatomic, strong) LGVideoRouteProbe *video;
@property(nonatomic, strong) NSMutableArray *samples;
@property(nonatomic) BOOL completed;
@property(nonatomic, strong) AVPlayer *hlsPlayer;
@property(nonatomic, copy) NSString *lastCaption;
@property(nonatomic, strong) AVPlayerItemVideoOutput *tailVideoOutput;
@property(nonatomic) NSInteger tailStage;
@property(nonatomic) BOOL tailEnded;
@property(nonatomic, strong) id tailEndObserver;
@property(nonatomic) NSTimeInterval tailPausedAt;
@property(nonatomic) double tailHeld;
@end
@implementation LGVideoAirPlayChecks
- (void)finish:(NSString *)error {
    if (self.completed) return;
    self.completed = YES;
    NSString *directory = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    [NSFileManager.defaultManager createDirectoryAtPath:directory withIntermediateDirectories:YES attributes:nil error:nil];
    UIGraphicsImageRenderer *renderer = [[UIGraphicsImageRenderer alloc] initWithBounds:self.window.bounds];
    UIImage *image = [renderer imageWithActions:^(UIGraphicsImageRendererContext *context) {
        [self.window drawViewHierarchyInRect:self.window.bounds afterScreenUpdates:YES];
    }];
    [UIImagePNGRepresentation(image) writeToFile:[directory stringByAppendingPathComponent:@"airplay-controls.png"] atomically:YES];
    NSDictionary *report = @{@"success": @(!error), @"error": error ?: @"", @"samples": self.samples,
        @"scope": @"Real UIKit/VLC audio, native MP4/MKV remux and AVKit HLS subtitle selection/seek; simulated receiver events; no physical Apple TV"};
    [[NSJSONSerialization dataWithJSONObject:report options:NSJSONWritingPrettyPrinted error:nil]
        writeToFile:[directory stringByAppendingPathComponent:@"result.json"] atomically:YES];
}
- (void)scene:(UIScene *)scene willConnectToSession:(UISceneSession *)session options:(UISceneConnectionOptions *)options {
    self.samples = [NSMutableArray array];
    self.window = [[UIWindow alloc] initWithWindowScene:(UIWindowScene *)scene];
    LGVideoRouteProbe *v = self.video = [LGVideoRouteProbe new];
    v.videoURL = [[NSBundle.mainBundle URLForResource:@"fixture" withExtension:@"mp4"] absoluteString];
    v.startMilliseconds = 0;
    v.knownDuration = 30000;
    v.subtitleJSON = @"[]"; v.queueJSON = @"[]";
    v.optionsJSON = @"{\"video_title\":\"Catching Fire (2013).mkv\",\"source_label\":\"Local file\",\"source_remote\":false}";
    v.allowed = ^BOOL(BOOL external) { return YES; };
    v.requestPlay = ^BOOL { return YES; };
    v.airPlayAllowed = ^BOOL { return YES; };
    v.castTransition = ^uint64_t(NSInteger output, NSInteger action, uint64_t token) {
        return token ?: 1; // This fixture drives synthetic receiver events on one controller.
    };
    v.airPlayAvailable = YES;
    self.window.rootViewController = [[LGVideoNavigationController alloc] initWithRootViewController:v];
    [self.window makeKeyAndVisible];
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        // A transient muted decoder must never become the user's mute choice.
        v.player.audio.muted = YES;
        v.audioSuppressed = NO;
        [v pause];
        if (v.resumeMuted) { [self finish:@"Decoder mute leaked into user intent"]; return; }
        [v startByUser];
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 3 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            if (!v.player.isPlaying || v.player.audio.isMuted || !v.player.audioTracks.count) {
                [self finish:@"Local playback did not restore unmuted audio"]; return;
            }
            [self.samples addObject:@{@"event": @"local-audio", @"muted": @(v.player.audio.isMuted)}];
            [v toggleMute:nil]; [v pause]; [v startByUser];
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                if (!v.resumeMuted || !v.player.audio.isMuted) { [self finish:@"User mute was lost on resume"]; return; }
                [v toggleMute:nil];
                v.localAudioNeedsRefresh = YES;
                [v tick:nil];
                if (v.localAudioNeedsRefresh || v.player.audio.isMuted) { [self finish:@"Local route recovery did not flush audio"]; return; }
                [v pause];
                [v setControlsShown:YES];
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 2), dispatch_get_main_queue(), ^{ [self checkReceiver]; });
            });
        });
    });
}
- (LGReceiverPlayer *)attachReceiver {
    LGReceiverPlayer *player = [LGReceiverPlayer new];
    player.seeks = [NSMutableArray array];
    player.fixtureItem = [[LGReceiverItem alloc] initWithURL:[NSBundle.mainBundle URLForResource:@"fixture" withExtension:@"mp4"]];
    LGVideoRouteProbe *v = self.video;
    v.airPlayCastToken = 1;
    v.airPlayPlayer = player;
    v.fixtureRoute = YES;
    v.airPlayWasExternal = NO;
    v.airPlaySeekTarget = -1;
    v.airPlayClock = v.airPlayStartPosition = v.airPlayConfirmedPosition = 0;
    v.airPlayAdvanced = v.airPlaySawTransport = v.airPlayRecovered = NO;
    player.fixtureTime = kCMTimeZero;
    player.allowsExternalPlayback = YES;
    return player;
}
- (BOOL)checkLockPolicy {
    LGVideoRouteProbe *v = self.video;
    v.fixtureDataUnavailable = YES;
    if ([v canPlay:NO] || [v allowsAirPlay]) { [self finish:@"Locked device admitted new playback"]; return NO; }
    LGReceiverPlayer *player = [self attachReceiver];
    [v protectedData:nil];
    if ([v hasAirPlay] || player.allowsExternalPlayback) { [self finish:@"Lock retained an unestablished handoff"]; return NO; }

    v.fixtureDataUnavailable = NO;
    player = [self attachReceiver];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    player.fixtureExternal = YES;
    v.airPlayWasExternal = YES;
    [v startAirPlayPlayback];
    v.fixtureDataUnavailable = YES;
    [v protectedData:nil]; [v background]; [v tick:nil];
    if (v.airPlayPlayer != player || !v.playRequested || ![v canPlay:NO] || ![v allowsAirPlay]) {
        [self finish:@"Screen lock stopped authorized AirPlay"]; return NO;
    }
    // A receiver pause and a resume on the locked phone keep the same item.
    [player pause]; [v updateAirPlay];
    if (v.playRequested || v.airPlayPlayer != player) { [self finish:@"Locked receiver pause lost the session"]; return NO; }
    [v startAirPlayPlayback];
    if (!v.playRequested || player.playCalls != 2) { [self finish:@"Locked AirPlay could not resume"]; return NO; }
    v.interrupted = YES;
    if ([v canPlay:NO]) { [self finish:@"Locked AirPlay bypassed an interruption"]; return NO; }
    v.interrupted = NO;
    v.airPlayAllowed = ^BOOL { return NO; };
    [v updateAirPlay];
    if ([v hasAirPlay] || player.allowsExternalPlayback || [v canPlay:NO]) {
        [self finish:@"Lock exemption bypassed source revocation"]; return NO;
    }
    v.airPlayAllowed = ^BOOL { return YES; };

    player = [self attachReceiver];
    v.airPlayWasExternal = YES;
    v.playRequested = YES;
    v.fixtureRoute = NO; player.fixtureExternal = NO;
    [v updateAirPlay];
    v.airPlayRouteLossDeadline = NSProcessInfo.processInfo.systemUptime - 1;
    [v updateAirPlay];
    if ([v hasAirPlay] || v.playRequested || [v canPlay:NO]) {
        [self finish:@"Route loss resumed local video while locked"]; return NO;
    }

    player = [self attachReceiver];
    player.fixtureExternal = YES;
    v.airPlayWasExternal = YES;
    v.restricted = YES;
    [v protectedData:nil];
    if ([v hasAirPlay] || !v.lockHidden || [v canPlay:NO] || player.allowsExternalPlayback) {
        [self finish:@"Session-protected video survived lock"]; return NO;
    }
    v.restricted = NO;
    v.fixtureDataUnavailable = NO;
    [v revealSurface];
    [self.samples addObject:@{@"event": @"airplay-lock", @"continued": @YES, @"pauseResume": @YES,
        @"newHandoffDenied": @YES, @"revocation": @YES, @"routeLoss": @YES, @"protectedStopped": @YES}];
    return YES;
}
- (BOOL)checkWatchdogs {
    LGVideoRouteProbe *v = self.video;
    LGReceiverPlayer *player = [self attachReceiver];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    player.fixtureExternal = YES;
    [v startAirPlayPlayback];
    [v updateAirPlay];
    if (v.airPlayStartDeadline <= 0 || v.airPlayAdvanced) {
        [self finish:@"A ready route cleared the startup deadline before the playhead advanced"]; return NO;
    }
    v.airPlayStartDeadline = NSProcessInfo.processInfo.systemUptime - 1;
    AVPlayerItem *first = player.currentItem;
    [v updateAirPlay];
    if (!v.airPlayRecovered || player.currentItem == first || !v.playRequested) {
        [self finish:@"A ready but stationary startup did not replace the item"]; return NO;
    }
    v.airPlayStartDeadline = NSProcessInfo.processInfo.systemUptime - 1;
    [v updateAirPlay];
    if ([v hasAirPlay] || player.currentItem || player.allowsExternalPlayback) {
        [self finish:@"Second startup failure left an item or route player"]; return NO;
    }
    [self.samples addObject:@{@"event": @"ready-start-timeout", @"oneReplacement": @YES, @"retired": @YES}];

    player = [self attachReceiver];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    player.fixtureExternal = YES;
    [v startAirPlayPlayback];
    [v updateAirPlay];
    player.fixtureTime = CMTimeMake(800, 1000);
    player.fixtureControl = AVPlayerTimeControlStatusPlaying;
    [v updateAirPlay];
    if (!v.airPlayAdvanced || v.airPlayStartDeadline || v.airPlayConfirmedPosition != 800) {
        [self finish:@"Verified forward media time did not establish playback"]; return NO;
    }
    first = player.currentItem;
    player.fixtureControl = AVPlayerTimeControlStatusWaitingToPlayAtSpecifiedRate;
    v.airPlayLastProgress = NSProcessInfo.processInfo.systemUptime - 3;
    [v updateAirPlay];
    if (player.currentItem != first) { [self finish:@"Brief buffering replaced the item"]; return NO; }
    [player pause];
    v.airPlayLastProgress = NSProcessInfo.processInfo.systemUptime - 20;
    [v updateAirPlay];
    if (v.playRequested || player.currentItem != first) { [self finish:@"Manual Pause triggered recovery"]; return NO; }
    [v startAirPlayPlayback];
    v.airPlayLastProgress = NSProcessInfo.processInfo.systemUptime - 20;
    v.fixtureDataUnavailable = YES;
    [v protectedData:nil]; [v background]; [v updateAirPlay];
    if (v.airPlayRecovered || player.currentItem != first) { [self finish:@"Lock started a new handoff"]; return NO; }
    v.fixtureDataUnavailable = NO;
    [v foregroundNotification:nil];
    if (!v.airPlayRecovered || player.currentItem == first || v.airPlayStartPosition != 800 ||
        v.airPlaySeekTarget != 800 || !player.muted) {
        [self finish:@"Wake did not retry once at the last confirmed position"]; return NO;
    }
    [v detachAirPlay];
    [self.samples addObject:@{@"event": @"established-stall", @"shortBufferKept": @YES,
        @"pausedKept": @YES, @"lockedKept": @YES, @"wakeRetryMilliseconds": @800}];

    player = [self attachReceiver];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    player.fixtureExternal = YES;
    [v startAirPlayPlayback];
    [v updateAirPlay];
    first = player.currentItem;
    player.fixtureExternal = NO;
    [v updateAirPlay];
    v.airPlayRouteLossDeadline = NSProcessInfo.processInfo.systemUptime - 1;
    [v updateAirPlay];
    if (!v.airPlayRecovered || player.currentItem == first || !player.muted) {
        [self finish:@"External video route loss with a ready item did not retry the selected TV"]; return NO;
    }
    [v detachAirPlay];
    [self.samples addObject:@{@"event": @"route-break", @"readyItemReplaced": @YES}];

    player = [self attachReceiver];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    player.fixtureExternal = YES;
    [v startAirPlayPlayback];
    [v updateAirPlay];
    player.fixtureControl = AVPlayerTimeControlStatusPlaying;
    player.fixtureTime = CMTimeMake(28000, 1000);
    [v updateAirPlay];
    first = player.currentItem;
    v.airPlayLastPoll = NSProcessInfo.processInfo.systemUptime - 180;
    v.airPlayLastProgress = v.airPlayLastPoll;
    player.fixtureControl = AVPlayerTimeControlStatusWaitingToPlayAtSpecifiedRate;
    [v foregroundNotification:nil];
    if (player.currentItem != first || v.airPlayRecovered) {
        [self finish:@"A suspended timer caused immediate replacement on wake"]; return NO;
    }
    v.ended = YES;
    v.playRequested = NO;
    v.airPlayStallGraceUntil = 0;
    [v updateAirPlay];
    if (!v.ended || v.playRequested || player.currentItem != first) {
        [self finish:@"End of video entered the stall recovery path"]; return NO;
    }
    v.ended = NO;
    [v detachAirPlay];
    [self.samples addObject:@{@"event": @"wake-sampling-and-eof", @"staleSampleKept": @YES, @"endKept": @YES}];
    return YES;
}
- (void)checkLockedItemFailure {
    LGVideoRouteProbe *v = self.video;
    LGReceiverPlayer *player = [self attachReceiver];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    player.fixtureExternal = YES;
    [v startAirPlayPlayback];
    [v updateAirPlay];
    player.fixtureControl = AVPlayerTimeControlStatusPlaying;
    player.fixtureTime = CMTimeMake(20355, 1000);
    [v updateAirPlay];
    AVPlayerItem *failedItem = player.currentItem;
    v.fixtureDataUnavailable = YES;
    [v protectedData:nil];
    [player pause]; // AVKit can stop the rate before it reports the item failure.
    [v updateAirPlay];
    if (v.playRequested || v.airPlayConfirmedPosition != 20355) {
        [self finish:@"Locked failure fixture did not reach the stationary ready item"]; return;
    }
    NSError *error = [NSError errorWithDomain:AVFoundationErrorDomain
        code:AVErrorExternalPlaybackNotSupportedForAsset userInfo:nil];
    [v airPlayFailed:[NSNotification notificationWithName:AVPlayerItemFailedToPlayToEndTimeNotification
        object:failedItem userInfo:@{AVPlayerItemFailedToPlayToEndTimeErrorKey: error}]];
    [v airPlayEnded:[NSNotification notificationWithName:AVPlayerItemDidPlayToEndTimeNotification object:failedItem]];
    dispatch_async(dispatch_get_main_queue(), ^{
        [v updateAirPlay];
        if (v.ended || !v.playRequested || v.airPlayRecovered || player.currentItem != failedItem) {
            [self finish:@"A failed locked item was treated as ended or retried before wake"]; return;
        }
        v.fixtureDataUnavailable = NO;
        [v foregroundNotification:nil];
        if (!v.airPlayRecovered || player.currentItem == failedItem || v.airPlaySeekTarget != 20355 ||
            v.airPlayConfirmedPosition != 20355 || !v.playRequested || !player.muted) {
            [self finish:@"Wake did not replace the failed item at its last confirmed point"]; return;
        }
        [v airPlayFailed:[NSNotification notificationWithName:AVPlayerItemFailedToPlayToEndTimeNotification
            object:player.currentItem userInfo:@{AVPlayerItemFailedToPlayToEndTimeErrorKey: error}]];
        dispatch_async(dispatch_get_main_queue(), ^{
            if ([v hasAirPlay] || [v positionMilliseconds] != 20355) {
                [self finish:@"A second failure spun up another retry or lost the resume point"]; return;
            }
            [self.samples addObject:@{@"event": @"locked-item-failure", @"wakeRetryMilliseconds": @20355,
                @"spuriousEndIgnored": @YES, @"secondFailureKeptPosition": @YES}];
            LGReceiverPlayer *endPlayer = [self attachReceiver];
            v.playRequested = YES;
            [v airPlayEnded:[NSNotification notificationWithName:AVPlayerItemDidPlayToEndTimeNotification
                object:endPlayer.currentItem]];
            dispatch_async(dispatch_get_main_queue(), ^{
                if (!v.ended || v.playRequested || v.airPlayRecovered) {
                    [self finish:@"A genuine end notification did not stop playback"]; return;
                }
                v.ended = NO;
                [v detachAirPlay];
                [self checkReceiverLoading];
            });
        });
    });
}
- (BOOL)checkRemuxMetadata {
    LGMKVRemux *remux = [[LGMKVRemux alloc] initWithPath:[NSBundle.mainBundle pathForResource:@"airplay" ofType:@"mkv"]];
    NSData *data = [[remux renditionsJSON] dataUsingEncoding:NSUTF8StringEncoding];
    NSDictionary *metadata = data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:nil] : nil;
    NSDictionary *video = metadata[@"video"];
    if (![video[@"range"] isEqual:@"PQ"] || fabs([video[@"frameRate"] doubleValue] - 24000.0 / 1001) > .001 ||
        ![remux initializationForTrack:-1].length || ![remux initializationForTrack:[metadata[@"defaultAudio"] intValue]].length) {
        [self finish:@"Bitstream HDR/cadence metadata or playable rendition headers are missing"]; return NO;
    }
    [self.samples addObject:@{@"event": @"hdr-metadata", @"video": video}];
    for (NSNumber *index in @[@0, @2, @1, @0, @2, @1]) {
        if (![remux fragment:index.unsignedIntegerValue track:-1].length ||
            ![remux fragment:index.unsignedIntegerValue track:[metadata[@"defaultAudio"] intValue]].length) {
            [self finish:@"A forward/backward MKV video/audio fragment request failed"]; return NO;
        }
    }
    return YES;
}
- (BOOL)exportSubtitleFixtures {
    NSString *documents = [NSHomeDirectory() stringByAppendingPathComponent:@"Documents"];
    NSMutableDictionary *fixtures = [NSMutableDictionary dictionary];
    for (NSString *extension in @[@"mkv", @"mp4", @"tail", @"reverse", @"reverse-opus"]) {
        BOOL reverseTail = [extension hasPrefix:@"reverse"];
        BOOL tail = [extension isEqualToString:@"tail"] || reverseTail;
        LGMKVRemux *remux = [[LGMKVRemux alloc] initWithPath:[NSBundle.mainBundle pathForResource:tail ? extension : @"captions" ofType:tail ? @"mkv" : extension]
            bounds:reverseTail ? @"{\"end_ms\":18000,\"audio\":[{\"end_ms\":3008}]}" : tail ? @"{\"end_ms\":90016}" : @"{}"];
        NSData *json = [[remux renditionsJSON] dataUsingEncoding:NSUTF8StringEncoding];
        NSDictionary *metadata = json ? [NSJSONSerialization JSONObjectWithData:json options:0 error:nil] : nil;
        if (!metadata || (!tail && [metadata[@"text"] count] != 2)) { [self finish:[extension stringByAppendingString:@" subtitle tracks missing"]]; return NO; }
        fixtures[extension] = metadata;
        NSString *root = [documents stringByAppendingPathComponent:[@"hls/" stringByAppendingString:extension]];
        NSMutableDictionary *routes = [NSMutableDictionary dictionaryWithObject:@-1 forKey:@"video"];
        for (NSDictionary *track in metadata[@"audio"]) routes[[NSString stringWithFormat:@"audio-%@", track[@"id"]]] = track[@"id"];
        for (NSDictionary *track in metadata[@"text"]) routes[[NSString stringWithFormat:@"text-%@", track[@"id"]]] = track[@"id"];
        for (NSString *route in routes) {
            NSString *directory = [root stringByAppendingPathComponent:route];
            [NSFileManager.defaultManager createDirectoryAtPath:directory withIntermediateDirectories:YES attributes:nil error:nil];
            int track = [routes[route] intValue];
            BOOL text = [route hasPrefix:@"text-"];
            if (!text && ![[remux initializationForTrack:track] writeToFile:[directory stringByAppendingPathComponent:@"init.mp4"] atomically:YES]) {
                [self finish:[NSString stringWithFormat:@"%@ %@ initialization failed", extension, route]]; return NO;
            }
            NSUInteger count = [metadata[@"boundaries"] count] - 1;
            // Read backwards first so subtitle extraction cannot depend on the
            // demuxer's previous cursor or a sequential video request.
            for (NSUInteger reverse = count; reverse; reverse--) {
                NSUInteger index = reverse - 1;
                NSNumber *audioEnd = nil;
                for (NSDictionary *audio in metadata[@"audio"]) if ([audio[@"id"] intValue] == track) audioEnd = audio[@"end_ms"];
                if (audioEnd && [metadata[@"boundaries"][index] longLongValue] >= audioEnd.longLongValue) continue;
                NSData *data = text ? [[remux textSegment:index track:track] dataUsingEncoding:NSUTF8StringEncoding] : [remux fragment:index track:track];
                NSString *file = [NSString stringWithFormat:@"segment-%lu.%@", (unsigned long)index, text ? @"json" : @"m4s"];
                if (!data.length || ![data writeToFile:[directory stringByAppendingPathComponent:file] atomically:YES]) {
                    [self finish:[NSString stringWithFormat:@"%@ %@ fragment %lu failed", extension, route, (unsigned long)index]]; return NO;
                }
                if (text && !tail && index == 2) {
                    NSString *cues = [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding];
                    if (![cues containsString:@"CROSSING AIRPLAY CAPTION"] || [cues containsString:@"Default,"]) {
                        [self finish:[extension stringByAppendingString:@" lost overlapping subtitle text"]]; return NO;
                    }
                }
            }
        }
    }
    [[NSJSONSerialization dataWithJSONObject:fixtures options:0 error:nil]
        writeToFile:[documents stringByAppendingPathComponent:@"hls-fixtures.json"] atomically:YES];
    [self awaitHLSFixtures:100];
    return YES;
}
- (void)awaitHLSFixtures:(NSUInteger)attempts {
    NSData *data = [NSData dataWithContentsOfFile:[NSHomeDirectory() stringByAppendingPathComponent:@"Documents/hls-urls.json"]];
    if (data) { [self checkHLS:[NSJSONSerialization JSONObjectWithData:data options:0 error:nil]]; return; }
    if (!attempts) { [self finish:@"Host did not serve subtitle fixtures"]; return; }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10), dispatch_get_main_queue(), ^{ [self awaitHLSFixtures:attempts - 1]; });
}
- (void)checkHLS:(NSArray<NSString *> *)urls {
    if (!urls.count) { [self finish:nil]; return; }
    if (([urls.firstObject containsString:@"/tail/"] || [urls.firstObject containsString:@"/reverse"])) {
        NSString *tailURL = urls.firstObject;
        if ([NSProcessInfo.processInfo.environment[@"LG_TAIL_AUDIO_ONLY"] boolValue])
            tailURL = [tailURL stringByReplacingOccurrencesOfString:@"/index.m3u8" withString:@"/audio-1/index.m3u8"];
        self.hlsPlayer = [AVPlayer playerWithURL:[NSURL URLWithString:tailURL]];
        AVPlayerItemLegibleOutput *captions = [[AVPlayerItemLegibleOutput alloc] initWithMediaSubtypesForNativeRepresentation:nil];
        [captions setDelegate:self queue:dispatch_get_main_queue()];
        [self.hlsPlayer.currentItem addOutput:captions];
        self.lastCaption = @"";
        AVPlayerItem *tailItem = self.hlsPlayer.currentItem;
        [tailItem.asset loadMediaSelectionGroupForMediaCharacteristic:AVMediaCharacteristicLegible completionHandler:^(AVMediaSelectionGroup *group, NSError *error) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (error || !group.options.count) { [self finish:@"Tail captions unavailable"]; return; }
                [tailItem selectMediaOption:group.options.firstObject inMediaSelectionGroup:group];
            });
        }];
        self.tailStage = 0; self.tailEnded = NO;
        self.tailEndObserver = [NSNotificationCenter.defaultCenter addObserverForName:AVPlayerItemDidPlayToEndTimeNotification object:self.hlsPlayer.currentItem queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) { self.tailEnded = YES; }];
        self.tailVideoOutput = [[AVPlayerItemVideoOutput alloc] initWithPixelBufferAttributes:@{(id)kCVPixelBufferPixelFormatTypeKey: @(kCVPixelFormatType_32BGRA)}];
        [self.hlsPlayer.currentItem addOutput:self.tailVideoOutput];
        [self.hlsPlayer play];
        [self checkHLSTail:urls attempts:100 sought:NO];
        return;
    }
    AVURLAsset *asset = [AVURLAsset URLAssetWithURL:[NSURL URLWithString:urls.firstObject] options:nil];
    [asset loadMediaSelectionGroupForMediaCharacteristic:AVMediaCharacteristicLegible completionHandler:^(AVMediaSelectionGroup *group, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            NSArray *options = [AVMediaSelectionGroup playableMediaSelectionOptionsFromArray:group.options ?: @[]];
            if (error || options.count != 2 || !group.allowsEmptySelection) {
                [self finish:[NSString stringWithFormat:@"AVKit subtitles unavailable: %lu options, %@", (unsigned long)options.count, error]]; return;
            }
            AVPlayerItem *item = [AVPlayerItem playerItemWithAsset:asset];
            AVPlayerItemLegibleOutput *captions = [[AVPlayerItemLegibleOutput alloc] initWithMediaSubtypesForNativeRepresentation:nil];
            [captions setDelegate:self queue:dispatch_get_main_queue()];
            [item addOutput:captions];
            self.lastCaption = @"";
            self.hlsPlayer = [AVPlayer playerWithPlayerItem:item];
            [item selectMediaOption:options.lastObject inMediaSelectionGroup:group];
            [self.hlsPlayer play];
            [self checkHLSReady:urls group:group attempts:100];
        });
    }];
}
- (BOOL)checkTailPicture:(NSString *)phase near:(double)expected {
    CMTime display = kCMTimeInvalid;
    CVPixelBufferRef frame = [self.tailVideoOutput copyPixelBufferForItemTime:self.hlsPlayer.currentTime itemTimeForDisplay:&display];
    double time = CMTimeGetSeconds(display);
    BOOL valid = frame && isfinite(time) && fabs(time - expected) < .8;
    [self.samples addObject:@{@"event": @"hls-tail-picture", @"phase": phase, @"present": @(frame != NULL), @"time": @(isfinite(time) ? time : -1)}];
    if (frame) CVPixelBufferRelease(frame);
    return valid;
}
- (void)checkHLSTail:(NSArray *)urls attempts:(NSUInteger)attempts sought:(BOOL)sought {
    AVPlayerItem *item = self.hlsPlayer.currentItem;
    double clock = CMTimeGetSeconds(self.hlsPlayer.currentTime);
    BOOL audioOnly = [NSProcessInfo.processInfo.environment[@"LG_TAIL_AUDIO_ONLY"] boolValue];
    BOOL reverse = [urls.firstObject containsString:@"/reverse"];
    if (attempts % 10 == 0) [self.samples addObject:@{@"event": @"hls-tail-state", @"clock": @(clock),
        @"status": @(item.status), @"control": @(self.hlsPlayer.timeControlStatus), @"stage": @(self.tailStage),
        @"reason": self.hlsPlayer.reasonForWaitingToPlay ?: @"", @"ranges": [item.loadedTimeRanges description]}];
    if (item.status == AVPlayerItemStatusFailed || !attempts) {
        [self finish:[NSString stringWithFormat:@"Audio-tail HLS failed stage %ld at %.3f: %@", (long)self.tailStage, clock, item.error]]; return;
    }
    double target = -1;
    if (item.status == AVPlayerItemStatusReadyToPlay && self.tailStage == 0) { target = 1; self.tailStage = 1; }
    else if (self.tailStage == 1 && clock > 3.5) {
        if (!audioOnly && ![self checkTailPicture:@"transition" near:reverse ? clock : 3]) { [self finish:@"Timing repair shifted the opening video presentation"]; return; }
        target = reverse ? 6 : 60; self.tailStage = 2;
    } else if (self.tailStage == 2 && clock > (reverse ? 6.5 : 60.5) && self.hlsPlayer.timeControlStatus == AVPlayerTimeControlStatusPlaying) {
        if (![self.lastCaption containsString:reverse ? @"VIDEO TAIL CAPTION" : @"AUDIO TAIL CAPTION"]) { [self finish:@"Native AVPlayer omitted the tail caption"]; return; }
        if (!audioOnly && ![self checkTailPicture:@"tail" near:reverse ? clock : 3]) { [self finish:@"Audio-tail HLS did not retain the final picture"]; return; }
        [self.samples addObject:@{@"event": @"hls-audio-tail", @"clock": @(clock), @"duration": @(CMTimeGetSeconds(item.duration))}];
        [self.hlsPlayer pause]; self.tailHeld = clock; self.tailPausedAt = NSProcessInfo.processInfo.systemUptime; self.tailStage = 3;
    } else if (self.tailStage == 3 && NSProcessInfo.processInfo.systemUptime-self.tailPausedAt > .4) {
        if (fabs(clock-self.tailHeld) > .1) { [self finish:@"Audio-tail HLS ignored Pause"]; return; }
        target = 1; self.tailStage = 4;
    } else if (self.tailStage == 4 && clock > 1.3) {
        if (!audioOnly && ![self checkTailPicture:@"back" near:clock]) { [self finish:@"Audio-tail HLS failed to restore video on backward seek"]; return; }
        target = reverse ? 17.5 : 89.5; self.tailStage = 5;
    } else if (self.tailStage == 5 && self.tailEnded && self.hlsPlayer.rate == 0 && clock > (reverse ? 17.5 : 89.5)) {
        double end = reverse ? 18 : 90.016;
        if (clock > end + .3 || CMTimeGetSeconds(item.duration) > end + .3) { [self finish:@"Text extended native HLS playback beyond A/V"]; return; }
        [NSNotificationCenter.defaultCenter removeObserver:self.tailEndObserver]; self.tailEndObserver = nil;
        [self.samples addObject:@{@"event": @"hls-tail-end", @"clock": @(clock), @"duration": @(CMTimeGetSeconds(item.duration))}];
        [self.hlsPlayer pause]; self.hlsPlayer = nil; self.tailVideoOutput = nil;
        [self checkHLS:[urls subarrayWithRange:NSMakeRange(1, urls.count - 1)]]; return;
    }
    if (target >= 0) {
        [self.hlsPlayer seekToTime:CMTimeMakeWithSeconds(target, 1000) toleranceBefore:kCMTimeZero toleranceAfter:kCMTimeZero completionHandler:^(BOOL finished) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (!finished) { [self finish:@"Audio-tail HLS seek rejected"]; return; }
                [self.hlsPlayer play];
                [self checkHLSTail:urls attempts:100 sought:YES];
            });
        }]; return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC/10), dispatch_get_main_queue(), ^{
        [self checkHLSTail:urls attempts:attempts-1 sought:sought];
    });
}
- (void)checkHLSReady:(NSArray *)urls group:(AVMediaSelectionGroup *)group attempts:(NSUInteger)attempts {
    AVPlayerItem *item = self.hlsPlayer.currentItem;
    if (item.status == AVPlayerItemStatusFailed || !attempts) { [self finish:[NSString stringWithFormat:@"HLS playback failed: %@", item.error]]; return; }
    if (item.status != AVPlayerItemStatusReadyToPlay) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10), dispatch_get_main_queue(), ^{ [self checkHLSReady:urls group:group attempts:attempts - 1]; });
        return;
    }
    if (![[item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:group] isEqual:group.options.lastObject]) { [self finish:@"AVKit did not select the requested subtitles"]; return; }
    [self.hlsPlayer seekToTime:CMTimeMakeWithSeconds(12.5, 1000) toleranceBefore:kCMTimeZero toleranceAfter:kCMTimeZero completionHandler:^(BOOL finished) {
        dispatch_async(dispatch_get_main_queue(), ^{
            if (!finished || item.status == AVPlayerItemStatusFailed) { [self finish:@"Captioned HLS seek failed"]; return; }
            [self checkHLSCaption:urls group:group attempts:30];
        });
    }];
}
- (void)legibleOutput:(AVPlayerItemLegibleOutput *)output didOutputAttributedStrings:(NSArray<NSAttributedString *> *)strings nativeSampleBuffers:(NSArray *)buffers forItemTime:(CMTime)time {
    for (NSAttributedString *string in strings) if (string.length) self.lastCaption = string.string;
}
- (void)checkHLSCaption:(NSArray *)urls group:(AVMediaSelectionGroup *)group attempts:(NSUInteger)attempts {
    if (![self.lastCaption containsString:@"CROSSING AIRPLAY CAPTION"]) {
        if (!attempts) { [self finish:@"AVKit did not deliver the subtitle spanning the seek"]; return; }
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10), dispatch_get_main_queue(), ^{ [self checkHLSCaption:urls group:group attempts:attempts - 1]; });
        return;
    }
    AVPlayerItem *item = self.hlsPlayer.currentItem;
    [item selectMediaOption:nil inMediaSelectionGroup:group];
    if ([item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:group]) { [self finish:@"AVKit could not turn subtitles off"]; return; }
    [self.samples addObject:@{@"event": @"hls-subtitles", @"container": [[NSURL URLWithString:urls.firstObject] URLByDeletingLastPathComponent].lastPathComponent,
        @"options": @(group.options.count), @"selected": @YES, @"off": @YES, @"seek": @YES, @"caption": self.lastCaption}];
    [self.hlsPlayer pause];
    LGVideoRouteProbe *probe = [LGVideoRouteProbe new];
    probe.allowed = ^BOOL(BOOL external) { return YES; };
    probe.airPlayAllowed = ^BOOL { return YES; };
    probe.castTransition = self.video.castTransition;
    probe.airPlayCastToken = 1;
    LGReceiverPlayer *receiver = [LGReceiverPlayer new];
    receiver.fixtureItem = (id)item;
    receiver.fixtureExternal = YES;
    probe.airPlayPlayer = receiver;
    probe.airPlayWasExternal = YES;
    NSMutableArray *writes = [NSMutableArray array];
    probe.command = ^(NSString *name, NSString *value) {
        if ([name isEqual:@"settings"])
            [writes addObject:[NSJSONSerialization JSONObjectWithData:[value dataUsingEncoding:NSUTF8StringEncoding]
                                                               options:0 error:nil]];
    };
    [probe loadAirPlayTrackGroups:item];
    [self checkTrackGroups:probe writes:writes urls:urls stage:0 attempts:100];
}
- (void)checkTrackGroups:(LGVideoRouteProbe *)probe writes:(NSArray *)writes urls:(NSArray *)urls
                   stage:(NSUInteger)stage attempts:(NSUInteger)attempts {
    AVPlayerItem *item = probe.airPlayPlayer.currentItem;
    AVMediaSelectionGroup *audio = probe.airPlayTrackGroups[LGAirPlayTrackField(NO)];
    AVMediaSelectionGroup *text = probe.airPlayTrackGroups[LGAirPlayTrackField(YES)];
    if (!attempts || item.status == AVPlayerItemStatusFailed) {
        [self finish:[NSString stringWithFormat:@"AirPlay track settings stage %lu did not finish", (unsigned long)stage]];
        return;
    }
    if (stage == 0 && audio.options.count >= 2 && text.options.count >= 2) {
        AVMediaSelectionOption *selected = [item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:audio];
        AVMediaSelectionOption *voice = audio.options.lastObject;
        if ([selected isEqual:voice]) voice = audio.options.firstObject;
        [probe selectAirPlayTrack:voice group:audio item:item subtitles:NO];
        if (![writes.lastObject[LGAirPlayTrackField(NO)] isEqual:LGAirPlayTrackKey(voice, audio, NO)]) {
            [self finish:@"The phone audio menu did not publish the selected AirPlay track"]; return;
        }
        // The receiver changes AVKit selection directly, without the phone menu.
        [item selectMediaOption:text.options.lastObject inMediaSelectionGroup:text];
        stage = 1;
    } else if (stage == 1 && [writes.lastObject[LGAirPlayTrackField(YES)]
                              isEqual:LGAirPlayTrackKey(text.options.lastObject, text, YES)]) {
        [probe selectAirPlayTrack:nil group:text item:item subtitles:YES];
        if (![writes.lastObject[LGAirPlayTrackField(YES)] isEqual:@"off"]) {
            [self finish:@"AirPlay subtitle Off did not publish a choice"]; return;
        }
        [probe removeAirPlayItemObservers];
        NSString *freshURL = [urls.firstObject stringByAppendingString:@"?reopened=1"];
        AVPlayerItem *fresh = [AVPlayerItem playerItemWithURL:[NSURL URLWithString:freshURL]];
        self.hlsPlayer = [AVPlayer playerWithPlayerItem:fresh];
        [(LGReceiverPlayer *)probe.airPlayPlayer setFixtureItem:(id)fresh];
        probe.airPlayWasExternal = NO;
        [probe loadAirPlayTrackGroups:fresh];
        stage = 2;
    } else if (stage == 2 && audio && text && item.status == AVPlayerItemStatusReadyToPlay) {
        AVMediaSelectionOption *voice = [item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:audio];
        NSString *saved = [probe playbackOptions][LGAirPlayTrackField(NO)];
        if (![saved isEqual:LGAirPlayTrackKey(voice, audio, NO)] ||
            [item.currentMediaSelection selectedMediaOptionInMediaSelectionGroup:text] || writes.count != 3) {
            [self finish:@"A fresh AirPlay item did not restore audio and subtitle Off"]; return;
        }
        [probe removeAirPlayItemObservers];
        [self.samples addObject:@{@"event": @"hls-track-resume", @"audio": @YES,
            @"receiverChange": @YES, @"subtitleOff": @YES, @"freshItem": @YES}];
        [self.hlsPlayer pause]; self.hlsPlayer = nil;
        [self checkHLS:[urls subarrayWithRange:NSMakeRange(1, urls.count - 1)]];
        return;
    }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC / 10), dispatch_get_main_queue(), ^{
        [self checkTrackGroups:probe writes:writes urls:urls stage:stage attempts:attempts - 1];
    });
}
- (BOOL)checkSelectedRoutePlay {
    LGVideoRouteProbe *v = self.video;
    __block NSUInteger requests = 0;
    __block BOOL audioAllowed = NO;
    void (^previousCommand)(NSString *, NSString *) = v.command;
    BOOL (^previousAllowed)(BOOL) = v.allowed;
    BOOL (^previousRequestPlay)(void) = v.requestPlay;
    v.allowed = ^BOOL(BOOL external) { return audioAllowed; };
    v.requestPlay = ^BOOL { audioAllowed = YES; return YES; };
    v.command = ^(NSString *name, NSString *value) {
        if ([name isEqual:@"airplay"]) requests++;
    };
    v.fixtureRoute = YES;
    [v updateAirPlayRoute];
    [v startByUser];
    BOOL waiting = !audioAllowed && requests == 0 && !v.playRequested && [v.message.text containsString:@"Press Play"];
    [v togglePlay:v.playButton];
    [v togglePlay:v.playButton];
    BOOL casting = requests == 1 && v.airPlayPreparing && !v.playRequested && !v.airPlayPickerOpen;
    [v detachAirPlay];
    v.fixtureRoute = NO;
    v.command = previousCommand;
    v.allowed = previousAllowed;
    v.requestPlay = previousRequestPlay;
    if (!waiting || !casting) { [self finish:@"Play on a selected TV route did not start exactly one cast"]; return NO; }
    [self.samples addObject:@{ @"event": @"play-selected-tv", @"explicitPlayOnly": @YES, @"pickerClosed": @YES }];
    return YES;
}
- (void)checkReceiver {
    LGVideoRouteProbe *v = self.video;
    [v setControlsShown:YES];
    [v.view layoutIfNeeded];
    [v showCachedRanges:@"{\"local\":true,\"approximate\":true,\"ranges\":[[0,1]]}"];
    [v updateTimeline];
    if (!v.cacheStrip.hidden || v.cacheApproximate || [v.timeLabel.text containsString:@"Cache"] ||
        ![v.videoTitle.text isEqual:@"Catching Fire (2013).mkv"] || ![v.sourceLabel.text isEqual:@"Local file"] ||
        !v.sourceIcon.image || v.navigationItem.prompt.length || !v.videoHeader.window) {
        [self finish:[NSString stringWithFormat:@"Local identity/cache: hidden=%d approximate=%d title=%@ source=%@ window=%@",
            v.cacheStrip.hidden, v.cacheApproximate, v.videoTitle.text, v.sourceLabel.text, v.videoHeader.window]]; return;
    }
    if (![LGVideoAudioLabel(2, @[@"", @"Surround", @""], @"Audio Coding 3 (AC-3)", 6, 48000) isEqual:@"#2 · AC-3 · 6 ch"] ||
        ![LGVideoAudioLabel(1, @[@"English", @"Commentary", @"commentary"], @"mp4a", 2, 44100)
            isEqual:@"#1 · English · Commentary · AAC · Stereo · 44.1 kHz"]) {
        [self finish:@"Audio labels lost useful metadata or repeated generic text"]; return;
    }
    NSString *audioLabel = [v trackLabel:v.player.audioTracks.firstObject index:0];
    if (![[audioLabel stringByReplacingOccurrencesOfString:@"✓ " withString:@""] isEqual:@"#1 · AAC · Mono"]) {
        [self finish:[@"Live VLC audio metadata missing from label: " stringByAppendingString:audioLabel]]; return;
    }
    [self.samples addObject:@{@"event": @"local-chrome", @"cacheHidden": @YES, @"audioLabels": @YES, @"audioLabel": audioLabel}];
    NSArray *buttons = [v.transport.arrangedSubviews filteredArrayUsingPredicate:
        [NSPredicate predicateWithBlock:^BOOL(UIView *button, NSDictionary *bindings) { return !button.hidden; }]];
    UIView *forwardButton = buttons.count == 4 ? buttons[2] : nil;
    CGRect route = [v.airPlayPicker convertRect:v.airPlayPicker.bounds toView:v.view];
    CGRect forward = [forwardButton convertRect:forwardButton.bounds toView:v.view];
    [self.samples addObject:@{@"event": @"layout", @"route": NSStringFromCGRect(route), @"forward": NSStringFromCGRect(forward), @"bounds": NSStringFromCGRect(v.view.bounds), @"count": @(buttons.count)}];
    CGRect routeAlignment = [v.airPlayPicker alignmentRectForFrame:route];
    CGRect forwardAlignment = [forwardButton alignmentRectForFrame:forward];
    if (buttons.count != 4 || buttons.lastObject != v.airPlayPicker ||
        ![forwardButton.accessibilityLabel isEqualToString:@"Forward 10 seconds"] ||
        CGRectGetMinX(route) < CGRectGetMaxX(forward) || fabs(CGRectGetMidY(routeAlignment)-CGRectGetMidY(forwardAlignment)) > 1 ||
        route.size.width < 44 || route.size.height < 44 || !CGRectContainsRect(v.view.bounds, route)) {
        [self finish:@"AirPlay is not reachable beside forward 10 seconds"]; return;
    }
    [v pause];
    if (![self checkSelectedRoutePlay]) return;
    if (![self checkLockPolicy]) return;
    if (![self checkWatchdogs]) return;
    [self checkLockedItemFailure];
}
- (void)checkReceiverLoading {
    LGVideoRouteProbe *v = self.video;
    LGReceiverPlayer *player = [self attachReceiver];
    v.airPlaySeekTarget = v.airPlayStartPosition = v.airPlayConfirmedPosition = 12000;
    [v startAirPlayPlayback];
    [v updateTimeline];
    if (player.playCalls != 1 || !v.seek.enabled || !v.playRequested) { [self finish:@"Loading resume blocked playback or timeline"]; return; }
    [v seekAirPlay:18000];
    if (v.airPlaySeekTarget != 18000 || player.seeks.count) { [self finish:@"Loading seek was not queued"]; return; }
    [v forward:nil]; [v forward:nil];
    if (v.airPlaySeekTarget != 29999 || player.seeks.count) { [self finish:@"Loading forward skips did not accumulate and clamp"]; return; }
    [v back:nil];
    if (v.airPlaySeekTarget != 19999) { [self finish:@"Loading direction change lost the pending position"]; return; }
    [v seekAirPlay:18000];
    player.fixtureItem.fixtureStatus = AVPlayerItemStatusReadyToPlay;
    [v updateAirPlay];
    [v forward:nil];
    if (v.airPlaySeekTarget != 28000) { [self finish:@"Ready forward skip lost the pending position"]; return; }
    [v forward:nil];
    if (v.airPlaySeekTarget != 29999) { [self finish:@"Ready forward skip was not bounded by duration"]; return; }
    [v back:nil];
    if (v.airPlaySeekTarget != 19999) { [self finish:@"Ready direction change lost the pending position"]; return; }
    [v seekAirPlay:9000];
    if (player.seeks.count != 5) { [self finish:@"Ready item did not accept updated seek"]; return; }
    ((void (^)(BOOL))player.seeks[0])(NO);
    dispatch_async(dispatch_get_main_queue(), ^{
        if (!v.airPlaySeekPending || v.airPlaySeekTarget != 9000) { [self finish:@"Obsolete completion erased newer seek"]; return; }
        ((void (^)(BOOL))player.seeks.lastObject)(NO);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (v.airPlaySeekPending || v.airPlaySeekTarget >= 0 || player.playCalls != 2) { [self finish:@"Interrupted seek left receiver stuck"]; return; }
            [v pause];
            v.airPlayChapters = @{@0: @"Opening", @15000: @"Second scene", @25000: @"Finale"};
            [v skipChapter:YES];
            if (v.airPlaySeekTarget != 15000 || CMTimeCompare(player.lastSeekTime, CMTimeMake(15000, 1000)) != 0 ||
                CMTimeCompare(player.lastSeekToleranceBefore, kCMTimeZero) != 0) {
                [self finish:@"Chapter skip did not seek the active AVPlayer to the labeled start"]; return;
            }
            player.fixtureTime = CMTimeMake(15000, 1000);
            ((void (^)(BOOL))player.seeks.lastObject)(YES);
            dispatch_async(dispatch_get_main_queue(), ^{
                if (player.playCalls != 2 || v.playRequested) { [self finish:@"Seek completion undid explicit Pause"]; return; }
                [self.samples addObject:@{@"event": @"sender chapter seek", @"target_ms": @15000, @"stayedPaused": @YES}];
                [self checkReceiverPause:player iteration:0];
            });
        });
    });
}
- (void)checkReceiverPause:(LGReceiverPlayer *)player iteration:(NSUInteger)iteration {
    LGVideoRouteProbe *v = self.video;
    if (iteration < 3) {
        [v startAirPlayPlayback];
        [v seekAirPlay:15000 + iteration * 1000];
        NSUInteger calls = player.playCalls;
        // AVKit/Apple TV pauses AVPlayer directly, bypassing the phone's pause
        // method. Cover both a timer tick during the seek and completion first.
        [player pause];
        if (iteration == 0) [v updateAirPlay];
        ((void (^)(BOOL))player.seeks.lastObject)(iteration != 2);
        dispatch_async(dispatch_get_main_queue(), ^{
            if (player.playCalls != calls || v.playRequested || player.timeControlStatus != AVPlayerTimeControlStatusPaused) {
                [self finish:@"Seek completion undid receiver Pause"]; return;
            }
            [self checkReceiverPause:player iteration:iteration + 1];
        });
        return;
    }
    [self.samples addObject:@{@"event": @"receiver-pause", @"duringSeek": @YES,
        @"beforeTick": @YES, @"interruptedSeek": @YES}];
    player.fixtureExternal = YES;
    v.airPlayWasExternal = YES;
    for (NSUInteger cycle = 0; cycle < 6; cycle++) {
        [player play]; [v updateAirPlay];
        [v backgroundNotification:nil];
        if (!v.playRequested || v.airPlayPlayer != player) { [self finish:@"App switching lost the receiver session"]; return; }
        [player pause];
        [v applyAirPlayPlaybackOptions]; [v updateAirPlay];
        if (v.playRequested || player.timeControlStatus != AVPlayerTimeControlStatusPaused) {
            [self finish:@"Receiver Pause was lost after app switching"]; return;
        }
    }
    [self.samples addObject:@{@"event": @"receiver-background", @"cycles": @6}];
    [v startAirPlayPlayback]; [v seekAirPlay:17000];
    v.airPlayRecovered = YES; // The last attempt already used its one replacement.
    v.airPlaySeekDeadline = NSProcessInfo.processInfo.systemUptime - 1;
    [v updateAirPlay];
    int64_t position = [v positionMilliseconds];
    if ([v hasAirPlay] || !v.localAudioNeedsRefresh || position != v.airPlayConfirmedPosition || position == 17000) {
        [self finish:@"Seek timeout did not detach at the last confirmed position"]; return;
    }
    [self.samples addObject:@{@"event": @"receiver", @"loadingSeek": @YES, @"staleCompletion": @YES,
        @"interruptedSeek": @YES, @"pausedSeek": @YES, @"timeout": @YES,
        @"forwardSkip": @YES, @"directionChange": @YES, @"endClamp": @YES}];
    if (player.allowsExternalPlayback || player.currentItem) { [self finish:@"Timeout did not retire the failed route player"]; return; }
    LGReceiverPlayer *retry = [LGReceiverPlayer new];
    NSURL *url = [NSBundle.mainBundle URLForResource:@"fixture" withExtension:@"mp4"];
    if (![v requestAirPlayOnSelectedRoute] ||
        ![v beginAirPlay:retry URL:url title:@"Generated media"] || v.airPlayPlayer != retry ||
        v.airPlayRecovered || v.airPlayStartPosition != position || retry.playCalls != 1) {
        [self finish:@"An explicit retry did not start a fresh player at the confirmed point"]; return;
    }
    [self.samples addObject:@{@"event": @"explicit-retry", @"newPlayer": @YES, @"position_ms": @(position)}];
    // The receiver returned Home while paused, but its audio route still
    // shows as selected. Play must wait for the old stream's ownership to end.
    v.airPlayWasExternal = YES;
    v.airPlayConfirmedPosition = position;
    [v pause];
    retry.fixtureExternal = NO;
    __block BOOL draining = YES;
    __block NSUInteger preparations = 0;
    uint64_t (^previousCastTransition)(NSInteger, NSInteger, uint64_t) = v.castTransition;
    void (^previousCommand)(NSString *, NSString *) = v.command;
    v.castTransition = ^uint64_t(NSInteger output, NSInteger action, uint64_t token) {
        if (draining && !token && (action == LGCastCheck || action == LGCastAcquire)) return 0;
        return token ?: 2;
    };
    v.command = ^(NSString *name, NSString *value) {
        if ([name isEqualToString:@"airplay"]) preparations++;
    };
    [v togglePlay:nil];
    if (v.airPlayPlayer || retry.currentItem || !v.airPlayHandoffPending ||
        preparations || v.playRequested || [v positionMilliseconds] != position) {
        [self finish:@"Play did not keep the confirmed position and wait for the stale session"];
        return;
    }
    v.fixtureRoute = NO;
    [v togglePlay:nil]; // Repeated Play during the route gap must not start local output.
    if (!v.airPlayHandoffPending || v.playRequested || preparations) {
        [self finish:@"Play while the route was returning started the wrong output"];
        return;
    }
    v.fixtureRoute = YES;
    [v updateAirPlayRoute];
    if (!v.airPlayHandoffPending || preparations) {
        [self finish:@"A replacement started before the old stream released its claim"];
        return;
    }
    draining = NO;
    [v updateAirPlayRoute];
    [v updateAirPlayRoute];
    LGReceiverPlayer *reconnected = [LGReceiverPlayer new];
    if (preparations != 1 || v.airPlayHandoffPending || ![v beginAirPlay:reconnected URL:url title:@"Generated media"] ||
        v.airPlayPlayer != reconnected || v.airPlayStartPosition != position || reconnected.playCalls != 1) {
        [self finish:@"One Play did not start one new session at the held position"];
        return;
    }
    [self.samples addObject:@{@"event": @"idle-receiver-reconnect", @"newPlayer": @YES,
        @"waitedForRelease": @YES, @"position_ms": @(position)}];
    v.castTransition = previousCastTransition;
    v.command = previousCommand;
    [v retireWithCompletion:^{
        if (reconnected.allowsExternalPlayback || reconnected.currentItem || v.airPlayPlayer) {
            [self finish:@"Closing after a fresh cast left AirPlay enabled"]; return;
        }
        [self.samples addObject:@{@"event": @"airplay-close", @"externalPlaybackDisabled": @YES, @"itemReleased": @YES}];
        if ([self checkRemuxMetadata]) [self exportSubtitleFixtures];
    }];
}
@end
int main(int argc, char **argv) { @autoreleasepool { return UIApplicationMain(argc, argv, nil, @"LGVideoAirPlayChecks"); } }
