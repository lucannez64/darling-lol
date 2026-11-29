"""OpenGL.framework defers loading /usr/lib/native/libEGL.dylib until CGL use."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]


def opengl_patch_section():
    patch = (ROOT / 'patches/darling.patch').read_text()
    start = patch.index('diff --git a/src/frameworks/OpenGL/OpenGL.c b/src/frameworks/OpenGL/OpenGL.c')
    next_diff = patch.find('\ndiff --git ', start + 1)
    return patch[start:] if next_diff == -1 else patch[start:next_diff]


def added_or_context_lines(section):
    lines = []
    for line in section.splitlines():
        if line.startswith(('+++', '---', '@@', 'diff --git', 'index ')):
            continue
        if line.startswith('-'):
            continue
        lines.append(line[1:] if line.startswith(('+', ' ')) else line)
    return '\n'.join(lines)


class OpenGLLazyEGLTests(unittest.TestCase):
    def setUp(self):
        self.section = opengl_patch_section()
        self.text = added_or_context_lines(self.section)

    def _function_body(self, signature_pattern):
        match = re.search(signature_pattern + r'\s*\{', self.text)
        self.assertIsNotNone(match, f'missing function matching {signature_pattern}')
        depth = 1
        pos = match.end()
        while pos < len(self.text) and depth > 0:
            ch = self.text[pos]
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
            pos += 1
        return self.text[match.end():pos - 1]

    def test_constructor_does_not_load_egl(self):
        # Upstream _CGLInitialize does not call ensure_native_egl(); the patch
        # must not add an eager EGL load into the constructor hunk either.
        if '_CGLInitialize' in self.text:
            body = self._function_body(r'static void _CGLInitialize\(void\)')
            self.assertNotIn('ensure_native_egl', body)
        self.assertNotIn('__attribute__((constructor))', self.section)
        source = ROOT / 'build/darling-src/src/frameworks/OpenGL/OpenGL.c'
        if source.is_file():
            src_text = source.read_text()
            match = re.search(r'static void _CGLInitialize\(void\)\s*\{([^}]*)\}', src_text)
            self.assertIsNotNone(match)
            self.assertNotIn('ensure_native_egl', match.group(1))

    def test_register_native_display_defers_egl_load(self):
        body = self._function_body(r'CGLError CGLRegisterNativeDisplay\(void \*native_display\)')
        self.assertNotIn('ensure_native_egl', body)
        self.assertNotIn('p_eglInitialize', body)
        self.assertIn('registered_native_display = native_display;', body)

    def test_ensure_default_display_uses_registered_native_display(self):
        body = self._function_body(r'static void ensureDefaultDisplay\(void\)')
        self.assertIn('ensure_native_egl();', body)
        self.assertIn('registered_native_display', body)
        self.assertIn('default_display_mutex', body)

    def test_window_and_context_entry_points_initialize_or_guard_egl(self):
        get_win = self._function_body(r'CGLWindowRef CGLGetWindow\(void \*native_window\)')
        self.assertIn('ensureDefaultDisplay();', get_win)
        get_alpha = self._function_body(
            r'CGLWindowRef CGLGetWindowWithAlpha\(void \*native_window, unsigned long visual_id\)')
        self.assertIn('ensureDefaultDisplay();', get_alpha)
        destroy_win = self._function_body(r'CGL_EXPORT void CGLDestroyWindow\(CGLWindowRef window\)')
        self.assertIn('!p_eglDestroySurface', destroy_win)
        set_cur = self._function_body(r'CGLError CGLSetCurrentContext\(CGLContextObj context\)')
        self.assertLess(
            set_cur.index('if (!context && !old && !currentDisplay)'),
            set_cur.index('ensure_native_egl();'),
        )


if __name__ == '__main__':
    unittest.main()
