"""Keep cocotron's fontconfig pattern lookup cached and fast for large font sets."""
import unittest

import test_runtime_compatibility as runtime

FONT_FREETYPE = 'Onyx2D/O2Font_freetype.m'


class CocotronFontconfigCacheChecks(unittest.TestCase):
    def test_filename_for_pattern_caches_and_prefers_scalable_font_match(self):
        source = runtime.CompatibilityChecks().patched('cocotron', FONT_FREETYPE)
        start = source.index('+ (NSString *) filenameForPattern: (NSString *) pattern {')
        body = source[start:source.index('\n}\n', start) + 3]

        # Memoize pattern -> path under @synchronized(self) with a bounded cache, including misses.
        self.assertIn('@synchronized(self)', body)
        self.assertIn('patternCache', body)
        self.assertIn('cachePatternResult(patternCache, key,', body)
        self.assertIn('[cache count] >= kO2FontPatternCacheLimit', source)
        self.assertIn('[cache removeAllObjects]', source)
        self.assertIn('[NSNull null]', source)

        # Shared fontconfig must add ATSApplicationFontsPath before publishing.
        cfg_start = source.index('FcConfig *O2FontSharedFontConfig() {')
        cfg_body = source[cfg_start:source.index('\n}\n', cfg_start) + 3]
        self.assertIn('@synchronized([O2Font_freetype class])', cfg_body)
        self.assertLess(cfg_body.index('addAppFont(cfg,'), cfg_body.index('fontConfig = cfg;'))

        # Fast path: ask FcFontMatch for a scalable face before falling back to FcFontSort.
        self.assertIn('FcPatternAddBool(scalablePat, FC_SCALABLE, FcTrue)', body)
        match_pos = body.index('FcFontMatch(config, scalablePat, &matchResult)')
        sort_pos = body.index('FcFontSort(config, pat, FcFalse, NULL, &fcResult)')
        self.assertLess(match_pos, sort_pos)
        self.assertNotIn('FcFontSort(config, pat, FcTrue,', body)
        self.assertIn('fontFileIsScalable(path)', body)


if __name__ == '__main__':
    unittest.main()
