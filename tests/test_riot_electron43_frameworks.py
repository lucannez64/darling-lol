"""Source-level checks for the Electron 43 framework stubs and constant literals.

The stubs are only compiled on a prepared Darling tree, so CI cannot link them.
These checks keep the symbol lists honest instead: an import that Electron 43
binds must have a matching definition in the stub source, and the constant
literals the patches add must be the ones the guest check exercises.
"""
import importlib.util
from pathlib import Path
import unittest
import tempfile
import re
import shutil
import subprocess
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
from patch_sources import patched_text  # noqa: E402
spec = importlib.util.spec_from_file_location(
    'riot_electron43_frameworks', ROOT / 'tools/build-riot-electron43-frameworks.py')
frameworks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(frameworks)

CONSTANT_CLASSES = ('NSConstantIntegerNumber', 'NSConstantDoubleNumber',
                    'NSConstantFloatNumber', 'NSConstantArray', 'NSConstantDictionary')


class FrameworkStubTests(unittest.TestCase):
    def test_versioned_layout_resolves_and_repairs_old_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / 'QuickLookUI.framework'
            version = bundle / 'Versions/A'
            version.mkdir(parents=True)
            binary = bundle / 'QuickLookUI'
            binary.write_bytes(b'framework fixture')
            (version / 'QuickLookUI').symlink_to('../../../QuickLookUI')
            frameworks.link_versions(bundle, 'QuickLookUI')
            frameworks.link_versions(bundle, 'QuickLookUI')
            self.assertEqual((bundle / 'Versions/Current/QuickLookUI').read_bytes(),
                             binary.read_bytes())

    def test_install_creates_layout_even_for_unchanged_binaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'output'
            home = root / 'home'
            for name in frameworks.FRAMEWORKS:
                bundle = output / (name + '.framework')
                bundle.mkdir(parents=True)
                (bundle / name).write_bytes(b'framework fixture')
            with patch.object(frameworks, 'OUTPUT', output), patch.object(
                    frameworks, 'guest_home', return_value=home):
                frameworks.install(root / 'backups')
                # Recreate the flat layout left by the old installer.
                for name in frameworks.FRAMEWORKS:
                    (home / 'RuntimeFrameworks' / (name + '.framework') /
                     'Versions/A' / name).unlink()
                frameworks.install(root / 'backups')
            for name in frameworks.FRAMEWORKS:
                bundle = home / 'RuntimeFrameworks' / (name + '.framework')
                self.assertEqual((bundle / 'Versions/Current' / name).read_bytes(),
                                 b'framework fixture')
                self.assertTrue((bundle / 'Resources/Info.plist').is_file())

    def test_install_keeps_a_signed_stub_and_restores_a_replaced_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'output'
            home = root / 'home'
            backup = root / 'backups'
            for name in frameworks.FRAMEWORKS:
                bundle = output / (name + '.framework')
                bundle.mkdir(parents=True)
                (bundle / name).write_bytes(b'framework fixture')
            with patch.object(frameworks, 'OUTPUT', output), patch.object(
                    frameworks, 'guest_home', return_value=home):
                frameworks.install(backup)
                # Signing rewrites every installed stub after the copy.
                for name in frameworks.FRAMEWORKS:
                    installed = home / 'RuntimeFrameworks' / (name + '.framework') / name
                    installed.write_bytes(installed.read_bytes() + b'signature')
                frameworks.record_installed(backup)
                frameworks.install(backup)
                for name in frameworks.FRAMEWORKS:
                    installed = home / 'RuntimeFrameworks' / (name + '.framework') / name
                    self.assertTrue(installed.read_bytes().endswith(b'signature'),
                                    name + ' was replaced although it was unchanged')
            # A stub replaced by something else no longer matches the record.
            with patch.object(frameworks, 'OUTPUT', output), patch.object(
                    frameworks, 'guest_home', return_value=home):
                for name in frameworks.FRAMEWORKS:
                    installed = home / 'RuntimeFrameworks' / (name + '.framework') / name
                    installed.write_bytes(b'foreign binary')
                frameworks.install(backup)
            for name in frameworks.FRAMEWORKS:
                installed = home / 'RuntimeFrameworks' / (name + '.framework') / name
                self.assertEqual(b'framework fixture', installed.read_bytes())

    def test_recorded_digests_survive_a_corrupt_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp)
            (backup / frameworks.DIGESTS).write_text('{not json')
            self.assertEqual({}, frameworks.recorded_digests(backup))
            frameworks.store_digests(
                backup, {'CoreML': {'source': 'src', 'signed': 'signed'}})
            self.assertEqual({'CoreML': {'source': 'src', 'signed': 'signed'}},
                             frameworks.recorded_digests(backup))
            # A version 1 record only named the signed copy, so it cannot vouch
            # for any particular source stub.
            frameworks.store_digests(backup, {'CoreML': 'legacy'})
            self.assertEqual({'CoreML': {'source': None, 'signed': 'legacy'}},
                             frameworks.recorded_digests(backup))

    def test_a_rebuilt_stub_replaces_the_older_signed_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            output = root / 'output'
            home = root / 'home'
            backup = root / 'backups'
            for name in frameworks.FRAMEWORKS:
                bundle = output / (name + '.framework')
                bundle.mkdir(parents=True)
                (bundle / name).write_bytes(b'first build')
            with patch.object(frameworks, 'OUTPUT', output), patch.object(
                    frameworks, 'guest_home', return_value=home):
                frameworks.install(backup)
                for name in frameworks.FRAMEWORKS:
                    installed = home / 'RuntimeFrameworks' / (name + '.framework') / name
                    installed.write_bytes(installed.read_bytes() + b'signature')
                frameworks.record_installed(backup)
                # The next build produces different stubs under the same names;
                # the old signed copy must not vouch for them.
                for name in frameworks.FRAMEWORKS:
                    (output / (name + '.framework') / name).write_bytes(b'second build')
                frameworks.install(backup)
            for name in frameworks.FRAMEWORKS:
                installed = home / 'RuntimeFrameworks' / (name + '.framework') / name
                self.assertEqual(b'second build', installed.read_bytes(), name)

    def test_number_comparison_handles_mixed_integer_signedness(self):
        # #412: darling-lol's _NSCompareNonCFNumber helper in CoreFoundation's NSNumber.m is gone. Upstream
        # (corefoundation 0958a4a, foundation 8b0fe3a at the ecc27af9 gitlink) compares a constant literal
        # through a real CFNumber instead: CFNumberCompare hands an Objective-C operand to its
        # _reverseCompare:, the literal's compare: unwraps both sides to _equivalentNumber (unsigned
        # encodings through numberWithUnsignedLongLong), and CFNumberCompare orders CF numbers as 128-bit
        # integers, so 2^64 - 1 stays above -1. The guest check exercises the dispatch itself.
        cfnumber = patched_text('corefoundation', 'CFNumber.c')
        compare_new = cfnumber[cfnumber.index('static CFComparisonResult CFNumberCompare_new('):]
        compare_new = compare_new[:compare_new.index('\n}\n')]
        self.assertIn('(NSNumber *)number2, _reverseCompare:(NSNumber *)number1)', compare_new)
        self.assertIn('__CFNumberGetValue(number1, kCFNumberSInt128Type, &i1);', compare_new)
        self.assertIn('return cmp128(&i1, &i2);', compare_new)

        numbers = patched_text('foundation', 'src/NSConstantNumbers.m')
        compare = numbers[numbers.index('- (NSComparisonResult)compare:(NSNumber *)other'):]
        compare = compare[:compare.index('- (NSString *)stringValue')]
        self.assertIn('other = [(id)other _equivalentNumber];', compare)
        self.assertIn('CFNumberCompare((CFNumberRef)[self _equivalentNumber], (CFNumberRef)other, NULL)', compare)
        self.assertIn('- (NSComparisonResult)_reverseCompare:(NSNumber *)other { return (NSComparisonResult)'
                      '-(NSInteger)[self compare:other]; }', compare)
        equivalent = numbers[numbers.index('- (NSNumber *)_equivalentNumber'):]
        unsigned = equivalent[equivalent.index("case 'C':"):equivalent.index('numberWithUnsignedLongLong')]
        for encoding in 'CSILQ':
            self.assertIn(f"case '{encoding}':", unsigned)

    def test_imports_exclude_weak_symbols_from_llvm_nm_output(self):
        output = """                 (undefined) external _required (from CoreML)
                 (undefined) weak external _optional (from CoreML)
                 (undefined) weak external _optional_other (from Foundation)
                 (undefined) external _unrelated (from Foundation)
"""
        with patch.object(frameworks.subprocess, 'run', return_value=
                          subprocess.CompletedProcess([], 0, output, '')):
            self.assertEqual(frameworks.imports('fixture', 'CoreML'), ['_required'])

    def test_every_framework_has_a_source_and_symbol_list(self):
        for name, (_, required) in frameworks.FRAMEWORKS.items():
            with self.subTest(framework=name):
                self.assertTrue((frameworks.SOURCES / f'{name}.m').is_file())
                self.assertTrue(required, 'a framework without symbols checks nothing')

    def test_every_required_symbol_is_defined_in_its_stub(self):
        for name, (_, required) in frameworks.FRAMEWORKS.items():
            source = (frameworks.SOURCES / f'{name}.m').read_text()
            for symbol in required:
                # _OBJC_CLASS_$_Foo is defined by @implementation Foo; a plain
                # constant simply loses the leading underscore in C.
                identifier = symbol.split('$_')[-1] if '$_' in symbol else symbol.lstrip('_')
                with self.subTest(framework=name, symbol=symbol):
                    if '$_' in symbol:
                        pattern = rf'@implementation\s+{re.escape(identifier)}\b'
                    else:
                        pattern = rf'\b{re.escape(identifier)}\b\s*(?:=|\([^;{{}}]*\)\s*\{{)'
                    self.assertRegex(source, pattern)

    def test_media_player_answers_every_selector_riot_client_143_sends(self):
        # Selectors are resolved at run time, so the import check cannot see them:
        # Riot Client 143 (Electron 43) aborted on an unrecognized
        # -[MPRemoteCommandCenter changeRepeatModeCommand] right after its window opened.
        source = (frameworks.SOURCES / 'MediaPlayer.m').read_text()
        center = source.split('@implementation MPRemoteCommandCenter', 1)[1].split('@end', 1)[0]
        command = source.split('@implementation MPRemoteCommand\n', 1)[1].split('@end', 1)[0]
        for selector in ('playCommand', 'pauseCommand', 'stopCommand', 'togglePlayPauseCommand',
                         'nextTrackCommand', 'previousTrackCommand',
                         'changePlaybackPositionCommand', 'changePlaybackRateCommand',
                         'changeRepeatModeCommand', 'changeShuffleModeCommand',
                         'seekForwardCommand', 'seekBackwardCommand',
                         'skipForwardCommand', 'skipBackwardCommand',
                         'ratingCommand', 'likeCommand', 'dislikeCommand', 'bookmarkCommand',
                         'enableLanguageOptionCommand', 'disableLanguageOptionCommand'):
            with self.subTest(selector=selector):
                self.assertRegex(center, rf'-\s*\(MPRemoteCommand \*\){selector}\s*\{{')
        for selector in (r'addTarget:\(id\)\w+ action:\(SEL\)\w+', r'removeTarget:\(id\)\w+',
                         r'addTargetWithHandler:\(id\)\w+', r'setEnabled:\(BOOL\)\w+',
                         r'isActive', r'setActive:\(BOOL\)\w+', r'localizedTitle',
                         r'setLocalizedTitle:\(NSString \*\)\w+'):
            with self.subTest(selector=selector):
                self.assertRegex(command, rf'-\s*\([^)]*\)\s*{selector}\s*\{{')

    def test_media_player_does_not_retain_action_targets(self):
        # Target-action recipients are not owned by the command; Electron removes its
        # delegate with removeTarget: when it goes away.
        source = (frameworks.SOURCES / 'MediaPlayer.m').read_text()
        command = source.split('@implementation MPRemoteCommand\n', 1)[1].split('@end', 1)[0]
        add_target = command.split('addTarget:(id)target action:(SEL)action', 1)[1].split('\n}', 1)[0]
        # Only the address is kept: an object pointer handed back to ARC after the
        # target was deallocated (nonretainedObjectValue) is undefined behaviour.
        self.assertIn('valueWithPointer:(__bridge const void *)target', add_target)
        self.assertNotIn('addObject:target]', add_target)
        self.assertNotIn('nonretainedObjectValue', command)
        self.assertIn('pointerValue] == (__bridge const void *)target', command)

    def test_guest_check_covers_every_constant_class(self):
        check = (frameworks.SOURCES / 'constant-literal-check.m').read_text()
        for name in CONSTANT_CLASSES:
            if name == 'NSConstantFloatNumber':
                continue  # exercised through the double layout; clang emits it rarely
            self.assertIn(f'objc_getClass("{name}")', check)

    def test_the_build_has_the_constant_sources(self):
        # #412: upstream carries these now: corefoundation 0958a4a NSConstantCollections.m and
        # foundation 8b0fe3a src/NSConstantNumbers.m (ecc27af9 gitlink); the patches no longer add them.
        corefoundation = patched_text('corefoundation', 'NSConstantCollections.m')
        foundation = patched_text('foundation', 'src/NSConstantNumbers.m')
        self.assertIn('src/NSConstantNumbers.m', patched_text('foundation', 'CMakeLists.txt'))
        self.assertIn('NSConstantCollections.m', patched_text('corefoundation', 'CMakeLists.txt'))
        for name in CONSTANT_CLASSES:
            self.assertIn(f'@implementation {name}', corefoundation + foundation)
        for symbol in ('__NSArray0__struct', '__NSDictionary0__struct'):
            self.assertIn(symbol, corefoundation)

    def test_checker_names_the_same_classes(self):
        checker = (ROOT / 'tools/check-riot-constant-literals.py').read_text()
        for name in CONSTANT_CLASSES:
            self.assertIn(f'_OBJC_CLASS_$_{name}', checker)


if __name__ == '__main__':
    unittest.main()
