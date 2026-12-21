"""Check who owns the current drawing appearance.

darling-lol PR #175 kept it in a pthread key with a destructor so a replaced
appearance, a raising scope and thread exit all released it. Upstream
darling-cocotron (pinned since df012cca6) keeps it in the thread dictionary
instead, which gives the same ownership: the dictionary retains the value,
replacing or removing it releases the old one, and NSThread releases the
dictionary when the thread exits.
"""
import unittest

import test_runtime_compatibility as sources


def method(text, signature):
    start = text.index(signature)
    opening = text.index('{', start)
    depth, end = 1, opening + 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


class CurrentAppearanceOwnershipTests(unittest.TestCase):
    def test_replacement_scope_and_thread_exit_own_the_current_appearance(self):
        text = sources.CompatibilityChecks().patched('cocotron', 'AppKit/NSAppearance.m')
        current = method(text, '+ (NSAppearance *) currentDrawingAppearance')
        self.assertIn('[[[NSThread currentThread] threadDictionary]', current)
        self.assertIn('objectForKey: NSAppearanceThreadKey]', current)

        setter = method(text, '+ (void) setCurrentAppearance:')
        self.assertIn('[thread setObject: appearance forKey: NSAppearanceThreadKey];', setter)
        self.assertIn('[thread removeObjectForKey: NSAppearanceThreadKey];', setter)

        scope = method(text, '- (void) performAsCurrentDrawingAppearance:')
        self.assertIn('[[thread objectForKey: NSAppearanceThreadKey] retain];', scope)
        restore = scope.split('@finally', 1)[1]
        self.assertIn('[thread setObject: previous forKey: NSAppearanceThreadKey];', restore)
        self.assertIn('[thread removeObjectForKey: NSAppearanceThreadKey];', restore)
        self.assertIn('[previous release];', restore)


if __name__ == '__main__':
    unittest.main()
