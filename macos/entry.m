// SPDX-License-Identifier: Apache-2.0
#import <AppKit/AppKit.h>
#import <dlfcn.h>
#import <sys/stat.h>

// The executable and Info.plist belong to the installed application. Its
// window host and Python framework live together in a versioned runtime.
typedef int (*WindowMain)(int, char **, NSString *);

int main(int argc, char **argv) {
    @autoreleasepool {
        umask(0077);
        BOOL check = argc == 2 && strcmp(argv[1], "--check-display") == 0;
        NSBundle *bundle = NSBundle.mainBundle;
        NSString *version = [bundle objectForInfoDictionaryKey:@"LAOHRuntime"];
        NSString *home = NSHomeDirectory();
        if (check && getenv("LAOH_CHECK_HOME"))
            home = [NSString stringWithUTF8String:getenv("LAOH_CHECK_HOME")];
        NSString *base = [home stringByAppendingPathComponent:@"Library/Application Support/Linux App on HL/Runtimes"];
        NSString *runtime = [base stringByAppendingPathComponent:version];
        NSString *library = [runtime stringByAppendingPathComponent:@"bin/windows.dylib"];
        // CPython extension modules resolve Python's C API in the host.
        void *handle = dlopen(library.fileSystemRepresentation, RTLD_NOW | RTLD_GLOBAL);
        WindowMain start = handle ? (WindowMain)dlsym(handle, "LAOHWindowMain") : NULL;
        if (start) return start(argc, argv, runtime);

        NSString *message = [NSString stringWithFormat:@"无法加载运行环境 %@。请在这台 Mac 上重新运行对应版本的安装器。", version];
        if (check) {
            fprintf(stderr, "%s\n%s\n", message.UTF8String, dlerror());
        } else {
            [NSApplication sharedApplication];
            NSAlert *alert = [NSAlert new];
            alert.messageText = [bundle objectForInfoDictionaryKey:@"CFBundleDisplayName"];
            alert.informativeText = message;
            [alert runModal];
        }
        return 1;
    }
}
