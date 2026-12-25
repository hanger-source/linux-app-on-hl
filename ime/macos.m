// Compose in the foreground Mac application. No guest document contents cross
// this boundary: only an input context generation and its caret rectangle.
#import <AppKit/AppKit.h>
#import <Carbon/Carbon.h>
#include <sys/socket.h>
#include <sys/un.h>
#include "wire.h"

static NSString *inputSource(void) {
    TISInputSourceRef source = TISCopyCurrentKeyboardInputSource();
    if (!source) return nil;
    CFStringRef type = TISGetInputSourceProperty(source, kTISPropertyInputSourceType);
    NSString *identifier = nil;
    if (type && (CFEqual(type, kTISTypeKeyboardInputMode) ||
                 CFEqual(type, kTISTypeKeyboardInputMethodWithoutModes) ||
                 CFEqual(type, kTISTypeKeyboardInputMethodModeEnabled))) {
        identifier = [(__bridge NSString *)TISGetInputSourceProperty(source, kTISPropertyInputSourceID) copy];
    }
    CFRelease(source);
    return identifier;
}

static NSString *plain(id value) {
    return [value isKindOfClass:NSAttributedString.class] ? [value string] : value;
}

// X11 may still describe the previous desktop while AppKit is reconnecting
// screens. Resolve both caret formats relative to the receiving window.
static NSRect caretRect(LAOHFocus focus, NSPoint rootOrigin, NSRect content, CGFloat scale) {
    NSPoint origin = (focus.flags & LAOH_RELATIVE) ? NSZeroPoint : rootOrigin;
    CGFloat height = MAX(1, focus.height / scale);
    return NSMakeRect(NSMinX(content) + (focus.x - origin.x) / scale,
                      NSMaxY(content) - (focus.y - origin.y) / scale - height,
                      MAX(1, focus.width / scale), height);
}

@interface LAOHInput : NSObject <NSTextInputClient>
- (instancetype)initWithSocket:(int)fd scale:(CGFloat)scale;
- (BOOL)handle:(NSEvent *)event rootOrigin:(NSPoint)origin;
- (void)stop;
@end

@implementation LAOHInput {
    int _fd;
    CGFloat _scale;
    dispatch_source_t _reader, _writer;
    NSMutableData *_pending;
    LAOHFocus _focus, _incoming;
    size_t _count;
    NSTextInputContext *_context;
    __weak NSWindow *_window;
    NSPoint _rootOrigin;
    NSString *_source, *_marked;
    NSRange _selection;
    NSMutableIndexSet *_consumed;
    BOOL _active, _changed, _command;
}

- (instancetype)initWithSocket:(int)fd scale:(CGFloat)scale {
    if (!(self = [super init])) return nil;
    _fd = fd;
    _scale = scale;
    _consumed = [NSMutableIndexSet indexSet];
    _pending = [NSMutableData data];
    _context = [[NSTextInputContext alloc] initWithClient:self];
    _reader = dispatch_source_create(DISPATCH_SOURCE_TYPE_READ, fd, 0, dispatch_get_main_queue());
    __weak LAOHInput *weak = self;
    dispatch_source_set_event_handler(_reader, ^{ [weak readFocus]; });
    dispatch_source_set_cancel_handler(_reader, ^{ close(fd); });
    dispatch_resume(_reader);
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(resign:)
        name:NSApplicationDidResignActiveNotification object:NSApp];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(windowMoved:)
        name:NSWindowDidMoveNotification object:nil];
    return self;
}

- (void)stop {
    if (_fd < 0) return;
    [NSNotificationCenter.defaultCenter removeObserver:self];
    _fd = -1;
    [self deactivate];
    if (_writer) dispatch_source_cancel(_writer);
    dispatch_source_cancel(_reader);
    _context = nil;
}

- (void)failed {
    fprintf(stderr, "LAOH input transport error\n");
    [self stop];
}

- (void)readFocus {
    while (_fd >= 0) {
        ssize_t n = recv(_fd, (char *)&_incoming + _count, sizeof(_incoming) - _count, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && errno == EAGAIN) return;
        if (n <= 0) { [self failed]; return; }
        _count += n;
        if (_count != sizeof(_incoming)) continue;
        _count = 0;
        if (_incoming.version != LAOH_IME_VERSION) { [self failed]; return; }
        if (!_focus.version) {
            LAOHEdit hello = {LAOH_IME_VERSION, _incoming.generation, LAOH_HELLO, 0, 0};
            [_pending appendBytes:&hello length:sizeof(hello)];
            [self flush];
        }
        if (_focus.generation != _incoming.generation) [self deactivate];
        _focus = _incoming;
        if (_active) [_context invalidateCharacterCoordinates];
    }
}

- (void)flush {
    while (_pending.length && _fd >= 0) {
        ssize_t n = send(_fd, _pending.bytes, _pending.length, 0);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 && errno == EAGAIN) {
            if (!_writer) {
                _writer = dispatch_source_create(DISPATCH_SOURCE_TYPE_WRITE, _fd, 0, dispatch_get_main_queue());
                __weak LAOHInput *weak = self;
                dispatch_source_set_event_handler(_writer, ^{ [weak flush]; });
                dispatch_resume(_writer);
            }
            return;
        }
        if (n <= 0) { [self failed]; return; }
        [_pending replaceBytesInRange:NSMakeRange(0, n) withBytes:NULL length:0];
    }
    if (_writer) {
        dispatch_source_cancel(_writer);
        _writer = nil;
    }
}

- (void)send:(uint32_t)action string:(NSString *)string cursor:(NSUInteger)cursor {
    if (!_active || _fd < 0) return;
    NSData *data = [string dataUsingEncoding:NSUTF8StringEncoding];
    if (!data || data.length > LAOH_TEXT_LIMIT || _pending.length > 4 * LAOH_TEXT_LIMIT) {
        [self failed];
        return;
    }
    LAOHEdit edit = {LAOH_IME_VERSION, _focus.generation, action, (uint32_t)data.length,
                     (uint32_t)[[string substringToIndex:cursor] lengthOfBytesUsingEncoding:NSUTF8StringEncoding]};
    [_pending appendBytes:&edit length:sizeof(edit)];
    [_pending appendData:data];
    _changed = YES;
    [self flush];
}

- (void)deactivate {
    if (!_active) return;
    if (_marked.length) [self send:LAOH_CANCEL string:@"" cursor:0];
    _active = NO;
    _marked = nil;
    _selection = NSMakeRange(0, 0);
    [_context discardMarkedText];
    [_context deactivate];
    _source = nil;
    _window = nil;
}

- (void)resign:(NSNotification *)notification {
    [self deactivate];
    [_consumed removeAllIndexes];
}

- (void)windowMoved:(NSNotification *)notification {
    if (_active && notification.object == _window) [_context invalidateCharacterCoordinates];
}

- (BOOL)handle:(NSEvent *)event rootOrigin:(NSPoint)origin {
    if (event.type == NSEventTypeKeyUp) {
        if (![_consumed containsIndex:event.keyCode]) return NO;
        [_consumed removeIndex:event.keyCode];
        return YES;
    }
    if (event.type != NSEventTypeKeyDown || _fd < 0) return NO;
    if (!event.isARepeat) [_consumed removeIndex:event.keyCode];
    // The GTK event may run before the queue delivers focus from the last click.
    [self readFocus];
    if (!(_focus.flags & LAOH_FOCUS) || _fd < 0 ||
        (event.modifierFlags & (NSEventModifierFlagCommand | NSEventModifierFlagControl))) return NO;
    NSWindow *window = event.window ?: NSApp.keyWindow;
    if (!window || (!window.isKeyWindow && !window.isMainWindow)) return NO;
    NSString *source = inputSource();
    if (_active && (_window != window || ![_source isEqualToString:source])) [self deactivate];
    if (!source) return NO;
    if (!NSEqualPoints(_rootOrigin, origin)) {
        _rootOrigin = origin;
        if (_active) [_context invalidateCharacterCoordinates];
    }
    if (!_active) {
        _window = window;
        _source = source;
        _context.selectedKeyboardInputSource = source;
        [_context activate];
        _active = YES;
    }
    _changed = _command = NO;
    BOOL handled = [_context handleEvent:event];
    if (!_changed && (_command || !handled)) return NO;
    [_consumed addIndex:event.keyCode];
    return YES;
}

- (NSWindow *)window { return _window; }
- (BOOL)hasMarkedText { return _marked.length != 0; }
- (NSRange)markedRange { return _marked.length ? NSMakeRange(0, _marked.length) : NSMakeRange(NSNotFound, 0); }
- (NSRange)selectedRange { return _selection; }
- (NSArray *)validAttributesForMarkedText { return @[]; }
- (NSUInteger)characterIndexForPoint:(NSPoint)point { return NSNotFound; }
- (void)doCommandBySelector:(SEL)command { _command = YES; }

- (void)setMarkedText:(id)value selectedRange:(NSRange)range replacementRange:(NSRange)replacement {
    if (!_active) return;
    _marked = [plain(value) copy];
    NSUInteger pos = MIN(range.location, _marked.length);
    _selection = NSMakeRange(pos, MIN(range.length, _marked.length - pos));
    [self send:_marked.length ? LAOH_MARK : LAOH_CANCEL string:_marked cursor:pos];
}

- (void)unmarkText {
    if (_marked.length) [self insertText:_marked replacementRange:NSMakeRange(NSNotFound, 0)];
}

- (void)insertText:(id)value replacementRange:(NSRange)range {
    NSString *text = plain(value);
    if (!_marked.length && text.length == 1 &&
        [NSCharacterSet.controlCharacterSet characterIsMember:[text characterAtIndex:0]]) {
        _command = YES;
        return;
    }
    _marked = nil;
    _selection = NSMakeRange(0, 0);
    [self send:text.length ? LAOH_COMMIT : LAOH_CANCEL string:text cursor:0];
}

- (NSAttributedString *)attributedSubstringForProposedRange:(NSRange)range actualRange:(NSRangePointer)actual {
    if (range.location > _marked.length || !_marked.length) return nil;
    range.length = MIN(range.length, _marked.length - range.location);
    if (actual) *actual = range;
    return [[NSAttributedString alloc] initWithString:[_marked substringWithRange:range]];
}

- (NSRect)firstRectForCharacterRange:(NSRange)range actualRange:(NSRangePointer)actual {
    if (actual) *actual = _selection;
    NSWindow *window = _window;
    if (!window) return NSZeroRect;
    NSView *content = window.contentView;
    NSRect frame = [window convertRectToScreen:[content convertRect:content.bounds toView:nil]];
    return caretRect(_focus, _rootOrigin, frame, _scale);
}
@end

bool laoh_input_key(void *opaque, void *native, int32_t rootX, int32_t rootY) {
    NSEvent *event = (__bridge NSEvent *)native;
    if (event.type != NSEventTypeKeyDown && event.type != NSEventTypeKeyUp) return 0;
    return [(__bridge LAOHInput *)opaque handle:event rootOrigin:NSMakePoint(rootX, rootY)];
}

void *laoh_input_open(const char *path, double scale) {
    struct sockaddr_un addr = {.sun_family = AF_UNIX};
    if (strlcpy(addr.sun_path, path, sizeof(addr.sun_path)) >= sizeof(addr.sun_path) || scale < 1)
        return NULL;
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0) return NULL;
    int yes = 1;
    if (fcntl(fd, F_SETFD, FD_CLOEXEC) || setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes)) ||
        connect(fd, (struct sockaddr *)&addr, sizeof(addr)) || fcntl(fd, F_SETFL, O_NONBLOCK)) {
        close(fd);
        return NULL;
    }
    return (__bridge_retained void *)[[LAOHInput alloc] initWithSocket:fd scale:scale];
}

void laoh_input_close(void *opaque) {
    LAOHInput *input = (__bridge_transfer LAOHInput *)opaque;
    [input stop];
}
