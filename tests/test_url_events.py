"""URL events reach running guest apps, as LaunchServices delivers them on macOS.

The Riot Client finishes Google sign-in through riotclient://auth/...; its
RiotClientServices registers an NSAppleEventManager handler for kAEGetURL and
also implements -application:openURLs:. Darling had neither path, so
darling-lol PR #194 added an AppKit URL inbox, Apple Event dispatch in
Foundation and LaunchServices delivery.

Upstream now has the whole path (pinned since darling ecc27af9, foundation
8b0fe3af and darling-cocotron df012cca6): LaunchServices sends each non-file
URL to a running application as a kAEGetURL Apple Event (LSDeliver), the
Foundation event manager dispatches it to the registered handler, and AppKit
installs a default handler that ends in -application:openURLs:. These checks
read the patched sources; sign-in through the real client still needs a live
check (tools/riot-url-event-check.m).
"""
import unittest

import test_runtime_compatibility as sources

LAUNCH_SERVICES = 'src/frameworks/CoreServices/src/LaunchServices/LaunchServices.c'


def block(source, signature):
    start = source.index(signature)
    opening = source.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class AppleEventFoundationTests(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def test_manager_records_handlers_and_dispatches(self):
        manager = self.patched('foundation', 'src/NSAppleEventManagerHandlers.m')
        self.assertIn('[record->target performSelector: record->selector withObject: eventDescriptor '
                      'withObject: replyDescriptor];', manager)
        self.assertIn('- (NSAppleEventDescriptor *) currentAppleEvent {', manager)

    def test_strings_are_unicode_text(self):
        # Apple documents +descriptorWithString: as creating typeUnicodeText ('utxt').
        descriptor = self.patched('foundation', 'src/NSAppleEventDescriptor.m')
        make = block(descriptor, '+ (NSAppleEventDescriptor *) descriptorWithString: (NSString *) string')
        self.assertIn('descriptorWithDescriptorType: typeUnicodeText', make)
        self.assertIn('return type == typeUnicodeText || type == typeUTF8Text || type == typeChar;', descriptor)


class AppKitURLEventTests(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def setUp(self):
        self.appkit = self.patched('cocotron', 'AppKit/NSApplication.m')

    def test_installs_a_default_get_url_handler(self):
        self.assertIn('andSelector: @selector(_handleGetURLEvent:withReplyEvent:)\n'
                      '              forEventClass: kInternetEventClass\n'
                      '                 andEventID: kAEGetURL];', self.appkit)

    def test_every_url_of_the_event_is_opened(self):
        handler = block(self.appkit, '- (void) _handleGetURLEvent: (NSAppleEventDescriptor *) event')
        self.assertIn('[object descriptorType] == typeAEList ? [object numberOfItems] : 1', handler)
        self.assertIn('[NSURL URLWithString: string]', handler)
        self.assertIn('[self _openURLs: urls];', handler)


class LaunchServicesDeliveryTests(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def setUp(self):
        self.source = self.patched('darling', LAUNCH_SERVICES)

    def test_running_application_gets_the_url_as_kaegeturl(self):
        send = block(self.source, 'static OSStatus send_get_url_event(pid_t pid, CFStringRef url, Boolean queue)')
        self.assertIn('AECreateAppleEvent(kInternetEventClass, kAEGetURL, &target', send)
        self.assertIn('AEPutParamPtr(&event, keyDirectObject, typeUTF8Text, utf8, strlen(utf8));', send)
        self.assertIn('pid_t _LSFindRunningApplication(CFURLRef appURL)', self.source)
        self.assertIn('OSStatus _LSDeliverEvent(const AppleEvent *event, pid_t pid, Boolean justLaunched)',
                      self.source)

    def test_file_urls_are_documents_not_urls(self):
        self.assertIn('static Boolean is_file_url(CFURLRef url)', self.source)
        self.assertIn('if (!(is_file_url(item) && same_file_path(item, appURL)))', self.source)


if __name__ == '__main__':
    unittest.main()
