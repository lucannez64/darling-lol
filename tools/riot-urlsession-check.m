// Standalone CFNetwork regression: only the host runner's loopback fixture is used.
#import <Foundation/Foundation.h>
#import <dispatch/dispatch.h>
#include <stdio.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
static void broken_pipe(int sig) {
    const char message[] = "FAIL SIGPIPE\n";
    write(STDERR_FILENO, message, sizeof(message) - 1);
    _exit(128 + sig);
}
static NSString *probeURL;
static NSString *failureURL;

enum ExpectedResponse { Payload, Cancelled, Refused, TLSAlert };
static int session_check(NSString *url, enum ExpectedResponse expected) {
    printf("SESSION_CHECK expected=%d\n", expected);
    dispatch_semaphore_t sem = dispatch_semaphore_create(0);
    __block int ok = 0;
    __block int callbacks = 0;
    NSURLSessionDataTask *task = [[NSURLSession sharedSession] dataTaskWithURL:[NSURL URLWithString:url] completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        __sync_add_and_fetch(&callbacks, 1);
        if (expected == Cancelled) ok = error && [error code] == NSURLErrorCancelled;
        else if (expected == Refused) ok = error && [[error domain] isEqualToString:NSURLErrorDomain] &&
                                         [error code] == NSURLErrorCannotConnectToHost;
        else if (expected == TLSAlert) {
            ok = error && [[error domain] isEqualToString:NSURLErrorDomain] &&
                 [error code] == NSURLErrorSecureConnectionFailed;
            if (!ok) printf("TLS unexpected error code=%ld\n", (long)[error code]);
        }
        else ok = !error && [data length] == 18 && memcmp([data bytes], "darling-session-ok", 18) == 0 && [(NSHTTPURLResponse *)response statusCode] == 200;
        dispatch_semaphore_signal(sem);
    }];
    if (!task || [task state] != NSURLSessionTaskStateSuspended) return 1;
    if (expected == Cancelled) { [task cancel]; [task cancel]; }
    [task resume]; [task resume];
    if (dispatch_semaphore_wait(sem, dispatch_time(DISPATCH_TIME_NOW, 15 * NSEC_PER_SEC))) { printf("TIMEOUT\n"); return 2; }
    if (!ok || callbacks != 1 || [task state] != NSURLSessionTaskStateCompleted) {printf("FAIL callback=%d ok=%d\n",callbacks,ok);return 3;}
    return 0;
}
static dispatch_semaphore_t invalidated;
static volatile int invalidationCount;
@interface LifecycleProbe : NSObject <NSURLSessionDelegate>
@end
@implementation LifecycleProbe
- (void)URLSession:(NSURLSession *)session didBecomeInvalidWithError:(NSError *)error {
    __sync_add_and_fetch(&invalidationCount, 1);
    dispatch_semaphore_signal(invalidated);
}
@end
static int lifecycle_check(int cancel) {
    invalidated = dispatch_semaphore_create(0);
    invalidationCount = 0;
    dispatch_semaphore_t completed = dispatch_semaphore_create(0);
    __block int ok = 0;
    LifecycleProbe *delegate = [[LifecycleProbe alloc] init];
    NSURLSession *session = [[NSURLSession sessionWithConfiguration:[NSURLSessionConfiguration defaultSessionConfiguration] delegate:delegate delegateQueue:nil] retain];
    NSURLSessionDataTask *task = [session dataTaskWithURL:[NSURL URLWithString:probeURL] completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        ok = cancel ? (error && [error code] == NSURLErrorCancelled) : (!error && [data length] == 18);
        dispatch_semaphore_signal(completed);
    }];
    if (cancel) { [session invalidateAndCancel]; [session invalidateAndCancel]; }
    else { [task resume]; [session finishTasksAndInvalidate]; [session finishTasksAndInvalidate]; }
    if (dispatch_semaphore_wait(completed, dispatch_time(DISPATCH_TIME_NOW, 15*NSEC_PER_SEC))) return 10;
    if (dispatch_semaphore_wait(invalidated, dispatch_time(DISPATCH_TIME_NOW, 15*NSEC_PER_SEC))) return 11;
    if (!ok || invalidationCount != 1) return 12;
    [session release]; [delegate release];
    return 0;
}
static int queue_check(void) {
    NSOperationQueue *queue = [[NSOperationQueue alloc] init];
    [queue setMaxConcurrentOperationCount:1];
    [queue setSuspended:YES];
    NSURLSession *session = [[NSURLSession sessionWithConfiguration:[NSURLSessionConfiguration defaultSessionConfiguration] delegate:nil delegateQueue:queue] retain];
    dispatch_semaphore_t completed = dispatch_semaphore_create(0);
    __block int callbacks = 0, correctQueue = 0;
    NSURLSessionDataTask *task = [session dataTaskWithURL:[NSURL URLWithString:probeURL] completionHandler:^(NSData *data, NSURLResponse *response, NSError *error) {
        correctQueue = [NSOperationQueue currentQueue] == queue;
        ++callbacks;
        dispatch_semaphore_signal(completed);
    }];
    [task cancel];
    [session finishTasksAndInvalidate];
    // A suspended delegate queue must also suspend task completion delivery.
    if (!dispatch_semaphore_wait(completed, dispatch_time(DISPATCH_TIME_NOW, 100*NSEC_PER_MSEC))) return 20;
    [queue setSuspended:NO];
    if (dispatch_semaphore_wait(completed, dispatch_time(DISPATCH_TIME_NOW, 15*NSEC_PER_SEC))) return 21;
    if (callbacks != 1 || !correctQueue) return 22;
    [session release]; [queue release];
    puts("QUEUE_PASS: completion obeys delegate queue and suspension");
    return 0;
}
int main(int argc, const char **argv) { @autoreleasepool {
 setvbuf(stdout, NULL, _IONBF, 0);
 signal(SIGPIPE, broken_pipe);
 if (argc == 3 && !strcmp(argv[1], "--refusal")) {
     NSString *url = [NSString stringWithUTF8String:argv[2]];
     // Repeated attempts expose premature writable callbacks on fresh sockets.
     for (int i = 0; i < 32; ++i) {
         if (session_check(url, Refused)) return 3;
     }
     puts("REFUSAL_PASS count=32");
     return 0;
 }
 if (argc != 3 && argc != 4) { puts("Usage: probe <loopback-success-url> <loopback-error-url|--> [tls-alert-url]"); return 64; }
 probeURL = [NSString stringWithUTF8String:argv[1]];
 failureURL = [NSString stringWithUTF8String:argv[2]];
 for (int i=0;i<5;i++) if (session_check(probeURL,Payload)) return 1;
 if (session_check(probeURL,Cancelled)) return 2;
 if (strcmp(argv[2], "--") && session_check(failureURL,Refused)) return 3;
 if (argc == 4) {
     if (session_check([NSString stringWithUTF8String:argv[3]],TLSAlert)) return 7;
     puts("TLS_ALERT_PASS");
 }
 [[NSURLSession sharedSession] finishTasksAndInvalidate];
 [[NSURLSession sharedSession] invalidateAndCancel];
 if (session_check(probeURL,Payload)) { puts("SHARED_SESSION_FAIL"); return 5; }
 puts("SHARED_SESSION_PASS: invalidation leaves singleton usable");
 if (queue_check()) { puts("QUEUE_FAIL"); return 6; }
 if (lifecycle_check(0) || lifecycle_check(1)) { puts("LIFECYCLE_FAIL"); return 4; }
 puts("LIFECYCLE_PASS: finish waits for request; cancel delivers callback; invalidation once");
 puts("URLSESSION_PASS: 5 HTTP requests and cancel/resume, callbacks exactly once");
 return 0;
}}
