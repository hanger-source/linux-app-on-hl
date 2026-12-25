// SPDX-License-Identifier: Apache-2.0
#import <AppKit/AppKit.h>
#import <UserNotifications/UserNotifications.h>
#import <os/log.h>

// All mutable state and all calls into the embedded client live on the main
// queue. The center's delegate is weak. The portal owns it for one session.
typedef void (*NotifyEvent)(uint32_t, uint64_t, const char *, int);

@interface LAOHNotifications : NSObject <UNUserNotificationCenterDelegate>
@property UNUserNotificationCenter *center;
@property NSString *prefix;
@property NSMutableDictionary<NSNumber *, UNNotificationRequest *> *active;
@property NSMutableDictionary<NSNumber *, UNNotificationCategory *> *categories;
@property NSMutableDictionary<NSNumber *, UNNotificationRequest *> *waiting;
@property NotifyEvent callback;
@property BOOL authorizing;
@property BOOL trace;
@end

@implementation LAOHNotifications

- (instancetype)init {
    if ((self = [super init])) {
        _prefix = [@"laoh." stringByAppendingString:NSUUID.UUID.UUIDString];
        _active = [NSMutableDictionary dictionary];
        _categories = [NSMutableDictionary dictionary];
        _waiting = [NSMutableDictionary dictionary];
        _center = UNUserNotificationCenter.currentNotificationCenter;
        _center.delegate = self;
        _trace = [NSProcessInfo.processInfo.environment[@"LAOH_TRACE_NOTIFICATIONS"] isEqual:@"1"];
        if (_trace) {
            [_center getNotificationSettingsWithCompletionHandler:^(UNNotificationSettings *settings) {
                os_log(OS_LOG_DEFAULT, "Desktop notifications authorization %ld, alerts %ld",
                       (long)settings.authorizationStatus, (long)settings.alertSetting);
            }];
        }
    }
    return self;
}

- (BOOL)current:(UNNotificationRequest *)request {
    NSDictionary *info = request.content.userInfo;
    UNNotificationRequest *live = self.active[info[@"id"]];
    return [live.identifier isEqual:request.identifier] &&
           [live.content.userInfo[@"revision"] isEqual:info[@"revision"]];
}

- (void)traceDelivery:(UNNotificationRequest *)request {
    // An accepted request and a notification present in Notification Center
    // are different observations. Never log identifiers or content.
    if (!self.trace) return;
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, NSEC_PER_SEC), dispatch_get_main_queue(), ^{
        [self.center getDeliveredNotificationsWithCompletionHandler:^(NSArray<UNNotification *> *items) {
            for (UNNotification *item in items) {
                if ([item.request.identifier isEqual:request.identifier] &&
                    [item.request.content.userInfo[@"revision"] isEqual:request.content.userInfo[@"revision"]]) {
                    os_log(OS_LOG_DEFAULT, "Desktop notification present in Notification Center");
                    return;
                }
            }
            os_log(OS_LOG_DEFAULT, "Desktop notification absent from Notification Center");
        }];
    });
}

- (void)remove:(NSString *)identifier {
    [self.center removePendingNotificationRequestsWithIdentifiers:@[identifier]];
    [self.center removeDeliveredNotificationsWithIdentifiers:@[identifier]];
}

- (void)withdraw:(NSNumber *)number {
    UNNotificationRequest *request = self.active[number];
    if (!request) return;
    [self.active removeObjectForKey:number];
    [self.waiting removeObjectForKey:number];
    [self.categories removeObjectForKey:number];
    [self remove:request.identifier];
    [self traceDelivery:request];
    [self.center setNotificationCategories:[NSSet setWithArray:self.categories.allValues]];
}

- (void)finish:(UNNotificationRequest *)request event:(const char *)event index:(int)index {
    if (![self current:request]) return;
    NSDictionary *info = request.content.userInfo;
    [self withdraw:info[@"id"]];
    self.callback([info[@"id"] unsignedIntValue], [info[@"revision"] unsignedLongLongValue], event, index);
}

- (void)submit:(UNNotificationRequest *)request {
    __weak LAOHNotifications *owner = self;
    [self.center addNotificationRequest:request withCompletionHandler:^(NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            LAOHNotifications *self = owner;
            if (!self) {
                [UNUserNotificationCenter.currentNotificationCenter
                    removeDeliveredNotificationsWithIdentifiers:@[request.identifier]];
                return;
            }
            NSDictionary *info = request.content.userInfo;
            if (![self current:request]) {
                // A withdrawal may have overtaken the asynchronous add. A
                // replacement shares its identifier and must stay visible.
                if (!self.active[info[@"id"]]) [self remove:request.identifier];
                return;
            }
            if (error) {
                os_log_error(OS_LOG_DEFAULT, "Desktop notification rejected, code %ld", (long)error.code);
                [self finish:request event:"failed" index:0];
                return;
            }
            [self traceDelivery:request];
            self.callback([info[@"id"] unsignedIntValue], [info[@"revision"] unsignedLongLongValue],
                          "accepted", 0);
        });
    }];
}

- (void)enqueue:(UNNotificationRequest *)request number:(NSNumber *)number
       category:(UNNotificationCategory *)category {
    self.categories[number] = category;
    self.active[number] = self.waiting[number] = request;
    if (self.authorizing) return;
    self.authorizing = YES;
    __weak LAOHNotifications *owner = self;
    // On first use the OS asks the user. Subsequent calls honor changes
    // made in System Settings without requiring a restart.
    [self.center requestAuthorizationWithOptions:UNAuthorizationOptionAlert | UNAuthorizationOptionSound
                              completionHandler:^(BOOL granted, NSError *error) {
        dispatch_async(dispatch_get_main_queue(), ^{
            LAOHNotifications *self = owner;
            if (!self) return;
            self.authorizing = NO;
            if (!self.callback) return;
            NSArray *batch = self.waiting.allValues;
            [self.waiting removeAllObjects];
            if (error || !granted)
                os_log(OS_LOG_DEFAULT, "Desktop notifications unavailable, code %ld", (long)error.code);
            [self.center setNotificationCategories:[NSSet setWithArray:self.categories.allValues]];
            for (UNNotificationRequest *item in batch) {
                if (granted && !error) [self submit:item];
                else [self finish:item event:"failed" index:0];
            }
        });
    }];
}

- (void)userNotificationCenter:(UNUserNotificationCenter *)center
       willPresentNotification:(UNNotification *)notification
         withCompletionHandler:(void (^)(UNNotificationPresentationOptions))completion {
    dispatch_async(dispatch_get_main_queue(), ^{
        UNNotificationRequest *request = notification.request;
        UNNotificationPresentationOptions options = UNNotificationPresentationOptionNone;
        if ([self current:request]) {
            options = UNNotificationPresentationOptionList;
            if (request.content.interruptionLevel != UNNotificationInterruptionLevelPassive)
                options |= UNNotificationPresentationOptionBanner;
            if (request.content.sound) options |= UNNotificationPresentationOptionSound;
        }
        completion(options);
    });
}

- (void)userNotificationCenter:(UNUserNotificationCenter *)center
 didReceiveNotificationResponse:(UNNotificationResponse *)response
         withCompletionHandler:(void (^)(void))completion {
    dispatch_async(dispatch_get_main_queue(), ^{
        UNNotificationRequest *request = response.notification.request;
        NSString *action = response.actionIdentifier;
        if ([self current:request]) {
            if ([action isEqual:UNNotificationDismissActionIdentifier]) {
                [self finish:request event:"dismissed" index:0];
            } else {
                int index = [action isEqual:UNNotificationDefaultActionIdentifier] ? -1 : action.intValue;
                [NSApp activate];
                [self finish:request event:"action" index:index];
            }
        }
        completion();
    });
}

@end

void *laoh_notifications_open(NotifyEvent callback) {
    LAOHNotifications *client = [LAOHNotifications new];
    client.callback = callback;
    return (__bridge_retained void *)client;
}

void laoh_notify(void *client, uint32_t number, uint64_t revision, const char *title, const char *body,
                 bool quiet, bool sound, const char **buttons) {
    LAOHNotifications *owner = (__bridge LAOHNotifications *)client;
    UNMutableNotificationContent *content = [UNMutableNotificationContent new];
    content.title = @(title);
    content.body = @(body);
    if (quiet) content.interruptionLevel = UNNotificationInterruptionLevelPassive;
    if (sound) content.sound = UNNotificationSound.defaultSound;
    content.userInfo = @{@"id": @(number), @"revision": @(revision)};
    NSString *identifier = [owner.prefix stringByAppendingFormat:@".%u", number];
    content.categoryIdentifier = [owner.prefix stringByAppendingFormat:@"-%llu", revision];
    NSMutableArray *actions = [NSMutableArray array];
    for (int i = 0; i < 4 && buttons[i]; i++) {
        [actions addObject:[UNNotificationAction actionWithIdentifier:@(i).stringValue
                               title:@(buttons[i]) options:UNNotificationActionOptionForeground]];
    }
    UNNotificationCategory *category = [UNNotificationCategory categoryWithIdentifier:content.categoryIdentifier
        actions:actions intentIdentifiers:@[] options:UNNotificationCategoryOptionCustomDismissAction];
    UNNotificationRequest *request = [UNNotificationRequest requestWithIdentifier:identifier
        content:content trigger:nil];
    [owner enqueue:request number:@(number) category:category];
}

void laoh_withdraw(void *client, uint32_t number) {
    [(__bridge LAOHNotifications *)client withdraw:@(number)];
}

void laoh_notifications_close(void *client) {
    LAOHNotifications *owner = (__bridge_transfer LAOHNotifications *)client;
    owner.callback = NULL;
    owner.center.delegate = nil;
    for (NSNumber *number in owner.active.allKeys) [owner withdraw:number];
}
