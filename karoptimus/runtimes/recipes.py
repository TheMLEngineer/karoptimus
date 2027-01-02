"""How each engine is asked: the command line for a picture, a clip or a recording, and what its words mean. Pure."""

import re
from dataclasses import dataclass
from pathlib import Path

LONGEST = 1500                  # letters of a description. The engines cut long ones off anyway
MOST_FRAMES = 81                # the makers of these models trained them for clips of 5 seconds
SHAPES = ("Square 1:1", "Wide 16:9", "Portrait 9:16")


@dataclass(frozen=True)
class Recipe:
    """What the makers of a model recommend for it."""
    files: tuple[str, ...]              # the option for each file of the entry, in the order of the list
    sizes: tuple[tuple[int, int], ...]  # one for each of SHAPES
    steps: int
    options: tuple[str, ...] = ()
    frames: int = 0
    fps: int = 0

    @property
    def video(self) -> bool:
        return self.frames > 0


LLM_FILES = ("--diffusion-model", "--vae", "--llm")       # the newer ones read the description with a language model
LARGE = ((1024, 1024), (1344, 768), (768, 1344))
RECIPES = {
    "sdxl": Recipe(("-m",), LARGE, 20),
    "flux": Recipe(("--diffusion-model", "--vae", "--clip_l", "--t5xxl"), LARGE, 4,
                   ("--clip-on-cpu", "--cfg-scale", "1.0", "--sampling-method", "euler")),
    "sd15": Recipe(("-m",), ((512, 512), (768, 448), (448, 768)), 20, ("--vae-tiling",)),
    "flux2": Recipe(LLM_FILES, LARGE, 4, ("--cfg-scale", "1.0", "--sampling-method", "euler")),
    "zimage": Recipe(LLM_FILES, LARGE, 8, ("--cfg-scale", "1.0")),
    "qwenimage": Recipe(LLM_FILES, LARGE, 20,
                        ("--cfg-scale", "2.5", "--sampling-method", "euler", "--flow-shift", "3")),
    "wan": Recipe(("--diffusion-model", "--vae", "--t5xxl"), ((624, 624), (832, 480), (480, 832)), 20,
                  ("--clip-on-cpu", "--cfg-scale", "6.0", "--sampling-method", "euler", "--flow-shift", "3.0"), 33, 16),
    "wanhd": Recipe(("--diffusion-model", "--vae", "--t5xxl"), ((960, 960), (1280, 720), (720, 1280)), 20,
                    ("--clip-on-cpu", "--cfg-scale", "6.0", "--sampling-method", "euler", "--flow-shift", "5.0"),
                    33, 16),
}


# A card that is smaller than the model: the weights wait in the main memory, and only the part in use is on the card.
SMALL_CARD = ("--offload-to-cpu", "--vae-tiling")
CPU = "cpu"
# What a model that finds texts wants to read in front of a passage and in front of a question.
FINDERS = {"nomic": ("search_document: ", "search_query: ")}


def clean(text: str) -> str:
    """One line without control characters, and never with a dash in front, where a program would see an option."""
    line = " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())
    return line[:LONGEST].lstrip("- ")


def frames(family: str, seconds: int | None = None) -> int:
    """Of a clip that lasts so long: the engine wants a multiple of 4 and one more. 0 for a picture."""
    recipe = RECIPES[family]
    return min(MOST_FRAMES, 4 * max(1, round(recipe.fps * seconds / 4)) + 1) if recipe.video and seconds else \
        recipe.frames


def drawing(family: str, files: list[Path], prompt: str, shape: str, out: Path, seed: int, device: str | None = None,
            preview: Path | None = None, steps: int | None = None, small_card: bool = False,
            frames: int = 0) -> list[str]:
    """`device` as the engine names it, such as Vulkan1, or CPU. None lets the engine choose, as on a Mac."""
    recipe, told = RECIPES[family], clean(prompt)
    if not told:
        raise ValueError("Describe what you'd like to see first")
    if len(files) != len(recipe.files):
        raise ValueError(f"{family} needs {len(recipe.files)} files")
    width, height = recipe.sizes[SHAPES.index(shape)]
    asked = [*(part for option, file in zip(recipe.files, files, strict=True) for part in (option, str(file))),
             "-W", str(width), "-H", str(height), "--steps", str(steps or recipe.steps), "-s", str(seed),
             *recipe.options, *(SMALL_CARD if small_card else ()), "--disable-image-metadata", "-p", told, "-o",
             str(out)]
    if device:
        asked += ["--backend", device.lower()]
    if recipe.video:
        asked += ["-M", "vid_gen", "--video-frames", str(frames or recipe.frames), "--fps", str(recipe.fps)]
    elif preview:
        asked += ["--preview", "proj", "--preview-path", str(preview), "--preview-interval", "2"]
    return asked


def listening(model: Path, recording: Path, out: Path, threads: int) -> list[str]:
    """Writes `out`.json, with the time of every sentence."""
    return ["-m", str(model), "-f", str(recording), "-l", "auto", "-t", str(threads), "-pp", "-oj", "-of", str(out)]


_DEVICE = re.compile(r"ggml_vulkan: (\d+) = (.+?) \| uma: (\d)")


def device_of(listed: str, card: str | None = None) -> str | None:
    """The graphics card among the devices that the engine lists: the one that was measured, else one with memory of
    its own, else any. None: there is no graphics card."""
    found = [(f"Vulkan{number}", name, uma == "0") for number, name, uma in _DEVICE.findall(listed)
             if "llvmpipe" not in name.lower()]
    for fits in (lambda one: card is not None and card.lower() in one[1].lower(), lambda one: one[2], lambda one: True):
        if chosen := next((one[0] for one in found if fits(one)), None):
            return chosen
    return None


_STEP = re.compile(r"\|[=> ]*\|\s*(\d+)/(\d+) - +[\d.]+(?:s/it|it/s)")
_HEARD = re.compile(r"progress =\s*(\d+)%")


def progress(line: str) -> tuple[float, str] | None:
    """From 0 to 1, and a word for it. The steps are nearly everything, but loading and developing take time too."""
    if found := _STEP.search(line):
        return 0.1 + 0.8 * int(found[1]) / max(1, int(found[2])), f"Step {found[1]} of {found[2]}"
    if found := _HEARD.search(line):
        return min(0.99, int(found[1]) / 100), "Listening"
    if "sampling completed" in line or "sample completed" in line:
        return 0.92, "Developing the picture"
    if "loading tensors completed" in line:
        return 0.05, "Warming up"
    return None


def problem(told: str) -> str:
    """One plain sentence for the last words of an engine that gave up."""
    low = told.lower()
    if re.search(r"out ?of ?(device )?memory|failed to allocate|erroroutofdevicememory", low):
        return "It didn't fit into the free graphics memory. Close other programs that use the card, then try again."
    if "failed to read audio" in low:
        return "This recording can't be read. WAV, MP3, FLAC and OGG files work."
    if "no such file" in low or "cannot inspect model" in low:
        return "A file of this model is missing. Delete the model and get it again."
    return "The engine stopped before it was done. Try it once more."
