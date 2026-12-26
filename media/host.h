// SPDX-License-Identifier: Apache-2.0
#import <Foundation/Foundation.h>
#import <os/log.h>

@protocol LAOHMediaDevice
- (void)stop;
@end

// Each connection and all subsequent callbacks for a device belong to its
// serial queue. The service owns accepted descriptors until disconnection.
dispatch_source_t MediaListen(NSString *path, dispatch_queue_t queue, void (^acceptClient)(int));
dispatch_source_t MediaReader(int fd, dispatch_queue_t queue, dispatch_block_t handler);
void MediaAccess(NSString *type, dispatch_queue_t queue, void (^result)(BOOL));
id<LAOHMediaDevice> MediaAudio(NSString *directory);
id<LAOHMediaDevice> MediaCamera(NSString *directory);

int LAOHMediaStart(const char *directory);
void LAOHMediaStop(void);
