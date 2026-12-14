"""Find LLVM command line tools, including versioned Debian/Ubuntu names.

Ubuntu's llvm-<N>-dev installs llvm-objdump and llvm-nm in /usr/lib/llvm-<N>/bin
without an unversioned name in PATH, so a bare ['llvm-objdump'] run fails on an
otherwise complete host (issue #138). Resolution order: an unversioned tool on
PATH, then the highest versioned name on PATH, then the directory llvm-config
reports. Nothing here runs a guest process.
"""
import os
import shlex
import subprocess

TIMEOUT = 30  # A probe that hangs must not stall the preflight or the build.


def _collect(directory, name, found):
    """Add every `name` and `name-<digits>` executable in the directory to found."""
    try:
        entries = os.listdir(directory)
    except OSError:
        return
    for entry in entries:
        suffix = entry[len(name) + 1:]
        if entry == name:
            version = 0  # An unversioned name always wins.
        elif entry.startswith(name + '-') and suffix.isdigit():
            version = int(suffix)
        else:
            continue
        path = os.path.join(directory or '.', entry)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            found.setdefault(version, path)


def _executables(name):
    """{version: path} for `name` and for every `name-<digits>` on PATH."""
    found = {}
    for folder in os.environ.get('PATH', '').split(os.pathsep):
        _collect(folder or '.', name, found)
    return found


def _preferred(candidates):
    return candidates[0 if 0 in candidates else max(candidates)] if candidates else None


def _run(command):
    """Run a short probe; return (completed process, problem), one of them None."""
    try:
        result = subprocess.run(command, capture_output=True, text=True, errors='replace',
                                timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f'did not finish within {TIMEOUT} seconds'
    except OSError as error:
        return None, f'could not be started: {error}'
    return result, None


def _bindir():
    """`llvm-config --bindir` from the preferred llvm-config, or None."""
    configuration = _preferred(_executables('llvm-config'))
    if not configuration:
        return None
    result, _ = _run([configuration, '--bindir'])
    if result is None:
        return None
    directory = result.stdout.strip()
    if result.returncode or not os.path.isdir(directory):
        return None
    return directory


def find(name):
    """Path of an LLVM tool, or None when this host does not have it."""
    candidates = _executables(name)
    if candidates:
        return _preferred(candidates)
    directory = _bindir()
    if directory:
        in_bindir = {}
        _collect(directory, name, in_bindir)
        if in_bindir:
            return _preferred(in_bindir)
    return None


def require(name):
    """Path of an LLVM tool, or exit with what was tried and what to install."""
    path = find(name)
    if path:
        return path
    raise SystemExit(f'{name} not found: looked for an unversioned {name}, a versioned '
                     f'{name}-<N> in PATH and `llvm-config --bindir`. Install the LLVM tools '
                     f'package (for example llvm-dev, llvm15-tools or llvm23-tools).')


def config(*arguments):
    """Run llvm-config with the arguments, or exit with an actionable message."""
    path = require('llvm-config')
    result, problem = _run([path, *arguments])
    called = f'{path} {" ".join(arguments)}'
    if problem:
        raise SystemExit(f'{called} {problem}; reinstall the LLVM development package.')
    if result.returncode:
        raise SystemExit(f'{called} failed: {result.stderr.strip()}')
    return result.stdout.strip()


# Darling's cmake/clang_version_check.cmake rejects any compiler that is not
# clang. Its CMakeLists only searches for clang when CMAKE_C_COMPILER is not
# already defined, so a cache left by a configure that ran before clang was
# installed keeps the host's default cc (GCC on Debian/Ubuntu) forever
# (issue #409). scripts/build.sh therefore passes the compilers resolved here.
COMPILERS = (('CC', 'clang', 'c'), ('CXX', 'clang++', 'c++'))


def clang_major(compiler, language='c', args=()):
    """Clang major version of a compiler, or None when it is not clang."""
    result, _ = _run([compiler, *args, '-dM', '-E', '-x', language, os.devnull])
    if result is None or result.returncode:
        return None
    major = None
    clang = False
    for line in result.stdout.splitlines():
        parts = line.split()
        if parts[:2] == ['#define', '__clang__']:
            clang = True
        elif parts[:2] == ['#define', '__clang_major__'] and len(parts) > 2 and parts[2].isdigit():
            major = int(parts[2])
    return major if clang else None


def _resolve(command):
    """Absolute path of a command name or path, or None."""
    if os.sep in command:
        return os.path.abspath(command) if os.access(command, os.X_OK) else None
    for folder in os.environ.get('PATH', '').split(os.pathsep):
        path = os.path.join(folder or '.', command)
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return os.path.abspath(path)
    return None


def _split_override(value):
    """(program, extra_args) from CC/CXX, matching CMake's whole-value-first rule."""
    if not value:
        return '', []
    if _resolve(value):
        return value, []
    try:
        parts = shlex.split(value)
    except ValueError:
        parts = value.split()
    return (parts[0], parts[1:]) if parts else ('', [])


def compiler_specs():
    """([(variable, path, args, major)], problem): clang C/C++ compilers and extra flags.

    CC and CXX win when set; otherwise clang/clang++ are found like the LLVM
    tools (unversioned, highest clang-<N>, then `llvm-config --bindir`).
    problem is an actionable message, or None when both are clang.
    """
    found = []
    for variable, name, language in COMPILERS:
        # Like CMake: the whole value when it names a program, else its first word
        # plus trailing arguments (CC='clang --gcc-toolchain=/opt/gcc').
        value = os.environ.get(variable, '').strip()
        override, extra = _split_override(value)
        if override:
            path = _resolve(override)
            if not path:
                return found, f'{variable}={override} was not found; unset it or point it at {name}.'
        else:
            path = find(name)
            if not path:
                return found, (f'{name} not found: looked for {name}, {name}-<N> in PATH and '
                               '`llvm-config --bindir`. Install clang (for example the clang '
                               'package); the default cc is not used because Darling only builds '
                               'with clang.')
            # Keep symlink names (e.g. clang++, nix-compiler.sh) while ensuring CMake
            # never sees a relative PATH entry like ./clang.
            path = os.path.abspath(path)
        major = clang_major(path, language, extra)
        if major is None:
            source = f'{variable}={path}' if override else path
            return found, (f'{source} is not clang; Darling only builds with clang. '
                           f'Install clang or set {variable} to {name}.')
        found.append((variable, path, extra, major))
    return found, None


def compilers():
    """([(variable, path, major)], problem): the clang C and C++ compilers."""
    found, problem = compiler_specs()
    return [(variable, path, major) for variable, path, _, major in found], problem


def main(argv=None):
    import sys
    arguments = sys.argv[1:] if argv is None else argv
    if arguments != ['compilers']:
        raise SystemExit('usage: llvm_tools.py compilers')
    found, problem = compiler_specs()
    if problem:
        raise SystemExit(f'error: {problem}')
    for _, path, _, _ in found:
        print(path)
    if any(extra for _, _, extra, _ in found):
        for _, _, extra, _ in found:
            print(shlex.join(extra))


if __name__ == '__main__':
    main()
