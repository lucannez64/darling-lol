#!/usr/bin/env python3
"""Rebuild libc++ and libc++abi with -O3 -march=native -mtune=generic.

The CMake tree has no build type, so both libraries are clang's -O0 output: the
game imports 131 functions from libc++.1.dylib (out-of-line std::string,
iostream, locale, shared_ptr/atomic refcounts, mutex, chrono, new/delete) and
13 from libc++abi.dylib, and neither has an overlay today.

This is tools/build-riot-cxx-optimized.py without -DNDEBUG: the configured
defines and includes are kept exactly, only the optimization level changes.
The earlier builder also compiles libc++ at -O2, but with assertions disabled,
which changes what the library checks at run time; the batch installer uses
this one so the shipped library differs from the configured build in code
generation only. Outputs build/riot-libc++.1.dylib and build/riot-libc++abi.dylib.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import shlex
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import riot_build_cache
import riot_build_gate

# build/runtime/build is a symlink to this checkout's build/; resolve it so
# path strings match the real repository root no matter which copy runs.
root = (Path(__file__).resolve().parent.parent / "build").resolve().parent
resource_dir = subprocess.check_output(["clang", "-print-resource-dir"], text=True).strip()


def current_clang(values):
    return [re.sub(r"/usr/lib/clang/\d+/include", resource_dir + "/include", value) for value in values]


def read_flags(folder, object_dir):
    flags = {}
    for line in (folder / ("CMakeFiles/%s/flags.make" % object_dir)).read_text().splitlines():
        if line.startswith("CXX_") and " = " in line:
            key, value = line.split(" = ", 1)
            flags[key] = current_clang(shlex.split(value))
    return flags


def cmake_optimized_ready(folder, source, flags_by_dir, link_dir, cmake_artifact, jobs):
    """True when cmake --build already produced a current -O3 -march=native -mtune=generic library."""
    if os.environ.get("RCLOL_REUSE_CMAKE_CXX") != "1" or not jobs or not cmake_artifact.is_file():
        return False
    try:
        artifact_mtime = cmake_artifact.stat().st_mtime_ns
        link_mtime = (folder / ("CMakeFiles/%s/link.txt" % link_dir)).stat().st_mtime_ns
    except OSError:
        return False
    if link_mtime > artifact_mtime:
        return False
    flags_mtimes = {}
    for object_dir, flags in flags_by_dir.items():
        cxx_flags = flags.get("CXX_FLAGS", [])
        if "-march=native" not in cxx_flags or "-mtune=generic" not in cxx_flags:
            return False
        opt_flags = [f for f in cxx_flags if f in ("-O0", "-O1", "-O2", "-O3", "-Os", "-Oz")]
        if not opt_flags or opt_flags[-1] != "-O3":
            return False
        flags_file = folder / ("CMakeFiles/%s/flags.make" % object_dir)
        try:
            flags_mtime = flags_file.stat().st_mtime_ns
            raw_flags = flags_file.read_text()
        except OSError:
            return False
        if flags_mtime > artifact_mtime:
            return False
        if re.sub(r"/usr/lib/clang/\d+/include", resource_dir + "/include", raw_flags) != raw_flags:
            return False
        flags_mtimes[object_dir] = flags_mtime
    build_root = root / "build/darling-src/build"
    dep_mtimes = {}
    for object_dir, relative, _ in jobs:
        cmake_obj = folder / ("CMakeFiles/%s/%s.o" % (object_dir, relative))
        if not cmake_obj.is_file():
            return False
        try:
            obj_mtime = cmake_obj.stat().st_mtime_ns
            src_mtime = (source / relative).stat().st_mtime_ns
        except OSError:
            return False
        if obj_mtime > artifact_mtime or flags_mtimes[object_dir] > obj_mtime or src_mtime > obj_mtime:
            return False
        deps = riot_build_cache.dependency_paths(Path(str(cmake_obj) + ".d"))
        if not deps:
            return False
        for dep in deps:
            dep_path = Path(dep)
            if not dep_path.is_absolute():
                dep_path = build_root / dep_path
            if dep_path not in dep_mtimes:
                try:
                    dep_mtimes[dep_path] = dep_path.stat().st_mtime_ns
                except OSError:
                    return False
            if dep_mtimes[dep_path] > obj_mtime:
                return False
    return True


def build(library, object_dirs, link_dir, output):
    """Recompile every object of object_dirs on the link line, each with its own target's flags.

    libcxx 19 builds std::filesystem into cxx_obj, so it has one object library;
    a library with several gets each one's flags.
    """
    folder = root / "build/darling-src/build/src/external" / library
    source = root / "build/darling-src/src/external" / library
    flags_by_dir = {object_dir: read_flags(folder, object_dir) for object_dir in object_dirs}
    link_text = (folder / ("CMakeFiles/%s/link.txt" % link_dir)).read_text()
    link = shlex.split(link_text)
    jobs = []
    link_updates = []
    for index, argument in enumerate(link):
        for object_dir in object_dirs:
            prefix = "CMakeFiles/%s/" % object_dir
            if argument.startswith(prefix) and argument.endswith(".o"):
                relative = argument[len(prefix):-2]
                obj = root / ("build/riot-opt-%s-%s.o" % (library, relative.replace("/", "_")))
                jobs.append((object_dir, relative, obj))
                link_updates.append((index, str(obj)))
    stamp = root / ("build/riot-cxx-%s-build.json" % library)
    if "-o" in link and link.index("-o") + 1 < len(link):
        cmake_artifact = (folder / link[link.index("-o") + 1]).resolve()
        if cmake_optimized_ready(folder, source, flags_by_dir, link_dir, cmake_artifact, jobs):
            target = root / "build" / output
            target.parent.mkdir(parents=True, exist_ok=True)
            # The stamp describes the previous fallback output; drop it before the output changes.
            stamp.unlink(missing_ok=True)
            staged = target.with_name(target.name + ".next")
            shutil.copy2(cmake_artifact, staged)
            os.replace(staged, target)
            print(library, "already built at -O3 by cmake; reusing", cmake_artifact.name, flush=True)
            return
    for index, obj_path in link_updates:
        link[index] = obj_path
    # Wait for a quiet machine before hashing (and later compiling).
    riot_build_gate.wait_until_free()

    def compute_chunks():
        # Everything that can change the result: this script, the effective
        # flags (after the clang resource-directory rewrite, so a compiler
        # update invalidates the cache), the link line, every recompiled
        # source's content, and the headers the previous dependency files list.
        chunks = [riot_build_cache.digest_text(Path(__file__).read_text()),
                  riot_build_cache.digest_text("\0".join(
                      object_dir + ":" + key + "=" + " ".join(flags[key])
                      for object_dir, flags in sorted(flags_by_dir.items()) for key in sorted(flags))),
                  riot_build_cache.digest_text(link_text)]
        for _, relative, obj in jobs:
            chunks.append(relative + "\0" + riot_build_cache.digest_file(source / relative))
        chunks.append(riot_build_cache.dependency_chunk(
            [Path(str(obj) + ".d") for _, _, obj in jobs]))
        return chunks

    chunks = compute_chunks()
    digest = riot_build_cache.fingerprint(chunks)
    if riot_build_cache.stable_inputs(chunks, chunks) and riot_build_cache.up_to_date(stamp, digest, [root / "build" / output]):
        print(library, "up to date; skipping rebuild", flush=True)
        return
    # A failed build must not leave the old stamp validating its outputs.
    stamp.unlink(missing_ok=True)
    print(library, "recompiling", len(jobs), "objects at -O3", flush=True)

    def compile_one(job):
        object_dir, relative, obj = job
        flags = flags_by_dir[object_dir]
        cxx_flags = [f for f in flags["CXX_FLAGS"] if f not in ("-g", "-O0", "-O1", "-O2")]
        subprocess.run(["clang++", *flags["CXX_DEFINES"], *flags["CXX_INCLUDES"], *cxx_flags,
                        "-O3", "-march=native", "-mtune=generic", "-fno-strict-aliasing",
                        "-MD", "-MF", str(obj) + ".d",
                        "-c", str(source / relative), "-o", str(obj)],
                       check=True, capture_output=True)

    with ThreadPoolExecutor(max_workers=os.cpu_count() or 8) as pool:
        list(pool.map(compile_one, jobs))
    link[link.index("-o") + 1] = str(root / "build" / output)
    subprocess.run(link, cwd=folder, check=True)
    print("built build/" + output, len(jobs), "objects at -O3", flush=True)
    post = compute_chunks()
    if not riot_build_cache.stable_inputs(chunks, post):
        # Inputs changed while compiling; record nothing so the next run
        # rebuilds instead of stamping objects compiled from mixed inputs.
        print(library, "inputs changed while building; not recording the stamp", flush=True)
        return
    riot_build_cache.record(stamp, riot_build_cache.fingerprint(post), output + " -O3 -march=native")


if __name__ == "__main__":
    build("libcxxabi", ("cxxabi_obj.dir",), "cxxabi.dir", "riot-libc++abi.dylib")
    build("libcxx", ("cxx_obj.dir",), "cxx.dir", "riot-libc++.1.dylib")
