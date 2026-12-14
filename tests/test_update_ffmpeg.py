"""The updater's FFmpeg ABI check, run from its own text with a fake pkg-config."""
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPDATE = ROOT / 'scripts/update.sh'
INSTALLER = ROOT / 'scripts/install-native.sh'
SH = shutil.which('sh')


def update_text(start, end):
    """The updater source from the first `start` up to the next `end`."""
    source = UPDATE.read_text()
    begin = source.index(start)
    return source[begin:source.index(end, begin)]


def abi_sets(text):
    """Every 'release:majors' entry in an FFMPEG_ABI_SETS definition."""
    return sorted(re.findall(r"\b(\d+:[\d/]+)\b", text))


class UpdateFfmpegCheck(unittest.TestCase):
    """check_ffmpeg reads the installed ABI majors and judges them as one set."""

    BLOCK = (update_text("FFMPEG_ABI_SETS='", '\n\n')
             + '\n' + update_text('check_ffmpeg() {', '\nprepare_output() {'))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='update ffmpeg ')
        self.addCleanup(self.tmp.cleanup)
        self.bin = Path(self.tmp.name) / 'bin'
        self.bin.mkdir()

    def pkg_config(self, versions):
        """A fake pkg-config that answers --modversion from `versions`."""
        body = ['#!/bin/sh', 'case "$2" in']
        for name, version in versions.items():
            body.append('%s) printf \'%s\\n\' ;;' % (name, version))
        body += ['*) exit 1 ;;', 'esac']
        path = self.bin / 'pkg-config'
        path.write_text('\n'.join(body) + '\n')
        path.chmod(0o755)

    def check(self, versions=None, path=None):
        if versions is not None:
            self.pkg_config(versions)
        script = Path(self.tmp.name) / 'block.sh'
        # The updater prints through info/warning; stub them to plain streams.
        script.write_text(
            "info() { printf 'info: %s\\n' \"$*\"; }\n"
            "warning() { printf 'warning: %s\\n' \"$*\" >&2; }\n" + self.BLOCK)
        result = subprocess.run([SH, '-euc', '. "$1"; check_ffmpeg', 'sh', str(script)],
                                env={'PATH': str(self.bin) if path is None else path},
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_the_trixie_ffmpeg_7_set_names_the_sonames_the_rebuild_binds(self):
        result = self.check({'libavcodec': '61.19.101', 'libavformat': '61.7.100',
                             'libavutil': '59.39.100', 'libswresample': '5.3.100'})
        self.assertIn('FFmpeg 7 detected', result.stdout)
        self.assertIn('libav*.so.61', result.stdout)
        self.assertEqual(result.stderr, '')

    def test_every_supported_release_is_accepted_without_a_warning(self):
        releases = {
            '8': {'libavcodec': '62.11.100', 'libavformat': '62.3.100',
                  'libavutil': '60.12.100', 'libswresample': '6.1.100'},
            '9': {'libavcodec': '63.24.100', 'libavformat': '63.16.100',
                  'libavutil': '61.19.100', 'libswresample': '7.6.100'},
        }
        for release, versions in releases.items():
            with self.subTest(release=release):
                result = self.check(versions)
                self.assertIn('FFmpeg %s detected' % release, result.stdout)
                self.assertEqual(result.stderr, '')

    def test_a_partially_upgraded_set_warns_before_the_build(self):
        result = self.check({'libavcodec': '62.11.100', 'libavformat': '61.7.100',
                             'libavutil': '59.39.100', 'libswresample': '5.3.100'})
        self.assertEqual(result.stdout, '')
        self.assertIn('62/61/59/5', result.stderr)
        self.assertIn('are not one supported release', result.stderr)
        # The message names every release, so the user can see what to align to.
        for expected in ('FFmpeg 7 (61/61/59/5)', 'FFmpeg 8 (62/62/60/6)',
                         'FFmpeg 9 (63/63/61/7)'):
            self.assertIn(expected, result.stderr)

    def test_an_ffmpeg_release_this_project_does_not_know_warns(self):
        result = self.check({'libavcodec': '60.31.102', 'libavformat': '60.16.100',
                             'libavutil': '58.29.100', 'libswresample': '4.12.100'})
        self.assertIn('60/60/58/4', result.stderr)
        self.assertIn('are not one supported release', result.stderr)

    def test_an_unreadable_version_skips_the_check_instead_of_guessing(self):
        result = self.check({'libavcodec': 'n7.1.4', 'libavformat': '61.7.100',
                             'libavutil': '59.39.100', 'libswresample': '5.3.100'})
        self.assertEqual(result.stdout, '')
        self.assertIn('Could not read the ABI major version of libavcodec', result.stderr)

    def test_a_host_without_pkg_config_says_nothing(self):
        result = self.check(path=str(self.bin))
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')

    def test_the_abi_table_matches_the_installer_s(self):
        installer = INSTALLER.read_text()
        start = installer.index('FFMPEG_ABI_SETS=(')
        self.assertEqual(abi_sets(update_text("FFMPEG_ABI_SETS='", '\n\n')),
                         abi_sets(installer[start:installer.index(')', start)]))


if __name__ == '__main__':
    unittest.main()
