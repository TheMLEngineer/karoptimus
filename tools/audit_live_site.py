"""Looks at the finished website from outside, as a visitor: every link, every file, and every button.

    python tools/audit_live_site.py                      https://karoptimus.com, the links and two browsers
    python tools/audit_live_site.py --folder SITE        the same for a folder, before it goes online
    python tools/audit_live_site.py --browsers none      only links and pages
    python tools/audit_live_site.py --archives           also fetches the finished apps and looks what is inside

Exit code 0 means nothing failed. A warning is something that a program can't decide, and it is always printed. The
browsers get a profile of their own and are closed in every case. Nothing is sent but the requests of a visitor.
"""

import argparse
import concurrent.futures
import contextlib
import hashlib
import html.parser
import json
import re
import shutil
import struct
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zipfile
from collections.abc import Callable, Iterator
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import clean_room  # noqa: E402
import site_frame  # noqa: E402
import try_web  # noqa: E402

from karoptimus.engine.diagnostics import REPOSITORY, SHARE_HARDWARE  # noqa: E402
from karoptimus.registry.load import human_name, installed  # noqa: E402
from karoptimus.registry.models import installed_companions  # noqa: E402

LIVE = "https://karoptimus.com"
OURS = ("/", "/privacy.html", "/terms.html", "/sample-report.html", "/portfolio/")
MOVED = {"/check/": "/", "/check/index.html": "/", "/check/privacy.html": "/privacy.html",
         "/check/sample-report.html": "/sample-report.html"}
PAGES = (*OURS, *MOVED)
SIZES = ((1440, 900), (768, 1024), (360, 800))
SIX = {"GPU-01", "VRAM-04", "CPU-02", "RAM-01", "COOL-01", "AI-01"}
NOTICE = ("Views and personal projects here are my own, built outside work hours on personal hardware. "
          "KarOptimus is non-commercial and free for personal use.")
HEADLINE = "Test your machine. Before you trust its AI."
STORY = ("Test My Machine", "Built for everyday certainty.", "Karo draws your machine.",
         "Check it. Get an AI. Ask Karo.",
         "What do you want an AI for?", "A smoke alarm nobody tested", "Break it yourself.",
         "Proven on real silicon.", "Every layer verified.", "Browse all 71 checks", "All 71 tests. And Karo.",
         "Open a report that you already have", "Building the world's first open hardware-trust standard.")
LAYERS = ["Compute & Math", "Memory & Speed", "Cooling & Power", "Storage & Links", "Privacy & AI"]
HELP = ["★ Star KarOptimus on GitHub", "Share Report ›"]
SYSTEMS = ["Linux", "Windows", "macOS", "Android"]
OLD = ("machines calibrated", "1 of 10", "Three voices", "a real phone comes next",
       "gives all the graphics memory back")
ARCHIVES = ("karoptimus-linux-x64.tar.gz", "karoptimus-windows-x64.zip", "karoptimus-macos-arm64.zip",
            "karoptimus-android.apk")
ENGINE = re.compile(r"(?:^|/)(?:llama_cpp/lib|lib/arm64-v8a)/(?:lib)?llama\.(?:so|dll|dylib)$")
# LinkedIn answers 999 to every program, whether the page exists or not. That's no proof in either direction.
NO_PROGRAMS = {("www.linkedin.com", 999)}
BLOCKS = {"p", "h1", "h2", "h3", "h4", "li", "dt", "dd", "summary", "details", "div", "section", "article", "header",
          "footer", "nav", "figure", "figcaption", "button", "td", "th", "tr", "small", "ul", "ol", "dl", "table",
          "pre", "label", "text", "title", "br", "main", "option"}


class Report:
    """What was looked at, and what was wrong with it."""

    def __init__(self) -> None:
        self.good, self.bad = 0, []

    def look(self, right: object, where: str, what: str, level: str = "FAIL") -> bool:
        self.good += bool(right)
        if not right:
            self.bad.append((level, where, what))
            print(f"  {level}  {where}: {what}", flush=True)
        return bool(right)

    @property
    def failed(self) -> list[tuple[str, str, str]]:
        return [one for one in self.bad if one[0] == "FAIL"]


# ---- Links and files ----

class Page(html.parser.HTMLParser):
    """The addresses in a page, its texts, and the places where two words run into each other."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.links: list[tuple[str, str]] = []          # the kind and the address
        self.names, self.metas, self.mashed, self.tags = set(), {}, [], []
        self.before, self.border, self.quiet, self.code = " ", False, 0, 0
        self.text = ""
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        have = dict(attrs)
        self.tags.append((tag, have))
        self.names |= {have[key] for key in ("id", "name") if have.get(key)}
        self.border |= tag in BLOCKS
        self.quiet += tag in ("style", "script")
        self.code += tag == "pre"
        self.links += [(f"{tag} {key}", have[key]) for key in ("href", "src", "poster", "data") if have.get(key)]
        if tag == "meta":
            name = have.get("property") or have.get("name") or have.get("http-equiv") or ""
            self.metas[name] = have.get("content", "")
            if name in ("og:image", "twitter:image", "og:url"):
                self.links.append((name, have["content"]))
            if name.lower() == "refresh":
                self.links.append(("refresh", have["content"].partition("url=")[2]))

    def handle_endtag(self, tag):
        self.border |= tag in BLOCKS
        self.quiet -= tag in ("style", "script")
        self.code -= tag == "pre"

    def handle_data(self, data):
        if self.quiet:
            self.links += [("style", place) for place in re.findall(r"url\(['\"]?([^)'\"]+)", data)]
            return
        self.text += data
        if self.code:
            self.links += [("command", place) for place in re.findall(r"https://[^\s\"]+", data)]
        if self.border and not self.before[-1].isspace() and not data[0].isspace():
            self.mashed.append(f"{self.before}|{data[:24]}")
        self.before, self.border = data[-24:], False


def fetch(address: str, whole: bool) -> dict:
    """Asks as a visitor, follows redirects, and reads the beginning or everything. Three tries for a bad line."""
    told: dict = {"address": address, "status": 0, "size": 0, "body": b"", "kind": ""}
    for turn in range(3):
        try:
            asked = urllib.request.Request(address, headers={"User-Agent": "Mozilla/5.0 (link check)", "Accept": "*/*"})
            with urllib.request.urlopen(asked, timeout=30) as answer:
                body = answer.read() if whole else answer.read(65536)
                return told | {"status": answer.status, "size": int(answer.headers.get("Content-Length") or len(body)),
                               "body": body, "kind": answer.headers.get("Content-Type", "")}
        except urllib.error.HTTPError as error:
            told["status"] = error.code
            if error.code not in (429, 500, 502, 503, 504):
                return told
        except (OSError, ValueError) as error:
            told["error"] = str(error)
        time.sleep(3 * (turn + 1))
    return told


def png_size(data: bytes) -> tuple[int, int]:
    return struct.unpack(">II", data[16:24]) if data[:8] == b"\x89PNG\r\n\x1a\n" else (0, 0)


def links(home: str, report: Report) -> dict[str, dict]:
    """Every address on every page, once. Files of our own are read whole, and what they load is followed too."""
    def here(address: str) -> str:
        """The live address of a file stands for the one in the folder that is looked at."""
        return home + address.removeprefix(LIVE) if address == LIVE or address.startswith(f"{LIVE}/") else address

    seen, pages, used = {}, {}, {}
    todo = {f"{home}{page}": "the list of pages" for page in (*PAGES, "/robots.txt")}
    while todo:
        with concurrent.futures.ThreadPoolExecutor(8) as crew:
            answers = list(crew.map(lambda place: fetch(place, place.startswith(home)), todo))
        seen |= {answer["address"]: answer | {"from": todo[answer["address"]]} for answer in answers}
        more = {}
        for answer in answers:
            place = answer["address"]
            if not place.startswith(home) or answer["status"] != 200:
                continue
            text = answer["body"].decode("utf-8", "replace")
            if "html" in answer["kind"]:
                pages[place] = Page(text)
                found = pages[place].links
            elif place.endswith(".css"):
                found = [("style", one) for one in re.findall(r"url\(['\"]?([^)'\"]+)", text)]
            elif place.endswith(".js"):
                found = [("module", one) for one in re.findall(r"""(?:from|import|URL\()\s*["'](\./[^"']+)""", text)]
            else:
                continue
            for kind, link in found:
                if link.startswith(("data:", "blob:", "mailto:")):
                    continue
                link, _, spot = here(urllib.parse.urljoin(place, link)).partition("#")
                used.setdefault(link, []).append((place, spot))
                if link not in seen:
                    more[link] = f"{place.removeprefix(home)} ({kind})"
        todo = more
    for place, answer in seen.items():
        name, host = place.removeprefix(home) or "/", urllib.parse.urlsplit(place).hostname
        if (host, answer["status"]) in NO_PROGRAMS:
            report.look(False, name, f"{host} answers {answer['status']} to every program. Open it by hand", "WARN")
        elif report.look(answer["status"] == 200, name,
                         f"{answer['status'] or answer.get('error')}, linked from {answer['from']}"):
            report.look(answer["size"] and answer["body"], name, "an empty file")
    for link, places in used.items():
        for place, spot in places:
            if spot and link in pages:
                report.look(spot in pages[link].names, place.removeprefix(home), f"#{spot} isn't on {link}")
    robots = urllib.robotparser.RobotFileParser()
    robots.parse(seen[f"{home}/robots.txt"]["body"].decode().splitlines())
    for page in PAGES:
        report.look(robots.can_fetch("*", f"{home}{page}"), "/robots.txt", f"keeps search engines away from {page}")
    report.look(fetch(f"{home}/there-is-no-such-page", False)["status"] == 404, "/", "a wrong address gets no 404")
    words(home, pages, seen, report)
    told: dict[str, int] = {}
    for place in seen:
        host = "karoptimus.com" if place.startswith(home) else urllib.parse.urlsplit(place).hostname or ""
        if "/releases/download/" in place:
            host = "files of the GitHub release"
        told[host] = told.get(host, 0) + 1
    fine = sum(answer["status"] == 200 for answer in seen.values())
    print(f"  {fine} of {len(seen)} addresses answer 200: "
          + ", ".join(f"{host} {count}" for host, count in sorted(told.items())))
    return seen


def words(home: str, pages: dict[str, Page], seen: dict[str, dict], report: Report) -> None:
    """What stands on the pages and in their heads."""
    look, front, source = report.look, pages[f"{home}/"], seen[f"{home}/"]["body"].decode()
    text = re.sub(r"\s+", " ", front.text)
    title = re.search(r"<h1[^>]*>(.*?)</h1>", source, re.DOTALL)[1]
    look(title == HEADLINE, "/", f"the headline is {title!r}")
    for sign in "₹$€£":
        look(sign not in text, "/", f"a price in one currency: {sign}")
    look("KarOptimus 1.0" not in text, "/", "the name with a version")
    for told in ("PolyForm-Noncommercial-1.0.0", "hello@karoptimus.com"):
        look(told in text, "/", f"{told} is missing")
    missing = [test["id"] for test in installed()["tests"]
               if f"{test['human_name']}</strong>".replace("&", "&amp;") not in source or test["id"] not in text]
    look(not missing, "/", f"tests that can't be browsed by their plain name: {missing[:3]}")
    look("the floor plan" not in text and 'id="die"' not in source, "/", "the old drawing of 71 boxes is back")
    addresses = {link for kind, link in front.links if kind == "a href"}
    look({REPOSITORY, SHARE_HARDWARE} <= addresses, "/", "no way to star the project or to share a report")
    look("privacy@karoptimus.com" in pages[f"{home}/privacy.html"].text, "/privacy.html", "no address to write to")
    look("at your own risk" in pages[f"{home}/terms.html"].text, "/terms.html", "nothing about tests under load")
    portfolio = re.sub(r"\s+", " ", pages[f"{home}/portfolio/"].text)
    look(NOTICE in portfolio, "/portfolio/", "the notice about a personal project is missing")
    old = re.findall(r"AutoVal|PCIe link test|Ship log|spare time", portfolio, re.IGNORECASE)
    look(not old and "KarOptimus" in portfolio, "/portfolio/", f"another project than KarOptimus: {old}")
    frame = {"/": site_frame.bar(site_frame.FRONT), "/privacy.html": site_frame.bar(site_frame.OTHER),
             "/terms.html": site_frame.bar(site_frame.OTHER),
             "/sample-report.html": site_frame.bar(site_frame.SAMPLE, sign=site_frame.sign()),
             "/portfolio/": site_frame.bar(site_frame.PORTFOLIO, "../")}
    for name, bar in frame.items():
        whole = seen[f"{home}{name}"]["body"].decode()
        look(bar in whole, name, "the bar at the top isn't the one of the other pages")
        look(name == "/" or "← Back to KarOptimus" in whole, name, "no way back to the first page")
        names = clean_room.named(pages[f"{home}{name}"].text)
        look(not names, name, f"names {len(names)} words that never belong on a page")
    for address, page in pages.items():
        offers = clean_room.selling(page.text)
        look(not offers, address.removeprefix(home), f"words of selling: {offers[:3]}")
    order = [text.find(part) for part in STORY]
    look(-1 not in order and order == sorted(order), "/", "the sections don't come in the order of the story")
    for name in OURS:
        own = pages[f"{home}{name}"]
        look(not own.mashed, name, f"{len(own.mashed)} places where words run together, such as {own.mashed[:2]}")
        rules = own.metas.get("Content-Security-Policy", "")
        look("default-src 'none'" in rules, name, "no rules against foreign content")
        loads = ("script src", "img src", "style", "source src", "iframe src")
        foreign = [link for kind, link in own.links if kind in loads and re.match(r"(https?:)?//", link)]
        look(not foreign, name, f"loads from others: {foreign[:3]}")
    known = r"uvicorn|\bpython[\d.]*\b|/home/|\\Users\\|chrome|firefox"
    # "ACE-Step (Python)" stands in our own list of models. It isn't a program that was running.
    engines = "|".join(sorted({re.escape(one["engine"]) for one in installed_companions()}))
    told = re.sub(rf"(?:{engines})", "", pages[f"{home}/sample-report.html"].text)
    private = re.findall(known, told, re.IGNORECASE)
    look(not private, "/sample-report.html", f"names of programs or folders: {sorted(set(private))}")
    fixed = [link for kind, link in front.links if kind == "a href" and link.startswith((LIVE, "/"))]
    look(not fixed, "/", f"links inside the site that aren't relative: {fixed[:3]}")
    for name in ("/", "/privacy.html", "/terms.html", "/portfolio/"):
        page, metas = pages[f"{home}{name}"], pages[f"{home}{name}"].metas
        card = metas.get("og:image", "")
        look(card == f"{LIVE}/og-card.png" == metas.get("twitter:image"), name, f"the preview picture is {card}")
        kind = metas.get("twitter:card")
        look(kind == "summary_large_image", name, f"the preview is of the kind {kind}")
        size = png_size(seen.get(home + card.removeprefix(LIVE), {"body": b""})["body"])
        told = (metas.get("og:image:width"), metas.get("og:image:height"))
        look(size == (1200, 630) and told == ("1200", "630"), name, f"the picture is {size}, and the page says {told}")
        icons = {have.get("rel"): have.get("href") for tag, have in page.tags if tag == "link"}
        up = "../" if name == "/portfolio/" else "./"
        own = (f"{up}favicon.svg", f"{up}apple-touch-icon.png")
        look((icons.get("icon"), icons.get("apple-touch-icon")) == own, name,
             f"the icons are {icons.get('icon')} and {icons.get('apple-touch-icon')}")
    windows = source.partition('id="get-windows"')[2].partition('id="get-macos"')[0]
    look("Invoke-WebRequest" in windows and "Get-FileHash" in windows, "/",
         "Windows has no line that fetches and compares the checksum")


# ---- The first page of the project on GitHub ----

def readme(report: Report, live: bool) -> None:
    """Every picture and every link of README.md, as somebody on GitHub gets them. `live` reads the published one."""
    raw, blob = "https://raw.githubusercontent.com/TheMLEngineer/karoptimus/main/", f"{REPOSITORY}/blob/main/"
    text = fetch(f"{raw}README.md", True)["body"].decode() if live else (ROOT / "README.md").read_text(encoding="utf-8")
    report.look(text.count("\n") > 40, "README.md", "is missing or empty")
    found = set(re.findall(r"!?\[[^\]]*\]\(([^)\s]+)\)", text)) | set(re.findall(r'(?:src|href)="([^"]+)"', text))
    todo, here = {}, 0
    for link in sorted(found):
        place = link.partition("#")[0]
        if not place or place.startswith("mailto:"):
            continue
        if place.startswith("https://"):
            todo[place] = link
        elif live:
            picture = re.search(r"\.(?:png|svg|jpe?g|webp|gif)$", place)
            todo[f"{raw if picture else blob}{place.removeprefix('./')}"] = link
        else:
            here += 1
            report.look((ROOT / place).exists(), "README.md", f"{place} isn't there")
    if live:
        with concurrent.futures.ThreadPoolExecutor(8) as crew:
            for answer in crew.map(lambda place: fetch(place, False), todo):
                report.look(answer["status"] == 200, "README.md", f"{todo[answer['address']]}: {answer['status']}")
    print(f"  README.md: {len(found)} links and pictures, {len(todo) if live else here} of them looked up")


# ---- The browsers ----

@contextlib.contextmanager
def opened(kind: str) -> Iterator[try_web.Browser]:
    """A browser that is gone afterwards, whatever happens in between."""
    if kind == "firefox":
        browser = try_web.Firefox(shutil.which("firefox"))
    else:
        browser = try_web.Browser(try_web.find_browser(), try_web.WEBGPU_ON_LINUX if sys.platform == "linux" else ())
    folder = browser.folder.encode()
    try:
        yield browser
    finally:
        browser.close()
        left = [path.parent.name for path in Path("/proc").glob("[0-9]*/cmdline") if folder in command_line(path)]
        print(f"  {kind} is closed, {len(left)} processes of it are left")
        if left:
            raise RuntimeError(f"{kind} left processes behind: {left}")


def command_line(path: Path) -> bytes:
    with contextlib.suppress(OSError):
        return path.read_bytes()
    return b""


# Two texts next to each other that belong to different boxes need a space between them, or a program that reads the
# page aloud and a search engine make one word of them.
RUN_TOGETHER = r"""(() => {
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT), found = [];
  const shown = node => getComputedStyle(node).display;
  const box = node => {
    let at = node.parentElement;
    while (at !== document.body && shown(at).startsWith("inline") && !/flex|grid/.test(shown(at.parentElement))) {
      at = at.parentElement;
    }
    return at;
  };
  let last = null;
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    if (!node.data || node.parentElement.closest("script, style, svg")) continue;
    if (last && !/\s$/.test(last.data) && !/^\s/.test(node.data) && box(node) !== box(last)) {
      found.push(last.data.slice(-20) + "|" + node.data.slice(0, 20));
    }
    last = node;
  }
  return found;
})()"""


def until(true: Callable[[], object], seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        with contextlib.suppress(RuntimeError):
            if true():
                return True
        time.sleep(0.2)
    return False


class Visitor:
    """The whole way of a visitor, in one browser."""

    def __init__(self, browser: try_web.Browser, kind: str, home: str, report: Report, folder: Path,
                 pictures: Path | None) -> None:
        self.browser, self.kind, self.home, self.report = browser, kind, home, report
        self.folder, self.pictures, self.run = folder, pictures, browser.run

    def look(self, right: object, what: str, level: str = "FAIL", where: str = "/") -> bool:
        return self.report.look(right, f"{self.kind} {where}", what, level)

    def way(self) -> None:
        saved = self.folder / "saved"
        saved.mkdir()
        self.browser.save_into(saved)
        for page in ("/privacy.html", "/terms.html", "/sample-report.html", "/portfolio/", "/"):
            self.browser.open(self.home + page)
            self.fits(page)
        for old, new in MOVED.items():
            with contextlib.suppress(Exception):                    # the page leaves while it is being opened
                self.browser.open(self.home + old)
            self.look(until(lambda new=new: self.run("location.pathname").replace("/index.html", "/") == new
                            and self.run("document.readyState") == "complete", 15), f"{old} doesn't lead to {new}")
        self.browser.view(1440, 900, False)
        self.browser.open(f"{self.home}/")
        self.look(until(lambda: self.run("!document.getElementById('start').disabled"), 20), "the button stays off")
        questions = self.run("document.querySelectorAll('select, form, dialog, input:not([type=file])').length")
        self.look(questions == 0, "the page asks a question before the check")
        self.reads_well("the page")
        self.break_it()
        self.systems()
        self.karo()
        self.layers()
        if text := self.check(saved / "web_report.json"):
            self.fits("/ with a result")
            self.reads_well("the result")
            self.own_report(text)
        self.quiet()

    def fits(self, where: str) -> None:
        for wide, high in SIZES:
            self.browser.view(wide, high, False)
            time.sleep(0.3)
            too = self.run("document.documentElement.scrollWidth") - wide
            self.look(too <= 0, f"{too} points too wide at {wide}x{high}", where=where)
            if self.pictures:
                name = where.strip("/").replace(".html", "").replace("/ ", "").replace(" ", "-") or "front"
                self.browser.picture(self.pictures / f"{self.kind}-{name}-{wide}.png", whole=True)

    def reads_well(self, name: str) -> None:
        found = self.run(RUN_TOGETHER)
        self.look(not found, f"{name} has {len(found)} places where words run together, such as {found[:3]}")

    def break_it(self) -> None:
        """One bit flips, and the alarm goes off in the same moment. All 64 numbers have to work."""
        told = self.run("""(() => {
          const cells = [...document.querySelectorAll("#cells button")], answer = document.getElementById("answer");
          const got = [], before = answer.innerText, color = cell => getComputedStyle(cell).backgroundColor;
          for (const cell of cells) {
            const old = cell.textContent;
            cell.click();
            const caught = answer.classList.contains("caught") && answer.innerText.startsWith("Caught.");
            const seen = cell.className === "wrong" && cells.some(other => color(other) !== color(cell));
            const changed = cell.textContent !== old;
            cell.click();
            got.push([caught, seen, changed, answer.innerText.startsWith("All rows add up again")]);
          }
          return { before, got };
        })()""")
        self.look(told["before"].startswith("All rows add up."), f"the matrix begins with {told['before'][:40]!r}")
        good = sum(all(one) for one in told["got"])
        self.look(good == len(told["got"]) == 64, f"'Break it yourself' works for {good} of {len(told['got'])} numbers")

    def systems(self) -> None:
        """One system at a time, and every button that copies really copies its line."""
        names = self.run("[...document.querySelectorAll('#tabs button')].map(tab => tab.firstChild.data.trim())")
        self.look(names == SYSTEMS, f"the systems are {names}")
        panel, buttons = ".panel[data-system]:not([hidden])", 0
        for place, name in enumerate(names):
            self.run(f"document.getElementById('tabs').children[{place}].click()")
            stand = self.run("[...document.querySelectorAll('.panel[data-system]')]"
                             ".filter(one => one.offsetParent !== null).map(one => one.dataset.system)")
            self.look(stand == [name], f"after a press on {name}, these stand open: {stand}")
            self.run(f"document.querySelectorAll('{panel} details').forEach(one => {{ one.open = true; }})")
            count = self.run(f"document.querySelectorAll('{panel} .command button').length")
            buttons += count
            for number in range(count):
                self.copies(f"document.querySelectorAll('{panel} .command button')[{number}]",
                            f"{name}, button {number + 1}", "of.closest('.command').querySelector('code').textContent")
            self.run(f"document.querySelectorAll('{panel} details').forEach(one => {{ one.open = false; }})")
        there = self.run("document.getElementById('copy-link') !== null")
        if self.look(there, "no button that copies the link for another PC"):
            self.copies("document.getElementById('copy-link')", "the link for another PC", f"'{LIVE}/'")
        print(f"  {len(names)} systems, {buttons + there} buttons that copy")

    def copies(self, button: str, name: str, line: str) -> None:
        before = self.run(f"(() => {{ const of = {button}, was = of.innerText; of.click(); return was; }})()")
        right = until(lambda: self.run(f"{button}.innerText") == "Copied ✓", 1.5)
        self.look(right, f"{name}: the button says {self.run(f'{button}.innerText')!r} and not that it copied")
        if right and self.kind != "firefox":            # Firefox asks a person before a page may read what was copied
            self.look(self.run(f"(async () => {{ const of = {button}; return await navigator.clipboard.readText()"
                               f" === ({line}); }})()"), f"{name}: something else was copied")
        self.look(until(lambda: self.run(f"{button}.innerText") == before, 4), f"{name}: the button doesn't come back")

    def karo(self) -> None:
        """One voice in two languages, with the engineering one tap below, and no older promise left on the page."""
        said = self.run("[...document.querySelectorAll('#karo .said')].map(one => one.innerText)")
        self.look(len(said) == 2 and min(map(len, said), default=0) > 60, f"Karo gives {len(said)} answers")
        self.look(self.run("document.querySelectorAll('#karo .said[lang=hi]').length") == 1, "no answer in Hindi")
        self.look(self.run("document.querySelectorAll('#karo-tones').length") == 0, "there are tones to choose again")
        self.run("document.querySelector('#karo .deeper summary').click()")
        self.look(self.run("document.querySelector('#karo .deeper').open"), "the Engineering Breakdown stays shut")
        self.run("document.querySelector('#karo .deeper summary').click()")
        words = self.run("document.body.textContent")
        for old in OLD:
            self.look(old not in words, f"the page still says {old!r}")
        steps = self.run("[...document.querySelectorAll('#get .first')].map(one => one.querySelectorAll('li').length)")
        self.look(steps == [2] * len(SYSTEMS), f"the steps of the first launch are {steps}")

    def layers(self) -> None:
        """The explorer: five tabs, five cards each, and the whole list behind one press."""
        names = self.run("[...document.querySelectorAll('#layer-tabs button')].map(one => one.innerText)")
        if not self.look(names == LAYERS, f"the layers are {names}"):
            return
        for place, name in enumerate(LAYERS):
            self.run(f"document.querySelectorAll('#layer-tabs button')[{place}].click()")
            shown = self.run("[...document.querySelectorAll('#layers .layer')].filter(one => one.offsetParent !== null)"
                             ".map(one => [one.dataset.name, one.querySelectorAll('.came strong').length])")
            self.look(shown == [[name, 5]], f"after a press on {name}, the page shows {shown}")
        self.run("document.querySelectorAll('#layer-tabs button')[0].click()")
        rows = self.run("(document.querySelector('.drawer.all summary').click(), "
                        "[...document.querySelectorAll('.every li')].filter(one => one.offsetParent !== null).length)")
        self.look(rows == len(installed()["tests"]), f"the whole list shows {rows} tests")
        self.run("document.querySelector('.drawer.all summary').click()")

    def check(self, file: Path) -> str:
        """A real run: cancelled once, then whole. The saved file has to be the report, and valid."""
        from karoptimus.schemas.load import check
        press = "(globalThis.karoptimus = undefined, document.getElementById('start').click())"
        self.run(press)
        self.look(until(lambda: self.run("!document.getElementById('live').hidden"), 5), "the button starts nothing")
        time.sleep(2)
        self.run("document.getElementById('stop').click()")
        idle = "document.getElementById('module').hidden && !document.getElementById('start').disabled"
        self.look(until(lambda: self.run(idle), 20), "Cancel doesn't end it")
        self.run(press)
        if not self.look(until(lambda: self.run("globalThis.karoptimus !== undefined"), 150), "the check doesn't end"):
            return ""
        got = self.run("globalThis.karoptimus")
        if not self.look("error" not in got, f"the check broke off: {got.get('error')}"):
            return ""
        report = got["report"]
        faults = [fault for fault in report["detector_proof"]["faults"] if not fault["simulated"]]
        self.look(report["detector_proof"]["verified"] and [fault["caught"] for fault in faults] == [True] * 3,
                  "not 3 of 3 planted faults caught")
        of = {test["id"]: test for test in report["tests"]}
        self.look(set(of) == SIX, f"the tests are {sorted(of)}")
        blind = ("NO_ADAPTER", "NO_BASELINE")           # no WebGPU in this browser, and no run before this one
        unclear = {name: test.get("reason_code") for name, test in of.items()
                   if test["status"] == "NOT_CHECKED" and test.get("reason_code") not in blind}
        self.look(not unclear, f"no verdict: {unclear}")
        self.look(not [name for name in of if of[name]["status"] == "FAIL"], "a test failed on this machine", "WARN")
        print("  " + ", ".join(f"{name} {test['status']} {test.get('reason_code', '')}".strip()
                               for name, test in of.items()))
        asked = self.run("[...document.querySelectorAll('#next .calibrate .pill')].map(one => one.innerText)")
        math = [of[name]["status"] for name in ("GPU-01", "CPU-02", "RAM-01")]
        self.look(asked == ([] if "FAIL" in math else HELP), f"below the result, the ways to help are {asked}")
        title = self.run("document.querySelector('#verdict h2').innerText")
        self.look((title == "Your machine's math is spotless ✓") == (math == ["OK"] * 3), f"the verdict says {title!r}")
        print(f"  {title}")
        rows = self.run("(document.querySelector('#drawer summary').click(), document.getElementById('drawer').open"
                        " && document.querySelectorAll('#rows > tr').length)")
        self.look(rows == 6, f"the drawer for engineers shows {rows} tests")
        self.run("document.getElementById('save').click()")
        there = until(lambda: file.is_file() and file.stat().st_size > 1000, 15)
        if not self.look(there, "web_report.json isn't saved"):
            return ""
        time.sleep(0.5)
        text = file.read_text(encoding="utf-8")
        try:
            check("report", json.loads(text))
        except Exception as error:                  # any reason at all is worth telling
            self.look(False, f"web_report.json isn't valid: {error}")
        self.look(json.loads(text) == report, "the saved file isn't the report that the page shows")
        return text

    def own_report(self, text: str) -> None:
        """Both kinds of reports open, and a file that is none is refused in plain words."""
        ours, app, none = (self.folder / name for name in ("web_report.json", "report.json", "notes.json"))
        ours.write_text(text, encoding="utf-8")
        with zipfile.ZipFile(ROOT / "tests/fixtures/rtx4090_pulse.zip") as bundle:             # a real run, scrubbed
            app.write_bytes(bundle.read("report.json"))
        none.write_text('{"hello": 1}', encoding="utf-8")
        self.run("(document.querySelector('.drawer.own').open = true)")
        for file in (ours, app):
            report = json.loads(file.read_text(encoding="utf-8"))
            self.run("document.getElementById('own').replaceChildren()")
            self.browser.choose_file("#file", file)
            self.look(until(lambda: self.run("document.querySelectorAll('#own tbody tr').length") > 0, 5),
                      f"{file.name} isn't shown")
            line, rows, whole = self.run("(own => [own.querySelector('.verdict')?.innerText ?? '',"
                                         " own.querySelectorAll('tbody tr').length, own.innerText])"
                                         "(document.getElementById('own'))")
            names = [human_name(test["id"]) for test in report["tests"]]
            self.look(line and report["verdict"]["line"] in whole and rows == len(names) and "undefined" not in whole
                      and all(name in whole for name in names),
                      f"{file.name} is shown as {line[:80]!r} with {rows} tests")
        self.browser.choose_file("#file", none)
        self.look(until(lambda: "can't be shown" in self.run("document.getElementById('own').innerText"), 5),
                  "a file that is no report isn't refused")

    def quiet(self) -> None:
        """No errors, no failed requests, and nobody else was asked."""
        complaints, refused, asked = self.browser.complaints(), self.browser.refused(), self.browser.addresses()
        others = [place for place in asked if not place.startswith((self.home, "blob:", "data:", "about:"))]
        for found, name in ((complaints, "errors in the console or against the page's own rules"),
                            (refused, "failed requests"), (others, "requests to other servers")):
            self.look(not found, f"{len(found)} {name}: {sorted(set(found))[:3]}")
        print(f"  {len(asked)} requests, {len(others)} to others, {len(refused)} failed, {len(complaints)} complaints")


# ---- What is inside the finished apps ----

def archives(seen: dict[str, dict], report: Report) -> None:
    """Fetches each app that the page offers, compares it with the published list, and looks for Karo's engine."""
    offered = {place.rpartition("/")[2]: place for place in seen if place.endswith(ARCHIVES)}
    report.look(set(offered) == set(ARCHIVES), "/", f"the page offers {sorted(offered)}")
    for name, place in offered.items():
        with urllib.request.urlopen(f"{place.rpartition('/')[0]}/SHA256SUMS.txt", timeout=120) as answer:
            sums = {file: one for one, file in (line.split() for line in answer.read().decode().splitlines())}
        with tempfile.NamedTemporaryFile(suffix=name) as file:
            with urllib.request.urlopen(place, timeout=120) as answer:
                shutil.copyfileobj(answer, file)
            file.seek(0)
            same = hashlib.file_digest(file, "sha256").hexdigest() == sums.get(name)
            report.look(same, name, "not the published checksum")
            file.seek(0)
            if name.endswith((".zip", ".apk")):
                inside = zipfile.ZipFile(file).namelist()
            else:
                with tarfile.open(fileobj=file) as archive:
                    inside = archive.getnames()
        engine, models = any(map(ENGINE.search, inside)), sum(one.endswith(".gguf") for one in inside)
        report.look(engine, name, "Karo's engine isn't inside")
        print(f"  {name}: {len(inside)} files, checksum {'right' if same else 'WRONG'}, Karo's engine "
              f"{'inside' if engine else 'missing'}, {models} models")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--home", default=LIVE, help="the address of the site, without a slash at the end")
    parser.add_argument("--folder", type=Path, help="a folder with the whole site, served from this computer")
    parser.add_argument("--browsers", default="chrome,firefox", help="chrome, firefox, both with a comma, or none")
    parser.add_argument("--archives", action="store_true")
    parser.add_argument("--pictures", type=Path, help="a folder for a picture of every page in every size")
    asked = parser.parse_args()
    (ROOT / "out").mkdir(exist_ok=True)
    if asked.pictures:
        asked.pictures.mkdir(parents=True, exist_ok=True)
    report, start = Report(), time.monotonic()
    with try_web.served(asked.folder) if asked.folder else contextlib.nullcontext(asked.home) as home:
        print(f"{home}\n\nLinks and files")
        seen = links(home, report)
        readme(report, not asked.folder)
        if asked.archives:
            print("\nThe finished apps")
            archives(seen, report)
        for kind in [one for one in asked.browsers.split(",") if one != "none"]:
            print(f"\nThe way of a visitor, in {kind}")
            there = shutil.which("firefox") if kind == "firefox" else try_web.find_browser()
            if report.look(there, kind, "isn't on this computer", "WARN"):
                with tempfile.TemporaryDirectory(prefix="audit-", dir=ROOT / "out") as folder, opened(kind) as browser:
                    Visitor(browser, kind, home, report, Path(folder), asked.pictures).way()
    print(f"\n{report.good} checks right, {len(report.failed)} failed, {len(report.bad) - len(report.failed)} to look "
          f"at by hand, in {time.monotonic() - start:.0f} s")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
