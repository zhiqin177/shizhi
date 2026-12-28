// Finder starts the existing loopback service. This menu only sends fixed local commands.
#import <AppKit/AppKit.h>
#import <signal.h>

@interface ShizhiLauncher : NSObject <NSApplicationDelegate>
@property(strong) NSStatusItem *status;
@property(strong) NSMenuItem *stateLine, *showItem, *inviteItem, *quitItem;
@property(strong) NSTask *service;
@property(strong) NSPipe *input, *output;
@property(strong) NSMutableData *pending;
@property BOOL quitting;
@property BOOL ready;
@end

@implementation ShizhiLauncher

- (void)notice:(NSString *)title detail:(NSString *)detail {
    NSAlert *alert = [NSAlert new];
    alert.messageText = title;
    alert.informativeText = detail;
    [alert addButtonWithTitle:@"知道了"];
    [NSApp activateIgnoringOtherApps:YES];
    [alert runModal];
}

- (NSMenuItem *)add:(NSString *)title action:(SEL)action {
    NSMenuItem *item = [self.status.menu addItemWithTitle:title action:action keyEquivalent:@""];
    item.target = self;
    item.enabled = NO;
    return item;
}

- (void)send:(NSString *)word {
    if (!self.service.running) return;
    NSData *data = [[word stringByAppendingString:@"\n"] dataUsingEncoding:NSUTF8StringEncoding];
    NSError *error = nil;
    if (![self.input.fileHandleForWriting writeData:data error:&error] && !self.quitting) {
        self.stateLine.title = @"服务已停止，请重新打开";
    }
}
- (void)show:(id)sender { if (self.ready) [self send:@"open"]; }
- (void)copyCode:(id)sender { if (self.ready) [self send:@"c"]; }
- (void)quit:(id)sender { [NSApp terminate:self]; }

- (BOOL)applicationShouldHandleReopen:(NSApplication *)app hasVisibleWindows:(BOOL)visible {
    if (!self.quitting) [self show:nil];
    return NO;
}

- (void)receive:(NSData *)data {
    if (self.quitting) return;
    // Only recognize fixed status messages. No log files or arbitrary subprocess text in the UI.
    [self.pending appendData:data];
    NSData *end = [@"\n" dataUsingEncoding:NSUTF8StringEncoding];
    for (;;) {
        NSRange r = [self.pending rangeOfData:end options:0 range:NSMakeRange(0,self.pending.length)];
        if (r.location == NSNotFound) break;
        NSString *line = [[NSString alloc] initWithData:[self.pending subdataWithRange:NSMakeRange(0,r.location)]
                                               encoding:NSUTF8StringEncoding];
        [self.pending replaceBytesInRange:NSMakeRange(0,r.location + 1) withBytes:NULL length:0];
        if ([line isEqual:@"SHIZHI_READY"]) {
            self.ready = YES;
            self.stateLine.title = @"个人库 · 仅限本机";
            self.status.button.title = @"拾知";
            self.showItem.enabled = self.inviteItem.enabled = YES;
        } else if ([line isEqual:@"SHIZHI_COPIED"]) {
            self.stateLine.title = @"已复制备用邀请码";
        } else if ([line isEqual:@"SHIZHI_COPY_FAILED"]) {
            self.stateLine.title = @"复制失败，请点「打开拾知」";
        } else if ([line isEqual:@"SHIZHI_NO_BROWSER"]) {
            self.stateLine.title = @"未能自动打开浏览器";
            [self notice:@"浏览器未能进入拾知" detail:@"检查默认浏览器后，在菜单栏选「拾知」→「打开拾知」。也可在菜单中复制备用邀请码，在本机浏览器打开 http://127.0.0.1:8423 后粘贴。"];
        } else if ([line isEqual:@"SHIZHI_OPENED"]) {
            self.stateLine.title = @"个人库 · 仅限本机";
        }
    }
    if (self.pending.length > 1024) [self.pending setLength:0];
}

- (void)finished:(int)code {
    self.output.fileHandleForReading.readabilityHandler = nil;
    self.ready = NO;
    self.service = nil;
    if (self.quitting) {
        [NSApp replyToApplicationShouldTerminate:YES];
        return;
    }
    if (code != 0) {
        NSString *detail = @"请检查拾知文件是否完整，8421 和 8423 端口是否被其他程序使用。请保留原资料，勿覆盖已有文件夹。";
        if (code == 127 || code == 126)
            detail = @"请先准备 Node.js 26、uv 和 Python 3.12。首次启动需准备依赖，请查看随包的「先读我」。";
        else if (code == 71)
            detail = @"首次启动未能准备依赖。请检查网络、uv 和 Python 3.12 环境后再打开。";
        [self notice:@"拾知未能启动" detail:detail];
    }
    [NSApp terminate:self];
}

- (void)applicationDidFinishLaunching:(NSNotification *)note {
    NSURL *root = NSBundle.mainBundle.bundleURL.URLByDeletingLastPathComponent;
    NSURL *command = [root URLByAppendingPathComponent:@"启动拾知.command"];
    NSFileManager *files = NSFileManager.defaultManager;
    if (![files isReadableFileAtPath:command.path] ||
        ![files isReadableFileAtPath:[root URLByAppendingPathComponent:@"scripts/launch.py"].path]) {
        [self notice:@"请从完整的拾知文件夹打开" detail:@"请把「拾知」和随附的文件保存在一起，再双击文件夹里的「拾知」。"];
        [NSApp terminate:self];
        return;
    }
    self.status = [NSStatusBar.systemStatusBar statusItemWithLength:NSVariableStatusItemLength];
    self.status.button.title = @"拾知…";
    self.status.button.toolTip = @"拾知 · 本机个人库";
    self.status.menu = [NSMenu new];
    self.status.menu.autoenablesItems = NO;
    self.stateLine = [self add:@"正在准备本机服务…" action:NULL];
    [self.status.menu addItem:NSMenuItem.separatorItem];
    self.showItem = [self add:@"打开拾知" action:@selector(show:)];
    self.inviteItem = [self add:@"复制备用邀请码" action:@selector(copyCode:)];
    [self.status.menu addItem:NSMenuItem.separatorItem];
    self.quitItem = [self add:@"退出拾知" action:@selector(quit:)];
    self.quitItem.enabled = YES;
    self.service = [NSTask new];
    self.service.executableURL = [NSURL fileURLWithPath:@"/bin/bash"];
    self.service.arguments = @[command.path];
    self.service.currentDirectoryURL = root;
    self.service.environment = @{
        @"HOME": NSHomeDirectory(), @"LANG": @"en_US.UTF-8", @"TMPDIR": NSTemporaryDirectory(),
        @"PATH": @"/usr/bin:/bin:/usr/sbin:/sbin", @"NEXT_TELEMETRY_DISABLED": @"1",
        @"SHIZHI_MAC_MENU": @"1", @"PYTHONDONTWRITEBYTECODE": @"1", @"PYTHONNOUSERSITE": @"1"
    };
    self.input = [NSPipe pipe];
    self.output = [NSPipe pipe];
    self.service.standardInput = self.input;
    self.service.standardOutput = self.output;
    self.service.standardError = NSFileHandle.fileHandleWithNullDevice;
    self.pending = [NSMutableData data];
    __weak ShizhiLauncher *weak = self;
    self.output.fileHandleForReading.readabilityHandler = ^(NSFileHandle *stream) {
        NSData *data = stream.availableData;
        if (!data.length) { stream.readabilityHandler = nil; return; }
        dispatch_async(dispatch_get_main_queue(), ^{ [weak receive:data]; });
    };
    self.service.terminationHandler = ^(NSTask *task) {
        int status = task.terminationStatus;
        dispatch_async(dispatch_get_main_queue(), ^{ [weak finished:status]; });
    };
    if (![self.service launchAndReturnError:NULL]) [self finished:1];
}

- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender {
    if (!self.service.running) return NSTerminateNow;
    if (!self.quitting) {
        self.quitting = YES;
        self.showItem.enabled = self.inviteItem.enabled = self.quitItem.enabled = NO;
        self.stateLine.title = @"正在关闭…";
        if (self.ready) [self send:@"quit"];
        else [self.service terminate];
    }
    return NSTerminateLater;
}
@end

int main(void) {
    @autoreleasepool {
        signal(SIGPIPE, SIG_IGN);
        NSApplication *application = NSApplication.sharedApplication;
        [application setActivationPolicy:NSApplicationActivationPolicyAccessory];
        __attribute__((objc_precise_lifetime)) ShizhiLauncher *delegate = [ShizhiLauncher new];
        application.delegate = delegate;
        [application run];
        (void)delegate;
    }
    return 0;
}
