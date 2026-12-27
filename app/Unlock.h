// Unlocking the app without StikDebug, on iOS 27 and later: Unlock.m, with the helper in unlock/.
#import <UIKit/UIKit.h>
#include "../unlock/unlock.h"
// Apple's own, which starts the helper
@interface NSExtension : NSObject
+ (instancetype)extensionWithIdentifier:(NSString *)identifier error:(NSError **)error;
- (void)beginExtensionRequestWithInputItems:(NSArray *)items completion:(void (^)(NSUUID *))done;
@end
NSString *unlock_helper(void);  // its identifier, which changes with the signature
bool in_livecontainer(void);
bool unlock_possible(void);  // this iOS can do it, and the helper came along when the app was installed
bool unlock_paired(void);
void unlock_forget(void);
// said comes on the main thread, with an UNLOCK_ number or -1 while the developer image is being downloaded
void unlock_ask(void (^said)(int outcome));
// Whether the VPN leads to this iPhone's debug service and that knows the pairing: UNLOCK_DONE, or what is wrong
void unlock_look(void (^said)(int outcome));
// Announces the app as a computer that this iPhone can pair with: ready once that is so, and done after pairing (nil) or when it can't be done.
void pair_begin(void (^ready)(void), void (^done)(NSString *problem));
// Lend.m: whether memory made by the helper counts for the app. In MB, a multiple of 256; said comes on the main thread.
void lend_test(int megabytes, void (^said)(NSString *what));
