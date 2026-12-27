// The helper that unlocks the app (app/Unlock.m starts it) and lends it memory (app/Lend.m). It is a process of its own, because one that attaches a debugger to itself stops for good.
#import <Foundation/Foundation.h>
#import <objc/runtime.h>
#include <arpa/inet.h>
#include <mach/mach.h>
#include <unistd.h>
#include "unlock.h"
#import "lend.h"

// Apple's own files, which Xcode installs on every iPhone it is used with. Apple signs them for this iPhone while they are being installed.
static NSString *const IMAGES = @"https://github.com/doronz88/DeveloperDiskImage/raw/d35005adb77a9912fcacda65873cd7f08fb72f7f/PersonalizedImages/Xcode_iOS_DDI_Cryptex/";

static int app = -1;  // to the app: a letter, the text, a zero byte
static void send_app(char what, const char *text) {
    char line[600];
    int n = snprintf(line, sizeof line, "%c%s", what, text);
    write(app, line, MIN(n, (int)sizeof line - 1) + 1);
}
static void say(const char *text) { send_app('L', text); }

static bool fetch_images(NSString *folder) {
    [NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:nil];
    for (NSString *name in @[@"BuildManifest.plist", @"Image.dmg.trustcache", @"Image.dmg.cryptex_info", @"Image.dmg.root_hash", @"Image.dmg"]) {
        NSString *to = [folder stringByAppendingPathComponent:name];
        if ([NSFileManager.defaultManager fileExistsAtPath:to]) continue;
        dispatch_semaphore_t done = dispatch_semaphore_create(0);
        __block bool ok = false;
        [[NSURLSession.sharedSession downloadTaskWithURL:[NSURL URLWithString:[IMAGES stringByAppendingString:name]] completionHandler:^(NSURL *file, NSURLResponse *r, NSError *e) {
            ok = file && [(NSHTTPURLResponse *)r statusCode] == 200 && [NSFileManager.defaultManager moveItemAtPath:file.path toPath:to error:nil];
            if (!ok) say([NSString stringWithFormat:@"%@: %@ %ld", name, e.localizedDescription ?: @"answer", (long)[(NSHTTPURLResponse *)r statusCode]].UTF8String);
            dispatch_semaphore_signal(done);
        }] resume];
        dispatch_semaphore_wait(done, DISPATCH_TIME_FOREVER);
        if (!ok) return false;
    }
    return true;
}

@interface Lending : NSObject <Lender>
@end
@implementation Lending
- (void)lend:(uint64_t)bytes reply:(void (^)(xpc_object_t, int))reply {
    memory_object_size_t size = bytes;
    mach_port_t entry = MACH_PORT_NULL;
    // "Ledger tagged" makes the memory this program's, instead of whoever's writes to it. Its port stays open here until the end.
    int problem = mach_make_memory_entry_64(mach_task_self(), &size, 0, VM_PROT_READ | VM_PROT_WRITE | MAP_MEM_NAMED_CREATE | MAP_MEM_LEDGER_TAGGED, &entry, MACH_PORT_NULL);
    xpc_object_t memory = xpc_dictionary_create(NULL, NULL, 0);
    if (!problem) xpc_dictionary_set_mach_send(memory, "entry", entry);
    reply(memory, problem);
}
- (void)leave { dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 200 * NSEC_PER_MSEC), dispatch_get_main_queue(), ^{ exit(0); }); }
@end
static void lend(NSXPCListenerEndpoint *to) {
    static NSXPCConnection *app;
    app = [[NSXPCConnection alloc] initWithListenerEndpoint:to];
    app.exportedInterface = lender_interface();
    app.exportedObject = [Lending new];
    app.remoteObjectInterface = [NSXPCInterface interfaceWithProtocol:@protocol(Borrower)];
    app.invalidationHandler = app.interruptionHandler = ^{ exit(0); };  // the app is gone
    [app resume];
    [(id<Borrower>)app.remoteObjectProxy here];
}
// A request may hold only simple things, which an endpoint is not. Every request here comes from the app.
static BOOL any_class(id self, SEL _cmd, Class c, id key, BOOL invocations) { return YES; }
__attribute__((constructor)) static void allow_endpoint(void) {
    Method m = class_getInstanceMethod(NSClassFromString(@"NSXPCDecoder"), NSSelectorFromString(@"_validateAllowedClass:forKey:allowingInvocations:"));
    if (m) method_setImplementation(m, (IMP)any_class);
}

@interface Helper : NSObject <NSExtensionRequestHandling>
@end
@implementation Helper
- (void)beginRequestWithExtensionContext:(NSExtensionContext *)context {
    NSDictionary *d = [context.inputItems.firstObject userInfo];
    if (d[@"lend"]) { lend(d[@"lend"]); return; }
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        struct sockaddr_in a = {.sin_len = sizeof a, .sin_family = AF_INET, .sin_port = htons([d[@"answer"] intValue]), .sin_addr = {htonl(INADDR_LOOPBACK)}};
        app = socket(AF_INET, SOCK_STREAM, 0);
        setsockopt(app, SOL_SOCKET, SO_NOSIGPIPE, &(int){1}, sizeof(int));
        if (connect(app, (void *)&a, sizeof a)) exit(1);
        NSData *pairing = d[@"pairing"];
        NSString *images = [NSSearchPathForDirectoriesInDomains(NSCachesDirectory, NSUserDomainMask, YES)[0] stringByAppendingPathComponent:@"image"];
        int r = UNLOCK_NOT_REACHED;
        for (int i = 0; i < 2; i++) {
            r = unlock_run([d[@"address"] UTF8String], [d[@"port"] intValue], pairing.bytes, pairing.length, images.fileSystemRepresentation, [d[@"pid"] intValue], say);
            if (r != UNLOCK_NEEDS_IMAGE || i) break;
            send_app('I', "");
            if (!fetch_images(images)) break;
        }
        send_app('E', [NSString stringWithFormat:@"%d", r].UTF8String);
        close(app);
        [context completeRequestReturningItems:nil completionHandler:^(BOOL expired) { exit(0); }];
    });
}
@end
