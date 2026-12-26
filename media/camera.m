// SPDX-License-Identifier: Apache-2.0
#import "host.h"
#import "pixels.h"
#import <AVFoundation/AVFoundation.h>
#import <fcntl.h>
#import <sys/mman.h>
#import <sys/socket.h>
#import <unistd.h>

// A connection is one Linux open file description. Formats, queues and
// memory survive dup/fork. Only STREAMON starts the Apple capture session.
@interface LAOHCameraClient : NSObject <AVCaptureVideoDataOutputSampleBufferDelegate> {
    int _fd, _memory;
    dispatch_queue_t _io, _device;
    dispatch_source_t _reader;
    __weak NSMutableSet *_clients;
    hl_video_request _request;
    size_t _received, _bytes;
    Capture _video;
    uint8_t *_base, *_scratch;
    BOOL _notified, _starting;
    uint64_t _nextFrame;
    AVCaptureSession *_session;
    AVCaptureVideoDataOutput *_output;
    id _runtimeError, _interrupted;
}
- (instancetype)initWithFD:(int)fd clients:(NSMutableSet *)clients
                        io:(dispatch_queue_t)io device:(dispatch_queue_t)device;
- (void)disconnect;
@end

@implementation LAOHCameraClient
- (instancetype)initWithFD:(int)fd clients:(NSMutableSet *)clients
                        io:(dispatch_queue_t)io device:(dispatch_queue_t)device {
    if (!(self = [super init])) return nil;
    _fd = fd;
    _memory = -1;
    _io = io;
    _device = device;
    _clients = clients;
    CaptureInit(&_video);
    __weak LAOHCameraClient *weak = self;
    _reader = MediaReader(fd, io, ^{ [weak command]; });
    return self;
}

- (void)releaseFrames {
    if (_base) munmap(_base, _bytes);
    if (_memory >= 0) close(_memory);
    free(_scratch);
    _base = _scratch = NULL;
    _memory = -1;
    _bytes = 0;
}

- (BOOL)allocateFrames {
    [self releaseFrames];
    if (!_video.count) return YES;
    char name[32];
    snprintf(name, sizeof(name), "/laoh-%08x%08x%08x", arc4random(), arc4random(), arc4random());
    int fd = shm_open(name, O_CREAT | O_RDWR | O_EXCL, 0600);
    if (fd < 0) return NO;
    size_t bytes = (size_t)_video.count * _video.stride;
    // Remove the name before the object can hold any image data.
    if (shm_unlink(name) || fcntl(fd, F_SETFD, FD_CLOEXEC) < 0 || ftruncate(fd, bytes)) {
        close(fd);
        return NO;
    }
    void *frames = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (frames == MAP_FAILED) { close(fd); return NO; }
    _memory = fd;
    _base = frames;
    _bytes = bytes;
    return YES;
}

- (void)endCapture {
    _starting = NO;
    _video.running = 0;
    _nextFrame = 0;
    if (_runtimeError) [NSNotificationCenter.defaultCenter removeObserver:_runtimeError];
    if (_interrupted) [NSNotificationCenter.defaultCenter removeObserver:_interrupted];
    _runtimeError = _interrupted = nil;
    AVCaptureSession *session = _session;
    AVCaptureVideoDataOutput *output = _output;
    _session = nil;
    _output = nil;
    if (session) {
        dispatch_async(_device, ^{
            [output setSampleBufferDelegate:nil queue:NULL];
            [session stopRunning];
            os_log_debug(OS_LOG_DEFAULT, "LAOH media camera stopped");
        });
    }
}

- (void)disconnect {
    if (!_reader) return;
    dispatch_source_cancel(_reader);
    _reader = nil;
    [self endCapture];
    [self releaseFrames];
    [_clients removeObject:self];
}

- (void)notify {
    if (_reader && !_notified && (_video.fault || CaptureNext(&_video, COMPLETE) >= 0)) {
        uint8_t wake = HL_VIDEO_READY;
        if (write(_fd, &wake, 1) != 1) { [self disconnect]; return; }
        _notified = YES;
    }
}

- (void)reply:(int)error memory:(BOOL)memory {
    if (!_reader) return;
    uint8_t status = (uint8_t)error;
    unsigned size = !error && (_request.command & HL_VIDEO_READ) ? HL_VIDEO_SIZE(_request.command) : 0;
    struct iovec vec[2] = {{ &status, 1 }, { _request.data, size }};
    struct msghdr msg = { .msg_iov = vec, .msg_iovlen = size ? 2 : 1 };
    union { struct cmsghdr align; char bytes[CMSG_SPACE(sizeof(int))]; } control = {0};
    if (memory && !error) {
        msg.msg_control = control.bytes;
        msg.msg_controllen = sizeof(control.bytes);
        struct cmsghdr *c = CMSG_FIRSTHDR(&msg);
        c->cmsg_len = CMSG_LEN(sizeof(int));
        c->cmsg_level = SOL_SOCKET;
        c->cmsg_type = SCM_RIGHTS;
        memcpy(CMSG_DATA(c), &_memory, sizeof(_memory));
    }
    if (sendmsg(_fd, &msg, 0) != (ssize_t)(size + 1)) { [self disconnect]; return; }
    _notified = NO;
    [self notify];
}

- (void)lostCapture {
    if (!_video.running) return;
    [self endCapture];
    _video.fault = 1;
    [self notify];
}

- (void)startSession {
    unsigned height = _video.height;
    dispatch_queue_t io = _io;
    AVCaptureSession *session = [AVCaptureSession new];
    AVCaptureVideoDataOutput *output = [AVCaptureVideoDataOutput new];
    _session = session;
    _output = output;
    __weak LAOHCameraClient *weak = self;
    void (^lost)(NSNotification *) = ^(NSNotification *note) {
        dispatch_async(io, ^{
            LAOHCameraClient *client = weak;
            if (client && client->_session == note.object) [client lostCapture];
        });
    };
    NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
    _runtimeError = [center addObserverForName:AVCaptureSessionRuntimeErrorNotification
                                       object:session queue:nil usingBlock:lost];
    _interrupted = [center addObserverForName:AVCaptureSessionWasInterruptedNotification
                                       object:session queue:nil usingBlock:lost];
    dispatch_async(_device, ^{
        @autoreleasepool {
            // Select the current default per stream. The continuously
            // observed systemPreferredCamera can be nil on first access.
            AVCaptureDevice *camera = [AVCaptureDevice defaultDeviceWithMediaType:AVMediaTypeVideo];
            NSError *error = nil;
            AVCaptureDeviceInput *input = camera ?
                [AVCaptureDeviceInput deviceInputWithDevice:camera error:&error] : nil;
            const char *step = camera ? "input" : "device";
            BOOL ready = input && [session canAddInput:input];
            if (ready) {
                [session addInput:input];
                AVCaptureSessionPreset preset = height >= 1080 ? AVCaptureSessionPreset1920x1080 :
                    (height == 720 || height == 360) ? AVCaptureSessionPreset1280x720 :
                    AVCaptureSessionPreset640x480;
                if ([session canSetSessionPreset:preset]) session.sessionPreset = preset;
                step = "output";
                ready = [session canAddOutput:output];
            }
            if (ready) {
                [session addOutput:output];
                NSNumber *nv12 = @(kCVPixelFormatType_420YpCbCr8BiPlanarVideoRange);
                step = "format";
                ready = [output.availableVideoCVPixelFormatTypes containsObject:nv12];
                if (ready) {
                    output.videoSettings = @{(NSString *)kCVPixelBufferPixelFormatTypeKey: nv12};
                    output.alwaysDiscardsLateVideoFrames = YES;
                    [output setSampleBufferDelegate:weak queue:io];
                    step = "start";
                    [session startRunning];
                    ready = session.isRunning;
                }
            }
            if (!ready) NSLog(@"Mac camera %s error %ld", step, (long)error.code);
            dispatch_async(io, ^{
                if (self->_session != session) return;
                self->_starting = NO;
                self->_video.running = ready;
                if (!ready) [self endCapture];
                [self reply:ready ? 0 : ENODEV memory:NO];
            });
        }
    });
}

- (void)start {
    for (LAOHCameraClient *other in _clients) {
        if (other != self && (other->_starting || other->_video.running)) {
            [self reply:EBUSY memory:NO];
            return;
        }
    }
    _starting = YES;
    MediaAccess(AVMediaTypeVideo, _io, ^(BOOL allowed) {
        if (!self->_reader || !self->_starting) return;
        if (allowed) [self startSession];
        else {
            self->_starting = NO;
            [self reply:EACCES memory:NO];
        }
    });
}

- (void)command {
    if (!_reader) return;
    ssize_t n = read(_fd, (uint8_t *)&_request + _received, sizeof(_request) - _received);
    if (n < 0 && (errno == EINTR || errno == EAGAIN)) return;
    if (n <= 0 || _starting) { [self disconnect]; return; }
    _received += (size_t)n;
    if (_received < sizeof(_request)) return;
    _received = 0;
    if (_request.reserved || HL_VIDEO_SIZE(_request.command) > sizeof(_request.data)) {
        [self disconnect];
        return;
    }
    enum camera_action action;
    int error = CaptureControl(&_video, &_request, &action);
    if (!error) {
        switch (action) {
        case ALLOCATE:
            if (![self allocateFrames]) { _video.count = 0; error = ENOMEM; }
            break;
        case START: [self start]; return;
        case STOP: [self endCapture]; break;
        case MAP_FRAME: case CONFIGURE: break;
        }
    }
    [self reply:error memory:action == MAP_FRAME];
}

- (void)captureOutput:(AVCaptureOutput *)output didOutputSampleBuffer:(CMSampleBufferRef)sample
        fromConnection:(AVCaptureConnection *)connection {
    (void)connection;
    if (output != _output || !_video.running || _video.fault) return;
    uint64_t now = clock_gettime_nsec_np(CLOCK_MONOTONIC) / 1000;
    if (now + 2000 < _nextFrame) return;
    int index = CaptureNext(&_video, QUEUED);
    if (index < 0) return;
    uint64_t period = 1000000 / _video.fps;
    _nextFrame = (_nextFrame + period < now ? now : _nextFrame) + period;
    uint8_t *dst = _base + (size_t)index * _video.stride;
    if (!MediaPixels(CMSampleBufferGetImageBuffer(sample), &_video, dst, &_scratch)) {
        [self lostCapture];
        return;
    }
    CaptureComplete(&_video, index, now);
    if (_video.sequence == 1) os_log_debug(OS_LOG_DEFAULT, "LAOH media camera first frame");
    [self notify];
}
@end

@interface LAOHCamera : NSObject <LAOHMediaDevice> {
    dispatch_queue_t _io, _device;
    dispatch_source_t _listener;
    NSMutableSet *_clients;
}
@end

@implementation LAOHCamera
- (void)accept:(int)fd {
    if (!_listener || _clients.count >= 8) { close(fd); return; }
    [_clients addObject:[[LAOHCameraClient alloc] initWithFD:fd clients:_clients io:_io device:_device]];
}
- (instancetype)initWithDirectory:(NSString *)dir {
    if (!(self = [super init])) return nil;
    _io = dispatch_queue_create("laoh.camera.frames", DISPATCH_QUEUE_SERIAL);
    _device = dispatch_queue_create("laoh.camera.session", DISPATCH_QUEUE_SERIAL);
    _clients = [NSMutableSet set];
    __weak LAOHCamera *weak = self;
    _listener = MediaListen([dir stringByAppendingPathComponent:@"camera"], _io, ^(int fd) {
        [weak accept:fd];
    });
    return _listener ? self : nil;
}
- (void)stop {
    dispatch_sync(_io, ^{
        dispatch_source_cancel(self->_listener);
        self->_listener = nil;
        for (LAOHCameraClient *c in self->_clients.allObjects) [c disconnect];
    });
    dispatch_sync(_device, ^{});
}
@end

id<LAOHMediaDevice> MediaCamera(NSString *dir) {
    return [[LAOHCamera alloc] initWithDirectory:dir];
}
