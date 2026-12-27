// Memory that the helper makes for the app. iOS counts memory for the program that made it, here the helper (which has no limit), and for nobody once that
// has ended. Found out by Madeira (https://github.com/willfaust/Madeira, MemoryHost.m), whose way this is.
#import <Foundation/Foundation.h>
#import <xpc/xpc.h>
@protocol Lender
- (void)lend:(uint64_t)bytes reply:(void (^)(xpc_object_t memory, int problem))reply;  // memory: a dictionary with the Mach port "entry"
- (void)leave;
@end
@protocol Borrower
- (void)here;  // the app hears of the connection with its first message
@end
static inline NSXPCInterface *lender_interface(void) {
    NSXPCInterface *i = [NSXPCInterface interfaceWithProtocol:@protocol(Lender)];
    [i setXPCType:XPC_TYPE_DICTIONARY forSelector:@selector(lend:reply:) argumentIndex:0 ofReply:YES];
    return i;
}
