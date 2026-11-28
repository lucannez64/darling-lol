"""End-to-end regression for the VideoToolbox decode session on the host.

Runs tools/build-riot-vt-session-check.py, which compiles the framework's
decode chain (CVPixelBuffer.c, RclolMedia.c, VTDecompression.c, VTH264Core.c)
against the host FFmpeg and decodes a generated stream through the full API
path Chromium takes. Hardware decode is reported when a render node serves
VAAPI; the software fallback is required to decode the same frames.
"""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'tools/build-riot-vt-session-check.py'


class VTSessionChain(unittest.TestCase):

    def test_session_decodes_end_to_end(self):
        result = subprocess.run(['python3', str(SCRIPT)], capture_output=True, text=True,
                                timeout=300)
        output = (result.stdout + result.stderr).strip()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn('VT_SESSION PASS', output)
        self.assertIn('VT_SESSION_CHECK PASS', output)
        self.assertIn('frames=', output)


if __name__ == '__main__':
    unittest.main()
