"""Writes the parts of the website that come from the rest of the project: web/js/generated.js, the texts of
docs/PRIVACY.md and docs/TERMS.md inside their pages, and the parts of
web/index.html that say what the project holds: Karo's map, the kinds of AI, the layers with their results, and the
list of all tests. The bar and the foot come from site_frame.py.

    python tools/build_web.py            writes all four
    python tools/build_web.py --check    exit code 1 if one is no longer the same as its sources
    python tools/build_web.py --portfolio ../site/portfolio/index.html     the bar of the page about the maker

The marks, the help, the sentences and the models come from the registry, so the website can't judge by other rules
than the app. The shaders and the WebAssembly are put in as text, because the page forbids itself every connection:
with `connect-src 'none'` it couldn't even load them, and it can't send a result to anybody either.
"""

import base64
import hashlib
import html
import json
import re
import struct
import sys
from pathlib import Path

import site_frame
import yaml

import karoptimus
from karoptimus.engine import kinds, matcher, roofline
from karoptimus.engine.reference import installed_profiles
from karoptimus.registry.help import installed_help
from karoptimus.registry.load import installed, installed_bytes
from karoptimus.registry.models import installed_companions, installed_models
from karoptimus.report import visuals
from karoptimus.runtimes import manager

WEB = Path(__file__).parents[1] / "web"
TESTS = ("GPU-01", "VRAM-04", "CPU-02", "RAM-01", "COOL-01", "AI-01")
TEST_KEYS = ("id", "part", "name", "threshold_text", "marks", "baseline_marks", "plant", "suspect", "blocks_ai",
             "needs_machines", "help_code")
MODEL_KEYS = ("id", "list", "rank", "weights_gb", "read_gb", "layers", "kv_heads", "head_width", "context_length")
# A browser has no sensor. As the spec says, a false speed in the page's own stream stands in for the false reading.
READING = [{"status": "FAIL", "all": [{"metric": "largest_jump_pct", "op": ">=", "value": 60},
                                      {"metric": "clean_largest_jump_pct", "op": "<", "value": 60}]}]

# ---- WebAssembly: the instructions that web/wasm/kernels.wat uses, and no others ----

TYPES = {"i32": 0x7F, "v128": 0x7B}
PLAIN = {"end": 0x0B, "i32.lt_u": 0x49, "i32.add": 0x6A, "i32.shl": 0x74}
WITH_NAME = {"local.get": 0x20, "local.set": 0x21, "local.tee": 0x22, "call": 0x10}
VECTOR = {"i32x4.splat": 17, "v128.xor": 81, "i8x16.popcnt": 98, "i16x8.extadd_pairwise_i8x16_u": 125,
          "i32x4.extadd_pairwise_i16x8_u": 127, "i32x4.add": 174, "i32x4.mul": 181, "f32x4.add": 228, "f32x4.mul": 230}
VECTOR_SHIFT = {"i32x4.shr_u": 173}
VECTOR_MEMORY = {"v128.load": (0, 4), "v128.load32_splat": (9, 2), "v128.store": (11, 4)}     # and the usual alignment


def unsigned(value: int) -> bytes:
    made = bytearray()
    while True:
        value, low = value >> 7, value & 0x7F
        made.append(low | (0x80 if value else 0))
        if not value:
            return bytes(made)


def signed(value: int) -> bytes:
    made = bytearray()
    while True:
        low, value = value & 0x7F, value >> 7
        done = (value == 0 and not low & 0x40) or (value == -1 and low & 0x40)
        made.append(low | (0 if done else 0x80))
        if done:
            return bytes(made)


def tree(text: str) -> list:
    """The brackets of the text as nested lists."""
    stack: list[list] = [[]]
    for word in re.findall(r'"[^"]*"|[()]|[^\s()"]+', re.sub(r";;.*", "", text)):
        if word == "(":
            stack.append([])
        elif word == ")":
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(word)
    return stack[0]


def body(words: list[str], names: dict[str, int], functions: dict[str, int]) -> bytes:
    made, labels, place = bytearray(), [], 0

    def after() -> str:
        nonlocal place
        place += 1
        return words[place - 1]
    while place < len(words):
        word = after()
        if word == "loop":
            labels.append(after())
            made += b"\x03\x40"
        elif word == "br_if":
            made += b"\x0d" + unsigned(labels[::-1].index(after()))
        elif word in WITH_NAME:
            name = after()
            made += bytes([WITH_NAME[word]]) + unsigned((functions if word == "call" else names)[name])
        elif word == "i32.const":
            made += b"\x41" + signed(int(after(), 0))
        elif word == "v128.const":
            if after() != "i32x4":
                raise ValueError("only i32x4 constants")
            made += b"\xfd" + unsigned(12) + b"".join(struct.pack("<I", int(after(), 0)) for _ in range(4))
        elif word == "i32x4.extract_lane":
            made += b"\xfd" + unsigned(27) + bytes([int(after())])
        elif word in VECTOR_MEMORY:
            number, alignment = VECTOR_MEMORY[word]
            offset = int(after()[7:]) if place < len(words) and words[place].startswith("offset=") else 0
            made += b"\xfd" + unsigned(number) + unsigned(alignment) + unsigned(offset)
        elif word in VECTOR or word in VECTOR_SHIFT:
            made += b"\xfd" + unsigned((VECTOR | VECTOR_SHIFT)[word])
        else:
            made.append(PLAIN[word])
            if word == "end":
                labels.pop()
    return bytes(made) + b"\x0b"


def section(number: int, entries: list[bytes]) -> bytes:
    content = unsigned(len(entries)) + b"".join(entries)
    return bytes([number]) + unsigned(len(content)) + content


def named(text: str) -> bytes:
    data = text.strip('"').encode()
    return unsigned(len(data)) + data


def assemble(text: str) -> bytes:
    """A module from the text format, as far as our own file uses it. An unknown word is an error, never a guess."""
    (module,) = tree(text)
    functions = [part for part in module[1:] if part[0] == "func"]
    (memory,) = [part for part in module[1:] if part[0] == "memory"]
    names = {part[1]: place for place, part in enumerate(functions) if isinstance(part[1], str)}
    types, codes, exports = [], [], [named(memory[1][1]) + b"\x02\x00"]
    for place, part in enumerate(functions):
        lists = [item for item in part[1:] if isinstance(item, list)]
        values = {kind: [item[1:] for item in lists if item[0] == kind] for kind in ("param", "result", "local")}
        own = {name: number for number, (name, _) in enumerate([*values["param"], *values["local"]])}
        types.append(b"\x60" + unsigned(len(values["param"])) + bytes(TYPES[kind] for _, kind in values["param"])
                     + unsigned(len(values["result"])) + bytes(TYPES[kind] for (kind,) in values["result"]))
        exports += [named(item[1]) + b"\x00" + unsigned(place) for item in lists if item[0] == "export"]
        words = [item for item in part[2 if isinstance(part[1], str) else 1:] if isinstance(item, str)]
        code = (unsigned(len(values["local"])) + b"".join(b"\x01" + bytes([TYPES[kind]]) for _, kind in values["local"])
                + body(words, own, names))
        codes.append(unsigned(len(code)) + code)
    return (b"\0asm\x01\0\0\0" + section(1, types) + section(3, [unsigned(place) for place in range(len(types))])
            + section(5, [b"\x00" + unsigned(int(memory[2]))]) + section(7, exports) + section(10, codes))


# ---- The file ----

def content() -> str:
    catalog, texts = installed(), installed_help()
    known = {test["id"]: test for test in catalog["tests"]}
    tests = [{key: known[name][key] for key in TEST_KEYS if key in known[name]} for name in TESTS]
    detector = [{**fault, "marks": READING} if fault["class"] == "READING" else fault for fault in catalog["detector"]]
    values = {
        "VERSION": karoptimus.__version__,
        "REGISTRY": {"version": catalog["registry_version"],
                     "sha256": hashlib.sha256(installed_bytes()).hexdigest()},
        "CATALOG": {"detector": detector, "confirmed_machines": {}, "tests": tests, "lines": catalog["lines"]},
        "NAMES": {test["id"]: test["human_name"] for test in catalog["tests"]},
        "PROCESSORS": [[entry["match"], entry["kind"]] for entry in installed_profiles()["processors"]],
        "REASONS": {code: reason["meaning"] for code, reason in catalog["reason_codes"].items()},
        "PARTLESS": [code for code, reason in catalog["reason_codes"].items() if not reason["part_exists"]],
        "HELP": {test["help_code"]: {key: texts[test["help_code"]][key] for key in ("means", "next")}
                 for test in tests},
        "MODELS": [{key: model[key] for key in MODEL_KEYS} for model in installed_models()
                   if model["list"] != "research" and "chat" in model["kinds"] and not model.get("unfiltered")],
        "ROOFLINE": {"gpu_eta_w": roofline.GPU_ETA_W, "cpu_eta_w": roofline.CPU_ETA_W, "kv_share": roofline.KV_SHARE,
                     "usual_t0_ms": matcher.USUAL_T0_MS,
                     "context": matcher.CONTEXT, "chat_tokens": matcher.CHAT_TOKENS, "spare_gb": matcher.SPARE_GB,
                     "reading_tok_s": matcher.READING_TOK_S, "kv_bytes": roofline.KV_BYTES["F16"],
                     "speed_later": matcher.SPEED_LATER},
        "SHADERS": {path.stem: path.read_text(encoding="utf-8") for path in sorted((WEB / "shaders").glob("*.wgsl"))},
        "WASM": base64.b64encode(assemble((WEB / "wasm" / "kernels.wat").read_text(encoding="utf-8"))).decode(),
    }
    return ("// Written by tools/build_web.py from the registry, the shaders and kernels.wat. Don't edit it by hand.\n"
            + "".join(f"export const {name} = {json.dumps(value, ensure_ascii=False)};\n"
                      for name, value in values.items()))


def words(text: str) -> str:
    """One line of our own Markdown: bold, code and links."""
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    return re.sub(r"\[([^]]+)]\(((?:https://|mailto:)[^)\s]+)\)", r'<a href="\2">\1</a>', text)


def page(text: str) -> str:
    """Headings, paragraphs, lists and tables. More isn't in that file, and a test would notice."""
    made = []
    for block in text.strip().split("\n\n"):
        lines = block.split("\n")
        if block.startswith("#"):
            size, _, title = block.partition(" ")
            made.append(f"<h{len(size)}>{words(title)}</h{len(size)}>")
        elif block.startswith("- "):
            made += ["<ul>", *[f"<li>{words(line[2:])}</li>" for line in lines], "</ul>"]
        elif block.startswith("|"):
            rows = [[words(cell.strip()) for cell in line.strip("|").split(" | ")] for line in lines]
            head = " ".join(f'<th scope="col">{cell}</th>' for cell in rows[0])
            made += ['<div class="scroll"><table class="stack">', f"<thead><tr>{head}</tr></thead>", "<tbody>",
                     *["<tr>" + " ".join(f'<td data-label="{name}">{cell}</td>' for name, cell in
                                         zip(rows[0], row, strict=True)) + "</tr>" for row in rows[2:]],
                     "</tbody></table></div>"]
        else:
            made.append(f"<p>{words(' '.join(lines))}</p>")
    return "\n".join(made)


def legal(name: str) -> str:
    """The privacy policy and the terms of use: one text for the repository and for the website."""
    text = (WEB.parent / "docs" / f"{name.upper()}.md").read_text(encoding="utf-8")
    return filled(f"{name}.html", {
        "bar": site_frame.bar(site_frame.OTHER), "back": site_frame.back(), f"docs/{name.upper()}.md": page(text),
        "foot": site_frame.foot(site_frame.OTHER)})


# ---- Every layer: the explorer on the first page, and the list of all tests behind it ----

SIGNS = {"OK": "OK", "NOTE": "Note"}


def layers() -> str:
    """Five tabs with five cards each. The words and the results are in tools/layers.yaml."""
    made = []
    for number, tab in enumerate(yaml.safe_load((WEB.parent / "tools" / "layers.yaml").read_text(encoding="utf-8")), 1):
        cards = []
        for one in tab["cards"]:
            title, what, why, result, of = (html.escape(one[key], quote=False)
                                            for key in ("title", "what", "why", "result", "of"))
            verdict = one.get("status", "OK")
            cards.append(f'<li data-test="{one["id"]}"><h4>{title}</h4> <p>{what}</p> <p class="why">{why}</p> '
                         f'<p class="came"><span class="status {verdict}"><span class="hush">{SIGNS[verdict]}</span>'
                         f"</span> <strong>{result}</strong> <span>{of}</span></p></li>")
        name = html.escape(tab["title"], quote=False)
        made += [f'<section class="layer" id="layer-{number}" data-name="{name}">', f"<h3>{name}</h3>",
                 '<ul class="found">', *cards, "</ul>", "</section>"]
    return "\n".join(made)


def every_check() -> str:
    """All tests by their plain names, grouped as in the app. Six of them run in a browser too."""
    parts: dict[str, list[dict]] = {}
    for test in installed()["tests"]:
        parts.setdefault(test["part"], []).append(test)
    made = ['<div class="every">']
    for name, tests in parts.items():
        rows = []
        for test in tests:
            told, what = (html.escape(test[key], quote=False) for key in ("human_name", "plain_what"))
            here = " Runs in your browser too." if test["id"] in TESTS else ""
            rows.append(f'<li><strong>{told}</strong> <code class="test-id">{test["id"]}</code> '
                        f"<span>{what}{here}</span></li>")
        made += [f"<section><h4>{name}</h4>", "<ul>", *rows, "</ul></section>"]
    return "\n".join([*made, "</div>"])


# ---- Karo's map, and every kind of AI ----

def drawn_map() -> str:
    """The two drawings of the sample report, as they stand there: one for a wide screen, one for a phone."""
    page_ = (WEB / "sample-report.html").read_text(encoding="utf-8")
    found = re.findall(r'<svg class="map(?: tall)?".*?</svg>', page_, re.DOTALL)
    if len(found) != 2:
        raise SystemExit("the sample report has lost its map")
    return "\n".join(found)


def all_kinds() -> str:
    """Names, numbers and licences come from the list of models, so the page can't promise more than the app holds."""
    language, others = installed_models(), installed_companions()
    free = sum(bool(one.get("unfiltered")) for one in language)
    ours = sum(bool(manager.modality_of(one)) and one.get("list") != "research" for one in [*language, *others])
    made = ['<ul class="kinds">']
    for kind in kinds.KINDS:
        made.append(f"<li>{visuals.glyph(kind.key, kind.accents)} <div><h3>{kind.title}</h3> <p>{kind.what}</p></div>"
                    "</li>")
    return "\n".join([*made, "</ul>", '<ul class="free">',
        "<li><h3>Ready for This Device</h3> <p>What fits your fast memory comes first. One button, <strong>Get"
        "</strong>, and it becomes <strong>Open</strong>.</p></li>",
        "<li><h3>Full Library</h3> <p>Bigger ones stay in sight, with an honest word about "
        "their speed. You decide: <strong>Download anyway</strong>.</p></li>",
        "<li><h3>Gone when you say so</h3> <p><strong>Uninstall</strong> stands beside every model. It frees the "
        "graphics memory and gives the room on your drive back.</p></li>", "</ul>",
        f'<p class="note">{len(language)} open language models and {len(others)} more for images, sound, video and '
        f"search, each with its license and SHA-256. {ours} of them open in the app, wherever their engine runs. "
        f"{free} of the language models are {kinds.UNFILTERED}: they come without refusals and stay hidden until you "
        "switch them on.</p>"])


def front() -> str:
    """The first page with everything that comes from elsewhere: its frame, Karo's map, the kinds of AI, the layers."""
    return filled("index.html", {
        "bar": site_frame.bar(site_frame.FRONT), "map": drawn_map(), "kinds": all_kinds(), "layers": layers(),
        "every": every_check(), "foot": site_frame.foot(site_frame.FRONT)})


def portfolio(place: Path) -> str:
    """The page about the maker lies in the repository of the website. Only its bar and its way back come from here."""
    return filled(place, {"bar": site_frame.bar(site_frame.PORTFOLIO, "../"), "back": site_frame.back("../")})


def filled(name: str | Path, parts: dict[str, str]) -> str:
    text = (WEB / name).read_text(encoding="utf-8")
    for part, made in parts.items():
        begin, end = f"<!-- {part} -->\n", f"<!-- end {part} -->"
        head, found, rest = text.partition(begin)
        _, closed, tail = rest.partition(end)
        if not found or not closed:
            raise SystemExit(f"{name} has lost its marks of {part}")
        text = head + begin + made + "\n" + end + tail
    return text


def main() -> int:
    wrong, asked = 0, sys.argv[1:]
    pages = [(WEB / "js" / "generated.js", content()), (WEB / "privacy.html", legal("privacy")),
             (WEB / "terms.html", legal("terms")), (WEB / "index.html", front())]
    if "--portfolio" in asked:
        place = Path(asked[asked.index("--portfolio") + 1]).resolve()
        pages = [(place, portfolio(place))]
    for place, made in pages:
        name = "/".join(place.parts[-2:])
        if "--check" not in asked:
            place.write_text(made, encoding="utf-8", newline="\n")
            print(f"{name}: {len(made)} characters")
        elif place.is_file() and place.read_text(encoding="utf-8") == made:
            print(f"{name}: same")
        else:
            print(f"{name} is out of date: run python tools/build_web.py")
            wrong = 1
    return wrong


if __name__ == "__main__":
    sys.exit(main())
