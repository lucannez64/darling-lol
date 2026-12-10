"""Check that the Cocotron file panels always end their modal session and never throw on Open.

darling-lol PR #96 fixed this; upstream darling-cocotron reworked the panels
with the same guarantees (pinned since df012cca6), so the checks read
upstream's code.
"""
import unittest
import test_runtime_compatibility as sources


def body(source, signature):
    return source.split(signature + ' {', 1)[1].split('\n}', 1)[0]


class FilePanelCloseChecks(unittest.TestCase):
    patched = sources.CompatibilityChecks.patched

    def save_panel(self):
        return self.patched('cocotron', 'AppKit/NSSavePanel.subproj/NSSavePanel.m')

    def open_panel(self):
        return self.patched('cocotron', 'AppKit/NSSavePanel.subproj/NSOpenPanel.m')

    def test_both_buttons_dismiss_through_one_helper(self):
        source = self.save_panel()
        end = body(source, '- (void) _endWithCode: (NSModalResponse) code')
        modal = end.split('} else {', 2)[-1]
        self.assertIn('[NSApp modalWindow] == self', modal)
        self.assertIn('stopModalWithCode: code', modal)
        self.assertIn('orderOut', modal)
        self.assertIn('_endWithCode: NSCancelButton', body(source, '- (IBAction) _cancel: (id) sender'))
        self.assertIn('[self _endWithCode: NSOKButton];', body(source, '- (IBAction) _selectFile: (id) sender'))

    def test_open_without_a_selection_cannot_throw(self):
        # Nothing selected used to hand nil to -_setFilename:, and NSOpenPanel boxed it in @[ ... ].
        self.assertNotIn('@[ filename ]];', self.open_panel().replace('[filename length] > 0 ? @[ filename ] : @[]', ''))
        select = body(self.save_panel(), '- (IBAction) _selectFile: (id) sender')
        self.assertNotIn('itemAtRow: [_outlineView selectedRow]', select)
        # An empty selection keeps the panel up instead of accepting nothing.
        self.assertIn('if ([paths count] == 0) {', select)

    def test_open_panel_honours_what_it_may_choose(self):
        source = self.open_panel()
        self.assertIn('[self _canChooseURL: url isDirectory: isDirectory]', body(source, '- (NSArray *) _acceptablePaths'))
        choose = body(source, '- (BOOL) _canChooseURL: (NSURL *) url isDirectory: (BOOL) isDirectory')
        self.assertIn('_canChooseDirectories', choose)
        self.assertIn('_canChooseFiles', choose)

    def test_escape_cancels(self):
        self.assertIn('[self _cancel: sender]', body(self.save_panel(), '- (void) cancelOperation: (id) sender'))


if __name__ == '__main__':
    unittest.main()
