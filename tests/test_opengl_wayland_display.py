"""OpenGL.framework can present on a host Wayland display (RCLOL_WAYLAND=1).

#412: darling-lol's own Wayland bridge (CGLRegisterNativeWaylandDisplay,
CGLUsesWaylandDisplay, a process-wide wayland_mode) is gone. Upstream Darling
(ecc27af9 gitlink) and darling-cocotron (df012cca6) choose the window-system
backend per process: cocotron's Wayland backend registers its wl_display with
CGLRegisterNativeDisplayForPlatform(EGL_PLATFORM_WAYLAND_KHR), and its X11
backend does not exist on a non-X11 connection, so no X11 registration can
displace the Wayland display. These checks read the patched sources (CI cannot
run Darling). The direct IOSurface present path the old bridge switched off is
not in the rebase (see test_cgl_present_context).
"""
import re
import unittest

import test_runtime_compatibility as runtime

OPENGL_C = 'src/frameworks/OpenGL/OpenGL.c'
CGL_INTERNAL_H = 'src/frameworks/OpenGL/include/OpenGL/CGLInternal.h'
WAYLAND_DISPLAY = 'AppKit/Wayland.backend/WaylandDisplay.m'
X11_DISPLAY = 'AppKit/X11.backend/X11Display.m'


class OpenGLWaylandDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        checker = runtime.CompatibilityChecks()
        cls.code = checker.patched('darling', OPENGL_C)
        cls.header = checker.patched('darling', CGL_INTERNAL_H)
        cls.wayland = checker.patched('cocotron', WAYLAND_DISPLAY)
        cls.x11 = checker.patched('cocotron', X11_DISPLAY)

    def test_header_declares_the_platform_registration(self):
        self.assertIn('CGL_EXPORT CGLError CGLRegisterNativeDisplayForPlatform(void *native_display, '
                      'unsigned int platform);', self.header)

    def test_the_wayland_backend_registers_its_display_on_the_wayland_platform(self):
        self.assertIn('dlsym(RTLD_DEFAULT, "CGLRegisterNativeDisplayForPlatform")', self.wayland)
        self.assertIn('registerPlatform(_wlDisplay, 0x31D8 /* EGL_PLATFORM_WAYLAND_KHR */)', self.wayland)
        register = runtime.function(self.code, 'CGLRegisterNativeDisplayForPlatform')
        self.assertIn('register_native_display(native_display, (EGLenum) platform)', register)

    def test_wayland_registration_uses_the_platform_and_a_gl_window_config(self):
        register = runtime.function(self.code, 'register_native_display')
        self.assertIn('p_eglGetPlatformDisplay(platform, native_display, NULL)', register)
        self.assertIn('choose_registered_config(candidate, &candidate_config, &count)', register)
        self.assertIn('p_eglBindAPI(EGL_OPENGL_API)', register)
        self.assertIn('default_paced = platform == EGL_PLATFORM_WAYLAND_KHR;', register)
        config = runtime.function(self.code, 'choose_registered_config')
        self.assertIn('EGL_WINDOW_BIT', config)
        choose = runtime.function(self.code, 'choose_config')
        self.assertIn('EGL_RENDERABLE_TYPE, EGL_OPENGL_BIT', choose)

    def test_the_display_is_published_only_after_success(self):
        register = runtime.function(self.code, 'register_native_display')
        publish = register.index('display = candidate;')
        self.assertLess(register.index('p_eglInitialize(candidate, NULL, NULL)'), publish)
        self.assertLess(register.index('p_eglBindAPI(EGL_OPENGL_API)'), publish)
        self.assertLess(publish, register.index('registered_platform = platform;'))

    def test_an_x11_registration_cannot_displace_the_wayland_display(self):
        init = self.x11[self.x11.index('- init {'):]
        self.assertLess(init.index('if (_CGSNativeConnectionKind() != CGSNativeConnectionKindX11) {'),
                        init.index('CGLRegisterNativeDisplay(_display);'))
        # A noted X11 registration (opengl-deferred-x11-registration) is dropped by the Wayland one.
        register = runtime.function(self.code, 'CGLRegisterNativeDisplayForPlatform')
        self.assertLess(register.index('__atomic_store_n(&deferred_registration_pending, 0, __ATOMIC_RELEASE);'),
                        register.index('register_native_display('))

    def test_per_connection_lookups_keep_the_registered_platform(self):
        lookup = runtime.function(self.code, 'getCGLDisplay')
        self.assertIn('EGLenum platform = registered_platform;', lookup)
        self.assertIn('p_eglGetPlatformDisplay(platform, native_display, NULL)', lookup)
        self.assertNotRegex(self.code, re.compile(r'\bwayland_mode\b'))


if __name__ == '__main__':
    unittest.main()
