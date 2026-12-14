// Copyright (c) 2026 Marc-Andre Voyer (marcandre.voyer@gmail.com)
// SPDX-License-Identifier: MIT

#import <Foundation/Foundation.h>

@interface VLCRendererItem : NSObject
@end
@implementation VLCRendererItem
@end

@interface VLCRendererDiscovererDescription : NSObject
@property(nonatomic, copy) NSString *name;
@end
@implementation VLCRendererDiscovererDescription
@end

@class VLCRendererDiscoverer;
@protocol VLCRendererDiscovererDelegate <NSObject>
- (void)rendererDiscovererItemAdded:(VLCRendererDiscoverer *)discoverer item:(VLCRendererItem *)item;
- (void)rendererDiscovererItemDeleted:(VLCRendererDiscoverer *)discoverer item:(VLCRendererItem *)item;
@end

static int starts, stops, releases, failedReleases;
@interface VLCRendererDiscoverer : NSObject
@property(nonatomic, weak) id<VLCRendererDiscovererDelegate> delegate;
@property(nonatomic) BOOL startsSuccessfully;
+ (NSArray *)list;
- (instancetype)initWithName:(NSString *)name;
- (BOOL)start;
- (void)stop;
@end
@implementation VLCRendererDiscoverer
+ (NSArray *)list {
    VLCRendererDiscovererDescription *worker = [VLCRendererDiscovererDescription new];
    worker.name = @"worker";
    VLCRendererDiscovererDescription *failure = [VLCRendererDiscovererDescription new];
    failure.name = @"failure";
    return @[worker, failure];
}
- (instancetype)initWithName:(NSString *)name {
    if ((self = [super init])) _startsSuccessfully = [name isEqualToString:@"worker"];
    return self;
}
- (BOOL)start {
    if (self.startsSuccessfully) starts++;
    return self.startsSuccessfully;
}
- (void)stop { assert(self.startsSuccessfully); stops++; }
- (void)dealloc { if (self.startsSuccessfully) releases++; else failedReleases++; }
@end

#import "CastDiscovery.m"

@interface TestDiscovery : LGVideoCastDiscovery
@property(nonatomic) NSTimeInterval now;
@end
@implementation TestDiscovery
- (NSTimeInterval)uptime { return self.now; }
@end

static void drain(void) { dispatch_sync(LGVideoTeardownQueue(), ^{}); }

int main(void) {
    @autoreleasepool {
        TestDiscovery *owner = [TestDiscovery new];
        owner.now = 1;
        assert(starts == 0 && !owner.scan);
        LGVideoCastScan *old = [owner open];
        VLCRendererItem *first = [VLCRendererItem new];
        [old rendererDiscovererItemAdded:nil item:first];
        [old rendererDiscovererItemAdded:nil item:first];
        assert(owner.scan.items.count == 1 && starts == 1 && !owner.expiry);
        [owner dismiss];
        assert(owner.deadline == 11);
        NSTimer *cancelled = owner.expiry;
        owner.now = 10;
        assert([owner open] == old && starts == 1 && old.items.firstObject == first);
        [cancelled fire];
        assert(owner.pickerOpen && owner.scan == old && !owner.expiry);
        owner.now = 20; // More than the first deadline, while the picker is visible.
        [owner dismiss];
        [owner dismiss];
        assert(owner.deadline == 30);
        dispatch_semaphore_t queued = dispatch_semaphore_create(0);
        __block BOOL eventDrained = NO;
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_DEFAULT, 0), ^{
            [old rendererDiscovererItemAdded:nil item:[VLCRendererItem new]];
            dispatch_async(dispatch_get_main_queue(), ^{ eventDrained = YES; });
            dispatch_semaphore_signal(queued);
        });
        assert(dispatch_semaphore_wait(queued, dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC)) == 0);
        owner.now = 30;
        [owner.expiry fire];
        drain();
        assert(!owner.scan && !old.items && stops == 1 && releases == 1);

        LGVideoCastScan *current = [owner open];
        NSDate *limit = [NSDate dateWithTimeIntervalSinceNow:1];
        while (!eventDrained && [limit timeIntervalSinceNow] > 0)
            [NSRunLoop.mainRunLoop runMode:NSDefaultRunLoopMode beforeDate:limit];
        assert(eventDrained && current.items.count == 0 && !old.items);
        VLCRendererItem *selected = [VLCRendererItem new];
        [old rendererDiscovererItemAdded:nil item:first];
        [old rendererDiscovererItemDeleted:nil item:selected];
        [current rendererDiscovererItemAdded:nil item:selected];
        owner.casting = YES;
        [owner dismiss];
        owner.now = 90;
        assert(current != old && owner.scan == current && current.items.count == 1 && !owner.expiry && stops == 1);
        [current rendererDiscovererItemDeleted:nil item:selected];
        assert(current.items.count == 0 && owner.casting); // VLC owns the established iOS route.
        owner.casting = NO; // Return to this device.
        assert(owner.deadline == 100);
        owner.now = 100;
        assert([owner open] != current); // Reopen wins over a due timer that has yet to run.
        [owner stop]; // Revoke with the picker still open.
        [owner stop];
        [owner dismiss];
        drain();
        assert(!owner.scan && !owner.expiry && starts == 3 && stops == 3 && releases == 3);
        [owner open];
        [owner dismiss];
        [owner stop]; // Close during grace.
        [owner stop];
        drain();
        assert(!owner.scan && !owner.expiry && starts == 4 && stops == 4 && releases == 4 && failedReleases == 4);
        puts("iOS generated receivers: 4 starts, 4 stops, 4 releases, 4 failed starts released");
    }
}
