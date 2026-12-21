"""Keep cocotron's fontconfig lookups cached and its shared configuration built once (#442).

#412: upstream cocotron keeps the font file each name resolves to and sorts without trimming
the character sets, which stalled the client for seconds on a host with thousands of fonts.
darling-lol only adds the lock around the shared configuration.
"""
import unittest

import test_runtime_compatibility as runtime

FONT_FREETYPE = 'Onyx2D/O2Font_freetype.m'


class CocotronFontconfigCacheChecks(unittest.TestCase):
    patched = runtime.CompatibilityChecks.patched

    def test_lookups_are_cached_and_never_trimmed(self):
        source = self.patched('cocotron', FONT_FREETYPE)
        self.assertIn('[fontFileCache setObject:', source)
        self.assertIn('FcFontSort(', source)
        self.assertNotRegex(source, r'FcFontSort\([^;]*FcTrue')

    def test_shared_configuration_is_published_complete(self):
        source = self.patched('cocotron', FONT_FREETYPE)
        start = source.index('FcConfig *O2FontSharedFontConfig() {')
        body = source[start:source.index('\n}\n', start) + 3]
        self.assertLess(body.index('@synchronized([O2Font_freetype class])'), body.index('if (fontConfig == NULL)'))
        self.assertLess(body.rindex('addAppFont(config,'), body.index('fontConfig = config;'))


if __name__ == '__main__':
    unittest.main()
