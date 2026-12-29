"""Builds the engine that writes down speech for the Android app, from the source of whisper.cpp (MIT).

    python packaging/build_ears.py out/ears              with Android's NDK, two wheels for `flet build`
    python packaging/build_ears.py out/ears --here       one library for this Linux, to try the script without an NDK

A phone may not run anything that was fetched later, so this engine has to be inside the app, and its makers publish
none for Android. The source is one commit, compared by its full name, and it's the same release that the computers use
(karoptimus/runtimes/manager.py). Of the finished library only the whisper_ functions can be seen from outside. The
language model in the same app brings another version of the same helpers, and neither may find those of the other.

The version of the wheels ends in +b5907. The public index of Python packages accepts no such name, so nobody can put
a stranger's package in their place.
"""

import argparse
import base64
import hashlib
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

SOURCE, COMMIT = "https://github.com/ggml-org/whisper.cpp", "5eaee0cc9024eb9e9a99469199920c8b7f5cb9ec"
NAME, VERSION = "karoptimus_ears", "1.9.6+b5907"
LIBRARY, FAST = "libkaroptimus_ears.so", "libkaroptimus_ears_fast.so"
LEAST_SDK = 26
PLAIN_PC = {name: "OFF" for name in ("AVX", "AVX_VNNI", "AVX2", "BMI2", "FMA", "F16C", "AVX512")} | {"SSE42": "ON"}
# Every 64-bit phone runs the first one. The second needs two more abilities, which most chips since 2018 have.
BUILDS = {"arm64-v8a": {LIBRARY: {"CPU_ARM_ARCH": "armv8-a"}, FAST: {"CPU_ARM_ARCH": "armv8.2-a+dotprod+fp16"}},
          "x86_64": {LIBRARY: PLAIN_PC}}
SETTINGS = {"CMAKE_BUILD_TYPE": "Release", "BUILD_SHARED_LIBS": "OFF", "CMAKE_POSITION_INDEPENDENT_CODE": "ON",
            "WHISPER_BUILD_IS_DEV": "OFF", "WHISPER_BUILD_TESTS": "OFF", "WHISPER_BUILD_EXAMPLES": "OFF",
            "WHISPER_BUILD_SERVER": "OFF",
            "GGML_NATIVE": "OFF", "GGML_OPENMP": "OFF", "GGML_LLAMAFILE": "OFF"}
ONLY_THESE = "{ global: whisper_*; local: *; };\n"
STAMP = (2026, 1, 1, 0, 0, 0)           # the same source gives the same wheel


def run(*words: object) -> str:
    print("+", *words, flush=True)
    return subprocess.run([str(word) for word in words], check=True, stdout=subprocess.PIPE, text=True, timeout=1800,
                          shell=False).stdout


def source(folder: Path) -> Path:
    if not (folder / ".git").is_dir():
        run("git", "init", "-q", folder)
    run("git", "-C", folder, "fetch", "-q", "--depth", "1", SOURCE, COMMIT)
    run("git", "-C", folder, "checkout", "-q", "--force", COMMIT)
    if (found := run("git", "-C", folder, "rev-parse", "HEAD").strip()) != COMMIT:
        sys.exit(f"the source is {found}, expected {COMMIT}")
    return folder


def ndk() -> Path:
    for name in ("ANDROID_NDK_LATEST_HOME", "ANDROID_NDK_HOME", "ANDROID_NDK_ROOT"):
        if (found := os.environ.get(name)) and Path(found).is_dir():
            return Path(found)
    sys.exit("Android's NDK isn't here. ANDROID_NDK_HOME has to name its folder")


def library(code: Path, work: Path, name: str, abi: str | None, options: dict[str, str]) -> Path:
    """One library that needs nothing but the system itself."""
    build, settings = work / f"{abi or 'here'}-{Path(name).stem}", dict(SETTINGS)
    settings |= {f"GGML_{key}": value for key, value in options.items()}
    compiler: list[object] = [shutil.which("c++") or "c++"]
    if abi:
        kit = ndk()
        settings |= {"CMAKE_TOOLCHAIN_FILE": str(kit / "build/cmake/android.toolchain.cmake"), "ANDROID_ABI": abi,
                     "ANDROID_PLATFORM": f"android-{LEAST_SDK}", "ANDROID_STL": "c++_static"}
        tools = next((kit / "toolchains/llvm/prebuilt").iterdir()) / "bin"
        compiler = [tools / "clang++", f"--target={abi.replace('arm64-v8a', 'aarch64')}-linux-android{LEAST_SDK}"]
    run("cmake", "-S", code, "-B", build, "-G", "Ninja", *(f"-D{key}={value}" for key, value in settings.items()))
    run("cmake", "--build", build, "--target", "whisper", "--parallel", os.cpu_count() or 2)
    parts = sorted(build.rglob("libggml*.a"))
    visible, finished = work / "visible.txt", work / (abi or "here") / name
    visible.write_text(ONLY_THESE, encoding="ascii")
    finished.parent.mkdir(exist_ok=True)
    run(*compiler, "-shared", "-o", finished, f"-Wl,-soname,{name}", "-Wl,--whole-archive",
        next(build.rglob("libwhisper.a")), "-Wl,--no-whole-archive", "-Wl,--start-group", *parts, "-Wl,--end-group",
        f"-Wl,--version-script={visible}", "-Wl,-Bsymbolic", "-Wl,--gc-sections", "-Wl,--no-undefined", "-Wl,-s",
        "-Wl,-z,max-page-size=16384", *(["-static-libstdc++", "-llog"] if abi else ["-lpthread"]), "-lm", "-ldl")
    return finished


def wheel(target: Path, abi: str, files: dict[str, bytes]) -> Path:
    """A wheel is a zip with a list of its files and their sums."""
    tag, about = f"py3-none-android_24_{abi.replace('-', '_')}", f"{NAME}-{VERSION}.dist-info"
    files = {f"{NAME}/__init__.py": b'"""The libraries of whisper.cpp for KarOptimus on Android."""\n',
             **{f"{NAME}/{name}": data for name, data in files.items() if name.endswith(".so")},
             f"{about}/licenses/LICENSE": files["LICENSE"],
             f"{about}/METADATA": (f"Metadata-Version: 2.4\nName: {NAME.replace('_', '-')}\nVersion: {VERSION}\n"
                                   "Summary: whisper.cpp for KarOptimus on Android\nLicense-Expression: MIT\n"
                                   "License-File: LICENSE\n").encode(),
             f"{about}/WHEEL": ("Wheel-Version: 1.0\nGenerator: karoptimus\nRoot-Is-Purelib: false\n"
                                f"Tag: {tag}\n").encode()}
    sums = [f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}"
            for name, data in files.items()]
    files[f"{about}/RECORD"] = ("\n".join([*sums, f"{about}/RECORD,,"]) + "\n").encode()
    path = target / f"{NAME}-{VERSION}-{tag}.whl"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as out:
        for name, data in files.items():
            entry = zipfile.ZipInfo(name, STAMP)
            entry.compress_type, entry.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            out.writestr(entry, data)
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", type=Path)
    parser.add_argument("--here", action="store_true", help="only a library for this Linux")
    asked = parser.parse_args()
    target = asked.target.resolve()
    work = target / "work"
    work.mkdir(parents=True, exist_ok=True)
    code = source(work / "source")
    if asked.here:
        print(library(code, work, LIBRARY, None, PLAIN_PC))
        return
    licence = (code / "LICENSE").read_bytes()
    for abi, wanted in BUILDS.items():
        made = {name: library(code, work, name, abi, options).read_bytes() for name, options in wanted.items()}
        path = wheel(target, abi, {"LICENSE": licence, **made})
        print(path.name, f"{path.stat().st_size / 1e6:.1f} MB", ", ".join(f"{name} {len(data) / 1e6:.1f} MB"
                                                                          for name, data in made.items()))


if __name__ == "__main__":
    main()
