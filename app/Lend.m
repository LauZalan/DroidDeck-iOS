// A test: does memory that the helper made (unlock/lend.h) count as the app's own? iOS ends an app that has too much of its own. If lent memory does not
// count, games can have it on top. The result is on the screen and, step by step, in the log, in case iOS ends the app in the middle.
#import "Unlock.h"
#import "../unlock/lend.h"
#import <Metal/Metal.h>
#include <mach/mach.h>
#include <os/proc.h>

extern void shell_note(const char *, ...);
enum { MB = 1 << 20, PIECE = 256 };
static const int64_t PATIENCE = 15 * NSEC_PER_SEC;

@interface Loan : NSObject <NSXPCListenerDelegate, Borrower>
@property NSXPCConnection *connection;
@property dispatch_semaphore_t met, gone;
@end
@implementation Loan
- (BOOL)listener:(NSXPCListener *)l shouldAcceptNewConnection:(NSXPCConnection *)c {
    if (self.connection) return NO;
    c.remoteObjectInterface = lender_interface();
    c.exportedInterface = [NSXPCInterface interfaceWithProtocol:@protocol(Borrower)];
    c.exportedObject = self;
    dispatch_semaphore_t gone = self.gone;
    c.invalidationHandler = c.interruptionHandler = ^{ dispatch_semaphore_signal(gone); };
    self.connection = c;
    [c resume];
    return YES;
}
- (void)here { dispatch_semaphore_signal(self.met); }
@end

static bool in_time(dispatch_semaphore_t s) { return !dispatch_semaphore_wait(s, dispatch_time(DISPATCH_TIME_NOW, PATIENCE)); }
// What iOS counts for the app, in MB, which is what it ends an app for
static int counted(void) {
    task_vm_info_data_t is;
    mach_msg_type_number_t n = TASK_VM_INFO_COUNT;
    return task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&is, &n) ? -1 : (int)(is.phys_footprint / MB);
}
static void tell(const char *when) {
    vm_statistics64_data_t vm = {0};
    mach_msg_type_number_t n = HOST_VM_INFO64_COUNT;
    host_statistics64(mach_host_self(), HOST_VM_INFO64, (host_info64_t)&vm, &n);
    shell_note("lent memory: %s: %d MB counted for the app, %zu MB left to it; iPhone: %llu MB free, %llu MB compressed", when, counted(), os_proc_available_memory() / MB,
               (uint64_t)vm.free_count * vm_kernel_page_size / MB, (uint64_t)vm.compressor_page_count * vm_kernel_page_size / MB);
}
// Numbers that do not compress, so that the memory is really used
static uint64_t number(int piece, size_t i) {
    uint64_t x = ((uint64_t)piece << 40 | i) * 0x9E3779B97F4A7C15;
    x = (x ^ x >> 30) * 0xBF58476D1CE4E5B9;
    return x ^ x >> 27;
}
enum { WORDS = (size_t)PIECE * MB / 8 };
static void fill(uint64_t *to, int piece) { for (size_t i = 0; i < WORDS; i++) to[i] = number(piece, i); }
static bool same(const uint64_t *at, int piece) {
    for (size_t i = 0; i < WORDS; i++) if (at[i] != number(piece, i)) return false;
    return true;
}
// Whether the graphics chip can use it, and what that adds to the count. This writes over the piece.
static NSString *graphics(void *at) {
    int before = counted();
    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLBuffer> buffer = [device newBufferWithBytesNoCopy:at length:(NSUInteger)PIECE * MB options:MTLResourceStorageModeShared deallocator:nil];
    if (!buffer) { shell_note("lent memory: Metal does not take it"); return @"Graphics can't use it."; }
    id<MTLCommandBuffer> work = [[device newCommandQueue] commandBuffer];
    id<MTLBlitCommandEncoder> e = [work blitCommandEncoder];
    [e fillBuffer:buffer range:NSMakeRange(0, buffer.length) value:0xA5];
    [e endEncoding];
    [work commit];
    [work waitUntilCompleted];
    const uint8_t *byte = at;
    bool ok = work.status == MTLCommandBufferStatusCompleted && byte[0] == 0xA5 && byte[buffer.length / 2] == 0xA5 && byte[buffer.length - 1] == 0xA5;
    int added = counted() - before;
    shell_note("lent memory: Metal %s %d MB of it, %+d MB counted; %s", ok ? "wrote" : "FAILED to write", PIECE, added, work.error.description.UTF8String ?: "no error");
    return !ok ? @"Graphics can't use it." : added < PIECE / 4 ? @"Graphics can use it too." : @"For graphics it counts.";
}

static NSString *test(int megabytes) {
    NSError *error = nil;
    static NSExtension *helper;  // kept, as is the listener, for as long as the helper runs
    static NSXPCListener *listener;
    helper = [NSClassFromString(@"NSExtension") extensionWithIdentifier:unlock_helper() error:&error];
    if (!helper) { shell_note("lent memory: no helper: %s", error.localizedDescription.UTF8String); return @"The helper is missing from this installation."; }
    Loan *loan = [Loan new];
    loan.met = dispatch_semaphore_create(0); loan.gone = dispatch_semaphore_create(0);
    listener = [NSXPCListener anonymousListener];
    listener.delegate = loan;
    [listener resume];
    NSExtensionItem *item = [NSExtensionItem new];
    item.userInfo = @{@"lend": listener.endpoint};
    [helper beginExtensionRequestWithInputItems:@[item] completion:^(NSUUID *request) { shell_note("lent memory: helper %s", request ? "started" : "did not start"); }];
    if (!in_time(loan.met)) { [loan.connection invalidate]; [listener invalidate]; shell_note("lent memory: the helper did not answer"); return @"The helper did not answer."; }

    tell("before");
    int count = megabytes / PIECE, have = 0;
    vm_address_t at[count];
    for (; have < count; have++) {
        dispatch_semaphore_t answered = dispatch_semaphore_create(0);
        __block mach_port_t entry = MACH_PORT_NULL;
        id<Lender> lender = [loan.connection remoteObjectProxyWithErrorHandler:^(NSError *e) {
            shell_note("lent memory: %s", e.localizedDescription.UTF8String);
            dispatch_semaphore_signal(answered);
        }];
        [lender lend:(uint64_t)PIECE * MB reply:^(xpc_object_t memory, int problem) {
            if (problem) shell_note("lent memory: the helper could not make it: %d", problem);
            else entry = xpc_dictionary_copy_mach_send(memory, "entry");
            dispatch_semaphore_signal(answered);
        }];
        if (!in_time(answered) || !entry) break;
        at[have] = 0;
        kern_return_t r = vm_map(mach_task_self(), &at[have], (vm_size_t)PIECE * MB, 0, VM_FLAGS_ANYWHERE, entry, 0, false,
                                 VM_PROT_READ | VM_PROT_WRITE, VM_PROT_READ | VM_PROT_WRITE, VM_INHERIT_NONE);
        mach_port_deallocate(mach_task_self(), entry);  // the mapping keeps the memory
        if (r) { shell_note("lent memory: could not be mapped: %d", r); break; }
    }
    [[loan.connection remoteObjectProxyWithErrorHandler:^(NSError *e) {}] leave];
    bool left = in_time(loan.gone);
    [loan.connection invalidate]; [listener invalidate];
    shell_note("lent memory: got %d of %d MB, the helper %s", have * PIECE, megabytes, left ? "has ended" : "has NOT ended");

    NSString *said = @"The helper could not lend any memory.";
    if (have) {
        // First with memory of the app's own, to be sure that the count shows it
        vm_address_t own = 0;
        int own_before = counted(), own_added = -1;
        if (!vm_allocate(mach_task_self(), &own, (vm_size_t)PIECE * MB, VM_FLAGS_ANYWHERE)) {
            fill((uint64_t *)own, 0);
            own_added = counted() - own_before;
            vm_deallocate(mach_task_self(), own, (vm_size_t)PIECE * MB);
        }
        shell_note("lent memory: for comparison, %+d MB counted for %d MB of the app's own", own_added, PIECE);
        int before = counted();
        for (int i = 0; i < have; i++) {
            fill((uint64_t *)at[i], i);
            tell([NSString stringWithFormat:@"%d MB filled", (i + 1) * PIECE].UTF8String);
        }
        [NSThread sleepForTimeInterval:2];
        int added = counted() - before;
        bool kept = true;
        for (int i = 0; i < have; i++) kept &= same((uint64_t *)at[i], i);
        shell_note("lent memory: %+d MB counted for %d MB, what was written is %s", added, have * PIECE, kept ? "still there" : "NOT there");
        bool sure = own_added > PIECE / 2;
        if (!kept) said = @"Failed: what was written to it got lost.";
        else if (!sure) said = @"No clear result: the comparison went wrong. Share the log.";
        else said = [NSString stringWithFormat:@"%@ %d MB lent, %d MB counted for the app. %@%@", added < have * PIECE / 10 ? @"It works:" : added < have * PIECE * 9 / 10 ? @"Works in part:" : @"No gain:",
                     have * PIECE, added, graphics((void *)at[0]), left ? @"" : @" But the helper did not end."];
    }
    for (int i = 0; i < have; i++) vm_deallocate(mach_task_self(), at[i], (vm_size_t)PIECE * MB);
    tell("given back");
    shell_note("lent memory: %s", said.UTF8String);
    return said;
}
void lend_test(int megabytes, void (^said)(NSString *)) {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
        @autoreleasepool {
            NSString *what = test(megabytes);
            dispatch_async(dispatch_get_main_queue(), ^{ said(what); });
        }
    });
}
