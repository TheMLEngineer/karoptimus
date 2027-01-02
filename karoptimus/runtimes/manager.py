"""Which engine runs a model here, and how it gets onto this machine: exact releases, checked by SHA-256, no root.

Four engines, all under the MIT licence:

- llama.cpp for chat, code, reasoning, photos and searching texts. It's part of the app, so nothing is fetched for
  it.
- stable-diffusion.cpp for images and clips.
- whisper.cpp for recordings, as a program.
- The library of whisper.cpp for the microphone, see dictation.py. On a phone it's part of the app.

The others are finished programs of their makers. They come with the first `Get`, into the cache folder of
KarOptimus, and each file of them is checked again before every start. A system for which the makers build no program
that was seen to start gets no `Get`, and nobody is sent to a terminal instead.
"""

import ctypes
import importlib.util
import json
import platform
import shutil
import stat
import tarfile
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from karoptimus.adapters.shared import ears, models
from karoptimus.runtime import assets as downloader
from karoptimus.runtime import atomic
from karoptimus.schemas.load import write_json

LLAMA, SD, WHISPER, EARS, VOICE = "llama", "sd", "whisper", "ears", "voice"
NAMES = {LLAMA: "llama.cpp", SD: "stable-diffusion.cpp", WHISPER: "whisper.cpp", EARS: "whisper.cpp",
         VOICE: "ONNX Runtime"}
PACKAGES = {LLAMA: "llama_cpp", VOICE: "onnxruntime"}       # parts of KarOptimus itself. The others are fetched
MODALITIES = {"chat": LLAMA, "code": LLAMA, "reasoning": LLAMA, "vision": LLAMA, "embed": LLAMA, "image": SD,
              "video": SD, "audio": WHISPER, "dictate": EARS, "speak": VOICE}
MANIFEST = "installed.json"
MOST_UNPACKED = 400_000_000     # bytes. The largest of them is 112 MB
LICENCES = ("LICENSE", ".txt")


class NotHere(RuntimeError):
    """The engine isn't installed, or a file of it isn't the one that was checked."""


@dataclass(frozen=True)
class Build:
    engine: str
    release: str
    url: str
    size: int
    sha256: str
    program: str
    lowest: tuple[int, int]         # glibc on Linux, the system itself on macOS. (0, 0): every supported Windows
    inside: str = ""                # the only folder of the archive that counts, and there only `program`

    @property
    def order(self) -> downloader.Order:
        return downloader.Order(self.url, self.size, self.sha256)


_SD = "https://github.com/leejet/stable-diffusion.cpp/releases/download"
_WHISPER = "https://github.com/ggml-org/whisper.cpp/releases/download/b5907"
BUILDS = {
    (SD, "linux", "x86_64"): Build(
        SD, "master-1352-400a530",
        f"{_SD}/master-1352-400a530/sd-master-400a530-bin-Linux-Ubuntu-24.04-x86_64-vulkan.zip", 40_653_433,
        "62a5d3f3913ec80cda499c2d2bd52e6d2e49eff6aa021dfbb2a5aa2bb8193d61", "sd-cli", (2, 38)),
    (SD, "windows", "x86_64"): Build(
        SD, "master-1352-400a530", f"{_SD}/master-1352-400a530/sd-master-400a530-bin-win-vulkan-x64.zip", 23_999_917,
        "8deed846e8ca3d3aff009f64bbde37b23719b9484e8fd091382640bfecce694a", "sd-cli.exe", (0, 0)),
    # The last release that still starts on macOS 15. Newer ones want macOS 26.
    (SD, "macos", "arm64"): Build(
        SD, "master-719-f440ad9", f"{_SD}/master-719-f440ad9/sd-master-f440ad9-bin-Darwin-macOS-15.7.7-arm64.zip",
        48_681_363, "399e65500cf661c4c23158da0a596b144f3eafc48ae1181de3a12144f7c56bcc", "sd-cli", (15, 0)),
    (WHISPER, "linux", "x86_64"): Build(
        WHISPER, "b5907", f"{_WHISPER}/whisper-bin-ubuntu-x64.tar.gz", 10_413_708,
        "a6199027fe5b4239c84171d2bca4c0ff44ec86a515494d5a39b237b212d429bd", "whisper-cli", (2, 34)),
    (WHISPER, "windows", "x86_64"): Build(
        WHISPER, "b5907", f"{_WHISPER}/whisper-bin-x64.zip", 9_168_428,
        "ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b", "whisper-cli.exe", (0, 0)),
}
BUILDS |= {
    (EARS, "linux", "x86_64"): replace(BUILDS[WHISPER, "linux", "x86_64"], engine=EARS, program="libwhisper.so.1"),
    (EARS, "windows", "x86_64"): replace(BUILDS[WHISPER, "windows", "x86_64"], engine=EARS, program="whisper.dll"),
    # The makers build no program for the Mac, only this library.
    (EARS, "macos", "arm64"): Build(
        EARS, "b5907", f"{_WHISPER}/whisper-b5907-xcframework.zip", 67_242_929,
        "2482ad38f3c8f25a0521d284c9ad3e5838aaa812f57c936f32624b9b7b1bc36c", "whisper", (13, 3),
        "build-apple/whisper.xcframework/macos-arm64_x86_64/whisper.framework/Versions/A/"),
}
LLAMA_ON = {("linux", "x86_64"), ("linux", "arm64"), ("windows", "x86_64"), ("macos", "arm64"),
            ("android", "arm64"), ("android", "x86_64")}
NOT_ON = {"android": {"vision", "embed"}}       # the engine of the phone app is built without these two parts


# ---- What runs where ----

def architecture(machine: str) -> str:
    return {"amd64": "x86_64", "x64": "x86_64", "aarch64": "arm64"}.get(machine.lower(), machine.lower())


def runtime_supported(modality: str, os_name: str, arch: str) -> bool:
    """Is there an engine for this on such a system? Only then may anything offer a `Get`."""
    engine, arch = MODALITIES.get(modality), architecture(arch)
    if engine in PACKAGES or (engine == EARS and os_name == "android"):
        return (os_name, arch) in LLAMA_ON and modality not in NOT_ON.get(os_name, ())
    return (engine, os_name, arch) in BUILDS


def build_for(engine: str, os_name: str | None = None, arch: str | None = None) -> Build | None:
    from karoptimus.adapters import here
    return BUILDS.get((engine, os_name or here.NAME, architecture(arch or platform.machine())))


def _version(text: str) -> tuple[int, int]:
    parts = [int(part) for part in text.split(".")[:2] if part.isdigit()]
    return (parts + [0, 0])[0], (parts + [0, 0])[1]


def system_version(os_name: str) -> tuple[int, int]:
    if os_name == "linux":
        kind, version = platform.libc_ver()
        return _version(version) if kind == "glibc" else (0, 0)
    return _version(platform.mac_ver()[0]) if os_name == "macos" else (0, 0)


def runs_here(modality: str) -> bool:
    """The same question for this very machine, with the age of its system and what is installed."""
    from karoptimus.adapters import here
    if not runtime_supported(modality, here.NAME, platform.machine()):
        return False
    if package := PACKAGES.get(MODALITIES[modality]):
        return importlib.util.find_spec(package) is not None
    if _in_the_app(MODALITIES[modality]):
        return _opens(ears.in_the_app())
    return system_version(here.NAME) >= build_for(MODALITIES[modality]).lowest


def _in_the_app(engine: str) -> bool:
    """A phone may not run anything that was fetched, so there the app itself brings this engine."""
    from karoptimus.adapters import here
    return engine == EARS and here.NAME == "android"


def _opens(library: str) -> bool:
    try:
        ctypes.CDLL(library)
    except OSError:
        return False
    return True


def modality_of(entry: dict) -> str | None:
    """What somebody does with an entry of the list of models. None: no engine of KarOptimus runs it."""
    if "kinds" in entry:
        return "vision" if "eyes" in entry or "eyes_gb" in entry else "chat"
    return entry["kind"] if entry.get("engine") == NAMES.get(MODALITIES.get(entry.get("kind"))) else None


def openable(entry: dict, os_name: str | None = None, arch: str | None = None) -> bool:
    """May this model have a `Get`? With a system: there. Without one: here."""
    modality = modality_of(entry)
    if modality is None:
        return False
    return runtime_supported(modality, os_name, arch or "") if os_name else runs_here(modality)


# ---- Onto this machine and off it again ----

def folder(engine: str) -> Path:
    return models.folder().with_name("runtimes") / engine


def _flat(names: list[str]) -> dict[str, str]:
    """Each file of the archive with its name here. The makers put them into no folder, or all into one. Anything
    else, and anything that points out of the folder, isn't the archive that was looked at."""
    parts = {name: PurePosixPath(name).parts for name in names}
    tops = {found[0] for found in parts.values() if len(found) > 1}
    if len(tops) > 1 or (tops and any(len(found) != 2 for found in parts.values())):
        raise NotHere("the archive holds more than one folder")
    found = {name: part[-1] for name, part in parts.items()}
    if any(name in ("", ".", "..") or "\\" in name or ":" in name or part[0] in ("/", "..")
           for name, part in ((found[name], parts[name]) for name in names)):
        raise NotHere("the archive holds a name that leads out of its folder")
    return found


def _wanted(name: str, program: str) -> bool:
    """The program, its libraries and the licences. The servers, tests and other tools of the makers stay out."""
    return name == program or name.endswith((".dll", ".dylib", *LICENCES)) or ".so" in name


def _files(archive: Path, program: str, inside: str = "") -> Iterator[tuple[str, object, str | None]]:
    """Name, open file, and for a link the name that it leads to."""
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as opened:
            entries = [one for one in opened.infolist() if not one.is_dir() and
                       (not inside or one.filename == inside + program)]
            if any(stat.S_ISLNK(one.external_attr >> 16) for one in entries):
                raise NotHere("the archive holds a link")
            _enough(sum(one.file_size for one in entries))
            names = {inside + program: program} if inside else _flat([one.filename for one in entries])
            for one in entries:
                if _wanted(names[one.filename], program):
                    with opened.open(one) as file:
                        yield names[one.filename], file, None
        return
    with tarfile.open(archive) as opened:
        entries = [one for one in opened.getmembers() if not one.isdir()]
        if any(not (one.isfile() or one.issym()) for one in entries):
            raise NotHere("the archive holds something that is neither a file nor a link")
        _enough(sum(one.size for one in entries))
        names = _flat([one.name.removeprefix("./") for one in entries])
        for one in entries:
            name = names[one.name.removeprefix("./")]
            if one.issym() and (one.linkname not in names.values() or "/" in one.linkname):
                raise NotHere("the archive holds a link that leads out of its folder")
            if _wanted(name, program):
                yield name, opened.extractfile(one) if one.isfile() else None, one.linkname if one.issym() else None


def _enough(size: int) -> None:
    if size > MOST_UNPACKED:
        raise NotHere("the archive unpacks to far more than it should")


def unpack(archive: Path, target: Path, program: str, inside: str = "") -> dict[str, str]:
    """Writes the wanted files into a new folder. Returns their sums. Nothing of the archive runs meanwhile."""
    target.mkdir(parents=True)
    links = {}
    for name, file, leads_to in _files(archive, program, inside):
        if leads_to:
            links[name] = leads_to
            continue
        with open(target / name, "xb") as out:
            shutil.copyfileobj(file, out)
        (target / name).chmod(0o644 if name.endswith(LICENCES) else 0o755)
    for name, leads_to in links.items():
        (target / name).symlink_to(leads_to)
    if not (target / program).is_file():
        raise NotHere(f"the archive holds no {program}")
    return {path.name: downloader.file_sha256(path) for path in sorted(target.iterdir())}


def _told(engine: str) -> dict:
    try:
        told = json.loads((folder(engine) / MANIFEST).read_text(encoding="utf-8"))
        return told if isinstance(told, dict) and isinstance(told.get("files"), dict) else {}
    except (OSError, ValueError):
        return {}


def installed(engine: str) -> bool:
    """The right release is here. Its files are only checked before a start."""
    build = build_for(engine)
    return engine in PACKAGES or _in_the_app(engine) or (
        build is not None and _told(engine).get("sha256") == build.sha256)


def program(engine: str) -> Path:
    """The engine's program, after every file of it was compared with its sum."""
    build, told = build_for(engine), _told(engine)
    if build is None or told.get("sha256") != build.sha256:
        raise NotHere(f"{NAMES[engine]} isn't installed yet")
    where = folder(engine)
    there = {path.name for path in where.iterdir()} - {MANIFEST}
    if there != set(told["files"]) or any(downloader.file_sha256(where / name) != sum_
                                          for name, sum_ in told["files"].items()):
        raise NotHere(f"a file of {NAMES[engine]} has changed since it was checked. Get it again")
    return where / build.program


def install(engine: str, *, go_on: Callable[[], None] = lambda: None,
            say: Callable[[int, int], None] = lambda at, size: None, web=None,
            metered: Callable[[], bool | None] = lambda: False, build: Build | None = None) -> downloader.Fetched:
    """Fetches, checks and unpacks. The old release goes only after the new one lies ready."""
    build = build or build_for(engine)
    if build is None:
        return downloader.Fetched("refused", detail=f"there is no {NAMES[engine]} for this system")
    where = folder(engine)
    archive = where.with_name(f"{engine}-{build.sha256[:12]}.archive")
    done = downloader.fetch(build.order, archive, go_on=go_on, say=say, web=web, metered=metered)
    if done.status != "ok":
        return done
    new = where.with_name(f"{engine}.new")
    shutil.rmtree(new, ignore_errors=True)
    try:
        sums = unpack(archive, new, build.program, build.inside)
        atomic.write(new / MANIFEST, write_json({"release": build.release, "sha256": build.sha256, "files": sums}))
        remove(engine)
        new.replace(where)
    except (NotHere, tarfile.TarError, zipfile.BadZipFile) as error:
        return downloader.Fetched("corrupt", None, downloader.CORRUPT, str(error))
    finally:
        shutil.rmtree(new, ignore_errors=True)
        archive.unlink(missing_ok=True)
    return downloader.Fetched("ok", where / build.program, received=done.received)


def remove(engine: str) -> None:
    shutil.rmtree(folder(engine), ignore_errors=True)


def size_on_disk(engine: str) -> int:
    where = folder(engine)
    return sum(path.stat().st_size for path in where.iterdir() if not path.is_symlink()) if where.is_dir() else 0


# ---- Everything that one `Get` needs ----

@dataclass(frozen=True)
class Part:
    order: downloader.Order
    target: Path

    @property
    def here(self) -> bool:
        return self.target.is_file() and self.target.stat().st_size == self.order.size


def parts(entry: dict, where: Path | None = None) -> list[Part]:
    """The files of one model: its weights, its eyes, its other halves. A file of the person has only its own path."""
    if "path" in entry:
        return [Part(downloader.Order("", entry["size_bytes"], ""), Path(entry["path"]))]
    files = entry["files"] if "files" in entry else [entry, *([entry["eyes"]] if "eyes" in entry else [])]
    names = [downloader.file_name(file["url"]) for file in files]
    return [Part(downloader.Order(file["url"], file["size_bytes"], file["sha256"]),
                 (where or models.folder()) / own_name(entry, name, names))
            for file, name in zip(files, names, strict=True)]


def own_name(entry: dict, name: str, names: list[str]) -> str:
    """Many makers call the eyes of their model just `mmproj-model-f16.gguf`. Two of these must not become one."""
    shared = name.lower().startswith("mmproj") or names.count(name) > 1
    return f"{entry['id']}.{name}" if shared else name


def is_here(entry: dict, where: Path | None = None) -> bool:
    return all(part.here for part in parts(entry, where))


def ready(entry: dict, where: Path | None = None) -> bool:
    """Can it be opened right now, without a download?"""
    modality = modality_of(entry)
    return modality is not None and is_here(entry, where) and installed(MODALITIES[modality])


def to_fetch(entry: dict, where: Path | None = None) -> int:
    """Bytes that are still missing, the engine included."""
    modality = modality_of(entry)
    engine = MODALITIES.get(modality)
    build = build_for(engine) if engine and engine not in PACKAGES and not installed(engine) else None
    return sum(part.order.size for part in parts(entry, where) if not part.here) + (build.size if build else 0)


def get(entry: dict, where: Path | None = None, *, go_on: Callable[[], None] = lambda: None,
        say: Callable[[int, int], None] = lambda at, size: None, web=None,
        metered: Callable[[], bool | None] = lambda: False, engine_too: bool = True) -> downloader.Fetched:
    """One click: the engine first, because it's small, then every file of the model. One progress for all of it."""
    from karoptimus.runtime.room import enough_for
    where = where or models.folder()
    whole, done_so_far, received = to_fetch(entry, where), 0, 0
    where.mkdir(parents=True, exist_ok=True)
    begun = sum(min(path.stat().st_size, part.order.size) for part in parts(entry, where) if not part.here
                and (path := part.target.with_name(part.target.name + ".part")).exists())
    if whole and (problem := enough_for(where, whole, already=begun)):
        return downloader.Fetched("no_room", detail=problem)

    def told(at: int, size: int) -> None:
        say(done_so_far + at, whole)
    engine = MODALITIES.get(modality_of(entry))
    if engine_too and engine and not installed(engine):
        done = install(engine, go_on=go_on, say=told, web=web, metered=metered)
        if done.status != "ok":
            return done
        done_so_far, received = done_so_far + build_for(engine).size, received + done.received
    wanted = parts(entry, where)
    for part in wanted:
        if part.here:
            continue
        done = downloader.fetch(part.order, part.target, go_on=go_on, say=told, web=web, metered=metered)
        if done.status != "ok":
            return done
        done_so_far, received = done_so_far + part.order.size, received + done.received
    return downloader.Fetched("ok", wanted[0].target, received=received)


def delete(entry: dict, where: Path | None = None, keep: frozenset[Path] = frozenset(),
           only_count: bool = False) -> int:
    """Deletes the files of one model, also half fetched ones. `keep`: files that another model here needs too.
    Returns the bytes that became free, or would. A file that the person brought along is never touched."""
    if "path" in entry:
        return 0
    freed = 0
    for part in parts(entry, where):
        if part.target in keep:
            continue
        for path in (part.target, *(part.target.with_name(part.target.name + end) for end in (".part", ".meta.json"))):
            if path.is_file():
                freed += path.stat().st_size
                if not only_count:
                    path.unlink()
    return freed
