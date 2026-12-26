// SPDX-License-Identifier: Apache-2.0
#import "host.h"
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <CoreAudio/CoreAudio.h>
#import <fcntl.h>
#import <sys/stat.h>
#import <unistd.h>

// PulseAudio mixes application streams and converts sample rates. A queue
// buffer contains 10 ms of signed 16-bit audio in the direction's format.
enum { frames = 480, buffers = 3 };
static AudioStreamBasicDescription pcm(unsigned channels) {
    return (AudioStreamBasicDescription){
        .mSampleRate = 48000, .mFormatID = kAudioFormatLinearPCM,
        .mFormatFlags = kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked,
        .mBytesPerPacket = channels * 2, .mFramesPerPacket = 1,
        .mBytesPerFrame = channels * 2, .mChannelsPerFrame = channels, .mBitsPerChannel = 16
    };
}

static int fifo(NSString *dir, NSString *name, int access) {
    NSString *path = [dir stringByAppendingPathComponent:name];
    int fd = open(path.fileSystemRepresentation, access | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    struct stat info;
    if (fd >= 0 && (fstat(fd, &info) < 0 || !S_ISFIFO(info.st_mode) || info.st_uid != getuid() ||
                    (access == O_WRONLY && fcntl(fd, F_SETNOSIGPIPE, 1) < 0))) {
        close(fd);
        return -1;
    }
    return fd;
}

static const AudioObjectPropertyAddress devices[] = {
    { kAudioHardwarePropertyDefaultInputDevice, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain },
    { kAudioHardwarePropertyDefaultOutputDevice, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain },
};

@interface LAOHAudio : NSObject <LAOHMediaDevice> {
    dispatch_queue_t _queue, _retire;
    dispatch_source_t _listener, _controlReader, _playback;
    int _speaker, _mic, _control;
    AudioQueueRef _input, _output;
    AudioQueueBufferRef _free[buffers];
    unsigned _available;
    BOOL _paused, _started, _stopped, _outputError;
    BOOL _recorded, _played;
    uint8_t _request;
    uint64_t _inputGeneration, _outputGeneration;
    AudioObjectPropertyListenerBlock _deviceChange;
}
@end

@implementation LAOHAudio
- (void)watchSpeaker:(BOOL)watch {
    if (watch == !_paused || !_playback) return;
    _paused = !watch;
    if (watch) dispatch_resume(_playback);
    else dispatch_suspend(_playback);
}

- (void)closeOutput {
    _outputGeneration++;
    AudioQueueRef old = _output;
    _output = NULL;
    _available = 0;
    _started = NO;
    // Disposal synchronously waits for all work on the callback queue.
    // Detach first, then retire off that queue so new playback can start.
    if (old) dispatch_async(_retire, ^{ AudioQueueDispose(old, true); });
    [self watchSpeaker:YES];
}

- (void)closeInput {
    _inputGeneration++;
    AudioQueueRef old = _input;
    _input = NULL;
    if (old) dispatch_async(_retire, ^{
        AudioQueueDispose(old, true);
        os_log_debug(OS_LOG_DEFAULT, "LAOH media microphone stopped");
    });
}

- (void)outputFailed:(OSStatus)code {
    NSLog(@"Mac audio output error %d", (int)code);
    [self closeOutput];
    _outputError = YES;
    [self watchSpeaker:NO];
    if (_control >= 0) {
        uint8_t failure = 255;
        (void)write(_control, &failure, 1);
    }
}

- (void)reclaim:(AudioQueueBufferRef)buffer from:(AudioQueueRef)output {
    if (output != _output) return;
    if (!_played) {
        _played = YES;
        os_log_debug(OS_LOG_DEFAULT, "LAOH media output first buffer");
    }
    _free[_available++] = buffer;
    [self watchSpeaker:YES];
    [self pump];
}

// The FIFO itself supplies back pressure. Never keep pulling silence on a
// timer while the app is idle. Let the last queued samples reach the device.
- (void)pump {
    if (_stopped || !_playback || _outputError) return;
    if (!_output) {
        _played = NO;
        AudioStreamBasicDescription desc = pcm(2);
        __weak LAOHAudio *weak = self;
        OSStatus err = AudioQueueNewOutputWithDispatchQueue(&_output, &desc, 0, _queue,
            ^(AudioQueueRef q, AudioQueueBufferRef b) { [weak reclaim:b from:q]; });
        for (int i = 0; i < buffers && !err; i++)
            err = AudioQueueAllocateBuffer(_output, frames * 4, &_free[i]);
        if (err) { [self outputFailed:err]; return; }
        _available = buffers;
    }
    while (_available) {
        AudioQueueBufferRef b = _free[_available - 1];
        ssize_t n = read(_speaker, b->mAudioData, b->mAudioDataBytesCapacity);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && errno == EAGAIN) break;
        if (n <= 0 || n % 4) { [self outputFailed:n < 0 ? errno : EPIPE]; return; }
        b->mAudioDataByteSize = (UInt32)n;
        OSStatus err = AudioQueueEnqueueBuffer(_output, b, 0, NULL);
        if (err) { [self outputFailed:err]; return; }
        _available--;
        _outputGeneration++;
    }
    if (!_available) [self watchSpeaker:NO];
    if (!_started && _available < buffers) {
        OSStatus err = AudioQueueStart(_output, NULL);
        if (err) { [self outputFailed:err]; return; }
        _started = YES;
    }
    if (_available == buffers) {
        uint64_t generation = _outputGeneration;
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200 * NSEC_PER_MSEC), _queue, ^{
            if (generation == self->_outputGeneration) [self closeOutput];
        });
    }
}

- (void)inputFailed:(OSStatus)code {
    NSLog(@"Mac audio input error %d", (int)code);
    [self closeInput];
    if (_request && _control >= 0) (void)write(_control, &_request, 1);
    _request = 0;
}

- (void)record:(AudioQueueBufferRef)b from:(AudioQueueRef)q {
    if (q != _input) return;
    // A stalled consumer must not block the hardware callback or grow a
    // recording backlog. The server reads 16-bit mono samples from the FIFO.
    if (b->mAudioDataByteSize) {
        ssize_t n = write(_mic, b->mAudioData, b->mAudioDataByteSize);
        if (!_recorded && n > 0) {
            _recorded = YES;
            os_log_debug(OS_LOG_DEFAULT, "LAOH media microphone first buffer");
        }
        if (n != b->mAudioDataByteSize && !(n < 0 && (errno == EAGAIN || errno == EINTR))) {
            [self inputFailed:n < 0 ? errno : EIO];
            return;
        }
    }
    OSStatus err = AudioQueueEnqueueBuffer(q, b, 0, NULL);
    if (err) [self inputFailed:err];
}

- (void)openInput {
    _recorded = NO;
    AudioStreamBasicDescription desc = pcm(1);
    __weak LAOHAudio *weak = self;
    OSStatus err = AudioQueueNewInputWithDispatchQueue(&_input, &desc, 0, _queue,
        ^(AudioQueueRef q, AudioQueueBufferRef b, const AudioTimeStamp *t, UInt32 n,
          const AudioStreamPacketDescription *p) {
            (void)t; (void)n; (void)p;
            [weak record:b from:q];
        });
    for (int i = 0; i < buffers && !err; i++) {
        AudioQueueBufferRef b = NULL;
        err = AudioQueueAllocateBuffer(_input, frames * 2, &b);
        if (!err) err = AudioQueueEnqueueBuffer(_input, b, 0, NULL);
    }
    if (!err) err = AudioQueueStart(_input, NULL);
    if (err) [self inputFailed:err];
}

- (void)inputRequest:(uint8_t)request {
    [self closeInput];
    _request = request;
    if (!request || _stopped) return;
    uint64_t generation = _inputGeneration;
    MediaAccess(AVMediaTypeAudio, _queue, ^(BOOL granted) {
        if (generation != self->_inputGeneration) return;
        if (granted) [self openInput];
        else [self inputFailed:EACCES];
    });
}

- (void)commands {
    uint8_t events[64];
    ssize_t n = read(_control, events, sizeof(events));
    if (n < 0 && (errno == EINTR || errno == EAGAIN)) return;
    if (n <= 0) {
        [self inputRequest:0];
        dispatch_source_cancel(_controlReader);
        _controlReader = nil;
        _control = -1;
        return;
    }
    // Ignore intervening start/stop pairs which have already been cancelled.
    [self inputRequest:events[n-1]];
}

- (void)connect:(int)fd {
    if (_controlReader || _stopped) { close(fd); return; }
    _control = fd;
    __weak LAOHAudio *weak = self;
    _controlReader = MediaReader(fd, _queue, ^{ [weak commands]; });
}

- (void)deviceChanged:(AudioObjectPropertySelector)selector {
    if (_stopped) return;
    if (selector == kAudioHardwarePropertyDefaultInputDevice && _input)
        [self inputRequest:_request];
    if (selector == kAudioHardwarePropertyDefaultOutputDevice) {
        if (_outputError && _control >= 0) {
            uint8_t resume = 254;
            (void)write(_control, &resume, 1);
        }
        _outputError = NO;
        [self closeOutput];
    }
}

- (instancetype)initWithDirectory:(NSString *)dir {
    if (!(self = [super init])) return nil;
    _queue = dispatch_queue_create("laoh.audio", DISPATCH_QUEUE_SERIAL);
    _retire = dispatch_queue_create("laoh.audio.dispose", DISPATCH_QUEUE_SERIAL);
    _speaker = fifo(dir, @"speaker", O_RDONLY);
    _mic = fifo(dir, @"mic", O_WRONLY);
    _control = -1;
    if (_speaker < 0 || _mic < 0) {
        if (_speaker >= 0) close(_speaker);
        if (_mic >= 0) close(_mic);
        return nil;
    }
    __weak LAOHAudio *weak = self;
    _playback = MediaReader(_speaker, _queue, ^{ [weak pump]; });
    _listener = MediaListen([dir stringByAppendingPathComponent:@"control"], _queue,
                            ^(int fd) { [weak connect:fd]; });
    _deviceChange = ^(UInt32 n, const AudioObjectPropertyAddress *properties) {
        for (UInt32 i = 0; i < n; i++) [weak deviceChanged:properties[i].mSelector];
    };
    for (unsigned i = 0; i < 2; i++)
        AudioObjectAddPropertyListenerBlock(kAudioObjectSystemObject, &devices[i], _queue, _deviceChange);
    if (!_listener) { [self stop]; return nil; }
    return self;
}

- (void)stop {
    dispatch_sync(_queue, ^{
        if (self->_stopped) return;
        self->_stopped = YES;
        for (unsigned i = 0; i < 2; i++)
            AudioObjectRemovePropertyListenerBlock(kAudioObjectSystemObject, &devices[i],
                                                   self->_queue, self->_deviceChange);
        [self closeInput];
        [self closeOutput];
        if (self->_listener) dispatch_source_cancel(self->_listener);
        if (self->_controlReader) {
            // Distinguish normal window shutdown from a lost audio host.
            uint8_t stop = 0;
            (void)write(self->_control, &stop, 1);
            dispatch_source_cancel(self->_controlReader);
        }
        dispatch_source_cancel(self->_playback);
        close(self->_mic);
    });
    dispatch_sync(_retire, ^{});
}
@end

id<LAOHMediaDevice> MediaAudio(NSString *dir) {
    return [[LAOHAudio alloc] initWithDirectory:dir];
}
