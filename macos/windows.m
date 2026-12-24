// SPDX-License-Identifier: Apache-2.0
#import <AppKit/AppKit.h>
#import <CoreText/CoreText.h>
#import <Python.h>
#import <signal.h>
#import <sys/stat.h>
#import <unistd.h>

// The bundle's main process owns the windows, menu and Dock identity.
// Its child manages only the private Linux session and its lifetime.
static void installMenus(void) {
    NSString *name = [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleName"];
    NSMenu *bar = [[NSMenu alloc] initWithTitle:@""];
    NSMenu *app = [[NSMenu alloc] initWithTitle:name];
    [bar addItemWithTitle:name action:nil keyEquivalent:@""].submenu = app;
    [app addItemWithTitle:[@"关于" stringByAppendingString:name] action:@selector(orderFrontStandardAboutPanel:) keyEquivalent:@""];
    [app addItem:NSMenuItem.separatorItem];
    [app addItemWithTitle:[@"隐藏" stringByAppendingString:name] action:@selector(hide:) keyEquivalent:@"h"];
    NSMenuItem *others = [app addItemWithTitle:@"隐藏其他应用" action:@selector(hideOtherApplications:) keyEquivalent:@"h"];
    others.keyEquivalentModifierMask = NSEventModifierFlagCommand | NSEventModifierFlagOption;
    [app addItemWithTitle:@"全部显示" action:@selector(unhideAllApplications:) keyEquivalent:@""];
    [app addItem:NSMenuItem.separatorItem];
    [app addItemWithTitle:[@"退出" stringByAppendingString:name] action:@selector(terminate:) keyEquivalent:@"q"].target = NSApp;
    NSMenu *windows = [[NSMenu alloc] initWithTitle:@"窗口"];
    [bar addItemWithTitle:@"窗口" action:nil keyEquivalent:@""].submenu = windows;
    // Borderless GTK windows can minimize but have no title-bar button
    // for performMiniaturize: to press. Keep AppKit's normal window target.
    [windows addItemWithTitle:@"最小化" action:@selector(miniaturize:) keyEquivalent:@"m"];
    [windows addItemWithTitle:@"缩放" action:@selector(performZoom:) keyEquivalent:@""];
    [windows addItem:NSMenuItem.separatorItem];
    [windows addItemWithTitle:@"前置全部窗口" action:@selector(arrangeInFront:) keyEquivalent:@""];
    NSApp.mainMenu = bar;
    NSApp.windowsMenu = windows;
}

static int fail(BOOL check, NSString *message) {
    fprintf(stderr, "%s\n", message.UTF8String);
    if (!check) {
        NSAlert *alert = [NSAlert new];
        alert.messageText = [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleDisplayName"];
        alert.informativeText = message;
        [alert addButtonWithTitle:@"知道了"];
        [alert runModal];
    }
    return 1;
}

static NSDictionary *launchMessage(NSFileHandle *reader) {
    NSMutableData *data = [NSMutableData data];
    while (data.length < 65536) {
        NSData *bytes = reader.availableData;
        if (!bytes.length) break;
        [data appendData:bytes];
        if (((const char *)data.bytes)[data.length-1] == '\n') {
            id value = [NSJSONSerialization JSONObjectWithData:data options:0 error:nil];
            return [value isKindOfClass:NSDictionary.class] ? value : nil;
        }
    }
    return nil;
}

// CoreText resolves the installed asset on this Mac. The PingFang path can
// change between OS updates. Never share the parent directory or user fonts.
static NSString *systemFontFiles(void) {
    NSFont *regular = [NSFont systemFontOfSize:NSFont.systemFontSize];
    NSMutableArray *fonts = [NSMutableArray arrayWithObject:regular];
    NSFont *italic = [NSFontManager.sharedFontManager convertFont:regular toHaveTrait:NSItalicFontMask];
    if (italic) [fonts addObject:italic];
    NSFont *chinese = [NSFont fontWithName:@"PingFangSC-Regular" size:NSFont.systemFontSize];
    if (chinese) [fonts addObject:chinese];
    NSMutableOrderedSet *paths = [NSMutableOrderedSet orderedSet];
    for (NSFont *font in fonts) {
        NSURL *url = CFBridgingRelease(CTFontCopyAttribute((__bridge CTFontRef)font, kCTFontURLAttribute));
        NSString *path = url.URLByResolvingSymlinksInPath.path;
        if (url.isFileURL && ([path hasPrefix:@"/System/Library/Fonts/"] ||
                              [path hasPrefix:@"/System/Library/AssetsV2/"]))
            [paths addObject:path];
    }
    NSData *json = [NSJSONSerialization dataWithJSONObject:paths.array options:0 error:nil];
    return [[NSString alloc] initWithData:json encoding:NSUTF8StringEncoding];
}

static NSDictionary *startSession(NSTask *task, NSPipe *client, NSString *resources, NSString *runtime, BOOL check) {
    // AppKit already knows the desktop bounds. Avoid starting another
    // Python process just to query NSScreen before the renderer attaches.
    NSArray<NSScreen *> *screens = NSScreen.screens;
    if (!screens.count) {
        NSLog(@"无法读取 macOS 显示器配置");
        return nil;
    }
    NSRect desktop = screens.firstObject.frame;
    CGFloat scale = 1;
    for (NSScreen *screen in screens) {
        desktop = NSUnionRect(desktop, screen.frame);
        scale = MAX(scale, screen.backingScaleFactor);
    }
    NSString *project = [resources stringByAppendingPathComponent:@"profile"];
    NSString *bin = [runtime stringByAppendingPathComponent:@"bin"];
    NSString *path = [bin stringByAppendingString:@":/usr/bin:/bin:/usr/sbin:/sbin"];
    NSBundle *bundle = NSBundle.mainBundle;
    NSString *helpers = [bundle.bundlePath stringByAppendingPathComponent:@"Contents/Helpers"];
    NSString *prefix = [helpers stringByAppendingPathComponent:[bundle objectForInfoDictionaryKey:@"LAOHHelperPrefix"]];
    task.executableURL = [NSURL fileURLWithPath:[prefix stringByAppendingString:@"-node"]];
    task.currentDirectoryURL = [NSURL fileURLWithPath:project];
    task.arguments = check ? @[@"session.mjs", @"--check-display"] : @[@"session.mjs"];
    NSString *appID = [bundle objectForInfoDictionaryKey:@"LAOHProfile"];
    NSString *base = [NSHomeDirectory() stringByAppendingPathComponent:@"Library/Application Support/Linux App on HL/Apps"];
    NSMutableDictionary *environment = [@{
        @"HOME": NSHomeDirectory(), @"TMPDIR": NSTemporaryDirectory(),
        @"PATH": path, @"USER": NSUserName(), @"LANG": @"zh_CN.UTF-8", @"LAOH_RUNTIME": runtime,
        @"LAOH_APP_NAME": [bundle objectForInfoDictionaryKey:@"CFBundleDisplayName"],
        @"LAOH_HELPER_PREFIX": prefix,
        @"LAOH_DESKTOP_WIDTH": @(NSWidth(desktop)).stringValue,
        @"LAOH_DESKTOP_HEIGHT": @(NSHeight(desktop)).stringValue,
        @"LAOH_DESKTOP_SCALE": @(scale).stringValue,
        @"LAOH_SYSTEM_FONTS": systemFontFiles(),
        @"LAOH_PROFILE": appID, @"LAOH_DATA_ROOT": [base stringByAppendingPathComponent:appID]
    } mutableCopy];
    if ([NSProcessInfo.processInfo.environment[@"LAOH_TRACE_RESIZE"] isEqualToString:@"1"])
        environment[@"LAOH_TRACE_RESIZE"] = @"1";
    if (!check && [NSProcessInfo.processInfo.environment[@"LAOH_TRACE_FAULT"] isEqualToString:@"1"])
        environment[@"HL_TRACE"] = @"proc,abi";
    if (check) {
        environment[@"LAOH_DATA_ROOT"] = [NSTemporaryDirectory() stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
        environment[@"PROBE_SECONDS"] = @"30";
    }
    task.environment = environment;
    NSPipe *response = [NSPipe pipe];
    task.standardInput = client;
    task.standardOutput = response;
    NSError *error = nil;
    if (![task launchAndReturnError:&error]) {
        NSLog(@"无法启动会话，错误码 %ld", (long)error.code);
        return nil;
    }

    // Keep Quit and the AppKit event loop responsive during cold startup.
    dispatch_semaphore_t ready = dispatch_semaphore_create(0);
    __block NSDictionary *message = nil;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            message = launchMessage(response.fileHandleForReading);
            dispatch_semaphore_signal(ready);
        }
    });
    while (dispatch_semaphore_wait(ready, DISPATCH_TIME_NOW)) {
        @autoreleasepool {
            NSEvent *e = [NSApp nextEventMatchingMask:NSEventMaskAny
                                             untilDate:[NSDate dateWithTimeIntervalSinceNow:0.05]
                                                inMode:NSDefaultRunLoopMode dequeue:YES];
            if (e) [NSApp sendEvent:e];
        }
    }
    return message;
}

static int runWindows(NSDictionary *message, NSString *runtime, const char *program, BOOL check) {
    NSDictionary *environment = message[@"env"];
    for (NSString *key in environment)
        setenv(key.UTF8String, [environment[key] UTF8String], 1);
    if (check) setenv("XPRA_HIDE_DOCK", "1", 1);
    NSString *script = [runtime stringByAppendingPathComponent:@"share/window_host.py"];
    char *argv[] = {
        (char *)program, (char *)script.fileSystemRepresentation,
        (char *)[message[@"socket"] fileSystemRepresentation],
        (char *)[message[@"dpr"] stringValue].UTF8String,
        (char *)[message[@"clipboard"] UTF8String], NULL
    };
    // Py_BytesMain finalizes Python before returning. AppKit still owns
    // GTK callbacks at that point, including during a session error alert.
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    PyStatus status = PyConfig_SetBytesArgv(&config, 5, argv);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return 2;

    PyObject *runpy = PyImport_ImportModule("runpy");
    PyObject *result = runpy ? PyObject_CallMethod(runpy, "run_path", "sOs", argv[1], Py_None, "__main__") : NULL;
    Py_XDECREF(runpy);
    if (result) {
        Py_DECREF(result);
        return 0;
    }
    if (!PyErr_ExceptionMatches(PyExc_SystemExit)) {
        PyErr_Print();
        return 2;
    }
    PyObject *exit = PyErr_GetRaisedException();
    PyObject *code = PyObject_GetAttrString(exit, "code");
    int rc = code == Py_None ? 0 : (code && PyLong_Check(code) ? PyLong_AsInt(code) : 2);
    Py_XDECREF(code);
    Py_DECREF(exit);
    if (PyErr_Occurred()) {
        PyErr_Print();
        return 2;
    }
    return rc;
}

static int runApplication(int argc, char **argv, NSString *runtime) {
    @autoreleasepool {
        umask(0077);
        BOOL check = argc == 2 && strcmp(argv[1], "--check-display") == 0;
        NSString *resources = NSBundle.mainBundle.resourcePath;
        [NSApplication sharedApplication];
        NSProcessInfo.processInfo.processName = [NSBundle.mainBundle objectForInfoDictionaryKey:@"CFBundleExecutable"];
        if (check) [NSApp setActivationPolicy:NSApplicationActivationPolicyProhibited];
        installMenus();
        [NSApp finishLaunching];
        NSTask *task = [NSTask new];
        dispatch_semaphore_t ended = dispatch_semaphore_create(0);
        task.terminationHandler = ^(NSTask *finished) {
            (void)finished;
            dispatch_semaphore_signal(ended);
        };
        NSPipe *client = [NSPipe pipe];
        NSDictionary *message = startSession(task, client, resources, runtime, check);
        if (!message[@"socket"] || !message[@"env"] || !message[@"dpr"] || !message[@"clipboard"]) {
            [client.fileHandleForWriting closeFile];
            if (task.running) [task terminate];
            return fail(check, @"请确认应用没有在其他窗口运行，且运行组件齐全。");
        }
        // Route renderer diagnostics through the existing filtered observer.
        // Closing both descriptors also notifies the owner on abnormal exit.
        int writer = client.fileHandleForWriting.fileDescriptor;
        int stderrCopy = dup(STDERR_FILENO);
        signal(SIGPIPE, SIG_IGN);
        if (dup2(writer, STDOUT_FILENO) < 0 || dup2(writer, STDERR_FILENO) < 0)
            return 1;
        [client.fileHandleForWriting closeFile];
        int result = runWindows(message, runtime, argv[0], check);
        fflush(NULL);
        close(STDOUT_FILENO);
        dup2(stderrCopy, STDERR_FILENO);
        close(stderrCopy);
        // Wait for the session owner without running pending GUI events.
        dispatch_semaphore_wait(ended, DISPATCH_TIME_FOREVER);
        if (check) {
            [NSFileManager.defaultManager trashItemAtURL:[NSURL fileURLWithPath:task.environment[@"LAOH_DATA_ROOT"]]
                                       resultingItemURL:nil error:nil];
        }
        // A normal guest exit closes the display socket. The renderer
        // reports a disconnect, while the session owner knows the cause.
        // The embedded client's CONNECTION_LOST status is 1.
        if (task.terminationReason != NSTaskTerminationReasonExit || task.terminationStatus != 0 ||
            (result != 0 && result != 1)) {
            NSLog(@"会话异常，进程 %d，终止类型 %ld，状态 %d，窗口 %d",
                  task.processIdentifier, (long)task.terminationReason, task.terminationStatus, result);
            return fail(check, [NSString stringWithFormat:@"应用意外结束（会话 %d，窗口 %d），请重新打开应用。",
                                task.terminationStatus, result]);
        }
        return 0;
    }
}

int LAOHWindowMain(int argc, char **argv, NSString *runtime) {
    int result = runApplication(argc, argv, runtime);
    // The alert, its nested event loop and the application autorelease
    // pool have all finished. No AppKit call may follow finalization.
    if (Py_IsInitialized() && Py_FinalizeEx() < 0) return 120;
    return result;
}
