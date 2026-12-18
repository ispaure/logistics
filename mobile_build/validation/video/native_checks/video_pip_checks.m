// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

static NSArray *LGPiPViewTree(UIView *view) {
    NSMutableArray *children = [NSMutableArray array];
    for (UIView *child in view.subviews) [children addObject:LGPiPViewTree(child)];
    return @[view.description, view.layer.description, children];
}

static NSArray *LGCaptionBrightnessSamples(BOOL hdr) {
    // Two caption pixels with the same coverage over dark and light video.
    // Two adjacent video-only pixels must survive all three composites exactly.
    CGRect bounds = CGRectMake(0, 0, 4, 1);
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceExtendedLinearSRGB);
    CIContext *context = [CIContext contextWithOptions:@{kCIContextWorkingColorSpace: (__bridge id)space}];
    const float captionPixels[] = {0, 0, 0, 0, .8, .8, .8, 1, .8, .8, .8, 1, 0, 0, 0, 0};
    const float videoPixels[] = {.05, .05, .05, 1, .05, .05, .05, 1, .6, .6, .6, 1, .6, .6, .6, 1};
    CIImage *caption = [CIImage imageWithBitmapData:[NSData dataWithBytes:captionPixels length:sizeof(captionPixels)]
        bytesPerRow:sizeof(captionPixels) size:bounds.size format:kCIFormatRGBAf colorSpace:space];
    CIImage *video = [CIImage imageWithBitmapData:[NSData dataWithBytes:videoPixels length:sizeof(videoPixels)]
        bytesPerRow:sizeof(videoPixels) size:bounds.size format:kCIFormatRGBAf colorSpace:space];
    NSMutableArray *samples = [NSMutableArray array];
    for (NSString *level in @[@"dim", @"default", @"bright"]) {
        CIImage *result = [LGAdjustCaptionBrightness(caption, level, hdr) imageByCompositingOverImage:video];
        float rgba[16] = {0};
        [context render:result toBitmap:rgba rowBytes:sizeof(rgba) bounds:bounds format:kCIFormatRGBAf colorSpace:space];
        [samples addObject:@[@(rgba[0]), @(rgba[4]), @(rgba[8]), @(rgba[12])]];
    }
    CGColorSpaceRelease(space);
    return samples;
}
// Read the actual PiP sample output, not a substitute subtitle label.
static NSDictionary *LGPiPPixels(AVSampleBufferDisplayLayer *layer, NSString *path) API_AVAILABLE(ios(17.4)) {
    CVPixelBufferRef pixels = [layer.sampleBufferRenderer copyDisplayedPixelBuffer];
    if (!pixels) return @{};
    CIImage *image = [CIImage imageWithCVPixelBuffer:pixels];
    CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
    CGImageRef cg = [[CIContext contextWithOptions:nil] createCGImage:image fromRect:image.extent
        format:kCIFormatRGBA8 colorSpace:space];
    CGColorSpaceRelease(space);
    if (!cg) { CVPixelBufferRelease(pixels); return @{}; }
    size_t width = CGImageGetWidth(cg), height = CGImageGetHeight(cg);
    unsigned char *data = calloc(width * height, 4);
    CGColorSpaceRef rgb = CGColorSpaceCreateDeviceRGB();
    CGContextRef context = CGBitmapContextCreate(data, width, height, 8, width * 4, rgb,
        kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big);
    CGContextDrawImage(context, CGRectMake(0, 0, width, height), cg);
    NSUInteger white = 0, yellow = 0, blue = 0, red = 0, captionPeak = 0;
    for (size_t i = 0; i < width * height; i++) {
        unsigned char r = data[i * 4], g = data[i * 4 + 1], b = data[i * 4 + 2];
        if (b > r + 20 && b > g + 10) blue++;
        if (r > g + 15 && r > b + 20) red++;
        if (r > 180 && g > 180) {
            if (b > 180) white++;
            else if (b < 100) yellow++;
        }
        captionPeak = MAX(captionPeak, MIN(r, MIN(g, b)));
    }
    if (path) [UIImagePNGRepresentation([UIImage imageWithCGImage:cg]) writeToFile:path atomically:YES];
    CFTypeRef transfer = CVBufferCopyAttachment(pixels, kCVImageBufferTransferFunctionKey, NULL);
    NSMutableDictionary *result = [@{@"transfer": transfer ? (__bridge id)transfer : @"", @"white": @(white), @"yellow": @(yellow),
        @"blue": @(blue), @"red": @(red), @"captionPeak": @(captionPeak), @"width": @(width), @"height": @(height),
        @"format": @(CVPixelBufferGetPixelFormatType(pixels))} mutableCopy];
    if (transfer) CFRelease(transfer);
    for (NSString *key in @[(__bridge NSString *)kCVImageBufferColorPrimariesKey, (__bridge NSString *)kCVImageBufferYCbCrMatrixKey]) {
        CFTypeRef value = CVBufferCopyAttachment(pixels, (__bridge CFStringRef)key, NULL);
        if (value) { result[key] = (__bridge id)value; CFRelease(value); }
    }
    CGContextRelease(context); CGColorSpaceRelease(rgb); CGImageRelease(cg); free(data); CVPixelBufferRelease(pixels);
    return result;
}

static NSDictionary *LGPiPWork(LGCaptionPictureInPicture *pip) API_AVAILABLE(ios(17.4)) {
    return @{@"attempts": @(pip.renderAttempts), @"captures": @(pip.framesCaptured),
        @"composites": @(pip.framesComposited), @"enqueued": @(pip.framesProduced)};
}

static BOOL LGPiPReleased(LGCaptionPictureInPicture *pip) API_AVAILABLE(ios(17.4)) {
    return !pip.timer && !pip.pool && !pip.layer.superlayer;
}

@implementation LGVideoChromeChecks (PiPChecks)
- (void)samplePipSubtitles {
    if (@available(iOS 17.4, *)) {
        NSTimeInterval now = NSProcessInfo.processInfo.systemUptime;
        if (now - self.started > 40) { [self finish:@"PiP caption stages did not finish"]; return; }
        LGVideoController *v = self.video;
        LGCaptionPictureInPicture *pip = (id)v.captionPiP;
        if (self.pipStage == 0 && v.player.isPlaying && now - self.started > 2) {
            for (NSNumber *hdr in @[@NO, @YES]) {
                NSArray *levels = LGCaptionBrightnessSamples(hdr.boolValue);
                NSArray *dim = levels[0], *normal = levels[1], *bright = levels[2];
                for (NSNumber *index in @[@0, @3]) {
                    NSUInteger i = index.unsignedIntegerValue;
                    if (![dim[i] isEqual:normal[i]] || ![normal[i] isEqual:bright[i]]) {
                        [self finish:@"Caption brightness changed video-only pixels"]; return;
                    }
                }
                for (NSNumber *index in @[@1, @2]) {
                    NSUInteger i = index.unsignedIntegerValue;
                    if ([normal[i] floatValue] - [dim[i] floatValue] < .2 ||
                        (hdr.boolValue ? [bright[i] floatValue] - [normal[i] floatValue] < .15 : ![normal[i] isEqual:bright[i]])) {
                        [self finish:@"Caption brightness did not produce the expected luminance ordering"]; return;
                    }
                }
                [self.samples addObject:@{@"event": @"caption-only-gain", @"hdr": hdr, @"levels": levels}];
            }
            if (![AVPictureInPictureController isPictureInPictureSupported]) {
                [self finish:@"AVKit reports system Picture in Picture is unavailable on this simulator"];
                return;
            }
            if ([[NSBundle.mainBundle objectForInfoDictionaryKey:@"QAPipEmbedded"] boolValue]) {
                if (!v.player.textTracks.count) return;
                v.player.textTracks.firstObject.selectedExclusively = YES;
            } else [v attachSubtitleURL:[NSBundle.mainBundle URLForResource:@"captions" withExtension:@"srt"].absoluteString];
            [v pip:nil]; self.pipStage = 1; self.pipStageTime = now;
            return;
        }
        [@{@"stage": @(self.pipStage), @"frames": @(pip.framesProduced),
            @"work": LGPiPWork(pip), @"timer": @(pip.timer.valid), @"playing": @(v.player.isPlaying),
            @"clock": @([v positionMilliseconds]), @"sourceReady": @([pip sourceLayer].readyForDisplay),
            @"possible": @(pip.controller.pictureInPicturePossible), @"active": @(pip.controller.pictureInPictureActive),
            @"ready": @(pip.layer.readyForDisplay), @"status": @(pip.layer.status),
            @"error": pip.layer.error.description ?: @"", @"views": v.movie.subviews.description ?: @""}
            writeToFile:[self outputPath:@"pip-progress.plist"] atomically:YES];
        if (self.pipStage == 12 || self.pipStage == 14) {
            if (pip.controller.pictureInPictureActive || v.pipActive ||
                UIApplication.sharedApplication.applicationState != UIApplicationStateActive) return;
            if (!LGPiPReleased(pip)) { [self finish:@"PiP kept a producer or pool after stop or revocation"]; return; }
            [self.samples addObject:@{@"event": self.pipStage == 12 ? @"stop-releases-pip" : @"paused-revocation-releases-pip",
                                      @"work": LGPiPWork(pip)}];
            v.allowed = ^BOOL(BOOL external) { return YES; };
            [v pip:nil];
            self.pipStage++;
            self.pipStageTime = now;
            return;
        }
        if (!pip.controller.pictureInPictureActive) return;
        if (self.pipStage == 1 && self.samples.count == 2 && now - self.pipStageTime > 1) {
            [self.samples addObject:@{@"event": @"native-caption-hierarchy", @"views": LGPiPViewTree(v.movie),
                @"tracks": v.player.textTracks.description ?: @""}];
            UIImage *plane = [pip subtitlePlane:pip.layer.bounds.size];
            [UIImagePNGRepresentation(plane) writeToFile:[self outputPath:@"subtitle-plane.png"] atomically:YES];
        }
        NSDictionary *pixels = LGPiPPixels(pip.layer, nil);
        NSUInteger white = [pixels[@"white"] unsignedIntegerValue], yellow = [pixels[@"yellow"] unsignedIntegerValue];
        NSUInteger red = [pixels[@"red"] unsignedIntegerValue];
        BOOL paused = !v.playRequested && !v.pausePending && !v.player.isPlaying;
        BOOL embedded = [[NSBundle.mainBundle objectForInfoDictionaryKey:@"QAPipEmbedded"] boolValue];
        if (pixels.count && [[NSBundle.mainBundle objectForInfoDictionaryKey:@"QAHDR"] boolValue] &&
            ([pixels[@"format"] unsignedIntValue] != kCVPixelFormatType_420YpCbCr10BiPlanarVideoRange ||
             ![pixels[@"transfer"] isEqual:(__bridge NSString *)kCVImageBufferTransferFunction_SMPTE_ST_2084_PQ] ||
             ![pixels[(__bridge NSString *)kCVImageBufferColorPrimariesKey] isEqual:(__bridge NSString *)kCVImageBufferColorPrimaries_ITU_R_2020] ||
             ![pixels[(__bridge NSString *)kCVImageBufferYCbCrMatrixKey] isEqual:(__bridge NSString *)kCVImageBufferYCbCrMatrix_ITU_R_2020])) {
            [self finish:@"Caption composition lost the 10-bit PQ output or BT.2020 attachments"]; return;
        }
        if (self.pipStage == 1 && white > 10) {
            if (![[NSBundle.mainBundle objectForInfoDictionaryKey:@"QAHDR"] boolValue] && [pixels[@"blue"] unsignedIntegerValue] < 100) {
                [self finish:@"Captioned PiP lost the decoded blue video plane"]; return;
            }
            [self.samples addObject:@{@"event": @"caption-in-active-pip", @"pixels": pixels, @"enqueuedFormat": @(pip.poolFormat)}];
            LGPiPPixels(pip.layer, [self outputPath:@"pip-caption-white.png"]);
            self.pipFrameCheckpoint = pip.framesProduced; self.pipClockCheckpoint = [v positionMilliseconds];
            [@"ready" writeToFile:[self outputPath:@"pip-ready.json"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
            self.pipStage = 2; self.pipStageTime = now;
        } else if (self.pipStage == 2 && now - self.pipStageTime > 2) {
            if (![NSFileManager.defaultManager fileExistsAtPath:[self outputPath:@"pip-background-ready"]] ||
                UIApplication.sharedApplication.applicationState != UIApplicationStateBackground ||
                pip.framesProduced < self.pipFrameCheckpoint + 15 || [v positionMilliseconds] < self.pipClockCheckpoint + 1000) return;
            [self.samples addObject:@{@"event": @"pip-background-frames-and-clock", @"frames": @(pip.framesProduced)}];
            [pip pictureInPictureController:pip.controller setPlaying:NO];
            self.pipStage = 3; self.pipStageTime = now;
        } else if (self.pipStage == 3 && now - self.pipStageTime > 1 && paused && white > 10 && red < 100) {
            self.pipCounterCheckpoint = LGPiPWork(pip);
            self.pipPixelCheckpoint = pixels;
            self.pipClockCheckpoint = [v positionMilliseconds];
            self.pipStage = 4; self.pipStageTime = now;
        } else if (self.pipStage == 4 && now - self.pipStageTime >= 2) {
            NSDictionary *work = LGPiPWork(pip);
            NSMutableDictionary *delta = [NSMutableDictionary dictionary];
            for (NSString *key in work)
                delta[key] = @([work[key] unsignedIntegerValue] - [self.pipCounterCheckpoint[key] unsignedIntegerValue]);
            [self.samples addObject:@{@"event": @"settled-pause", @"seconds": @(now - self.pipStageTime),
                @"before": self.pipCounterCheckpoint, @"after": work, @"delta": delta, @"pixels": pixels,
                @"timer": @(pip.timer.valid), @"clock": @([v positionMilliseconds])}];
            if (!paused || white <= 10 || red >= 100 || [v positionMilliseconds] != self.pipClockCheckpoint) {
                [self finish:@"The paused PiP picture, caption, or clock changed"]; return;
            }
            if ([[NSBundle.mainBundle objectForInfoDictionaryKey:@"QAPipPauseBaseline"] boolValue]) {
                [self finish:[delta[@"attempts"] unsignedIntegerValue] ? nil : @"Original paused timer made no render attempts"];
                return;
            }
            if (![work isEqual:self.pipCounterCheckpoint] || pip.timer ||
                ![pixels isEqual:self.pipPixelCheckpoint]) {
                [self finish:@"Settled paused PiP kept rendering or changed its displayed pixels"]; return;
            }
            [v setting:@"subtitle_brightness" value:@"dim"];
            self.pipStage = 5; self.pipStageTime = now;
        } else if (self.pipStage == 5 && paused && !pip.timer && [pixels[@"captionPeak"] unsignedIntegerValue] > 120 &&
                   [pixels[@"captionPeak"] unsignedIntegerValue] + 8 < [self.pipPixelCheckpoint[@"captionPeak"] unsignedIntegerValue]) {
            [self.samples addObject:@{@"event": @"paused-brightness-repaint", @"pixels": pixels, @"work": LGPiPWork(pip)}];
            [v setting:@"subtitle_brightness" value:@"default"];
            CGRect bounds = v.movie.bounds;
            bounds.size.width *= .7;
            bounds.size.height *= .7;
            v.movie.bounds = bounds;
            [v layoutVideoDrawable];
            self.pipStage = 6; self.pipStageTime = now;
        } else if (self.pipStage == 6 && paused && !pip.timer && white > 10 &&
                   (![pixels[@"width"] isEqual:self.pipPixelCheckpoint[@"width"]] ||
                    ![pixels[@"height"] isEqual:self.pipPixelCheckpoint[@"height"]])) {
            [self.samples addObject:@{@"event": @"paused-layout-repaint", @"pixels": pixels, @"work": LGPiPWork(pip)}];
            [v.player deselectAllTextTracks];
            self.pipStage = 7; self.pipStageTime = now;
        } else if (self.pipStage == 7 && paused && !pip.timer && pixels.count && white + yellow < 5) {
            [self.samples addObject:@{@"event": @"paused-subtitles-off", @"pixels": pixels, @"work": LGPiPWork(pip)}];
            if (!v.player.textTracks.count) { [self finish:@"The real VLC subtitle track disappeared"]; return; }
            v.player.textTracks.firstObject.selectedExclusively = YES;
            self.pipStage = 8; self.pipStageTime = now;
        } else if (self.pipStage == 8 && paused && !pip.timer && white > 10) {
            [self.samples addObject:@{@"event": @"paused-subtitles-on", @"pixels": pixels, @"work": LGPiPWork(pip)}];
            [pip pictureInPictureController:pip.controller skipByInterval:CMTimeMake(10000, 1000)
                completionHandler:^{ self.pipSeekCompletions++; }];
            self.pipStage = 9; self.pipStageTime = now;
        } else if (self.pipStage == 9 && paused && !pip.timer && red > 100 &&
                   (yellow > 10 || (embedded && white > 10)) && self.pipSeekCompletions == 1 &&
                   llabs([v positionMilliseconds] - self.pipClockCheckpoint - 10000) < 750) {
            [self.samples addObject:@{@"event": @"paused-forward-seek-selects-second-picture-and-cue",
                @"pixels": pixels, @"work": LGPiPWork(pip), @"clock": @([v positionMilliseconds])}];
            LGPiPPixels(pip.layer, [self outputPath:@"pip-caption-yellow.png"]);
            [pip pictureInPictureController:pip.controller skipByInterval:CMTimeMake(-10000, 1000)
                completionHandler:^{ self.pipSeekCompletions++; }];
            self.pipStage = 10; self.pipStageTime = now;
        } else if (self.pipStage == 10 && paused && !pip.timer && self.pipSeekCompletions == 2 &&
                   white > 10 && yellow < 5 && red < 100 && llabs([v positionMilliseconds] - self.pipClockCheckpoint) < 750) {
            [self.samples addObject:@{@"event": @"paused-backward-seek-selects-first-picture-and-cue",
                @"pixels": pixels, @"work": LGPiPWork(pip), @"clock": @([v positionMilliseconds])}];
            self.pipCounterCheckpoint = LGPiPWork(pip);
            self.pipClockCheckpoint = [v positionMilliseconds];
            [pip pictureInPictureController:pip.controller setPlaying:YES];
            self.pipStage = 11; self.pipStageTime = now;
        } else if (self.pipStage == 11 && v.player.isPlaying && [v positionMilliseconds] > self.pipClockCheckpoint + 300 &&
                   pip.framesProduced > [self.pipCounterCheckpoint[@"enqueued"] unsignedIntegerValue] + 5) {
            [self.samples addObject:@{@"event": @"play-restarts-pip-work", @"work": LGPiPWork(pip)}];
            [pip pictureInPictureController:pip.controller setPlaying:NO];
            [pip stopPictureInPicture];
            [@"ready" writeToFile:[self outputPath:@"pip-foreground-needed"] atomically:YES encoding:NSUTF8StringEncoding error:nil];
            self.pipStage = 12; self.pipStageTime = now;
        } else if (self.pipStage == 13 && paused && !pip.timer && white > 10) {
            [self.samples addObject:@{@"event": @"initial-paused-pip-picture-and-cue", @"pixels": pixels, @"work": LGPiPWork(pip)}];
            v.allowed = ^BOOL(BOOL external) { return !external; };
            self.pipStage = 14; self.pipStageTime = now;
        } else if (self.pipStage == 15 && paused && !pip.timer && pixels.count) {
            [v retireWithCompletion:^{
                if (!LGPiPReleased(pip)) { [self finish:@"PiP kept a frame producer or pool after retirement"]; return; }
                [self.samples addObject:@{@"event": @"retirement-releases-pip", @"work": LGPiPWork(pip)}];
                [self finish:nil];
            }];
            self.pipStage = 16;
        }
        [@{ @"stage": @(self.pipStage), @"pixels": pixels, @"work": LGPiPWork(pip), @"timer": @(pip.timer.valid),
            @"clock": @([v positionMilliseconds]), @"pipActive": @(pip.controller.pictureInPictureActive),
            @"sourcePixels": @([pip sourceLayer].readyForDisplay) }
            writeToFile:[self outputPath:@"pip-progress.plist"] atomically:YES];
    } else [self finish:@"PiP caption acceptance requires iOS 17.4 or later"];
}
@end
