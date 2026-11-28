// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

static const NSTimeInterval LGVideoCastReopenGrace = 10;

// Both idle and final retirement can join VLC threads that still need the UI.
static dispatch_queue_t LGVideoTeardownQueue(void) {
    static dispatch_queue_t queue;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ queue = dispatch_queue_create("logistics.video.teardown", DISPATCH_QUEUE_SERIAL); });
    return queue;
}

@interface LGVideoCastScan : NSObject <VLCRendererDiscovererDelegate>
@property(nonatomic, strong) NSMutableOrderedSet<VLCRendererItem *> *items;
@property(nonatomic, strong) NSMutableArray<VLCRendererDiscoverer *> *workers;
@end

@implementation LGVideoCastScan
- (void)deliverItem:(VLCRendererItem *)item added:(BOOL)added {
    __weak LGVideoCastScan *weakScan = self;
    dispatch_block_t event = ^{
        LGVideoCastScan *scan = weakScan;
        if (added) [scan.items addObject:item];
        else [scan.items removeObject:item];
    };
    if (NSThread.isMainThread) event();
    else dispatch_async(dispatch_get_main_queue(), event);
}
- (void)rendererDiscovererItemAdded:(VLCRendererDiscoverer *)discoverer item:(VLCRendererItem *)item {
    [self deliverItem:item added:YES];
}
- (void)rendererDiscovererItemDeleted:(VLCRendererDiscoverer *)discoverer item:(VLCRendererItem *)item {
    [self deliverItem:item added:NO];
}
@end

@interface LGVideoCastDiscovery : NSObject
@property(nonatomic, strong) LGVideoCastScan *scan;
@property(nonatomic) BOOL pickerOpen, casting;
@property(nonatomic) NSTimeInterval deadline;
@property(nonatomic, strong) NSTimer *expiry;
- (LGVideoCastScan *)open;
- (void)dismiss;
- (void)stop;
@end

@implementation LGVideoCastDiscovery
- (NSTimeInterval)uptime { return NSProcessInfo.processInfo.systemUptime; }
- (LGVideoCastScan *)open {
    if (self.deadline && [self uptime] >= self.deadline) [self stop];
    [self cancelDeadline];
    self.pickerOpen = YES;
    if (self.scan) return self.scan;
    LGVideoCastScan *scan = [LGVideoCastScan new];
    self.scan = scan;
    scan.items = [NSMutableOrderedSet orderedSet];
    scan.workers = [NSMutableArray array];
    for (VLCRendererDiscovererDescription *description in [VLCRendererDiscoverer list]) {
        VLCRendererDiscoverer *worker = [[VLCRendererDiscoverer alloc] initWithName:description.name];
        if (!worker) continue;
        // The pinned wrapper delivers callbacks from VLC threads by default.
        // Keep our own main-queue snapshot instead of reading its live array.
        worker.delegate = scan;
        if ([worker start]) [scan.workers addObject:worker];
        else worker.delegate = nil;
    }
    NSLog(@"[VideoCastDiscovery] start workers=%lu", (unsigned long)scan.workers.count);
    return scan;
}
- (void)dismiss {
    if (!self.pickerOpen) return;
    self.pickerOpen = NO;
    [self scheduleExpiry];
}
- (void)setCasting:(BOOL)casting {
    if (_casting == casting) return;
    _casting = casting;
    if (casting) [self cancelDeadline];
    else [self scheduleExpiry];
}
- (void)scheduleExpiry {
    if (!self.scan || self.pickerOpen || self.casting || self.expiry) return;
    self.deadline = [self uptime] + LGVideoCastReopenGrace;
    __weak LGVideoCastDiscovery *weakOwner = self;
    self.expiry = [NSTimer timerWithTimeInterval:LGVideoCastReopenGrace repeats:NO block:^(NSTimer *timer) {
        LGVideoCastDiscovery *owner = weakOwner;
        if (owner.expiry == timer) [owner stop];
    }];
    [NSRunLoop.mainRunLoop addTimer:self.expiry forMode:NSRunLoopCommonModes];
}
- (void)cancelDeadline {
    [self.expiry invalidate];
    self.expiry = nil;
    self.deadline = 0;
}
- (void)stop {
    [self cancelDeadline];
    self.pickerOpen = NO;
    LGVideoCastScan *retired = self.scan;
    self.scan = nil;
    if (!retired) return;
    retired.items = nil;
    __block NSArray<VLCRendererDiscoverer *> *workers = retired.workers;
    retired.workers = nil;
    dispatch_async(LGVideoTeardownQueue(), ^{
        @autoreleasepool {
            for (VLCRendererDiscoverer *worker in workers) [worker stop];
            NSLog(@"[VideoCastDiscovery] stop workers=%lu", (unsigned long)workers.count);
            workers = nil;
        }
    });
}
@end
