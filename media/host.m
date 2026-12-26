// SPDX-License-Identifier: Apache-2.0
#import "host.h"
#import <AVFoundation/AVFoundation.h>
#import <fcntl.h>
#import <sys/socket.h>
#import <sys/stat.h>
#import <sys/un.h>
#import <unistd.h>

dispatch_source_t MediaReader(int fd, dispatch_queue_t queue, dispatch_block_t handler) {
    dispatch_source_t reader = dispatch_source_create(DISPATCH_SOURCE_TYPE_READ, fd, 0, queue);
    dispatch_source_set_event_handler(reader, handler);
    dispatch_source_set_cancel_handler(reader, ^{ close(fd); });
    dispatch_activate(reader);
    return reader;
}

dispatch_source_t MediaListen(NSString *path, dispatch_queue_t queue, void (^acceptClient)(int)) {
    struct sockaddr_un addr = { .sun_family = AF_UNIX };
    if (strlcpy(addr.sun_path, path.fileSystemRepresentation, sizeof(addr.sun_path)) >= sizeof(addr.sun_path))
        return nil;
    int listener = socket(AF_UNIX, SOCK_STREAM, 0);
    if (listener < 0) return nil;
    if (fcntl(listener, F_SETFD, FD_CLOEXEC) < 0 || fcntl(listener, F_SETFL, O_NONBLOCK) < 0 ||
        bind(listener, (struct sockaddr *)&addr, sizeof(addr)) || chmod(addr.sun_path, 0600) ||
        listen(listener, 8)) {
        close(listener);
        return nil;
    }
    return MediaReader(listener, queue, ^{
        int fd = accept(listener, NULL, NULL);
        if (fd < 0) return;
        uid_t uid;
        gid_t gid;
        int one = 1;
        if (getpeereid(fd, &uid, &gid) || uid != getuid() ||
            fcntl(fd, F_SETFD, FD_CLOEXEC) < 0 || fcntl(fd, F_SETFL, O_NONBLOCK) < 0 ||
            setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &one, sizeof(one))) {
            close(fd);
            return;
        }
        acceptClient(fd);
    });
}

void MediaAccess(NSString *type, dispatch_queue_t queue, void (^result)(BOOL)) {
    AVAuthorizationStatus status = [AVCaptureDevice authorizationStatusForMediaType:type];
    // Lifecycle only. Never log device names, client properties or samples.
    if ([type isEqualToString:AVMediaTypeVideo])
        os_log_debug(OS_LOG_DEFAULT, "LAOH media camera request status=%ld", (long)status);
    else
        os_log_debug(OS_LOG_DEFAULT, "LAOH media microphone request status=%ld", (long)status);
    if (status == AVAuthorizationStatusNotDetermined) {
        [AVCaptureDevice requestAccessForMediaType:type completionHandler:^(BOOL allowed) {
            dispatch_async(queue, ^{ result(allowed); });
        }];
    } else {
        result(status == AVAuthorizationStatusAuthorized);
    }
}

static id<LAOHMediaDevice> audio, camera;

int LAOHMediaStart(const char *directory) {
    @autoreleasepool {
        if (audio || camera || !directory) return -1;
        NSString *path = [NSString stringWithUTF8String:directory];
        if (!path.isAbsolutePath) return -1;
        audio = MediaAudio(path);
        if (audio) camera = MediaCamera(path);
        if (audio && camera) {
            os_log_debug(OS_LOG_DEFAULT, "LAOH media host ready");
            return 0;
        }
        LAOHMediaStop();
        return -1;
    }
}

void LAOHMediaStop(void) {
    [camera stop];
    [audio stop];
    camera = nil;
    audio = nil;
}
