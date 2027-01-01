"""Unit and CLI coverage for scripts/install-native.sh."""
import json
import os
import pty
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/install-native.sh'
REGION_CODES = ('EUW', 'EUNE', 'NA', 'BR', 'KR', 'JP', 'OCE', 'LAN', 'LAS', 'TR', 'RU', 'SG2')


def installer_env(**extra):
    env = dict(os.environ, INSTALLER=str(SCRIPT), NO_COLOR='1')
    env.pop('RCLOL_REGION', None)
    env.pop('RCLOL_LOCALE', None)
    # Use the default desktop-entry policy unless a test overrides it.
    env.pop('DARLING_LOL_DESKTOP_ENTRY', None)
    # Window entries stay off unless a test asks for them, even if exported.
    env.pop('DARLING_LOL_WINDOW_ENTRIES', None)
    # The session decides the window entries, so never inherit the real one.
    env.pop('XDG_CURRENT_DESKTOP', None)
    # Keep default-release cases hermetic unless a test overrides it.
    env.pop('DARLING_LOL_TOOLBOX_RELEASE', None)
    # Keep locale detection deterministic unless a test overrides it.
    env['LC_ALL'] = ''
    env['LC_MESSAGES'] = ''
    env['LANG'] = 'C.UTF-8'
    env.update(extra)
    return env


def run_cli(*args, **extra_env):
    return subprocess.run(
        ['bash', str(SCRIPT), *args],
        capture_output=True, text=True, check=False,
        env=installer_env(**extra_env),
    )


def run_sourced(snippet, **extra_env):
    """Run a bash snippet that sources the installer, without starting main()."""
    return subprocess.run(
        ['bash', '-c', snippet],
        capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL,
        env=installer_env(**extra_env),
    )


def run_sourced_pty(snippet, reply, **extra_env):
    """Run a sourcing snippet with a pseudo-terminal so prompts are interactive."""
    master, slave = pty.openpty()
    process = subprocess.Popen(
        ['bash', '-c', snippet],
        stdin=slave, stdout=slave, stderr=slave, close_fds=True,
        env=installer_env(**extra_env),
    )
    os.close(slave)
    os.write(master, reply)
    chunks = []
    while True:
        try:
            data = os.read(master, 1024)
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
    os.close(master)
    return process.wait(), b''.join(chunks).decode(errors='replace')


def bin_sandbox(folder, *names):
    """Return a PATH-restricted bin dir exposing only the given system tools."""
    bindir = Path(folder) / 'bin'
    bindir.mkdir()
    for name in names:
        resolved = shutil.which(name)
        if resolved is None:
            raise unittest.SkipTest(f'{name} is unavailable')
        os.symlink(resolved, bindir / name)
    return bindir


class CliSmokeTests(unittest.TestCase):
    def test_help_lists_install_and_desktop_options(self):
        result = run_cli('--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        for expected in ('--toolbox', '--region', '--locale', 'DARLING_LOL_TOOLBOX_NAME',
                         'DARLING_LOL_DESKTOP_ENTRY', 'RCLOL_REGION', 'RCLOL_LOCALE'):
            self.assertIn(expected, result.stdout)

    def test_unknown_option_fails(self):
        result = run_cli('--unknown-option')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unknown option', result.stderr)

    def test_region_requires_a_value(self):
        result = run_cli('--region')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--region requires a value', result.stderr)

    def test_invalid_region_fails_before_installing(self):
        result = run_cli('--region', 'XX')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid region', result.stderr)

    def test_script_has_valid_bash_syntax(self):
        result = subprocess.run(['bash', '-n', str(SCRIPT)], capture_output=True, text=True,
                                check=False)
        self.assertEqual(result.returncode, 0, result.stderr)


class FailedStepOutputTests(unittest.TestCase):
    """A failed step shows the error that stopped it, not only the log tail (issue #404)."""

    def run_step(self, body, previous_log=''):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        log = Path(cache.name) / 'darling-lol-install.log'
        log.write_text(previous_log)
        step = Path(cache.name) / 'step.sh'
        step.write_text(body)
        return run_sourced(f'source "$INSTALLER"\nrun "Building Darling-LoL" bash {step}',
                           XDG_CACHE_HOME=cache.name)

    def test_the_first_error_is_shown_above_the_parallel_build_tail(self):
        result = self.run_step(
            'echo "src/vim/os_mac_conv.c:2:10: fatal error: \'SoftLinking/WeakLinking.h\' file not found"\n'
            'for i in $(seq 40); do echo "[100%] Built target other$i"; done\n'
            'echo "make: *** [Makefile:136: all] Error 2"\n'
            'exit 2\n',
            previous_log='old.c:1:1: error: from an earlier run\n')
        self.assertNotEqual(result.returncode, 0)
        first, _, tail = result.stderr.partition('Last log lines:')
        self.assertIn('First errors:', first)
        self.assertIn("fatal error: 'SoftLinking/WeakLinking.h' file not found", first)
        self.assertIn('make: *** [Makefile:136: all] Error 2', first)
        # an error a previous run left in the log is not this step's
        self.assertNotIn('from an earlier run', first)
        # the compiler error scrolled out of the 25-line tail; only the summary shows it
        self.assertNotIn('WeakLinking.h', tail)
        self.assertIn('Full log:', tail)

    def test_only_diagnostics_count_as_errors(self):
        # issue #404: a grep for "error:" only found Foundation warnings naming selectors like range:error:
        result = self.run_step(
            "echo \"src/foundation/src/NSDateFormatter.m:18:17: warning: method definition for "
            "'getObjectValue:forString:range:error:' not found [-Wincomplete-implementation]\"\n"
            "echo \"   31 | - (BOOL)getObjectValue:(out id *)obj forString:(NSString *)string "
            "range:(inout NSRange *)rangep error:(out NSError **)error;\"\n"
            'echo "ld: error: undefined symbol: _missing"\n'
            'echo "CMake Error at src/CMakeLists.txt:3 (add_library):"\n'
            'exit 1\n')
        first, _, _ = result.stderr.partition('Last log lines:')
        self.assertIn('ld: error: undefined symbol: _missing', first)
        self.assertIn('CMake Error at src/CMakeLists.txt:3', first)
        self.assertNotIn('getObjectValue', first)
        self.assertNotIn('NSError', first)

    def test_a_failure_without_error_lines_prints_no_error_heading(self):
        result = self.run_step('echo "Killed"\nexit 137\n')
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('First errors:', result.stderr)
        self.assertIn('Killed', result.stderr)

    def test_a_successful_step_prints_no_log(self):
        result = self.run_step('echo "foo.c:1:1: error: not fatal here"\nexit 0\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('First errors:', result.stderr)
        self.assertNotIn('Last log lines:', result.stderr)


class RegionAndArgumentTests(unittest.TestCase):
    def test_every_documented_region_is_valid(self):
        snippet = '\n'.join([
            'source "$INSTALLER"',
            *[f'valid_region {code} || exit 9' for code in REGION_CODES],
        ])
        result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_region_codes_match_the_documented_list(self):
        result = run_sourced('source "$INSTALLER"\nregion_codes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, ' '.join(REGION_CODES))

    def test_parse_args_normalizes_region_and_locale_and_sets_flags(self):
        result = run_sourced(
            'source "$INSTALLER"\n'
            'parse_args --region euw --locale PT_br --yes --toolbox --verbose --no-confirm\n'
            'printf "%s|%s|%s|%s|%s|%s\\n" "$REGION" "$LOCALE" "$YES" "$USE_TOOLBOX" "$VERBOSE" "$NO_CONFIRM"'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'EUW|pt_BR|1|1|1|1')

    def test_window_entries_flag_and_environment(self):
        flag = run_sourced('source "$INSTALLER"\nparse_args --window-entries\necho "$WINDOW_ENTRIES"')
        self.assertEqual(flag.returncode, 0, flag.stderr)
        self.assertEqual(flag.stdout.strip(), '1')
        env = run_sourced('source "$INSTALLER"\necho "$WINDOW_ENTRIES"', DARLING_LOL_WINDOW_ENTRIES='1')
        self.assertEqual(env.stdout.strip(), '1')
        default = run_sourced('source "$INSTALLER"\nparse_args --yes\necho "$WINDOW_ENTRIES"')
        self.assertEqual(default.stdout.strip(), '0')

    def resolve_window_entries(self, *args, **env):
        """parse_args, printing the window entry choice."""
        flags = ' '.join(args)
        return run_sourced(
            f'source "$INSTALLER"\nparse_args {flags}\n'
            'echo "$WINDOW_ENTRIES"',
            **env)

    def test_a_gnome_session_keeps_the_window_entries_opt_in(self):
        # They carry third-party product names, so even GNOME only gets them on request.
        for desktop in ('GNOME', 'ubuntu:GNOME', 'GNOME-Classic:GNOME', 'pop:GNOME'):
            with self.subTest(desktop=desktop):
                result = self.resolve_window_entries(XDG_CURRENT_DESKTOP=desktop)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), '0')

    def test_other_sessions_keep_the_window_entries_off(self):
        for desktop in ('KDE', 'XFCE', 'Hyprland', ''):
            with self.subTest(desktop=desktop):
                result = self.resolve_window_entries(XDG_CURRENT_DESKTOP=desktop)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), '0')

    def test_an_explicit_choice_decides(self):
        off = self.resolve_window_entries('--no-window-entries', XDG_CURRENT_DESKTOP='GNOME')
        self.assertEqual(off.returncode, 0, off.stderr)
        self.assertEqual(off.stdout.strip(), '0')

        off_env = self.resolve_window_entries(XDG_CURRENT_DESKTOP='GNOME',
                                              DARLING_LOL_WINDOW_ENTRIES='0')
        self.assertEqual(off_env.stdout.strip(), '0')

        on = self.resolve_window_entries('--window-entries', XDG_CURRENT_DESKTOP='KDE')
        self.assertEqual(on.stdout.strip(), '1')

        on_env = self.resolve_window_entries(XDG_CURRENT_DESKTOP='KDE',
                                             DARLING_LOL_WINDOW_ENTRIES='1')
        self.assertEqual(on_env.stdout.strip(), '1')

    def test_parse_args_rejects_an_unknown_region(self):
        result = run_sourced('source "$INSTALLER"\nparse_args --region XX')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid region', result.stderr)

    def test_locale_requires_a_value_and_rejects_invalid_values(self):
        result = run_sourced('source "$INSTALLER"\nparse_args --locale')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('--locale requires a value', result.stderr)

        result = run_sourced('source "$INSTALLER"\nparse_args --locale portuguese')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid locale', result.stderr)

    def test_an_explicit_locale_the_client_does_not_ship_is_refused(self):
        for arguments in ('--locale fr_CA', '--locale=de-at'):
            with self.subTest(arguments=arguments):
                result = run_sourced(f'source "$INSTALLER"\nparse_args {arguments}\necho reached')
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Unsupported locale', result.stderr)
                self.assertIn('Supported locales: ', result.stderr)
                self.assertIn('fr_FR', result.stderr)
                self.assertNotIn('reached', result.stdout)

        result = run_sourced('source "$INSTALLER"\nresolve_locale\necho reached',
                             RCLOL_LOCALE='fr_CA')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unsupported RCLOL_LOCALE 'fr_CA'", result.stderr)
        self.assertNotIn('reached', result.stdout)

    def test_the_locale_list_matches_the_one_configure_uses(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('rclol_common', ROOT / 'scripts/common.py')
        common = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(common)
        result = run_sourced('source "$INSTALLER"\nlocale_codes')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), list(common.LOCALES))
        self.assertIn(common.DEFAULTS['locale'], common.LOCALES)
        # Every region the installer offers is one configure.py accepts.
        self.assertLessEqual(set(REGION_CODES), set(common.REGIONS))


class LocaleDetectionTests(unittest.TestCase):
    def test_detect_system_locale_uses_lc_all_then_messages_then_lang(self):
        cases = (
            ({'LC_ALL': 'pt_BR.UTF-8', 'LC_MESSAGES': 'fr_FR.UTF-8', 'LANG': 'en_US.UTF-8'}, 'pt_BR'),
            ({'LC_ALL': '', 'LC_MESSAGES': 'pt_BR.UTF-8', 'LANG': 'en_US.UTF-8'}, 'pt_BR'),
            ({'LC_ALL': '', 'LC_MESSAGES': '', 'LANG': 'pt_BR.UTF-8'}, 'pt_BR'),
        )
        for environment, expected in cases:
            with self.subTest(environment=environment):
                result = run_sourced('source "$INSTALLER"\ndetect_system_locale', **environment)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, expected)

    def test_detect_system_locale_strips_encoding_and_modifier(self):
        result = run_sourced(
            'source "$INSTALLER"\ndetect_system_locale',
            LC_ALL='', LC_MESSAGES='', LANG='pt_BR.UTF-8@euro',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'pt_BR')

    def test_detect_system_locale_ignores_c_and_posix(self):
        for value in ('C', 'C.UTF-8', 'POSIX'):
            with self.subTest(value=value):
                result = run_sourced(
                    'source "$INSTALLER"\ndetect_system_locale',
                    LC_ALL='', LC_MESSAGES='', LANG=value,
                )
                self.assertNotEqual(result.returncode, 0)

    def test_normalize_and_validate_locale(self):
        result = run_sourced(
            'source "$INSTALLER"\n'
            'normalize_locale PT-br\n'
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'pt_BR')

        result = run_sourced('source "$INSTALLER"\nvalid_locale pt_BR && valid_locale en_US')
        self.assertEqual(result.returncode, 0, result.stderr)

        result = run_sourced('source "$INSTALLER"\nvalid_locale pt-BR')
        self.assertNotEqual(result.returncode, 0)

    def test_region_for_locale_maps_known_territories(self):
        cases = {
            'pt_BR': 'BR', 'en_US': 'NA', 'en_CA': 'NA', 'en_GB': 'EUW',
            'es_MX': 'LAN', 'es_AR': 'LAS', 'ko_KR': 'KR', 'ja_JP': 'JP',
            'tr_TR': 'TR', 'ru_RU': 'RU', 'en_AU': 'OCE', 'pl_PL': 'EUNE',
            'de_DE': 'EUW', 'xx_ZZ': 'EUW',
        }
        snippet = 'source "$INSTALLER"\n' + '\n'.join(
            f'[[ $(region_for_locale {locale}) == {expected} ]] || exit 9'
            for locale, expected in cases.items()
        )
        result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_region_for_country_only_matches_real_servers(self):
        snippet = (
            'source "$INSTALLER"\n'
            '[[ $(region_for_country BR) == BR ]] || exit 9\n'
            '[[ $(region_for_country CA) == NA ]] || exit 9\n'
            '[[ $(region_for_country PL) == EUNE ]] || exit 9\n'
            '[[ $(region_for_country SG) == SG2 ]] || exit 9\n'
        )
        result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)

        for country in ('DE', 'GB', ''):
            result = run_sourced(f'source "$INSTALLER"\nregion_for_country {country!r}')
            self.assertNotEqual(result.returncode, 0, country)
            self.assertEqual(result.stdout, '', country)

    def test_resolve_locale_prefers_explicit_then_environment_then_system(self):
        result = run_sourced(
            'source "$INSTALLER"\n'
            'LOCALE=fr_FR\n'
            'resolve_locale\n'
            'printf "%s\\n" "$LOCALE"',
            RCLOL_LOCALE='pt_BR', LANG='en_US.UTF-8',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'fr_FR')

        result = run_sourced(
            'source "$INSTALLER"\nresolve_locale\nprintf "%s\\n" "$LOCALE"',
            RCLOL_LOCALE='PT-br', LANG='en_US.UTF-8',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'pt_BR')

        # Without a terminal the system locale is never used.
        result = run_sourced(
            'source "$INSTALLER"\nresolve_locale\nprintf "%s\\n" "$LOCALE"',
            RCLOL_LOCALE='', LC_ALL='', LC_MESSAGES='', LANG='pt_BR.UTF-8',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'en_GB')

        result = run_sourced(
            'source "$INSTALLER"\nresolve_locale\nprintf "%s\\n" "$LOCALE"',
            RCLOL_LOCALE='', LC_ALL='C', LC_MESSAGES='', LANG='pt_BR.UTF-8',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'en_GB')

    def test_resolve_region_prefers_explicit_then_environment_then_locale(self):
        result = run_sourced(
            'source "$INSTALLER"\n'
            'REGION=EUW\n'
            'LOCALE=pt_BR\n'
            'YES=1\n'
            'resolve_region\n'
            'printf "%s\\n" "$REGION"',
            RCLOL_REGION='NA',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'EUW')

        result = run_sourced(
            'source "$INSTALLER"\n'
            'LOCALE=pt_BR\n'
            'YES=1\n'
            'resolve_region\n'
            'printf "%s\\n" "$REGION"',
            RCLOL_REGION='na',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'NA')

        result = run_sourced(
            'source "$INSTALLER"\n'
            'LOCALE=pt_BR\n'
            'LOCALE_EXPLICIT=1\n'
            'YES=1\n'
            'resolve_region\n'
            'printf "%s\\n" "$REGION"',
            RCLOL_REGION='',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'BR')

    def unattended(self, arguments='--yes', **environment):
        """Region and locale as main() resolves them, without a terminal."""
        return run_sourced(
            'source "$INSTALLER"\n'
            f'parse_args {arguments}\n'
            'resolve_locale\nselect_locale\nresolve_region\n'
            'printf "%s/%s\\n" "$REGION" "$LOCALE"',
            **environment,
        )

    def test_unattended_runs_keep_the_default_region_and_locale(self):
        for system in ('en_US.UTF-8', 'pt_BR.UTF-8', 'fr_CA.UTF-8', 'de_AT.UTF-8', 'C.UTF-8'):
            for arguments in ('--yes', ''):
                with self.subTest(system=system, arguments=arguments):
                    result = self.unattended(arguments, LANG=system)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), 'EUW/en_GB')

    def test_an_explicit_locale_still_derives_the_region_when_unattended(self):
        result = self.unattended('--yes --locale pt_BR', LANG='en_US.UTF-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'BR/pt_BR')

        result = self.unattended('--yes', LANG='en_US.UTF-8', RCLOL_LOCALE='ko_KR')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'KR/ko_KR')

        result = self.unattended('--yes --locale pt_BR --region na', LANG='en_US.UTF-8')
        self.assertEqual(result.stdout.strip(), 'NA/pt_BR')

    def test_supported_system_locale_drops_locales_the_client_does_not_ship(self):
        result = run_sourced('source "$INSTALLER"\nsupported_system_locale', LANG='en_US.UTF-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'en_US')
        for system in ('fr_CA.UTF-8', 'de_AT.UTF-8', 'C.UTF-8'):
            with self.subTest(system=system):
                result = run_sourced('source "$INSTALLER"\nsupported_system_locale', LANG=system)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')

    def test_resolve_region_rejects_an_invalid_environment_value(self):
        result = run_sourced(
            'source "$INSTALLER"\n'
            'LOCALE=pt_BR\n'
            'resolve_region',
            RCLOL_REGION='XX',
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Invalid RCLOL_REGION', result.stderr)


class LocalePromptTests(unittest.TestCase):
    """The system locale is only the suggested answer of the interactive picker."""

    def run_prompt(self, reply, *, system, yes=0):
        snippet = (
            'source "$INSTALLER"\n'
            f'YES={yes}\n'
            'resolve_locale\n'
            'printf "BEFORE=%s\\n" "$LOCALE"\n'
            'select_locale\n'
            'printf "LOCALE=%s\\n" "$LOCALE"\n'
        )
        return run_sourced_pty(snippet, reply, LANG=system)

    def test_the_system_locale_is_offered_and_confirmed_with_enter(self):
        code, output = self.run_prompt(b'\n', system='en_US.UTF-8')
        self.assertEqual(code, 0, output)
        self.assertIn('BEFORE=\r\n', output)
        self.assertIn('▶ Locale [en_US]: ', output)
        self.assertIn('LOCALE=en_US', output)

    def test_another_listed_locale_can_be_typed(self):
        code, output = self.run_prompt(b'FR-fr\n', system='en_US.UTF-8')
        self.assertEqual(code, 0, output)
        self.assertIn('LOCALE=fr_FR', output)

    def test_an_unshipped_system_locale_suggests_the_default(self):
        for system in ('fr_CA.UTF-8', 'de_AT.UTF-8'):
            with self.subTest(system=system):
                code, output = self.run_prompt(b'\n', system=system)
                self.assertEqual(code, 0, output)
                self.assertIn('▶ Locale [en_GB]: ', output)
                self.assertIn('LOCALE=en_GB', output)

    def test_an_unshipped_answer_asks_again(self):
        code, output = self.run_prompt(b'fr_CA\nes_MX\n', system='en_US.UTF-8')
        self.assertEqual(code, 0, output)
        self.assertIn('Unsupported locale. Choose one of the listed locales.', output)
        self.assertIn('LOCALE=es_MX', output)

    def test_yes_never_asks(self):
        code, output = self.run_prompt(b'', system='en_US.UTF-8', yes=1)
        self.assertEqual(code, 0, output)
        self.assertNotIn('Locale [', output)
        self.assertIn('BEFORE=en_GB', output)
        self.assertIn('LOCALE=en_GB', output)


class RegionPromptTests(unittest.TestCase):
    """Interactive shortcut when the chosen locale maps to a server."""

    def run_prompt(self, locale, reply, *, yes=0):
        snippet = (
            'source "$INSTALLER"\n'
            f'LOCALE={locale}\n'
            f'YES={yes}\n'
            'resolve_region\n'
            'printf "REGION=%s\\n" "$REGION"\n'
        )
        return run_sourced_pty(snippet, reply)

    def test_accepting_the_shortcut_skips_the_region_list(self):
        code, output = self.run_prompt('pt_BR', b'y\n')
        self.assertEqual(code, 0, output)
        # The arrow marks an input prompt, and no region code leaks from
        # region_for_country's stdout before it.
        self.assertIn('▶ Use the region server for your locale (BR)? [Y/n]', output)
        self.assertNotIn('BRUse', output)
        self.assertNotIn('Region number or code', output)
        self.assertIn('REGION=BR', output)

    def test_an_empty_answer_takes_the_default_yes(self):
        code, output = self.run_prompt('pt_BR', b'\n')
        self.assertEqual(code, 0, output)
        self.assertNotIn('Region number or code', output)
        self.assertIn('REGION=BR', output)

    def test_declining_the_shortcut_falls_back_to_the_region_list(self):
        code, output = self.run_prompt('pt_BR', b'n\n4\n')
        self.assertEqual(code, 0, output)
        self.assertIn('▶ Use the region server for your locale (BR)? [Y/n]', output)
        self.assertIn('▶ Region number or code [BR]', output)
        self.assertIn('REGION=BR', output)

    def test_an_invalid_answer_asks_again(self):
        code, output = self.run_prompt('pt_BR', b'x\ny\n')
        self.assertEqual(code, 0, output)
        self.assertIn('Invalid answer. Enter y or n.', output)
        self.assertIn('REGION=BR', output)

    def test_an_unmapped_locale_goes_straight_to_the_region_list(self):
        code, output = self.run_prompt('de_DE', b'3\n')
        self.assertEqual(code, 0, output)
        self.assertNotIn('Use the region server', output)
        self.assertIn('▶ Region number or code [EUW]', output)
        self.assertIn('REGION=NA', output)

    def test_non_interactive_runs_derive_the_region_only_from_an_explicit_locale(self):
        for explicit, expected in ((1, 'REGION=BR'), (0, 'REGION=EUW')):
            with self.subTest(explicit=explicit):
                snippet = (
                    'source "$INSTALLER"\n'
                    'LOCALE=pt_BR\n'
                    f'LOCALE_EXPLICIT={explicit}\n'
                    'YES=0\n'
                    'resolve_region\n'
                    'printf "REGION=%s\\n" "$REGION"\n'
                )
                result = run_sourced(snippet)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), expected)


class DetectDistributionTests(unittest.TestCase):
    FEDORA_40 = 'ID=fedora\nID_LIKE="rhel fedora"\nVERSION_ID="40"\n'
    FEDORA_44 = 'ID=fedora\nID_LIKE="rhel fedora"\nVERSION_ID="44"\n'
    FEDORA_47 = 'ID=fedora\nID_LIKE="rhel fedora"\nVERSION_ID="47"\n'
    UBUNTU_2404 = 'ID=ubuntu\nID_LIKE=debian\nVERSION_ID="24.04"\n'
    ZORIN_17 = 'ID=zorin\nID_LIKE="ubuntu debian"\nVERSION_ID="17"\n'
    DEBIAN_12 = 'ID=debian\nVERSION_ID="12"\nVERSION_CODENAME=bookworm\n'
    DEBIAN_13 = 'ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n'
    # Testing and unstable carry no VERSION_ID, only a codename.
    DEBIAN_12_CODENAME = 'ID=debian\nVERSION_CODENAME=bookworm\n'
    DEBIAN_13_CODENAME = 'ID=debian\nVERSION_CODENAME=trixie\n'
    OPENSUSE_LEAP = 'ID=opensuse-leap\nID_LIKE="suse opensuse"\nVERSION_ID="16.0"\n'

    def detect(self, os_release, *, container=0, release=''):
        with tempfile.TemporaryDirectory(prefix='install-native-distro ') as folder:
            release_file = Path(folder) / 'os-release'
            release_file.write_text(os_release)
            snippet = (
                'source "$INSTALLER"\n'
                f'CONTAINER_INSTALL={container}\n'
                'detect_distribution\n'
                'printf "FAMILY=%s\\n" "$FAMILY"\n'
                'printf "TOOLBOX_RELEASE=%s\\n" "$TOOLBOX_RELEASE"\n'
            )
            env = {'DARLING_OS_RELEASE': str(release_file)}
            if release:
                env['DARLING_LOL_TOOLBOX_RELEASE'] = release
            return run_sourced(snippet, **env)

    def test_container_mode_skips_host_version_gates(self):
        result = self.detect(self.UBUNTU_2404, container=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('26.04', result.stderr)
        self.assertNotIn('only launches the container', result.stdout)
        self.assertIn('FAMILY=debian', result.stdout)

    def test_native_mode_still_requires_new_ubuntu(self):
        result = self.detect(self.UBUNTU_2404)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Ubuntu 26.04', result.stderr)

    def test_container_mode_accepts_an_old_fedora_host(self):
        result = self.detect(self.FEDORA_40, container=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Fedora 44', result.stderr)
        self.assertIn('FAMILY=fedora', result.stdout)
        # An old host is bumped to the minimum release, keeping the banner and
        # the created container consistent.
        self.assertIn('TOOLBOX_RELEASE=44', result.stdout)

        result = self.detect(self.FEDORA_40)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Fedora 44 or newer', result.stderr)

    def test_toolbox_release_resolution_matches_the_container(self):
        result = self.detect(self.FEDORA_47, container=1)
        self.assertIn('TOOLBOX_RELEASE=47', result.stdout)

        result = self.detect(self.UBUNTU_2404, container=1)
        self.assertIn('TOOLBOX_RELEASE=44', result.stdout)

        result = self.detect(self.FEDORA_47, container=1, release='45')
        self.assertIn('TOOLBOX_RELEASE=45', result.stdout)

    def test_a_current_fedora_host_still_passes_natively(self):
        result = self.detect(self.FEDORA_44)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FAMILY=fedora', result.stdout)

    def test_an_unknown_host_distro_never_fails_in_container_mode(self):
        result = self.detect(self.OPENSUSE_LEAP, container=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FAMILY=other', result.stdout)

        result = self.detect(self.OPENSUSE_LEAP)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Supported distributions', result.stderr)

    def test_debian_13_trixie_is_supported_natively(self):
        for release in (self.DEBIAN_13, self.DEBIAN_13_CODENAME):
            with self.subTest(release=release.splitlines()[-1]):
                result = self.detect(release)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('FAMILY=debian', result.stdout)

    def test_debian_12_bookworm_is_still_rejected(self):
        for release in (self.DEBIAN_12, self.DEBIAN_12_CODENAME):
            with self.subTest(release=release.splitlines()[-1]):
                result = self.detect(release)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('Debian 13 (trixie)', result.stderr)

    def test_a_derivative_keeps_its_debian_family(self):
        result = self.detect(self.ZORIN_17, container=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FAMILY=debian', result.stdout)

        result = self.detect(self.ZORIN_17)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Derivative 'zorin' detected", result.stderr)
        self.assertIn('FAMILY=debian', result.stdout)


class ToolboxSupportTests(unittest.TestCase):
    """check_toolbox_support must not depend on the host distribution."""

    PLENTY_KIB = 200 * 1024 * 1024  # 200 GiB

    def run_support(self, *, toolbox=True, toolbox_stub=None, distrobox=False,
                    podman=True, podman_info='ok', free_kib=PLENTY_KIB, family='',
                    os_release=None, strict_err_trap=False):
        with tempfile.TemporaryDirectory(prefix='install-native-toolbox-support ') as folder:
            # Restrict PATH so the real toolbox/podman binaries cannot leak in.
            bindir = bin_sandbox(folder, 'bash', 'awk', 'dirname', 'basename')
            stubs = []
            if toolbox_stub is not None:
                stubs.append(toolbox_stub)
            elif toolbox:
                stubs.append(
                    'toolbox() { [[ ${1:-} == --version ]] && '
                    'printf "toolbox version 0.0.99.5\\n"; }'
                )
            if distrobox:
                stubs.append('distrobox() { :; }')
            if podman:
                if podman_info == 'ok':
                    stubs.append('podman() { printf "%s\\n" "/mock-toolbox-test/containers"; }')
                elif podman_info == 'fail':
                    stubs.append('podman() { return 1; }')
            stubs.append(
                'df() { printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n'
                'mock 1 1 %s 1%% /\\n" "$DF_FREE"; }'
            )
            lines = ['source "$INSTALLER"']
            if strict_err_trap:
                lines.append('set -Eeuo pipefail')
                lines.append('trap \'printf "ERR_TRAP\\n" >&2\' ERR')
            lines.extend(stubs)
            lines.extend([
                'info() { printf "info:%s\\n" "$*"; }',
                f'FAMILY={family}',
                f'DF_FREE={free_kib}',
                'check_toolbox_support',
                'printf "BACKEND=%s\\n" "${CONTAINER_BACKEND:-none}"',
            ])
            env = {'PATH': str(bindir)}
            if os_release is not None:
                release_file = Path(folder) / 'os-release'
                release_file.write_text(os_release)
                env['DARLING_OS_RELEASE'] = str(release_file)
            return run_sourced('\n'.join(lines), **env)

    def test_toolbox_and_podman_with_plenty_of_storage_pass_on_any_host(self):
        result = self.run_support()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_toolbox_fails_without_a_fedora_requirement(self):
        result = self.run_support(toolbox=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Toolbox is not installed', result.stderr)
        self.assertNotIn('Fedora hosts', result.stderr)

    def test_missing_podman_fails(self):
        result = self.run_support(podman=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Podman is not installed', result.stderr)

    def test_missing_packages_hint_the_host_package_manager(self):
        result = self.run_support(toolbox=False, family='debian')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Install it with 'sudo apt install podman-toolbox'", result.stderr)

        result = self.run_support(podman=False, family='fedora')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Install it with 'sudo dnf install toolbox podman'", result.stderr)

    def test_an_unknown_host_falls_back_to_a_generic_hint(self):
        result = self.run_support(podman=False, family='other')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('packages from your distribution', result.stderr)

    def test_little_space_on_the_podman_storage_partition_fails(self):
        result = self.run_support(free_kib=1024)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('GiB free', result.stderr)
        self.assertIn('/mock-toolbox-test/containers', result.stderr)

    def test_a_podman_info_failure_falls_back_to_the_default_storage(self):
        result = self.run_support(podman_info='fail')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_opensuse_microos_toolbox_without_distrobox_gives_zypper_hint(self):
        result = self.run_support(
            toolbox_stub='toolbox() { echo "toolbox: unrecognized option \'$1\'" >&2; return 1; }',
            os_release='ID=opensuse-tumbleweed\nID_LIKE="opensuse suse"\n',
            strict_err_trap=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn('ERR_TRAP', result.stderr)
        self.assertIn("'toolbox' is not Toolbx (containers/toolbox)", result.stderr)
        self.assertIn('sudo zypper install distrobox podman', result.stderr)

    def test_incompatible_toolbox_falls_back_to_distrobox(self):
        result = self.run_support(
            toolbox_stub='toolbox() { echo "toolbox: unrecognized option \'$1\'" >&2; return 1; }',
            distrobox=True,
            strict_err_trap=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('ERR_TRAP', result.stderr)
        self.assertIn('BACKEND=distrobox', result.stdout)
        self.assertIn('using Distrobox instead', result.stdout)

    def test_missing_toolbox_falls_back_to_distrobox(self):
        result = self.run_support(toolbox=False, distrobox=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('BACKEND=distrobox', result.stdout)

    def test_real_toolbx_is_preferred_over_distrobox(self):
        result = self.run_support(toolbox=True, distrobox=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('BACKEND=toolbox', result.stdout)

    def test_containers_toolbox_version_variants_pass(self):
        for version in ('toolbox version 0.0.99.3', 'toolbox version 0.3'):
            with self.subTest(version=version):
                result = self.run_support(
                    toolbox_stub=f'toolbox() {{ [[ ${{1:-}} == --version ]] && printf "{version}\\n"; }}',
                    strict_err_trap=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('BACKEND=toolbox', result.stdout)
                self.assertNotIn('ERR_TRAP', result.stderr)


class PreflightTests(unittest.TestCase):
    """preflight relaxes host-only requirements in container mode."""

    def run_preflight(self, *, container=0):
        with tempfile.TemporaryDirectory(prefix='install-native-preflight ') as folder:
            # Restrict PATH: sudo, git, uname and df must not resolve, so their
            # behaviour has to come from the stubs (git is stubbed in both
            # modes; sudo absence is exactly what the test exercises).
            bindir = bin_sandbox(folder, 'bash', 'awk', 'dirname', 'basename')
            stubs = (
                'uname() { case $1 in -r) printf "6.6.0-generic" ;; *) printf "x86_64" ;; esac; }\n'
                'df() { printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n'
                'mock 1 1 62914560 1%% /\\n"; }\n'
                'git() { :; }\n'
            )
            snippet = (
                'source "$INSTALLER"\n'
                f'{stubs}\n'
                f'CONTAINER_INSTALL={container}\n'
                'preflight\n'
            )
            return run_sourced(snippet, PATH=str(bindir))

    def test_container_mode_does_not_require_sudo_on_the_host(self):
        result = self.run_preflight(container=1)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_native_mode_still_requires_sudo(self):
        result = self.run_preflight(container=0)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('sudo is required', result.stderr)


class SudoKeepAliveTests(unittest.TestCase):
    """keep_sudo_alive accepts passwordless sudo without `sudo -v`."""

    def run_keep_alive(self, sudo_body):
        snippet = f'''
source "$INSTALLER"
sudo() {{ {sudo_body} }}
fail() {{ printf 'fail:%s\\n' "$1"; exit 1; }}
keep_sudo_alive
printf 'pid:%s\\n' "${{SUDO_PID:-none}}"
[ -n "$SUDO_PID" ] && kill "$SUDO_PID" 2>/dev/null
exit 0
'''
        return run_sourced(snippet)

    def test_passwordless_runas_root_skips_validate(self):
        # distrobox: `sudo -n true` works, but `sudo -v` wants a password
        # because only the root runas rule is NOPASSWD.
        result = self.run_keep_alive(
            'if [ "$1" = -v ]; then echo "sudo: A terminal is required" >&2; return 1; fi; return 0;')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn('fail:', result.stdout)

    def test_cached_credential_still_starts_refresh_loop(self):
        # A ticket cached before the script started passes `sudo -n true`
        # but expires during a long build (#446); keep refreshing it.
        result = self.run_keep_alive(
            'if [ "$1" = -v ]; then echo "unexpected -v" >&2; return 1; fi; return 0;')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertRegex(result.stdout, r'pid:\d+')
        self.assertNotIn('unexpected -v', result.stderr)

    def test_password_sudo_still_validates(self):
        result = self.run_keep_alive(
            'if [ "$1" = -n ]; then return 1; fi; if [ "$1" = -v ]; then return 1; fi; return 0;')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('fail:sudo authentication failed.', result.stdout)


class DiskSpaceTests(unittest.TestCase):
    """Existing Darling data counts toward the required install footprint."""

    GIB_KIB = 1024 * 1024

    def run_preflight(self, *, free_kib, prefix_kib=0, other_device=False, **extra_env):
        with tempfile.TemporaryDirectory(prefix='install-native-disk ') as folder:
            home = Path(folder, 'home')
            (home / '.darling').mkdir(parents=True)
            repo = Path(folder, 'repo')
            for rel_path in ('scripts/preflight.py', 'scripts/configure.py',
                             'scripts/build.sh', 'scripts/install-runtime.sh',
                             'requirements.txt'):
                (repo / rel_path).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel_path).touch()
            # Only a prefix that is meant to live elsewhere gets a distinct
            # device from df; the marker never matches a real path otherwise.
            other_marker = str(home / '.darling') if other_device else '/no-such-device-marker'
            snippet = '\n'.join([
                'source "$INSTALLER"',
                'sudo() { :; }',
                'git() { :; }',
                # Every path reports the same filesystem unless the prefix is
                # meant to live on another one.
                f'df() {{ case "$*" in *"{other_marker}"*) dev=other ;; *) dev=mock ;; esac',
                '  printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n'
                '  %s 1 1 %s 1%% /\\n" "$dev" "$DF_FREE"; }',
                # Only the guest prefix holds existing Darling data here.
                f'du() {{ case "$*" in *"{home}/.darling"*) printf "%s\\t/x\\n" "$DU_KIB" ;;'
                '  *) printf "0\\t/x\\n" ;; esac; }',
                f'TARGET_DIR="{repo}"',
                f'HOME="{home}"',
                f'DF_FREE={free_kib}',
                f'DU_KIB={prefix_kib}',
                'preflight',
            ])
            return run_sourced(snippet, **extra_env)

    def test_existing_darling_data_covers_the_shortfall(self):
        # 30 GiB free is not enough alone, but the 25 GiB guest prefix already
        # installed brings the available footprint past the 50 GiB minimum.
        result = self.run_preflight(free_kib=30 * self.GIB_KIB,
                                    prefix_kib=25 * self.GIB_KIB)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_free_space_alone_still_passes(self):
        result = self.run_preflight(free_kib=60 * self.GIB_KIB)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_data_cannot_replace_free_space_for_staging(self):
        result = self.run_preflight(free_kib=0, prefix_kib=55 * self.GIB_KIB)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('At least 5 GiB must be free', result.stderr)

    def test_reinstall_with_five_gib_free_and_enough_existing_data(self):
        result = self.run_preflight(free_kib=5 * self.GIB_KIB,
                                    prefix_kib=45 * self.GIB_KIB)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_shortfall_is_reported_when_existing_data_is_too_small(self):
        result = self.run_preflight(free_kib=30 * self.GIB_KIB,
                                    prefix_kib=1 * self.GIB_KIB)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('30.0 GiB free', result.stderr)
        self.assertIn('1.0 GiB already used by Darling-LoL', result.stderr)

    def test_sizes_keep_a_decimal_point_under_a_comma_locale(self):
        # es_ES and de_DE print 30,0 through awk's printf; the message is English.
        comma = next((name for name in subprocess.run(
            ['locale', '-a'], capture_output=True, text=True, check=False).stdout.split()
            if name.lower().replace('-', '') in ('es_es.utf8', 'de_de.utf8')), None)
        if comma is None:
            self.skipTest('no es_ES or de_DE locale installed')
        result = self.run_preflight(free_kib=30 * self.GIB_KIB,
                                    prefix_kib=1 * self.GIB_KIB,
                                    LC_ALL=comma, LANG=comma)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('30.0 GiB free', result.stderr)
        self.assertIn('1.0 GiB already used by Darling-LoL', result.stderr)

    def test_a_prefix_on_another_filesystem_does_not_count(self):
        result = self.run_preflight(free_kib=30 * self.GIB_KIB,
                                    prefix_kib=25 * self.GIB_KIB,
                                    other_device=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('30.0 GiB free', result.stderr)

    def test_the_prefix_comes_from_the_saved_configuration(self):
        with tempfile.TemporaryDirectory(prefix='install-native-prefix ') as folder:
            repo = Path(folder, 'repo')
            (repo / 'build').mkdir(parents=True)
            (repo / 'build/config.json').write_text('{\n  "prefix": "/custom/prefix"\n}\n')
            result = run_sourced(f'source "$INSTALLER"\nTARGET_DIR="{repo}"\ndarling_prefix_dir')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), '/custom/prefix')

    def test_a_unicode_escaped_prefix_resolves_to_the_existing_directory(self):
        with tempfile.TemporaryDirectory(prefix='install-native-unicode ') as folder:
            repo = Path(folder, 'repo')
            (repo / 'build').mkdir(parents=True)
            prefix = Path(folder, 'prefixé')
            prefix.mkdir()
            config = json.dumps({'prefix': str(prefix)})
            (repo / 'build/config.json').write_text(config)
            # configure.py writes non-ASCII paths as JSON escapes.
            self.assertIn('\\u00e9', config)
            result = run_sourced(
                'source "$INSTALLER"\n'
                f'TARGET_DIR="{repo}"\n'
                'prefix=$(darling_prefix_dir)\n'
                '[[ -d $prefix ]] && printf "%s\\n" "$prefix"\n'
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(prefix))

    def test_a_prefix_nested_in_the_build_tree_is_not_counted_twice(self):
        with tempfile.TemporaryDirectory(prefix='install-native-nested ') as folder:
            repo = Path(folder, 'repo')
            prefix = repo / 'build' / 'prefix'
            prefix.mkdir(parents=True)
            (repo / 'build/config.json').write_text(json.dumps({'prefix': str(prefix)}))
            snippet = '\n'.join([
                'source "$INSTALLER"',
                'df() { printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n"',
                '  "mock 1 1 1 1% /\\n"; }',
                'du() { case "${@: -1}" in',
                f'  "{repo}/build") printf "10\\t/x\\n" ;;',
                f'  "{prefix}") printf "7\\t/x\\n" ;;',
                '  *) printf "0\\t/x\\n" ;; esac; }',
                f'TARGET_DIR="{repo}"',
                f'HOME="{folder}/home"',
                'darling_footprint_kib',
            ])
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            # The build tree already includes the prefix, so its 7 KiB is not
            # added a second time.
            self.assertEqual(result.stdout.strip(), '10')

    def test_a_symlinked_prefix_counts_the_linked_directory_contents(self):
        with tempfile.TemporaryDirectory(prefix='install-native-symlink ') as folder:
            repo = Path(folder, 'repo')
            (repo / 'build').mkdir(parents=True)
            target = Path(folder, 'real-prefix')
            target.mkdir()
            (target / 'payload').write_bytes(b'x' * (8 * 1024 * 1024))
            link = Path(folder, 'prefix-link')
            link.symlink_to(target, target_is_directory=True)
            (repo / 'build/config.json').write_text(json.dumps({'prefix': str(link)}))
            snippet = '\n'.join([
                'source "$INSTALLER"',
                'df() { case "$*" in *"/usr/local/libexec/darling"*)',
                '  printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n'
                '  other 1 1 1 1%% /\\n" ;;',
                '  *) printf "Filesystem 1024-blocks Used Available Capacity Mounted\\n'
                '  mock 1 1 1 1%% /\\n" ;; esac; }',
                f'TARGET_DIR="{repo}"',
                f'HOME="{folder}/home"',
                'darling_footprint_kib',
            ])
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            # The symlink itself is tiny; the linked prefix holds 8 MiB.
            self.assertGreaterEqual(int(result.stdout.strip()), 8 * 1024)


class ShowBannerTests(unittest.TestCase):
    def run_banner(self, *, container=0, backend='', family='debian', region='EUW', locale='pt_BR',
                   toolbox_release='', explicit=1, yes=0):
        release_line = f'\nTOOLBOX_RELEASE="{toolbox_release}"' if toolbox_release else ''
        snippet = (
            'source "$INSTALLER"\n'
            f'CONTAINER_INSTALL={container}\n'
            f'CONTAINER_BACKEND="{backend}"\n'
            f'FAMILY={family}\n'
            f'REGION={region}\n'
            f'LOCALE={locale}\n'
            f'LOCALE_EXPLICIT={explicit}\n'
            f'YES={yes}\n'
            'TOOLBOX_NAME="my-box"\n'
            f'{release_line}\n'
            'show_banner\n'
        )
        return run_sourced(snippet)

    def test_container_mode_shows_the_toolbox_fedora_release(self):
        result = self.run_banner(container=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Toolbox Distribution: Fedora 44', result.stdout)
        self.assertNotIn('Toolbox container', result.stdout)

        result = self.run_banner(container=1, toolbox_release='45')
        self.assertIn('Toolbox Distribution: Fedora 45', result.stdout)

        result = self.run_banner(container=1, backend='distrobox', toolbox_release='44')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Distrobox Distribution: Fedora 44', result.stdout)

    def test_native_mode_shows_only_the_family(self):
        result = self.run_banner(container=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Distribution: debian', result.stdout)
        self.assertNotIn('Toolbox Distribution', result.stdout)

    def test_locale_derived_region_has_no_source_suffix(self):
        result = self.run_banner(container=0, region='', locale='pt_BR')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Riot Client region: BR', result.stdout)
        self.assertNotIn('(from the system locale)', result.stdout)


    def test_an_unattended_banner_shows_the_defaults(self):
        result = self.run_banner(region='', locale='en_GB', explicit=0, yes=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Riot Client region: EUW (default)', result.stdout)
        self.assertIn('Riot Client locale: en_GB (default)', result.stdout)


class ArchUpgradeTests(unittest.TestCase):
    PROMPT_SNIPPET = (
        'source "$INSTALLER"\n'
        'CONTAINER_INSTALL={container}\n'
        'FAMILY=arch\n'
        'confirm_arch_upgrade\n'
        'printf "DONE\\n"\n'
    )

    def test_container_mode_skips_the_upgrade_warning(self):
        result = run_sourced(self.PROMPT_SNIPPET.format(container=1))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DONE', result.stdout)
        self.assertNotIn('full system upgrade', result.stdout)

    def test_native_mode_still_asks_on_arch(self):
        result = run_sourced(self.PROMPT_SNIPPET.format(container=0))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('pacman -Syu', result.stderr)
        self.assertIn('Installation cancelled', result.stderr)

    def test_omarchy_skips_the_upgrade_warning(self):
        snippet = self.PROMPT_SNIPPET.format(container=0).replace(
            'FAMILY=arch\n', 'FAMILY=arch\nIS_OMARCHY=1\n')
        result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('DONE', result.stdout)
        self.assertNotIn('full system upgrade', result.stdout)


class OmarchyTests(unittest.TestCase):
    """Omarchy's pacman hook refuses 'pacman -Syu' (issue #289)."""

    def detect(self, os_release):
        with tempfile.TemporaryDirectory(prefix='install-native-omarchy ') as folder:
            release_file = Path(folder) / 'os-release'
            release_file.write_text(os_release)
            snippet = (
                'source "$INSTALLER"\n'
                'CONTAINER_INSTALL=0\n'
                'detect_distribution\n'
                'printf "FAMILY=%s IS_OMARCHY=%s\\n" "$FAMILY" "$IS_OMARCHY"\n'
            )
            # Expose only what sourcing the installer needs, wherever it lives.
            base_path = bin_sandbox(folder, 'bash', 'dirname', 'basename')
            return run_sourced(snippet, DARLING_OS_RELEASE=str(release_file),
                               PATH=str(base_path))

    def test_detects_omarchy_from_os_release(self):
        for release in ('ID=omarchy\nID_LIKE=arch\n', 'ID=arch\nID_LIKE=omarchy\n'):
            result = self.detect(release)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('FAMILY=arch IS_OMARCHY=1', result.stdout)

    def test_detects_artix_as_arch(self):
        # Artix's os-release has ID=artix and no ID_LIKE (issue #375).
        result = self.detect('NAME="Artix Linux"\nID=artix\nBUILD_ID=rolling\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FAMILY=arch IS_OMARCHY=0', result.stdout)

    def test_plain_arch_is_not_omarchy(self):
        result = self.detect('ID=arch\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('FAMILY=arch IS_OMARCHY=0', result.stdout)

    def install(self, *, omarchy_command):
        with tempfile.TemporaryDirectory(prefix='install-native-omarchy ') as folder:
            # bin_sandbox() owns folder/bin; keep the stubs apart from it.
            bin_dir = Path(folder) / 'stubs'
            bin_dir.mkdir()
            calls = Path(folder) / 'calls'
            names = ['sudo', 'git'] + (['omarchy'] if omarchy_command else [])
            for name in names:
                stub = bin_dir / name
                stub.write_text(f'#!/bin/sh\nprintf "%s %s\\n" {name} "$*" >>"{calls}"\n')
                stub.chmod(0o755)
            snippet = (
                'source "$INSTALLER"\n'
                'FAMILY=arch\nIS_OMARCHY=1\nYES=1\nPACKAGES=(cmake clang)\n'
                'install_packages\n'
            )
            base_path = bin_sandbox(folder, 'bash', 'dirname', 'basename')
            result = run_sourced(snippet, PATH=f'{bin_dir}:{base_path}')
            self.assertEqual(result.returncode, 0, result.stderr)
            return calls.read_text()

    def test_uses_omarchy_pkg_add(self):
        calls = self.install(omarchy_command=True)
        self.assertIn('omarchy pkg add cmake clang', calls)
        self.assertNotIn('pacman', calls)
        self.assertIn('git lfs install --skip-repo', calls)

    def test_falls_back_to_pacman_without_full_upgrade(self):
        calls = self.install(omarchy_command=False)
        self.assertIn('sudo pacman -S --needed --noconfirm -- cmake clang', calls)
        self.assertNotIn('-Syu', calls)


class FedoraFfmpegPackageTests(unittest.TestCase):
    """Issue #399: RPM Fusion's ffmpeg-libs conflicts with the *-free-devel packages."""
    FREE_DEVEL = ('libavcodec-free-devel', 'libavformat-free-devel',
                  'libavutil-free-devel', 'libswresample-free-devel')

    def run_with_rpm(self, snippet, *, rpmfusion):
        with tempfile.TemporaryDirectory(prefix='install-native-ffmpeg ') as folder:
            bin_dir = Path(folder) / 'stubs'
            bin_dir.mkdir()
            calls = Path(folder) / 'calls'
            stubs = {
                'sudo': f'printf "sudo %s\\n" "$*" >>"{calls}"',
                'git': ':',
                # rpm -q ffmpeg-libs succeeds only with RPM Fusion's FFmpeg.
                'rpm': f'printf "rpm %s\\n" "$*" >>"{calls}"\n'
                       f'[ "$*" = "-q ffmpeg-libs" ] && exit {0 if rpmfusion else 1}\n'
                       'printf "9.0.2"',
                'dnf': f'printf "dnf %s\\n" "$*" >>"{calls}"\nprintf "9.0.2\\n"',
            }
            for name, body in stubs.items():
                stub = bin_dir / name
                stub.write_text(f'#!/bin/sh\n{body}\n')
                stub.chmod(0o755)
            base_path = bin_sandbox(folder, 'bash', 'dirname', 'basename', 'head')
            result = run_sourced('source "$INSTALLER"\nFAMILY=fedora\n' + snippet,
                                 PATH=f'{bin_dir}:{base_path}')
            self.assertEqual(result.returncode, 0, result.stderr)
            return calls.read_text() if calls.exists() else ''

    def install(self, *, rpmfusion):
        calls = self.run_with_rpm(
            f'PACKAGES=(cmake {" ".join(self.FREE_DEVEL)} git-lfs)\ninstall_packages\n',
            rpmfusion=rpmfusion)
        return next(line for line in calls.splitlines() if line.startswith('sudo dnf install'))

    def test_rpmfusion_ffmpeg_installs_ffmpeg_devel_instead_of_free_devel(self):
        line = self.install(rpmfusion=True)
        self.assertEqual(line, 'sudo dnf install -y cmake git-lfs ffmpeg-devel')

    def test_stock_fedora_keeps_the_free_devel_packages(self):
        line = self.install(rpmfusion=False)
        self.assertEqual(line, f'sudo dnf install -y cmake {" ".join(self.FREE_DEVEL)} git-lfs')

    def test_repo_check_queries_the_package_that_will_be_installed(self):
        calls = self.run_with_rpm('check_repo_ffmpeg\n', rpmfusion=True)
        self.assertIn('ffmpeg-devel', calls)
        self.assertNotIn('libavcodec-free-devel', calls)
        calls = self.run_with_rpm('check_repo_ffmpeg\n', rpmfusion=False)
        self.assertIn('libavcodec-free-devel', calls)


class DesktopEntryTests(unittest.TestCase):
    def create_entry(self, *, inside_toolbox=0, backend='', name='darling-lol', helper=True,
                     helper_fails=False, entry=None, window_entries=0):
        with tempfile.TemporaryDirectory(prefix='install-native-desktop-') as folder:
            repo = Path(folder) / 'repo'
            home = Path(folder) / 'home'
            home.mkdir()
            tools = repo / 'build/runtime/tools'
            tools.mkdir(parents=True)
            if helper:
                (tools / 'desktop-entry.py').write_text('')
            entry_file = home / '.local/share/applications/darling-launcher.desktop'
            if entry is not None:
                entry_file.parent.mkdir(parents=True)
                script = ('launch-shortcut.sh' if entry == 'current'
                          else 'desktop-run.sh')
                entry_file.write_text(
                    f'[Desktop Entry]\nExec="{repo}/scripts/{script}"\n')
            args_file = Path(folder) / 'args'
            # The stub helper records its arguments and, like the real one,
            # rewrites an existing entry to the current shortcut script.
            if helper_fails:
                fake_python = 'python3() { return 7; }'
            else:
                refresh = ''
                if entry is not None:
                    refresh = (
                        f'  printf "[Desktop Entry]\\nExec=\\"{repo}/scripts/launch-shortcut.sh\\"\\n"'
                        f' > "{entry_file}"\n'
                    )
                fake_python = (
                    'python3() {\n'
                    f'  printf "%s\\n" "$@" > "{args_file}"\n'
                    f'{refresh}'
                    '}\n'
                )
            snippet = f'''
source "$INSTALLER"
TARGET_DIR="{repo}"
TOOLBOX_NAME="{name}"
INSIDE_TOOLBOX={inside_toolbox}
CONTAINER_BACKEND="{backend}"
WINDOW_ENTRIES={window_entries}
HOME="{home}"
{fake_python}
create_desktop_entry
'''
            result = run_sourced(snippet)
            arguments = args_file.read_text().splitlines() if args_file.exists() else []
            # The disposable tree dies with this helper; hand back content.
            entry_text = entry_file.read_text() if entry_file.exists() else ''
            return result, arguments, entry_text

    def test_native_install_calls_helper_without_toolbox(self):
        result, arguments, _ = self.create_entry()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(arguments), 1)
        self.assertTrue(arguments[0].endswith('build/runtime/tools/desktop-entry.py'))

    def test_toolbox_install_passes_the_container_name(self):
        result, arguments, _ = self.create_entry(inside_toolbox=1, name='my-box')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(arguments), 3)
        self.assertEqual(arguments[1:], ['--toolbox', 'my-box'])
        self.assertTrue(arguments[0].endswith('build/runtime/tools/desktop-entry.py'))

    def test_distrobox_install_passes_the_container_name(self):
        result, arguments, _ = self.create_entry(inside_toolbox=1, backend='distrobox', name='my-box')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(arguments[1:], ['--distrobox', 'my-box'])

    def test_window_entries_are_not_requested_by_default(self):
        result, arguments, _ = self.create_entry()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('--window-entries', arguments)

    def test_native_install_forwards_window_entries(self):
        result, arguments, _ = self.create_entry(window_entries=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(arguments[1:], ['--window-entries'])

    def test_window_entries_create_the_game_window_entry(self):
        # install-native delegates the hidden entries to the rendered helper;
        # the game window (WM_CLASS LeagueofLegends) must get one too.
        with tempfile.TemporaryDirectory(prefix='install-native-window-entries-') as folder:
            repo = Path(folder) / 'repo'
            home = Path(folder) / 'home'
            home.mkdir()
            tools = repo / 'build/runtime/tools'
            tools.mkdir(parents=True)
            helper = (ROOT / 'tools/desktop-entry.py').read_text()
            (tools / 'desktop-entry.py').write_text(
                helper.replace('@PROJECT_ROOT@', str(repo))
                      .replace('@HOST_HOME@', str(home)))
            for icon in ('darling-lol.svg', 'darling-lol.png'):
                shutil.copy2(ROOT / icon, repo / icon)
            snippet = f'''
source "$INSTALLER"
TARGET_DIR="{repo}"
TOOLBOX_NAME="darling-lol"
INSIDE_TOOLBOX=0
WINDOW_ENTRIES=1
create_desktop_entry
'''
            result = run_sourced(snippet, HOME=str(home),
                                 XDG_CONFIG_HOME=str(home / '.config'))
            self.assertEqual(result.returncode, 0, result.stderr)
            applications = home / '.local/share/applications'
            for name in ('darling-league-client.desktop', 'darling-league-game.desktop',
                         'darling-riot-client.desktop'):
                self.assertTrue((applications / name).is_file(), name)
            game = (applications / 'darling-league-game.desktop').read_text()
            self.assertIn('StartupWMClass=LeagueofLegends', game)
            self.assertIn('Icon=darling-launcher', game)

    def test_toolbox_install_forwards_container_and_window_entries(self):
        result, arguments, _ = self.create_entry(inside_toolbox=1, name='my-box', window_entries=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(arguments[1:], ['--toolbox', 'my-box', '--window-entries'])

    def test_an_outdated_shortcut_is_flagged_and_refreshed(self):
        result, _, entry_text = self.create_entry(entry='old')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Updating the Darling Launcher shortcut', result.stdout)
        self.assertNotIn('still outdated', result.stderr)
        self.assertIn('scripts/launch-shortcut.sh', entry_text)

    def test_a_current_shortcut_is_not_flagged(self):
        result, _, entry_text = self.create_entry(entry='current')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('Updating the Darling Launcher shortcut', result.stdout)
        self.assertNotIn('still outdated', result.stderr)
        self.assertIn('scripts/launch-shortcut.sh', entry_text)

    def test_a_failed_helper_leaves_the_outdated_shortcut_with_a_warning(self):
        result, _, entry_text = self.create_entry(entry='old', helper_fails=True)
        self.assertEqual(result.returncode, 0)
        self.assertIn('Updating the Darling Launcher shortcut', result.stdout)
        self.assertIn('Could not create the desktop entry', result.stderr)
        self.assertIn('scripts/desktop-run.sh', entry_text)

    def offer_home(self, *, ready=False):
        """A disposable HOME, optionally holding a current launcher entry."""
        tmp = tempfile.TemporaryDirectory(prefix='install-native-offer-')
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        if ready:
            entry = home / '.local/share/applications/darling-launcher.desktop'
            entry.parent.mkdir(parents=True)
            entry.write_text('[Desktop Entry]\nExec="/repo/scripts/launch-shortcut.sh"\n')
        return home

    def offer_snippet(self, home, body='YES=0\noffer_desktop_entry'):
        return (
            'source "$INSTALLER"\n'
            'create_desktop_entry() { printf "CALLED\\n"; }\n'
            f'HOME="{home}"\n'
            f'{body}\n'
        )

    def test_enabled_environment_calls_helper(self):
        result = run_sourced(
            self.offer_snippet(self.offer_home(ready=True)),
            DARLING_LOL_DESKTOP_ENTRY='1',
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('CALLED', result.stdout)

    def test_disabled_environment_skips_helper_and_counts_as_declined(self):
        result = run_sourced(
            self.offer_snippet(self.offer_home()),
            DARLING_LOL_DESKTOP_ENTRY='0',
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('CALLED', result.stdout)

    def test_assume_yes_and_non_interactive_runs_decline_the_offer(self):
        result = run_sourced(self.offer_snippet(self.offer_home(), body='YES=1\noffer_desktop_entry'))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('CALLED', result.stdout)

        result = run_sourced(self.offer_snippet(self.offer_home()))
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn('CALLED', result.stdout)

    def test_affirmative_and_negative_prompt_answers(self):
        code, output = run_sourced_pty(
            self.offer_snippet(self.offer_home(ready=True)), b'YES\n')
        self.assertEqual(code, 0, output)
        self.assertIn('Create a desktop entry', output)
        self.assertIn('CALLED', output)

        code, output = run_sourced_pty(
            self.offer_snippet(self.offer_home()), b'n\n')
        self.assertEqual(code, 1, output)
        self.assertNotIn('CALLED', output)

    def test_an_empty_answer_defaults_to_yes(self):
        code, output = run_sourced_pty(
            self.offer_snippet(self.offer_home(ready=True)), b'\n')
        self.assertEqual(code, 0, output)
        self.assertIn('Create a desktop entry automatically? [Y/n]', output)
        self.assertIn('CALLED', output)

    def test_an_accepted_offer_without_a_ready_shortcut_counts_as_declined(self):
        # The stub create_desktop_entry prints but never installs the entry,
        # mirroring a failed helper: the summary keeps the manual blocks.
        code, output = run_sourced_pty(self.offer_snippet(self.offer_home()), b'\n')
        self.assertEqual(code, 1, output)
        self.assertIn('CALLED', output)

    def test_an_invalid_answer_asks_again(self):
        code, output = run_sourced_pty(
            self.offer_snippet(self.offer_home()), b'maybe\nn\n')
        self.assertEqual(code, 1, output)
        self.assertIn('Invalid answer. Enter y or n.', output)
        self.assertNotIn('CALLED', output)

    def test_missing_or_failing_helper_only_warns(self):
        result, arguments, _ = self.create_entry(helper=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(arguments, [])
        self.assertIn('Desktop entry helper not found', result.stderr)

        result, _, _ = self.create_entry(helper_fails=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Could not create the desktop entry', result.stderr)


class ToolboxInvocationTests(unittest.TestCase):
    def run_install_toolbox(self, *, yes=0, verbose=0, name='darling-lol', exists=False,
                            locale='pt_BR', family='', release='', toolbox_release='',
                            backend='', manager='distrobox', drm_vendors=()):
        with tempfile.TemporaryDirectory(prefix='install-native-toolbox ') as folder:
            log = Path(folder) / 'log'
            drm = Path(folder) / 'drm'
            drm.mkdir()
            for index, vendor in enumerate(drm_vendors):
                device = drm / f'card{index}' / 'device'
                device.mkdir(parents=True)
                (device / 'vendor').write_text(f'{vendor}\n')
            snippet = f'''
source "$INSTALLER"
run() {{ printf "run:%s\\n" "$*" >> "{log}"; }}
info() {{ :; }}
exec() {{ printf "exec:%s\\n" "$*" >> "{log}"; }}
podman() {{
  case "${{2:-}}" in
    exists) return "$PODMAN_RC" ;;
    inspect) printf "%s\\n" "$PODMAN_MANAGER" ;;
  esac
}}
USE_TOOLBOX=1
INSIDE_TOOLBOX=0
CONTAINER_BACKEND="{backend}"
YES={yes}
VERBOSE={verbose}
REGION=EUW
LOCALE="{locale}"
FAMILY="{family}"
TOOLBOX_RELEASE="{toolbox_release}"
TOOLBOX_NAME="{name}"
DRM_CLASS_DIR="{drm}"
install_toolbox
'''
            env = {'PODMAN_RC': '0' if exists else '1', 'PODMAN_MANAGER': manager}
            if release:
                env['DARLING_LOL_TOOLBOX_RELEASE'] = release
            result = run_sourced(snippet, **env)
            lines = log.read_text().splitlines() if log.exists() else []
            return result, lines

    def test_interactive_install_does_not_forward_yes(self):
        result, lines = self.run_install_toolbox(yes=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        command = next(line for line in lines if line.startswith('exec:'))
        self.assertIn('--no-confirm', command)
        self.assertIn('--region EUW', command)
        self.assertIn('--locale pt_BR', command)
        self.assertNotIn(' --yes ', f' {command} ')

    def test_yes_and_verbose_are_forwarded_when_requested(self):
        result, lines = self.run_install_toolbox(yes=1, verbose=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        command = next(line for line in lines if line.startswith('exec:'))
        self.assertIn(' --yes ', f' {command} ')
        self.assertIn(' --verbose ', f' {command} ')

    def test_container_is_created_only_when_missing(self):
        result, lines = self.run_install_toolbox(exists=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any('toolbox create' in line for line in lines), lines)

        result, lines = self.run_install_toolbox(exists=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any('toolbox create' in line for line in lines), lines)

    def test_custom_container_name_reaches_create_and_run(self):
        result, lines = self.run_install_toolbox(name='my-box')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(line for line in lines if 'toolbox create' in line)
        command = next(line for line in lines if line.startswith('exec:'))
        self.assertIn('my-box', create)
        self.assertIn('--container my-box', command)
        self.assertIn('DARLING_LOL_TOOLBOX_NAME=my-box', command)

    def test_a_fedora_host_reuses_its_supported_release(self):
        result, lines = self.run_install_toolbox(family='fedora', toolbox_release='47')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(line for line in lines if 'toolbox create' in line)
        self.assertIn('--distro fedora', create)
        self.assertIn('--release 47', create)

    def test_non_fedora_hosts_pin_the_minimum_fedora_release(self):
        result, lines = self.run_install_toolbox(family='debian')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(line for line in lines if 'toolbox create' in line)
        self.assertIn('--distro fedora', create)
        self.assertIn('--release 44', create)

        result, lines = self.run_install_toolbox(family='other')
        create = next(line for line in lines if 'toolbox create' in line)
        self.assertIn('--release 44', create)

    def test_release_override_is_forwarded_on_any_host(self):
        result, lines = self.run_install_toolbox(family='debian', release='45')
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(line for line in lines if 'toolbox create' in line)
        self.assertIn('--release 45', create)

        result, lines = self.run_install_toolbox(family='fedora', release='45')
        create = next(line for line in lines if 'toolbox create' in line)
        self.assertIn('--release 45', create)

    def test_distrobox_create_and_enter_commands(self):
        result, lines = self.run_install_toolbox(
            backend='distrobox', name='my-box', release='45', exists=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        create = next(line for line in lines if 'distrobox create' in line)
        command = next(line for line in lines if line.startswith('exec:'))
        self.assertIn(
            'env DBX_CONTAINER_MANAGER=podman distrobox create --yes --name my-box --image registry.fedoraproject.org/fedora-toolbox:45',
            create,
        )
        self.assertIn('exec:env DBX_CONTAINER_MANAGER=podman distrobox enter --no-tty --name my-box -- ', command)
        self.assertIn('DARLING_LOL_TOOLBOX_BACKEND=distrobox', command)
        self.assertIn('DARLING_LOL_TOOLBOX_NAME=my-box', command)

    def test_distrobox_create_shares_the_nvidia_driver_on_nvidia_hosts(self):
        # Without --nvidia the container has no NVIDIA OpenGL/EGL userspace and the
        # Riot Client aborts with CGL error 10017 on its first window.
        for vendors in (('0x10de',), ('0x8086', '0x10de')):
            result, lines = self.run_install_toolbox(backend='distrobox', drm_vendors=vendors)
            self.assertEqual(result.returncode, 0, result.stderr)
            create = next(line for line in lines if 'distrobox create' in line)
            self.assertIn('distrobox create --yes --nvidia --name darling-lol', create, vendors)
        for vendors in ((), ('0x1002',), ('0x8086',)):
            result, lines = self.run_install_toolbox(backend='distrobox', drm_vendors=vendors)
            create = next(line for line in lines if 'distrobox create' in line)
            self.assertNotIn('--nvidia', create, vendors)

    def test_distrobox_refuses_preexisting_non_distrobox_container(self):
        result, lines = self.run_install_toolbox(
            backend='distrobox', name='darling-lol', exists=True, manager='')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('was not created by Distrobox', result.stderr)
        self.assertIn('podman rm -f darling-lol', result.stderr)
        self.assertEqual(lines, [])

    def test_distrobox_reuses_existing_distrobox_container(self):
        result, lines = self.run_install_toolbox(
            backend='distrobox', name='my-box', exists=True, manager='distrobox')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any('distrobox create' in line for line in lines), lines)
        self.assertTrue(
            any('exec:env DBX_CONTAINER_MANAGER=podman distrobox enter --no-tty --name my-box -- ' in line
                for line in lines),
            lines,
        )

    def test_distrobox_enter_omits_no_tty_when_interactive(self):
        with tempfile.TemporaryDirectory(prefix='install-native-dbx-pty ') as folder:
            log = Path(folder) / 'log'
            snippet = f'''
source "$INSTALLER"
run() {{ :; }}
info() {{ :; }}
exec() {{ printf "exec:%s\\n" "$*" >> "{log}"; }}
podman() {{ return 1; }}
USE_TOOLBOX=1
INSIDE_TOOLBOX=0
CONTAINER_BACKEND="distrobox"
REGION=EUW
LOCALE="pt_BR"
TOOLBOX_NAME="my-box"
install_toolbox
'''
            code, output = run_sourced_pty(snippet, b'')
            self.assertEqual(code, 0, output)
            command = log.read_text().strip()
            self.assertTrue(
                command.startswith('exec:env DBX_CONTAINER_MANAGER=podman distrobox enter --name my-box -- '),
                command,
            )
            self.assertNotIn('--no-tty', command)


class RiotInstallerOfferTests(unittest.TestCase):
    def run_offer(self, reply, *, region='BR', yes=0, installer=True, installer_rc=0):
        with tempfile.TemporaryDirectory(prefix='install-native-riot ') as folder:
            target = Path(folder) / 'repo'
            (target / 'scripts').mkdir(parents=True)
            if installer:
                helper = target / 'scripts' / 'installer.sh'
                helper.write_text(
                    '#!/bin/sh\n'
                    'printf "RIOT %s %s\\n" "$1" "${RCLOL_LOCALE:-unset}" > riot.log\n'
                    f'exit {installer_rc}\n'
                )
                helper.chmod(0o755)
            snippet = (
                'source "$INSTALLER"\n'
                f'TARGET_DIR="{target}"\n'
                f'REGION={region}\n'
                'LOCALE=pt_BR\n'
                f'YES={yes}\n'
                'offer_riot_client_installer\n'
                'printf "OFFER_RC=%s\\n" "$?"\n'
            )
            code, output = run_sourced_pty(snippet, reply)
            log = ''
            log_file = target / 'riot.log'
            if log_file.exists():
                log = log_file.read_text()
            return code, output, log

    def test_accepting_launches_the_installer_with_the_region_and_locale(self):
        code, output, log = self.run_offer(b'y\n')
        self.assertEqual(code, 0)
        self.assertIn('▶ Launch the Riot Client installer now? [y/N]', output)
        self.assertNotIn('(br)', output)
        self.assertIn('OFFER_RC=0', output)
        self.assertEqual(log.strip(), 'RIOT br pt_BR')

    def test_an_empty_answer_takes_the_default_no(self):
        code, output, log = self.run_offer(b'\n')
        self.assertIn('Launch the Riot Client installer now? [y/N]', output)
        self.assertIn('OFFER_RC=1', output)
        self.assertEqual(log, '')

    def test_declining_skips_the_installer(self):
        code, output, log = self.run_offer(b'n\n')
        self.assertIn('Launch the Riot Client installer', output)
        self.assertIn('OFFER_RC=1', output)
        self.assertEqual(log, '')

    def test_the_installer_exit_code_propagates(self):
        code, output, log = self.run_offer(b'y\n', installer_rc=3)
        self.assertIn('OFFER_RC=3', output)
        self.assertEqual(log.strip(), 'RIOT br pt_BR')

    def test_yes_runs_skip_the_prompt(self):
        code, output, log = self.run_offer(b'', yes=1)
        self.assertNotIn('Launch the Riot Client installer', output)
        self.assertIn('OFFER_RC=1', output)
        self.assertEqual(log, '')

    def test_a_run_without_a_terminal_skips_the_prompt(self):
        with tempfile.TemporaryDirectory(prefix='install-native-riot ') as folder:
            target = Path(folder) / 'repo'
            (target / 'scripts').mkdir(parents=True)
            helper = target / 'scripts' / 'installer.sh'
            helper.write_text('#!/bin/sh\ntouch riot.log\n')
            helper.chmod(0o755)
            result = run_sourced(
                'source "$INSTALLER"\n'
                f'TARGET_DIR="{target}"\n'
                'REGION=BR\nYES=0\n'
                'offer_riot_client_installer\n'
                'printf "OFFER_RC=%s\\n" "$?"\n'
            )
            self.assertNotIn('Launch the Riot Client installer', result.stdout + result.stderr)
            self.assertIn('OFFER_RC=1', result.stdout)
            self.assertFalse((target / 'riot.log').exists())

    def test_a_missing_installer_script_is_not_offered(self):
        code, output, log = self.run_offer(b'\n', installer=False)
        self.assertNotIn('Launch the Riot Client installer', output)
        self.assertIn('OFFER_RC=1', output)
        self.assertEqual(log, '')

    def test_the_region_comes_from_the_selected_region(self):
        code, output, log = self.run_offer(b'y\n', region='EUW')
        self.assertIn('Launch the Riot Client installer now? [y/N]', output)
        self.assertNotIn('(euw)', output)
        self.assertIn('OFFER_RC=0', output)
        self.assertEqual(log.strip(), 'RIOT euw pt_BR')


class FinishTests(unittest.TestCase):
    def finish_snippet(self, *, riot_offer_rc, desktop_offer_rc=1, inside_toolbox=0, backend=''):
        with tempfile.TemporaryDirectory(prefix='install-native-finish-') as folder:
            target = Path(folder) / 'repo'
            log = Path(folder) / 'install.log'
            snippet = f'''
source "$INSTALLER"
git() {{
  case "$*" in
    *branch*) printf "main\\n" ;;
    *rev-parse*) printf "abc1234\\n" ;;
  esac
}}
offer_desktop_entry() {{ printf "DESKTOP_OFFER\\n"; return {desktop_offer_rc}; }}
offer_riot_client_installer() {{ printf "RIOT_OFFER\\n"; return {riot_offer_rc}; }}
TARGET_DIR="{target}"
LOG="{log}"
REGION=EUW
LOCALE=pt_BR
INSIDE_TOOLBOX={inside_toolbox}
CONTAINER_BACKEND="{backend}"
TOOLBOX_NAME="my-box"
SECONDS=0
finish
'''
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            return result

    def test_desktop_offer_precedes_launch_instructions(self):
        result = self.finish_snippet(riot_offer_rc=1)
        self.assertIn('Repository: ', result.stdout)
        self.assertIn('Branch: main', result.stdout)
        self.assertIn('Commit: abc1234', result.stdout)
        self.assertIn('Region/locale: EUW / pt_BR', result.stdout)
        self.assertIn('Log: ', result.stdout)
        self.assertIn('RCLOL_REGION=EUW RCLOL_LOCALE=pt_BR sh scripts/run.sh',
                      result.stdout)
        self.assertLess(result.stdout.index('DESKTOP_OFFER'),
                        result.stdout.index('To start the runtime'))

    def test_a_declined_shortcut_keeps_both_manual_blocks(self):
        result = self.finish_snippet(riot_offer_rc=1, desktop_offer_rc=1)
        self.assertIn('To start the runtime', result.stdout)
        self.assertIn('To install Riot Client later (EUW):', result.stdout)
        self.assertIn('./scripts/installer.sh euw', result.stdout)

    def test_a_launched_riot_installer_hides_only_the_later_hint(self):
        result = self.finish_snippet(riot_offer_rc=0, desktop_offer_rc=1)
        self.assertIn('To start the runtime', result.stdout)
        self.assertNotIn('To install Riot Client later', result.stdout)

    def test_a_ready_shortcut_hides_both_manual_blocks(self):
        result = self.finish_snippet(riot_offer_rc=1, desktop_offer_rc=0)
        self.assertNotIn('To start the runtime', result.stdout)
        self.assertNotIn('To install Riot Client later', result.stdout)

    def test_a_ready_shortcut_hides_the_manual_blocks_even_after_the_riot_offer(self):
        result = self.finish_snippet(riot_offer_rc=0, desktop_offer_rc=0)
        self.assertLess(result.stdout.index('DESKTOP_OFFER'),
                        result.stdout.index('RIOT_OFFER'))
        self.assertNotIn('To start the runtime', result.stdout)
        self.assertNotIn('To install Riot Client later', result.stdout)

    def test_riot_offer_sits_after_the_desktop_entry_and_hides_the_later_hint(self):
        result = self.finish_snippet(riot_offer_rc=0, desktop_offer_rc=1)
        self.assertLess(result.stdout.index('DESKTOP_OFFER'),
                        result.stdout.index('RIOT_OFFER'))
        self.assertLess(result.stdout.index('RIOT_OFFER'),
                        result.stdout.index('To start the runtime'))
        self.assertNotIn('To install Riot Client later', result.stdout)

    def test_the_safety_notice_precedes_the_riot_offer(self):
        with tempfile.TemporaryDirectory(prefix='install-native-finish-') as folder:
            snippet = f'''
source "$INSTALLER"
exec 2>&1
git() {{ :; }}
offer_desktop_entry() {{ return 1; }}
offer_riot_client_installer() {{ printf "RIOT_OFFER\\n"; return 0; }}
TARGET_DIR="{folder}"
LOG="{folder}/install.log"
REGION=EUW
LOCALE=pt_BR
SECONDS=0
finish
'''
            result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stdout.count('safety notice'), 1, result.stdout)
        self.assertLess(result.stdout.index('safety notice'),
                        result.stdout.index('RIOT_OFFER'))

    def test_the_summary_does_not_promise_a_locale_change_on_existing_installs(self):
        result = self.finish_snippet(riot_offer_rc=1)
        self.assertIn('Region/locale: EUW / pt_BR (used for new installs and the first launch)',
                      result.stdout)

    def test_a_skipped_riot_offer_keeps_the_manual_hint(self):
        result = self.finish_snippet(riot_offer_rc=1)
        self.assertIn('RIOT_OFFER', result.stdout)
        self.assertIn('To install Riot Client later (EUW):', result.stdout)
        self.assertIn('./scripts/installer.sh euw', result.stdout)

    def test_the_finish_mentions_the_shortcut_manager(self):
        # With a ready shortcut the manual blocks are hidden, so the mention
        # also carries the separating blank line.
        ready = self.finish_snippet(riot_offer_rc=1, desktop_offer_rc=0)
        self.assertIn('To manage the shortcuts and icons later:', ready.stdout)
        self.assertIn('./scripts/create-shortcuts.sh', ready.stdout)
        declined = self.finish_snippet(riot_offer_rc=1, desktop_offer_rc=1)
        self.assertIn('To manage the shortcuts and icons later:', declined.stdout)
        self.assertIn('./scripts/create-shortcuts.sh', declined.stdout)
        self.assertLess(declined.stdout.index('./scripts/installer.sh euw'),
                        declined.stdout.index('./scripts/create-shortcuts.sh'))

    def test_distrobox_finish_suggests_distrobox_enter(self):
        result = self.finish_snippet(riot_offer_rc=1, desktop_offer_rc=1,
                                     inside_toolbox=1, backend='distrobox')
        self.assertIn('  distrobox enter my-box\n', result.stdout)
        self.assertNotIn('toolbox enter', result.stdout)


class ConfigureProjectTests(unittest.TestCase):
    def test_configure_project_passes_the_selected_region_and_locale(self):
        with tempfile.TemporaryDirectory(prefix='install-native-configure ') as folder:
            target = Path(folder) / 'repo'
            target.mkdir()
            args_file = Path(folder) / 'args'
            snippet = f'''
source "$INSTALLER"
TARGET_DIR="{target}"
REGION=BR
LOCALE=pt_BR
python3() {{ printf "%s\\n" "$@" > "{args_file}"; }}
configure_project
'''
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            arguments = args_file.read_text().splitlines()
            self.assertEqual(arguments[0], 'scripts/configure.py')
            self.assertEqual(arguments[1], '--guest-user')
            self.assertIn('--region', arguments)
            self.assertEqual(arguments[arguments.index('--region') + 1], 'BR')
            self.assertIn('--locale', arguments)
            self.assertEqual(arguments[arguments.index('--locale') + 1], 'pt_BR')


class InstallMarkerTests(unittest.TestCase):
    """Install-mode markers are written only after every install step succeeded."""

    def run_main(self, target, *, toolbox_env=None, preexisting=None, inside_toolbox=0,
                 confirm_rc=0, preflight_rc=0, compile_rc=0):
        """Run main() in a sourced shell with every install step stubbed out.

        compile_project reports compile_rc through the run stub so a build
        failure aborts main() the way the real run() would. inside_toolbox
        emulates a manual run inside a container when the env vars do not.
        """
        build = Path(target) / 'build'
        build.mkdir(parents=True, exist_ok=True)
        if preexisting is not None:
            (build / 'toolbox-container').write_text(preexisting + '\n')
        snippet = f'''
source "$INSTALLER"
TARGET_DIR="{target}"
INSIDE_TOOLBOX={inside_toolbox}
parse_args() {{ :; }}
detect_distribution() {{ :; }}
check_toolbox_support() {{ :; }}
preflight() {{ return {preflight_rc}; }}
resolve_locale() {{ :; }}
confirm_install() {{ return {confirm_rc}; }}
select_locale() {{ :; }}
resolve_region() {{ :; }}
confirm_arch_upgrade() {{ :; }}
init_log() {{ :; }}
keep_sudo_alive() {{ :; }}
check_repo_ffmpeg() {{ :; }}
install_packages() {{ :; }}
install_packages_tee() {{ :; }}
ensure_no_active_session() {{ :; }}
verify_ffmpeg() {{ :; }}
prepare_python_env() {{ :; }}
configure_project() {{ :; }}
compile_project() {{ return {compile_rc}; }}
install_system_components() {{ :; }}
install_user_runtime() {{ :; }}
finish() {{ :; }}
run() {{ shift; "$@"; }}
info() {{ :; }}
python3() {{ :; }}
main
'''
        env = installer_env()
        env.pop('DARLING_LOL_TOOLBOX', None)
        env.pop('DARLING_LOL_TOOLBOX_NAME', None)
        env.pop('DARLING_LOL_TOOLBOX_BACKEND', None)
        env.update(toolbox_env or {})
        return subprocess.run(
            ['bash', '-c', snippet],
            capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL,
            env=env,
        )

    def test_install_toolbox_does_not_write_marker_before_exec(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            marker = Path(folder) / 'build' / 'toolbox-container'
            marker.parent.mkdir(parents=True)
            marker.write_text('old\n')
            snippet = f'''
source "$INSTALLER"
TARGET_DIR="{folder}"
run() {{ printf "run:%s\\n" "$*" >> "{folder}/log"; }}
info() {{ :; }}
exec() {{ printf "exec:%s\\n" "$*" >> "{folder}/log"; }}
podman() {{ return 1; }}
USE_TOOLBOX=1
INSIDE_TOOLBOX=0
REGION=EUW
LOCALE=pt_BR
TOOLBOX_NAME=my-box
install_toolbox
'''
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            log = (Path(folder) / 'log').read_text()
            self.assertIn('exec:toolbox run --container my-box', log)
            self.assertIn('env DARLING_LOL_TOOLBOX=1', log)
            self.assertEqual(marker.read_text(), 'old\n')

    def test_inner_run_success_writes_marker(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            (Path(folder) / 'build').mkdir(parents=True)
            (Path(folder) / 'build' / 'toolbox-backend').write_text('distrobox\n')
            result = self.run_main(folder, toolbox_env={
                'DARLING_LOL_TOOLBOX': '1', 'DARLING_LOL_TOOLBOX_NAME': 'newname'},
                inside_toolbox=1)
            self.assertEqual(result.returncode, 0, result.stderr)
            marker = Path(folder) / 'build' / 'toolbox-container'
            self.assertEqual(marker.read_text(), 'newname\n')
            self.assertFalse((Path(folder) / 'build' / 'toolbox-backend').exists())
            self.assertFalse((Path(folder) / 'build' / 'native-install').exists())

    def test_inner_distrobox_run_writes_backend_marker(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            result = self.run_main(folder, toolbox_env={
                'DARLING_LOL_TOOLBOX': '1',
                'DARLING_LOL_TOOLBOX_NAME': 'my-dbx',
                'DARLING_LOL_TOOLBOX_BACKEND': 'distrobox'},
                inside_toolbox=1)
            self.assertEqual(result.returncode, 0, result.stderr)
            build = Path(folder) / 'build'
            self.assertEqual((build / 'toolbox-container').read_text(), 'my-dbx\n')
            self.assertEqual((build / 'toolbox-backend').read_text(), 'distrobox\n')
            self.assertFalse((build / 'native-install').exists())

    def test_distrobox_detection_wins_over_darling_lol_toolbox_without_backend(self):
        with tempfile.TemporaryDirectory(prefix='install-native-dbx-detect ') as folder:
            # distrobox-init creates /run/.toolboxenv too; CONTAINER_ID decides.
            toolboxenv = Path(folder) / 'toolboxenv'
            toolboxenv.write_text('')
            containerenv = Path(folder) / 'containerenv'
            containerenv.write_text('name="my-dbx"\n')
            result = run_sourced(
                'source "$INSTALLER"\n'
                'printf "%s|%s|%s\\n" "$INSIDE_TOOLBOX" "$CONTAINER_BACKEND" "$TOOLBOX_NAME"',
                DARLING_TOOLBOX_ENV=str(toolboxenv),
                DARLING_CONTAINER_ENV=str(containerenv),
                DARLING_LOL_TOOLBOX='1',
                CONTAINER_ID='my-dbx',
                DARLING_LOL_TOOLBOX_NAME='',
                DARLING_LOL_TOOLBOX_BACKEND='',
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), '1|distrobox|my-dbx')

    def test_inside_toolbx_without_container_id_stays_toolbox(self):
        with tempfile.TemporaryDirectory(prefix='install-native-tbx-detect ') as folder:
            toolboxenv = Path(folder) / 'toolboxenv'
            toolboxenv.write_text('')
            containerenv = Path(folder) / 'containerenv'
            containerenv.write_text('name="darling-lol"\n')
            env = installer_env(
                DARLING_TOOLBOX_ENV=str(toolboxenv),
                DARLING_CONTAINER_ENV=str(containerenv),
                DARLING_LOL_TOOLBOX_NAME='',
                DARLING_LOL_TOOLBOX_BACKEND='',
            )
            env.pop('CONTAINER_ID', None)
            env.pop('DARLING_LOL_TOOLBOX', None)
            result = subprocess.run(
                ['bash', '-c', 'source "$INSTALLER"\n'
                 'printf "%s|%s|%s\\n" "$INSIDE_TOOLBOX" "$CONTAINER_BACKEND" "$TOOLBOX_NAME"'],
                capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), '1|toolbox|darling-lol')

    def test_manual_distrobox_install_records_distrobox_backend(self):
        # Documented path: distrobox enter NAME, then
        # DARLING_LOL_TOOLBOX=1 bash scripts/install-native.sh.
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            toolboxenv = Path(folder) / 'toolboxenv'
            toolboxenv.write_text('')
            containerenv = Path(folder) / 'containerenv'
            containerenv.write_text('name="my-dbx"\n')
            result = self.run_main(folder, toolbox_env={
                'DARLING_LOL_TOOLBOX': '1',
                'DARLING_TOOLBOX_ENV': str(toolboxenv),
                'DARLING_CONTAINER_ENV': str(containerenv),
                'CONTAINER_ID': 'my-dbx'},
                inside_toolbox=1)
            self.assertEqual(result.returncode, 0, result.stderr)
            build = Path(folder) / 'build'
            self.assertEqual((build / 'toolbox-container').read_text(), 'my-dbx\n')
            self.assertEqual((build / 'toolbox-backend').read_text(), 'distrobox\n')
            self.assertFalse((build / 'native-install').exists())

    def test_inner_run_failure_preserves_existing_marker(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            result = self.run_main(folder, toolbox_env={
                'DARLING_LOL_TOOLBOX': '1', 'DARLING_LOL_TOOLBOX_NAME': 'newname'},
                inside_toolbox=1, compile_rc=1, preexisting='old')
            self.assertNotEqual(result.returncode, 0)
            marker = Path(folder) / 'build' / 'toolbox-container'
            self.assertEqual(marker.read_text(), 'old\n')
            self.assertFalse((Path(folder) / 'build' / 'native-install').exists())

    def test_manual_run_inside_container_writes_no_marker(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            result = self.run_main(folder, inside_toolbox=1, preexisting='old')
            self.assertEqual(result.returncode, 0, result.stderr)
            marker = Path(folder) / 'build' / 'toolbox-container'
            self.assertEqual(marker.read_text(), 'old\n')
            self.assertFalse((Path(folder) / 'build' / 'native-install').exists())

    def test_native_cancel_keeps_markers(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            result = self.run_main(folder, confirm_rc=1, preexisting='old')
            self.assertNotEqual(result.returncode, 0)
            marker = Path(folder) / 'build' / 'toolbox-container'
            self.assertEqual(marker.read_text(), 'old\n')
            self.assertFalse((Path(folder) / 'build' / 'native-install').exists())

        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            result = self.run_main(folder, preflight_rc=1, preexisting='old')
            self.assertNotEqual(result.returncode, 0)
            marker = Path(folder) / 'build' / 'toolbox-container'
            self.assertEqual(marker.read_text(), 'old\n')
            self.assertFalse((Path(folder) / 'build' / 'native-install').exists())

    def test_native_success_records_native_mode(self):
        with tempfile.TemporaryDirectory(prefix='install-native-marker ') as folder:
            (Path(folder) / 'build').mkdir(parents=True)
            (Path(folder) / 'build' / 'toolbox-backend').write_text('distrobox\n')
            result = self.run_main(folder, preexisting='old')
            self.assertEqual(result.returncode, 0, result.stderr)
            build = Path(folder) / 'build'
            self.assertTrue((build / 'native-install').exists())
            self.assertFalse((build / 'toolbox-container').exists())
            self.assertFalse((build / 'toolbox-backend').exists())

    def test_sign_sdk_runtime_runs_sudo_with_resolved_rcodesign_and_warns_on_failure(self):
        with tempfile.TemporaryDirectory(prefix='install-native-sign ') as folder:
            root = Path(folder)
            sdk = root / 'sdk'
            sdk.mkdir()
            sdk.chmod(0o555)
            try:
                (root / 'tools/dc-codesign').mkdir(parents=True)
                for rel in ('tools/dc-codesign/dc-codesign', 'tools/sign-darling-runtime.sh'):
                    p = root / rel
                    p.write_text('#!/bin/sh\nexit 0\n')
                    p.chmod(0o755)
                rcodesign = root / 'home/.local/bin/rcodesign'
                rcodesign.parent.mkdir(parents=True)
                rcodesign.write_text('#!/bin/sh\nexit 0\n')
                rcodesign.chmod(0o755)
                sudo_log = root / 'sudo.log'
                clean_path = os.pathsep.join(
                    entry for entry in os.environ.get('PATH', '').split(os.pathsep)
                    if not (Path(entry) / 'rcodesign').is_file()
                )
                snippet = f'''
source "$INSTALLER"
TARGET_DIR="{root}"
HOME="{root / 'home'}"
DARLING_SDK_DIR="{sdk}"
unset RCODESIGN
sudo() {{ printf "%s\\n" "$*" >> "{sudo_log}"; return "${{FAKE_FAIL:-0}}"; }}
sign_sdk_runtime
FAKE_FAIL=1 sign_sdk_runtime
'''
                result = run_sourced(snippet, PATH=clean_path)
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = sudo_log.read_text().splitlines()
                expected = f'env RCODESIGN={rcodesign} sh {root}/tools/sign-darling-runtime.sh --sdk --quiet'
                self.assertEqual(calls, [expected, expected])
                self.assertIn('Base Darling SDK signing failed', result.stderr)
            finally:
                sdk.chmod(0o755)


class FirstInstallSpeedupTests(unittest.TestCase):
    def test_compile_project_skips_redundant_preflight_and_configure(self):
        with tempfile.TemporaryDirectory(prefix='install-native-compile ') as folder:
            root = Path(folder)
            (root / 'scripts').mkdir()
            env_log = root / 'build-env.log'
            (root / 'scripts/build.sh').write_text(
                f'printf "%s|%s\\n" "${{RCLOL_SKIP_PREFLIGHT:-}}" "${{RCLOL_SKIP_CONFIGURE:-}}" > "{env_log}"\n'
            )
            result = run_sourced(
                f'source "$INSTALLER"\nTARGET_DIR="{root}"\ncompile_project\n'
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(env_log.read_text().strip(), '1|1')

    def test_install_user_runtime_skips_redundant_subtargets_and_dserver_install(self):
        with tempfile.TemporaryDirectory(prefix='install-native-runtime ') as folder:
            root = Path(folder)
            (root / 'scripts').mkdir()
            env_log = root / 'runtime-env.log'
            (root / 'scripts/install-runtime.sh').write_text(
                f'printf "%s|%s|%s|%s|%s\\n" '
                f'"${{RCLOL_SKIP_PREFLIGHT:-}}" "${{RCLOL_SKIP_CONFIGURE:-}}" '
                f'"${{RCLOL_SKIP_CMAKE_SUBTARGETS:-}}" '
                f'"${{RCLOL_SKIP_DARLINGSERVER_INSTALL:-}}" '
                f'"${{RCLOL_RUNTIME_STOPPED:-}}" > "{env_log}"\n'
            )
            result = run_sourced(
                f'source "$INSTALLER"\nTARGET_DIR="{root}"\ninstall_user_runtime\n',
                RCLOL_RUNTIME_STOPPED='',
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(env_log.read_text().strip(), '1|1|1|1|')

    def test_install_system_components_records_stamp_and_warns_on_stamp_failure(self):
        with tempfile.TemporaryDirectory(prefix='install-native-sys ') as folder:
            root = Path(folder)
            (root / 'build/runtime/tools').mkdir(parents=True)
            stamp_log = root / 'stamp.log'
            (root / 'build/runtime/tools/darling-install-stamp.py').write_text(
                'import sys\n'
                f'with open({str(stamp_log)!r}, "a") as h: h.write(" ".join(sys.argv[1:]) + "\\n")\n'
                'raise SystemExit(int(__import__("os").environ.get("STAMP_FAIL", "0")))\n'
            )
            snippet = f'''
source "$INSTALLER"
TARGET_DIR="{root}"
sudo() {{ return "${{INSTALL_FAIL:-0}}"; }}
install_system_components
STAMP_FAIL=1 install_system_components
INSTALL_FAIL=1 install_system_components
'''
            result = run_sourced(snippet)
            # First two succeed (second warns on stamp failure), third returns INSTALL_FAIL=1.
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertEqual(stamp_log.read_text().splitlines(), [
                f'--root {root} record',
                f'--root {root} record',
            ])
            self.assertIn('Install stamp not recorded', result.stderr)

    # sign_sdk_runtime returns early when the SDK is writable, and root can write to 0555.
    @unittest.skipIf(os.geteuid() == 0, 'root can write to a read-only directory')
    def test_sign_sdk_runtime_records_sdk_stamp_and_warns_on_stamp_failure(self):
        with tempfile.TemporaryDirectory(prefix='install-native-sdk-stamp ') as folder:
            root = Path(folder)
            sdk = root / 'sdk'
            sdk.mkdir()
            sdk.chmod(0o555)
            try:
                (root / 'tools/dc-codesign').mkdir(parents=True)
                (root / 'build/runtime/tools').mkdir(parents=True)
                for rel in ('tools/dc-codesign/dc-codesign', 'tools/sign-darling-runtime.sh'):
                    p = root / rel
                    p.write_text('#!/bin/sh\nexit 0\n')
                    p.chmod(0o755)
                stamp_log = root / 'sdk-stamp.log'
                (root / 'build/runtime/tools/sdk-sign-stamp.py').write_text(
                    'import sys\n'
                    f'with open({str(stamp_log)!r}, "a") as h: h.write(" ".join(sys.argv[1:]) + "\\n")\n'
                    'raise SystemExit(int(__import__("os").environ.get("STAMP_FAIL", "0")))\n'
                )
                rcodesign = root / 'home/.local/bin/rcodesign'
                rcodesign.parent.mkdir(parents=True)
                rcodesign.write_text('#!/bin/sh\nexit 0\n')
                rcodesign.chmod(0o755)
                snippet = f'''
source "$INSTALLER"
TARGET_DIR="{root}"
HOME="{root / 'home'}"
DARLING_SDK_DIR="{sdk}"
sudo() {{ return 0; }}
sign_sdk_runtime
STAMP_FAIL=1 sign_sdk_runtime
'''
                result = run_sourced(snippet)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(stamp_log.read_text().splitlines(), [
                    f'--root {root} --sdk {sdk} record',
                    f'--root {root} --sdk {sdk} record',
                ])
                self.assertIn('Signing stamp not recorded', result.stderr)
            finally:
                sdk.chmod(0o755)

    def test_init_digest_cache_sets_env_and_cleanup_removes_file(self):
        with tempfile.TemporaryDirectory(prefix='install-native-cache ') as folder:
            snippet = f'''
source "$INSTALLER"
TMPDIR="{folder}"
init_digest_cache
printf "ENV=%s\\n" "${{RCLOL_CHECKOUT_DIGEST_CACHE:-}}"
: > "$RCLOL_CHECKOUT_DIGEST_CACHE"
cleanup
printf "EXISTS=%s\\n" "$([[ -e $RCLOL_CHECKOUT_DIGEST_CACHE ]] && echo 1 || echo 0)"
'''
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = dict(line.split('=', 1) for line in result.stdout.strip().splitlines())
            self.assertTrue(lines['ENV'].startswith(folder))
            self.assertEqual(lines['EXISTS'], '0')

    def test_prepare_host_tools_runs_python_and_signing_prep_and_propagates_python_rc(self):
        with tempfile.TemporaryDirectory(prefix='install-native-host-tools ') as folder:
            root = Path(folder)
            log = root / 'calls.log'
            snippet = f'''
source "$INSTALLER"
TARGET_DIR="{root}"
prepare_python_env() {{ echo "py" >> "{log}"; return "${{PY_FAIL:-0}}"; }}
prepare_signing_tools() {{ echo "sign" >> "{log}"; return 1; }}
prepare_host_tools
echo "OK=$? LEFT=${{#WORKER_PIDS[@]}}"
PY_FAIL=2 prepare_host_tools || echo "FAIL=$? LEFT=${{#WORKER_PIDS[@]}}"
'''
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('OK=0 LEFT=0', result.stdout)
            self.assertIn('FAIL=2 LEFT=0', result.stdout)
            self.assertEqual(sorted(log.read_text().splitlines()), ['py', 'py', 'sign', 'sign'])

    def test_prepare_host_tools_cleans_up_both_workers_on_term(self):
        with tempfile.TemporaryDirectory(prefix='install-native-term ') as folder:
            root = Path(folder)
            py_pid_file = root / 'py.pid'
            sign_pid_file = root / 'sign.pid'
            snippet = f'''
source "$INSTALLER"
trap cleanup EXIT
trap 'exit 143' TERM
VERBOSE=1
prepare_python_env() {{ sleep 30 & echo $! > "{py_pid_file}"; wait; }}
prepare_signing_tools() {{ sleep 30 & echo $! > "{sign_pid_file}"; wait; }}
run 'Preparing Python and signing tools' prepare_host_tools
'''
            proc = subprocess.Popen(
                ['bash', '-c', snippet],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, env=installer_env(),
            )
            try:
                deadline = time.monotonic() + 5.0
                while time.monotonic() < deadline:
                    if (py_pid_file.is_file() and py_pid_file.read_text().strip()
                            and sign_pid_file.is_file() and sign_pid_file.read_text().strip()):
                        break
                    time.sleep(0.05)
                else:
                    self.fail('workers did not start in time')
                # Allow parent shell to finish registering sign_pid before TERM arrives.
                time.sleep(0.05)
                child_pids = [int(py_pid_file.read_text().strip()),
                              int(sign_pid_file.read_text().strip())]
                proc.send_signal(signal.SIGTERM)
                rc = proc.wait(timeout=5)
                self.assertEqual(rc, 143)
                deadline = time.monotonic() + 2.0
                while time.monotonic() < deadline:
                    alive = []
                    for pid in child_pids:
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            continue
                        status_path = Path(f'/proc/{pid}/status')
                        if status_path.is_file() and '\nState:\tZ' in status_path.read_text():
                            continue
                        alive.append(pid)
                    if not alive:
                        break
                    time.sleep(0.05)
                self.assertEqual(alive, [], f'surviving worker children: {alive}')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()

    def test_prepare_signing_tools_warns_and_succeeds_when_helpers_fail(self):
        with tempfile.TemporaryDirectory(prefix='install-native-sign-prep ') as folder:
            root = Path(folder)
            (root / 'tools/dc-codesign').mkdir(parents=True)
            (root / 'tools/dc-codesign/Makefile').write_text('dc-codesign:\n\texit 1\n')
            (root / 'tools/install-rcodesign.sh').write_text('#!/bin/sh\nexit 1\n')
            result = run_sourced(
                f'source "$INSTALLER"\nTARGET_DIR="{root}"\nprepare_signing_tools\n'
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('dc-codesign did not build', result.stderr)
            self.assertIn('rcodesign could not be prepared ahead of time', result.stderr)

    def test_dnf_repoquery_uses_sudo_and_toolbox_omits_weak_deps_and_no_ninja(self):
        with tempfile.TemporaryDirectory(prefix='install-native-dnf ') as folder:
            log = Path(folder) / 'sudo.log'
            snippet = f'''
source "$INSTALLER"
FAMILY=fedora
INSIDE_TOOLBOX=1
PACKAGES=(pkgA pkgB)
sudo() {{ printf "%s\\n" "$*" >> "{log}"; }}
git() {{ :; }}
# Stock Fedora: no RPM Fusion ffmpeg-libs, whatever the host has installed.
rpm() {{ return 1; }}
check_repo_ffmpeg
install_packages
INSIDE_TOOLBOX=0
install_packages
'''
            result = run_sourced(snippet)
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = log.read_text().splitlines()
            self.assertTrue(lines[0].startswith('dnf repoquery '), lines)
            self.assertEqual(lines[1], 'dnf install -y --setopt=install_weak_deps=False pkgA pkgB')
            self.assertEqual(lines[2], 'dnf install -y pkgA pkgB')

            for family, content in (
                ('fedora', 'ID=fedora\nVERSION_ID=44\n'),
                ('debian', 'ID=debian\nVERSION_ID=14\n'),
            ):
                os_release = Path(folder) / f'os-release-{family}'
                os_release.write_text(content)
                pkg_result = run_sourced(
                    f'source "$INSTALLER"\nCONTAINER_INSTALL=0\n'
                    f'DARLING_OS_RELEASE="{os_release}" detect_distribution\n'
                    f'printf "%s\\n" "${{PACKAGES[@]}}"\n'
                )
                self.assertEqual(pkg_result.returncode, 0, pkg_result.stderr)
                packages = pkg_result.stdout.splitlines()
                self.assertTrue(packages, family)
                self.assertNotIn('ninja-build', packages, family)

    def test_build_sh_skips_configure_only_when_requested_and_rendered(self):
        with tempfile.TemporaryDirectory(prefix='build-skip-cfg ') as folder:
            root = Path(folder)
            (root / 'scripts').mkdir()
            (root / 'build/runtime/tools').mkdir(parents=True)
            shutil.copy2(ROOT / 'scripts/build.sh', root / 'scripts/build.sh')
            cfg_log = root / 'cfg.log'
            (root / 'scripts/configure.py').write_text(
                f'with open({str(cfg_log)!r}, "a") as h: h.write("configured\\n")\n'
            )
            (root / 'scripts/prepare.py').write_text('raise SystemExit(99)\n')
            # Without runtime-paths.sh, configure.py still runs even with RCLOL_SKIP_CONFIGURE=1.
            r1 = subprocess.run(
                ['sh', str(root / 'scripts/build.sh')],
                capture_output=True, text=True, check=False,
                env=dict(os.environ, RCLOL_SKIP_PREFLIGHT='1', RCLOL_SKIP_CONFIGURE='1'),
            )
            self.assertEqual(r1.returncode, 99)
            self.assertEqual(cfg_log.read_text().splitlines(), ['configured'])
            # Once runtime-paths.sh exists, RCLOL_SKIP_CONFIGURE=1 skips configure.py.
            (root / 'build/runtime/tools/runtime-paths.sh').write_text('# rendered\n')
            r2 = subprocess.run(
                ['sh', str(root / 'scripts/build.sh')],
                capture_output=True, text=True, check=False,
                env=dict(os.environ, RCLOL_SKIP_PREFLIGHT='1', RCLOL_SKIP_CONFIGURE='1'),
            )
            self.assertEqual(r2.returncode, 99)
            self.assertEqual(cfg_log.read_text().splitlines(), ['configured'])



class FFmpegAbiSetTests(unittest.TestCase):
    """Debian 13 (trixie) ships FFmpeg 7; the installer accepts 7, 8 and 9."""

    SETS = {
        '7': ('61.19.100', '61.7.100', '59.39.100', '5.3.100'),
        '8': ('62.11.100', '62.3.100', '60.8.100', '6.1.100'),
        '9': ('63.24.100', '63.16.100', '61.19.100', '7.6.100'),
    }
    LIBS = ('libavcodec', 'libavformat', 'libavutil', 'libswresample')

    def verify(self, versions, *, family='debian'):
        """Run verify_ffmpeg against a stubbed pkg-config reporting these versions."""
        table = ' '.join(f'{name}={value}' for name, value in zip(self.LIBS, versions))
        snippet = (
            'source "$INSTALLER"\n'
            f'FAMILY={family}\n'
            f'VERSIONS="{table}"\n'
            'pkg-config() {\n'
            '  local pair\n'
            '  case "$1" in\n'
            '    --exists)\n'
            '      for pair in $VERSIONS; do\n'
            '        [ "${pair%%=*}" = "$2" ] && return 0\n'
            '      done\n'
            '      return 1 ;;\n'
            '    --modversion)\n'
            '      for pair in $VERSIONS; do\n'
            '        [ "${pair%%=*}" = "$2" ] && printf "%s\\n" "${pair#*=}"\n'
            '      done ;;\n'
            '  esac\n'
            '}\n'
            'verify_ffmpeg && printf "ACCEPTED\\n"\n'
        )
        return run_sourced(snippet)

    def test_every_supported_release_is_accepted(self):
        for release, versions in self.SETS.items():
            with self.subTest(ffmpeg=release):
                result = self.verify(versions)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('ACCEPTED', result.stdout)

    def test_ffmpeg_6_is_still_rejected(self):
        result = self.verify(('60.31.102', '60.16.100', '58.29.100', '4.12.100'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FFmpeg 7 (61/61/59/5)', result.stderr)
        self.assertIn('FFmpeg 9 (63/63/61/7)', result.stderr)

    def test_a_mixed_installation_is_rejected(self):
        # libavutil from FFmpeg 8 next to an FFmpeg 7 libavcodec: a partial
        # upgrade, which the wrappers cannot bind consistently.
        result = self.verify(('61.19.100', '61.7.100', '60.8.100', '5.3.100'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Incompatible or mismatched FFmpeg libraries', result.stderr)

    def test_repository_check_accepts_a_trixie_candidate(self):
        snippet = (
            'source "$INSTALLER"\n'
            'FAMILY=debian\n'
            'apt-cache() { printf "  Candidate: 7:7.1.4-0+deb13u1\\n"; }\n'
            'check_repo_ffmpeg && printf "ACCEPTED\\n"\n'
        )
        result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('ACCEPTED', result.stdout)

    def test_repository_check_rejects_bookworm_ffmpeg_by_name(self):
        snippet = (
            'source "$INSTALLER"\n'
            'FAMILY=debian\n'
            'apt-cache() { printf "  Candidate: 7:5.1.6-0+deb12u1\\n"; }\n'
            'check_repo_ffmpeg\n'
        )
        result = run_sourced(snippet)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('FFmpeg 7 (ABI 61), FFmpeg 8 (ABI 62) or FFmpeg 9 (ABI 63)', result.stderr)

    def test_an_older_supported_ffmpeg_reports_the_soname_pin(self):
        def report(version):
            snippet = (
                'source "$INSTALLER"\n'
                f'pkg-config() {{ printf "{version}\\n"; }}\n'
                'report_ffmpeg_soname_pin\n'
            )
            return run_sourced(snippet)

        pinned = report('61.19.100')
        self.assertEqual(pinned.returncode, 0, pinned.stderr)
        self.assertIn('FFmpeg 7 detected', pinned.stdout + pinned.stderr)
        self.assertIn('scripts/update.sh', pinned.stdout + pinned.stderr)

        # The newest supported major needs no upgrade warning.
        newest = report('63.24.100')
        self.assertEqual(newest.returncode, 0, newest.stderr)
        self.assertNotIn('detected', newest.stdout + newest.stderr)


class DebianPackageAlternativeTests(unittest.TestCase):
    """The Debian list carries 'preferred|fallback' names for renamed packages."""

    def resolve(self, packages, available):
        known = ' '.join(available)
        snippet = (
            'source "$INSTALLER"\n'
            f'AVAILABLE="{known}"\n'
            'apt-cache() {\n'
            '  local name=$3 known\n'
            '  for known in $AVAILABLE; do\n'
            '    [ "$known" = "$name" ] && { printf "  Candidate: 1.0-1\\n"; return 0; }\n'
            '  done\n'
            '  printf "  Candidate: (none)\\n"\n'
            '}\n'
            f'PACKAGES=({" ".join(repr(name) for name in packages)})\n'
            'resolve_debian_alternatives\n'
            'printf "%s\\n" "${PACKAGES[@]}"\n'
        )
        result = run_sourced(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.split()

    def test_the_preferred_name_wins_when_apt_knows_it(self):
        self.assertEqual(
            self.resolve(['cmake', 'libfreetype-dev|libfreetype6-dev'],
                         ['cmake', 'libfreetype-dev', 'libfreetype6-dev']),
            ['cmake', 'libfreetype-dev'])

    def test_the_fallback_is_used_when_the_preferred_name_is_gone(self):
        self.assertEqual(
            self.resolve(['libgl1-mesa-dev|libgl-dev'], ['libgl-dev']),
            ['libgl-dev'])

    def test_an_unknown_alternative_keeps_the_first_name_for_apts_own_error(self):
        self.assertEqual(
            self.resolve(['libegl1-mesa-dev|libegl-dev'], []),
            ['libegl1-mesa-dev'])

    def test_the_shipped_debian_list_resolves_on_trixie(self):
        # Every alternative in the real list must resolve to the trixie name
        # when apt only knows the names trixie actually carries.
        trixie = ['libglu1-mesa-dev', 'libgl1-mesa-dev', 'libfreetype-dev',
                  'libegl1-mesa-dev']
        with tempfile.TemporaryDirectory(prefix='install-native-trixie ') as folder:
            release_file = Path(folder) / 'os-release'
            release_file.write_text('ID=debian\nVERSION_ID="13"\nVERSION_CODENAME=trixie\n')
            snippet = (
                'source "$INSTALLER"\n'
                f'AVAILABLE="{" ".join(trixie)}"\n'
                'apt-cache() {\n'
                '  local name=$3 known\n'
                '  for known in $AVAILABLE; do\n'
                '    [ "$known" = "$name" ] && { printf "  Candidate: 1.0-1\\n"; return 0; }\n'
                '  done\n'
                '  printf "  Candidate: (none)\\n"\n'
                '}\n'
                'CONTAINER_INSTALL=0\n'
                'detect_distribution\n'
                'resolve_debian_alternatives\n'
                'printf "%s\\n" "${PACKAGES[@]}"\n'
            )
            result = run_sourced(snippet, DARLING_OS_RELEASE=str(release_file))
        self.assertEqual(result.returncode, 0, result.stderr)
        packages = result.stdout.split()
        for name in trixie:
            self.assertIn(name, packages)
        self.assertFalse([name for name in packages if '|' in name], packages)

    def test_a_localized_apt_still_finds_the_fallback(self):
        # APT translates 'Candidate:'; the installer must parse the C locale output.
        snippet = (
            'source "$INSTALLER"\n'
            'apt-cache() {\n'
            '  if [ "${LC_ALL:-}" != C ]; then printf "  \\345\\200\\231\\351\\200\\211\\357\\274\\232 1.0-1\\n"; return 0; fi\n'
            '  [ "$3" = libgl-dev ] && { printf "  Candidate: 1.0-1\\n"; return 0; }\n'
            '  printf "  Candidate: (none)\\n"\n'
            '}\n'
            "PACKAGES=('libgl1-mesa-dev|libgl-dev')\n"
            'resolve_debian_alternatives\n'
            'printf "%s\\n" "${PACKAGES[@]}"\n'
        )
        result = run_sourced(snippet, LANG='zh_CN.UTF-8', LC_ALL='zh_CN.UTF-8')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ['libgl-dev'])


if __name__ == '__main__':
    unittest.main()
