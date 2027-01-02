"""The website: that it loads and sends nothing, that it says the same as the project, and that its check is right.

The tests with a browser are marked `live`. They need one of the Chrome family, which every machine of GitHub has.
"""

import contextlib
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
import yaml

import karoptimus
from karoptimus.adapters.shared import models
from karoptimus.engine import diagnostics, matcher, roofline
from karoptimus.engine import judge as judging
from karoptimus.registry.load import installed
from karoptimus.registry.models import installed_models, shape
from karoptimus.schemas.load import check

ROOT = Path(__file__).parents[1]
WEB = ROOT / "web"
sys.path.insert(0, str(ROOT / "tools"))
import audit_live_site  # noqa: E402
import build_web  # noqa: E402
import clean_room  # noqa: E402
import sample_report  # noqa: E402
import site_frame  # noqa: E402
import try_web  # noqa: E402

PAGES = sorted(path.name for path in WEB.glob("*.html") if path.name != "sample-report.html")
SCRIPTS = sorted((WEB / "js").glob("*.js"))
TEXTS = [path for path in WEB.rglob("*") if path.suffix in (".html", ".js", ".css", ".wgsl", ".wat", ".svg")]
LAYERS = yaml.safe_load((ROOT / "tools/layers.yaml").read_text(encoding="utf-8"))
SIX = {"GPU-01", "VRAM-04", "CPU-02", "RAM-01", "COOL-01", "AI-01"}


class Seen(HTMLParser):
    """Every tag with its attributes, and the text."""

    def __init__(self, page: str) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.feed((WEB / page).read_text(encoding="utf-8"))

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def all(self, tag: str) -> list[dict]:
        return [attributes for name, attributes in self.tags if name == tag]


def plain(piece: str) -> str:
    """What somebody reads of a piece of a page."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", piece))).strip()


# ---- Nothing from others, nothing to others ----

@pytest.mark.parametrize("page", PAGES)
def test_a_page_loads_only_its_own_files(page):
    seen = Seen(page)
    loaded = [attributes[key] for tag, attributes in seen.tags for key in ("src", "srcset", "poster", "data", "action")
              if attributes.get(key)] + [link["href"] for link in seen.all("link")]
    own = [f"https://karoptimus.com/{'' if page == 'index.html' else page}"]       # its address, and nothing to load
    assert own == [link["href"] for link in seen.all("link") if link["rel"] == "canonical"]
    loaded = [place for place in loaded if place not in own]
    assert loaded and all(place.startswith("./") and (WEB / place).is_file() for place in loaded), loaded
    assert not [attributes for _, attributes in seen.tags if "style" in attributes
                or any(name.startswith("on") for name in attributes)]
    assert all(script.get("src") for script in seen.all("script")), "no script inside a page"


@pytest.mark.parametrize("page", PAGES)
def test_a_page_forbids_itself_every_connection(page):
    seen = Seen(page)
    (rules,) = [meta["content"] for meta in seen.all("meta") if meta.get("http-equiv") == "Content-Security-Policy"]
    told = dict(rule.strip().split(" ", 1) for rule in rules.split(";"))
    assert told["default-src"] == told["connect-src"] == told["base-uri"] == told["form-action"] == "'none'"
    assert set(" ".join(told.values()).split()) <= {"'none'", "'self'", "'wasm-unsafe-eval'"}
    first = [attributes for tag, attributes in seen.tags if tag in ("meta", "link", "script")][:2]
    assert "charset" in first[0] and "http-equiv" in first[1], "the rules have to come before anything that loads"
    assert told["script-src"].startswith("'self'" if seen.all("script") else "'none'")


def test_no_script_knows_how_to_send_or_to_remember():
    forbidden = re.compile(r"\bfetch\s*\(|XMLHttpRequest|sendBeacon|WebSocket|EventSource|WebTransport|RTCPeer"
                           r"|importScripts|localStorage|sessionStorage|indexedDB|document\.cookie|\beval\s*\("
                           r"|new Function|innerHTML|outerHTML|insertAdjacentHTML|document\.write|serviceWorker")
    for path in SCRIPTS:
        text = path.read_text(encoding="utf-8")
        assert not forbidden.search(text), path.name
        assert all(name.startswith("./") for name in re.findall(r'(?:from|import)\s+"([^"]+)"', text)), path.name


def test_the_style_loads_nothing():
    assert not re.search(r"url\(|@import|https?:", (WEB / "css/site.css").read_text(encoding="utf-8"))


def test_links_lead_somewhere_and_foreign_ones_only_to_known_places():
    known = ("https://github.com/TheMLEngineer/karoptimus", "https://docs.github.com/en/site-policy/",
             "https://karoptimus.com/privacy.html", "https://karoptimus.com/terms.html",
             "mailto:hello@karoptimus.com", "mailto:privacy@karoptimus.com",
             "./portfolio/")        # the page about the person who made this lives in the repository of the site
    for page in PAGES:
        for link in Seen(page).all("a"):
            place, _, spot = link["href"].partition("#")
            if place.startswith(known):
                continue
            file = place if place != "./" else "index.html"         # the way home
            assert not place or place.startswith("./") and (WEB / file).is_file(), f"{page}: {place}"
            if spot:
                there = Seen(file.removeprefix("./") or page)
                assert spot in {attributes.get("id") for _, attributes in there.tags}, f"{page}: #{spot}"


def test_the_site_works_in_any_folder():
    """https://karoptimus.com/ and localhost:8080 get the same files. So no address may begin at the root."""
    for path in TEXTS:
        text = path.read_text(encoding="utf-8")
        found = re.findall(r"""(?:href|src|from|import|URL\()\s*[=(]?\s*["'](/[^"']*)""", text)
        assert not found, f"{path.name}: {found}"
    assert not re.search(r"location\.(origin|pathname)", "".join(path.read_text(encoding="utf-8") for path in SCRIPTS))


def test_no_page_loads_from_a_foreign_address():
    """Outside of links and commands to copy, no page and no script holds a web address."""
    for path in [*SCRIPTS, WEB / "css/site.css"]:
        if path.name != "generated.js":         # the commands of the guide
            assert not re.search(r"https?://", path.read_text(encoding="utf-8")), path.name
    for page in PAGES:
        # Links, commands, and what a messenger reads for its preview. A browser loads none of them.
        quiet = r'<pre>.*?</pre>|<a [^>]*>|<meta (?:property|name)="(?:og|twitter):[^>]*>|<link rel="canonical"[^>]*>'
        text = re.sub(quiet, "", (WEB / page).read_text(encoding="utf-8"), flags=re.DOTALL)
        found = set(re.findall(r"https?://[^\s\"'<]+", text))
        assert not found, f"{page}: {found}"


def test_a_shared_link_shows_a_title_and_a_picture():
    for page in PAGES:
        told = {meta.get("property") or meta.get("name"): meta.get("content") for meta in Seen(page).all("meta")}
        assert told["og:title"] and told["og:description"] and told["twitter:card"] == "summary_large_image"
        assert told["og:url"] == f"https://karoptimus.com/{'' if page == 'index.html' else page}"
        # A messenger needs the whole address. The file is the one next to the page.
        assert told["og:image"] == told["twitter:image"] == "https://karoptimus.com/og-card.png"
        assert (told["og:image:width"], told["og:image:height"]) == ("1200", "630")
        assert "Test your machine. Before you trust its AI." in told["og:image:alt"]
        icons = {link["rel"]: link["href"] for link in Seen(page).all("link")}
        assert (icons["icon"], icons["apple-touch-icon"]) == ("./favicon.svg", "./apple-touch-icon.png")
    assert audit_live_site.png_size((WEB / "og-card.png").read_bytes()) == (1200, 630)
    assert audit_live_site.png_size((WEB / "apple-touch-icon.png").read_bytes()) == (180, 180)
    assert (WEB / "robots.txt").read_text(encoding="utf-8") == "User-agent: *\nAllow: /\n"


def test_the_old_addresses_lead_to_the_new_ones():
    """The site was at /check/ in its first days. Whoever saved that address still arrives."""
    for name in ("index.html", "privacy.html", "sample-report.html"):
        seen, to = Seen(f"check/{name}"), "" if name == "index.html" else name
        (told,) = [meta["content"] for meta in seen.all("meta") if meta.get("http-equiv") == "refresh"]
        assert told == f"0; url=../{to}" and [link["href"] for link in seen.all("a")] == [f"../{to}"]
        assert {link["rel"]: link["href"] for link in seen.all("link")} == {
            "canonical": f"https://karoptimus.com/{to}", "icon": "data:,"}
        assert (WEB / (to or "index.html")).is_file() and not seen.all("script")


def test_the_check_begins_with_one_button_and_asks_nothing():
    seen, page = Seen("index.html"), (WEB / "index.html").read_text(encoding="utf-8")
    text = plain(page)
    assert "Test your machine. Before you trust its AI." in text and "Test My Machine" in text
    assert not seen.all("select") and not seen.all("form")
    assert [field["type"] for field in seen.all("input")] == ["file"], "only for a report that somebody already has"
    code = "".join(path.read_text(encoding="utf-8") for path in SCRIPTS)
    assert not re.search(r'el\("(?:select|input|form)"', code) and "Choose it here" not in page + code
    assert "KarOptimus 1.0" not in text
    for told in ("Source-Available · Free for Personal Use ( PolyForm-Noncommercial-1.0.0 )", "hello@karoptimus.com",
                 "Built by Karthikeyan Muthu", "Portfolio ›",
                 "Tested on a real Android phone & emulators · API 36, 16 KB verified · Google Play Closed Test next.",
                 "Download anyway", "Uninstall", "./install.sh", "uninstall.sh"):
        assert told in text, told


def test_the_page_tells_its_story_in_order():
    """First the check, then what it's good for, why to believe it, the proof, every layer, and the downloads."""
    text = plain((WEB / "index.html").read_text(encoding="utf-8").partition("<main")[2])
    places = [text.find(part) for part in audit_live_site.STORY]
    assert -1 not in places and places == sorted(places), dict(zip(audit_live_site.STORY, places, strict=True))
    assert "Private AI. Free forever." in text and "₹" not in text


@pytest.mark.parametrize("page", [*PAGES, "sample-report.html"])
def test_no_two_words_run_together(page):
    """A box around a text is nothing to somebody who hears the page, and nothing to a search engine."""
    assert not audit_live_site.Page((WEB / page).read_text(encoding="utf-8")).mashed
    if page == "index.html":
        assert "All layers on the card — 497 tok/s" in plain((WEB / page).read_text(encoding="utf-8"))


def test_what_karo_says_on_the_page_are_its_own_words():
    """The two answers stand uncut in the case study, with their questions, and the facts are the ones of the run."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    study = (ROOT / "docs/case-studies.md").read_text(encoding="utf-8").partition("\n## 5. ")[2]
    study = study.partition("\n## 6. ")[0]
    box = page[page.index('id="karo"'):page.index("<!-- end karo -->")]
    asked, said = (re.findall(rf'<p class="{kind}"[^>]*>(.*?)</p>', box) for kind in ("asked", "said"))
    assert len(asked) == len(said) == 2
    for question, answer, language in zip(asked, said, ("English", "Hindi"), strict=True):
        assert f"> {unescape(question)}\n" in study and f"**{language}.** {unescape(answer)}\n" in study
    assert box.count('lang="hi"') == 2, "a screen reader has to know"
    told = plain(box)
    for fact in ("Meet Karo. Your calm offline engineer.", "Engineering Breakdown", "100 °C", "0 connections",
                 "af_bella", "hf_alpha", "COOL-03", "0 in 98 looks", "Hinglish"):
        assert fact in told, fact
    assert "39 and 59 times" in study and 39 + 59 == 98


def test_no_older_promise_is_left():
    """What version 1.2.5 took away or repaired isn't told any more, neither on the website nor in the README."""
    for file in (*WEB.glob("*.html"), *WEB.glob("js/*.js"), ROOT / "README.md"):
        text = file.read_text(encoding="utf-8")
        for old in ("machines calibrated", "Three voices", "karo-tones", "Calm |", "like a coach",
                    "By Hand)", "only run on emulators", "a real phone comes next", "all the graphics memory back",
                    "v1.2.4"):
            assert old not in text, f"{file.name}: {old}"
        assert not re.search(r"\b1 of 10\b", text), file.name


def test_nobody_panics_at_the_first_launch():
    """Two steps for each system, in a box above the checksum, and why it asks. None of them needs sudo."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    for system, words in (("linux", ("./install.sh", "without <code>sudo</code>")),
                          ("windows", ("SmartScreen once", "More info", "Run anyway")),
                          ("macos", ("once on first open", "Privacy &amp; Security", "Open Anyway")),
                          ("android", ("Allow from this source", "Install", "API 36, 16 KB verified"))):
        panel = page.partition(f'id="get-{system}"')[2].partition('<div class="panel"')[0]
        box = panel.partition('<aside class="first"')[2].partition("</aside>")[0]
        assert "First launch? 2 quick steps" in box and box.count("<li>") == 2, system
        assert all(word in panel for word in words), system
        assert panel.index("</aside>") < panel.index("Compare the checksum") < panel.index('class="life"')


def test_the_rules_for_servers_are_the_same_for_every_host():
    """_headers is for Cloudflare Pages and Netlify, vercel.json for Vercel. Neither may be weaker than it says."""
    lines = (WEB / "_headers").read_text(encoding="utf-8").splitlines()
    place = lines.index("/sample-report.html")
    told, sample = (dict(line.strip().split(": ", 1) for line in part if line.startswith("  ") and "!" not in line)
                    for part in (lines[:place], lines[place:]))
    rule, other = json.loads((WEB / "vercel.json").read_text(encoding="utf-8"))["headers"]
    assert {one["key"]: one["value"] for one in rule["headers"]} == told and "/*" in lines
    assert {one["key"]: one["value"] for one in other["headers"]} == told | sample
    # Only the sample report may carry its own style, because it's one file. In exchange it may not run anything.
    assert "  ! Content-Security-Policy" in lines[place:] and sample.keys() == {"Content-Security-Policy"}
    assert "script" not in sample["Content-Security-Policy"]
    assert "default-src 'none'" in sample["Content-Security-Policy"]
    assert not re.match(rule["source"] + "$", "/sample-report.html")
    assert re.match(other["source"] + "$", "/sample-report.html")
    assert all(re.match(rule["source"] + "$", page) for page in ("/", "/terms.html", "/js/check.js"))
    rules = dict(part.strip().split(" ", 1) for part in told["Content-Security-Policy"].split(";"))
    for name in ("default-src", "connect-src", "base-uri", "form-action", "frame-ancestors"):
        assert rules[name] == "'none'"
    assert "'unsafe-inline'" not in rules["script-src"] and "http" not in told["Content-Security-Policy"]
    assert told["X-Content-Type-Options"] == "nosniff" and told["Referrer-Policy"] == "no-referrer"
    assert rules["style-src"] == "'self'" and told["X-Frame-Options"] == "DENY"
    assert told["Strict-Transport-Security"] == "max-age=63072000; includeSubDomains; preload"
    assert all(f"{one}=()" in told["Permissions-Policy"] for one in ("camera", "microphone", "geolocation"))


def test_the_terms_say_what_they_have_to():
    """Somebody may have read them only here, so each point has to be there, and every door has to lead to them."""
    terms, page = ((place).read_text(encoding="utf-8") for place in (ROOT / "docs/TERMS.md", WEB / "terms.html"))
    for words in ('"AS IS", without warranty of any kind', "at your own risk", "overclocked or badly cooled",
                  "power strips (PDUs)", "over SSH", "management controllers", "maintenance window",
                  "medical devices, aircraft, vehicles", "You are responsible", "straight from Hugging Face",
                  "None of these companies and organizations has checked, approved or recommended KarOptimus",
                  "OCPTV-compatible"):
        assert words in terms and unescape(words) in unescape(re.sub(r"<[^>]+>", "", page)), words
    assert 'href="./terms.html"' in (WEB / "index.html").read_text(encoding="utf-8")
    assert "docs/TERMS.md" in (ROOT / "README.md").read_text(encoding="utf-8")
    assert diagnostics.TERMS == "https://karoptimus.com/terms.html"


def test_nothing_of_ours_claims_to_be_recommended_by_somebody():
    never = re.compile(r"(?i)\b(?:endorsed|certified|approved|recommended|reviewed|official(?:ly)?) "
                       r"(?:\w+ )?(?:by|partner of) (?:apple|google|nvidia|amd|intel|anthropic|microsoft|"
                       r"(?:the )?open compute)")
    for path in (*TEXTS, ROOT / "README.md", ROOT / "NOTICE", *(ROOT / "docs").rglob("*.md"),
                 *(ROOT / "karoptimus/shells").rglob("*.py")):
        assert not never.search(path.read_text(encoding="utf-8")), path


def test_every_json_of_a_stranger_goes_through_one_door():
    """`plain_json` leaves out the names that could change how all objects of the page behave."""
    code = {path.name: path.read_text(encoding="utf-8") for path in SCRIPTS if path.name != "generated.js"}
    assert sum(text.count("JSON.parse(") for text in code.values()) == 1 and "NEVER.has(name)" in code["ocptv.js"]
    assert '["__proto__", "constructor", "prototype"]' in code["ocptv.js"] and "plain_json(text)" in code["viewer.js"]


def test_every_action_of_github_is_pinned_to_one_commit():
    for path in (ROOT / ".github/workflows").glob("*.yml"):
        for name in re.findall(r"uses: (?!\./)(\S+)", path.read_text(encoding="utf-8")):
            assert re.fullmatch(r"actions/[\w-]+@[0-9a-f]{40}", name), f"{path.name}: {name}"


def test_no_private_word_and_no_word_we_never_say():
    never = re.compile(r"/home/|certified|healthy|data center ready", re.IGNORECASE)
    # One headline says it, of checks and not of a machine: "All 14 checks healthy — 1 normal note".
    # One word stands at the very top of a report whose checks found nothing. Only there, and only so.
    ordered = re.compile(r"checks healthy — 1 normal note(:|&#58;) |"
                         r'<p class="pill word good"><i aria-hidden="true">✓</i> <b>HEALTHY</b> </p>')
    for path in TEXTS:
        text = path.read_text(encoding="utf-8")
        assert text.count("HEALTHY") == (path == WEB / "sample-report.html"), path
        assert not never.search(ordered.sub("", text)), path.name


# ---- The same as in the project ----

def test_the_generated_parts_are_fresh():
    assert (WEB / "js/generated.js").read_text(encoding="utf-8") == build_web.content()
    for name in ("privacy", "terms"):
        assert (WEB / f"{name}.html").read_text(encoding="utf-8") == build_web.legal(name)
    assert (WEB / "index.html").read_text(encoding="utf-8") == build_web.front()


def test_the_same_bar_stands_on_every_page():
    """One sign of the page that is open, the K that leads home, and no second way to write it."""
    here = {"index.html": site_frame.FRONT, "privacy.html": site_frame.OTHER, "terms.html": site_frame.OTHER,
            "sample-report.html": site_frame.SAMPLE}
    for name, page in here.items():
        text = (WEB / name).read_text(encoding="utf-8")
        sign = site_frame.sign() if page == site_frame.SAMPLE else ""
        assert site_frame.bar(page, sign=sign) in text and site_frame.foot(page) in text and text.count("<nav") >= 1
        assert (site_frame.back() in text) == (page != site_frame.FRONT)
        bar = text.partition('<header class="bar">')[2].partition("</header>")[0]
        assert re.findall(r">([^<>]+)</(?:a|span)>", bar) == [
            "KarOptimus", "Home", "How it works", "Proof", "Portfolio", "Download"]
        assert bar.count("aria-current") == (page != site_frame.OTHER)
    # The same for the page about the maker, which lies in the repository of the website.
    assert '<a class="place" href="../portfolio/" aria-current="page">' in site_frame.bar(site_frame.PORTFOLIO, "../")
    # No menu to open on a phone, and nothing hidden but the word that the K says already.
    rules = site_frame.style()
    assert "backdrop-filter: saturate(180%) blur(20px)" in rules and "url(" not in rules and "http" not in rules


def test_every_layer_shows_what_was_measured():
    """Five tabs with five cards. Each result stands word for word in the case study, with the run it comes from, and
    a note is shown as a note."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    study = (ROOT / "docs/case-studies.md").read_text(encoding="utf-8").partition("\n## 7. ")[2]
    assert [tab["title"] for tab in LAYERS] == [
        "Compute & Math", "Memory & Speed", "Cooling & Power", "Storage & Links", "Privacy & AI"]
    known = {test["id"] for test in installed()["tests"]}
    cards = [card for tab in LAYERS for card in tab["cards"]]
    assert all(len(tab["cards"]) == 5 for tab in LAYERS) and len({card["id"] for card in cards} & known) == 25
    shown = dict(re.findall(r'<li data-test="([A-Z0-9-]+)">(.*?)</li>', page))
    rows = {row.split(" | ")[0].strip("| "): row.split(" | ") for row in study.splitlines() if row.startswith("| ")}
    for card in cards:
        verdict, said = card.get("status", "OK"), plain(shown[card["id"]])
        assert said == " ".join((card["title"], card["what"], card["why"], {"OK": "OK", "NOTE": "Note"}[verdict],
                                 card["result"], card["of"]))
        assert rows[card["id"]][1:3] == [verdict, f'{card["result"]}, {card["of"]}'], card["id"]
        assert f'class="status {verdict}"' in shown[card["id"]]
    assert "#7-every-layer-once-december-2026" in page and study.startswith("Every layer once, December 2026\n")


def test_all_checks_can_be_browsed():
    """The quiet list for engineers: every test once, by its plain name, and the six that a browser can run."""
    listed = (WEB / "index.html").read_text(encoding="utf-8").partition("<!-- every -->")[2].partition("<!-- end")[0]
    rows = re.findall(r"<li>(.*?)</li>", listed)
    tests = installed()["tests"]
    assert len(rows) == len(tests) == 71 and "Browse all 71 checks" in plain((WEB / "index.html").read_text("utf-8"))
    for test, row in zip(tests, rows, strict=True):
        assert plain(row).startswith(f'{test["human_name"]} {test["id"]} {test["plain_what"]}')
        assert ("Runs in your browser too." in row) == (test["id"] in SIX)


def test_nobody_is_pushed_to_help():
    """Two ways to help, once on the page and once more after a good check. Both are links, and money is never one."""
    page = (WEB / "index.html").read_text(encoding="utf-8")
    box = page.partition('id="calibrate"')[2].partition("</aside>")[0]
    links = re.findall(r'<a class="pill quiet" href="([^"]+)">([^<]+)</a>', box)
    assert links == [("https://github.com/TheMLEngineer/karoptimus", "★ Star KarOptimus on GitHub"),
                     ("https://github.com/TheMLEngineer/karoptimus/issues/new?template=hardware_report.md",
                      "Share Report ›")]
    assert "Building the world's first open hardware-trust standard." in plain(box)
    assert "Help grow the verified device library." in plain(box) and "<progress" not in box
    assert (ROOT / ".github/ISSUE_TEMPLATE/hardware_report.md").is_file()
    assert not clean_room.selling(plain(page)) and not re.search(r"donat|tip jar|sponsor", page, re.IGNORECASE)


def test_the_flow_chart_is_the_one_of_the_spec():
    """The page has it in fewer colours and in the same size, and small enough for a phone."""
    shown = (WEB / "KarOptimus-flow-chart.webp").read_bytes()
    whole = (ROOT / "spec/KarOptimus-flow-chart.png").read_bytes()
    assert shown[:4] == b"RIFF" and shown[8:16] == b"WEBPVP8L" and len(shown) < 220_000
    bits = int.from_bytes(shown[21:25], "little")
    assert ((bits & 0x3FFF) + 1, (bits >> 14 & 0x3FFF) + 1) == audit_live_site.png_size(whole)
    assert "KarOptimus-flow-chart.webp" in (WEB / "index.html").read_text(encoding="utf-8")


def test_the_numbers_of_the_front_page_are_the_measured_ones():
    page = plain((WEB / "index.html").read_text(encoding="utf-8"))
    study = (ROOT / "docs/case-studies.md").read_text(encoding="utf-8")
    for number in ("23,275", "49.3", "52.0", "497", "202", "83", "5.5%"):
        assert number in page and number in study, number
    assert round(100 * (52.0 / 49.3 - 1), 1) == 5.5 and round(497 / 83) == 6 and "6× slower" in page
    # How often NIC-05 looked, with the run that it belongs to
    for text in (page, study, (ROOT / "README.md").read_text(encoding="utf-8")):
        assert "346 looks" in text and "every 50 ms" in text
    assert "one RTX 4090 laptop" in page and "ten machines" in page, "how little that is has to stand there too"


def anchors(text: str) -> set[str]:
    """The addresses that GitHub gives to the headings of a page."""
    heads = re.findall(r"^#+ (.+)$", text, re.MULTILINE)
    return {re.sub(r"[^\w\- ]", "", head.lower()).replace(" ", "-") for head in heads}


def test_every_link_and_picture_of_the_readme_is_there():
    """The live ones are looked up by tools/audit_live_site.py. Here: each file, each heading, and each version."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    found = set(re.findall(r"\]\(([^)\s]+)\)", text)) | set(re.findall(r'(?:src|href)="([^"]+)"', text))
    here = sorted(link for link in found if not link.startswith(("https://", "mailto:")))
    assert len(here) > 12
    for link in here:
        place, _, heading = link.partition("#")
        assert (ROOT / place).is_file() and not place.startswith(("out/", "/", "..")), link
        assert not heading or heading in anchors((ROOT / place).read_text(encoding="utf-8")), link
    pictures = re.findall(r'<img src="([^"]+)"([^>]*)>', text)
    assert [place for place, _ in pictures] == ["assets/k_mark.svg", "docs/assets/readme_hero.png",
                                               "docs/assets/readme_app_preview.png", "spec/KarOptimus-flow-chart.png"]
    for place, words in pictures:
        assert re.search(r'alt="[^"]{12,}"', words), f"{place} says nothing to somebody who can't see it"
    assert audit_live_site.png_size((ROOT / "docs/assets/readme_hero.png").read_bytes()) == (1280, 640)
    assert audit_live_site.png_size((ROOT / "docs/assets/readme_app_preview.png").read_bytes())[0] >= 1600
    releases = [link for link in found if "/releases/" in link]
    assert len(releases) >= 5 and all(f"/v{karoptimus.__version__}" in link for link in releases)
    assert not any(word in text for word in ("shields.io", "badge.svg", "camo.")), "no wall of badges"
    assert text.index("<h1") < text.index("readme_hero") < text.index("## Why it exists") < text.index("app_preview") \
        < text.index("## Proven on real silicon") < text.index("## Get started") < text.index("## Under the hood") \
        < text.index("## Help grow") < text.index("Built by")


def test_no_guide_names_a_version_that_nobody_can_get():
    """This repository begins with one release. A link to an older one would lead nowhere."""
    files = [ROOT / "NOTICE", *ROOT.glob("*.md"), *(ROOT / "docs").rglob("*.md"), *WEB.glob("*.html"),
             *(ROOT / ".github").rglob("*.yml"), *(ROOT / ".github").rglob("*.md"), ROOT / "spec/MASTER_SPEC_MATRIX.md"]
    assert len(files) > 15
    for file in files:
        text = file.read_text(encoding="utf-8")
        old = re.search(r"\b(?:v|[Vv]ersion )(?:0\.\d|1\.[01])\.\d+|milestone-\d", text)
        assert not old, f"{file.name}: {old[0]}"
        assert not re.search(r"karoptimus/(?:actions/runs|commit|pull)/", text), f"{file.name}: a run of the past"


def test_every_command_of_the_download_page_is_in_the_guide():
    page, guide = (path.read_text(encoding="utf-8") for path in (WEB / "index.html", ROOT / "docs/INSTALL.md"))
    told = [line.replace("&amp;", "&") for line in re.findall(r"<pre><code>(.*?)</code></pre>", page)]
    ours = [line for line in told if "karoptimus" in line or "SHA256SUMS" in line]
    assert len(ours) == 3 * 3 + 1, "a PC: for engineers, to install, and the checksum. A phone: the last"
    for line in ours:
        for system in ("windows", "macos"):
            if " karoptimus run " in line:
                line = line.replace(f"karoptimus[{system}]", "karoptimus[linux]")
        assert line in guide, line
    assert f"Version {karoptimus.__version__}" in page
    assert set(re.findall(r"karoptimus-(\d+\.\d+\.\d+)-py3", page)) == {karoptimus.__version__}
    # The finished apps: the same names here and in the guide.
    release = f"https://github.com/TheMLEngineer/karoptimus/releases/download/v{karoptimus.__version__}/"
    links = {link["href"].removeprefix(release) for link in Seen("index.html").all("a") if release in link["href"]}
    assert links == {"karoptimus-linux-x64.tar.gz", "karoptimus-windows-x64.zip", "karoptimus-macos-arm64.zip",
                     "karoptimus-android.apk", "SHA256SUMS.txt"}
    build = (ROOT / ".github/workflows/desktop.yml").read_text(encoding="utf-8")
    build += (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
    build += (ROOT / "packaging/sign_android.sh").read_text(encoding="utf-8")
    assert all(name in guide and name in build for name in links)


def test_the_policy_names_every_server_that_the_program_knows():
    policy, page = (path.read_text(encoding="utf-8") for path in (ROOT / "docs/PRIVACY.md", WEB / "privacy.html"))
    for host in ("www.cloudflare.com", "www.google.com", "pypi.org", "files.pythonhosted.org", "huggingface.co",
                 "github.com", "abetlen.github.io", "karoptimus.com"):
        assert f"`{host}`" in policy and f"<code>{host}</code>" in page
    code = "".join(path.read_text(encoding="utf-8") for folder in ("karoptimus",) for path in
                   (ROOT / folder).rglob("*") if path.suffix in (".py", ".yaml"))
    hosts = {host.replace("\\", "") for host in re.findall(r"https://([\w\\.-]+\.[a-z]+)/", code)}
    assert hosts <= {"www.cloudflare.com", "www.google.com", "pypi.org", "huggingface.co", "github.com",
                     "abetlen.github.io", "karoptimus.com"}, hosts
    assert models.URL.startswith("https://huggingface.co/")
    for word in ("--offline", "SYS-06", "NIC-01", "NIC-03", "NIC-05", "Flet", "SHA-256", "no analytics", "no ads"):
        assert word in policy


def test_the_sample_report_is_scrubbed_and_loads_nothing():
    from karoptimus.report import html
    page = (WEB / "sample-report.html").read_bytes()
    ours = (ROOT / "docs/sample_rtx4090_report.html").read_bytes()
    assert html.is_safe(ours) and b"href=" not in ours and page == sample_report.for_a_server(ours)
    text = page.decode("utf-8")
    # The rules of the page are the strict ones of the report, and it loads nothing: its links are only for a press.
    assert html.CSP_LINE in text and "url(" not in text and not re.search(r"<(?:script|img|iframe)|@import", text)
    assert re.findall(r"<link [^>]*>", text) == ['<link rel="icon" href="data:,">']
    assert "prefers-color-scheme" not in text, "one look for the whole website"
    assert "RTX 4090" in text
    programs = re.findall(r"(?:also on the card|most memory): ([^<]*)", unescape(text))
    assert programs and all(re.fullmatch(r"a program [\d.]+ GB(, a program [\d.]+ GB)*", told) for told in programs)
    assert karoptimus.__version__ in text


def test_the_assembler_makes_a_module_and_refuses_what_it_doesnt_know():
    text = (WEB / "wasm/kernels.wat").read_text(encoding="utf-8")
    made = build_web.assemble(text)
    assert made[:8] == b"\0asm\x01\0\0\0" and made == build_web.assemble(text)
    assert all(name in made for name in (b"memory", b"gemm", b"fill", b"wrong_bits", b"read"))
    with pytest.raises(KeyError):
        build_web.assemble(text.replace("i32x4.add", "i32x4.sub"))
    for value in (0, 1, -1, 63, 64, -64, -65, 127, 128, 16384, -(2 ** 31), 2 ** 31 - 1):
        data, back, shift = build_web.signed(value), 0, 0
        for byte in data:
            back, shift = back | (byte & 0x7F) << shift, shift + 7
        assert (back - (1 << shift) if data[-1] & 0x40 else back) == value


# ---- In a real browser ----

@pytest.fixture(scope="module")
def browser():
    program = try_web.find_browser()
    if not program:
        assert not os.environ.get("CI"), "the machines of GitHub have a browser. Where is it?"
        pytest.skip("no browser of the Chrome family here. KAROPTIMUS_BROWSER can name one")
    with contextlib.closing(try_web.Browser(program)) as opened:
        yield opened


@pytest.fixture(scope="module")
def home():
    with try_web.served() as address:
        yield address


def lines_of_a_run(chance: random.Random) -> list[dict]:
    """Made-up lines of one run of the website, good and bad ones."""
    catalog, lines = json.loads(json.dumps(web_catalog())), []
    for fault in catalog["detector"]:
        metrics = [{"name": one["metric"], "value": chance.choice([one["value"], one["value"], 0, None])
                    if chance.random() < 0.15 else one["value"] if one["op"] != "<" else one["value"] / 2, "unit": ""}
                   for one in fault["marks"][0]["all"]]
        lines.append({"phase": "detector", "test_id": "DETECTOR", "fault_class": fault["class"], "metrics": metrics})
    for test in catalog["tests"]:
        if chance.random() < 0.1:
            continue
        limited = {"mode": "RUN:LIMITED", "limited": "in a browser"}
        if test["id"] == "VRAM-04" and chance.random() < 0.7:
            limited["reference"] = "baseline"
        plant = test["plant"]["baseline_metrics" if "reference" in limited else "metrics"]
        names = {metric["name"] for metric in plant}
        if chance.random() < 0.9:
            lines.append({"phase": "plant", "test_id": test["id"], "fault_class": test["plant"]["fault_class"],
                          "metrics": plant if chance.random() < 0.9 else
                          [{"name": name, "value": 0, "unit": ""} for name in names], **limited})
        if chance.random() < 0.15:
            real = {"reason_code": chance.choice(["NO_ADAPTER", "NO_BASELINE", "LOW_MEMORY"]), "metrics": []}
        else:
            values = [0, 1, 0.5, 0.79, 0.8, 0.85, 0.9, 1.2, None, True, "x"]
            real = {"metrics": [{"name": name, "value": chance.choice(values), "unit": ""} for name in names]}
        lines.append({"phase": "real", "test_id": test["id"], "fault_class": None, **limited, **real,
                      "seconds": chance.choice([0.5, 1.5, 2.25, 20.4])})
    return lines


def web_catalog() -> dict:
    found = re.search(r"^export const CATALOG = (.*);$", (WEB / "js/generated.js").read_text(encoding="utf-8"), re.M)
    return json.loads(found[1])


def test_the_marks_of_the_website_are_the_marks_of_the_app():
    ours, theirs = {test["id"]: test for test in installed()["tests"]}, web_catalog()
    assert {test["id"] for test in theirs["tests"]} == SIX
    for test in theirs["tests"]:
        assert all(ours[test["id"]][key] == value for key, value in test.items())
        assert ours[test["id"]]["platforms"]["web"] == "RUN:LIMITED"
    assert {name for name, test in ours.items() if test["platforms"]["web"]} == SIX
    for one, other in zip(theirs["detector"][:3], installed()["detector"][:3], strict=True):
        assert one["marks"] == other["marks"]


@pytest.mark.live
def test_both_judges_reach_the_same_verdict(browser, home):
    chance, catalog = random.Random(4090), web_catalog()
    runs = [lines_of_a_run(chance) for _ in range(400)]
    expected = []
    for lines in runs:
        told = judging.judge(catalog, lines, [])
        expected.append([told, judging.exit_code(told["verdict"] | told, lines, [])])
    browser.open(f"{home}/index.html")
    found = browser.run("import('./js/judge.js').then(m => " + json.dumps(runs)
                        + ".map(lines => { const told = m.judge(lines); return [told, m.exit_code(told)]; }))")
    assert len({json.dumps(told["verdict"]["status"]) for told, _ in expected}) == 4, "all four verdicts have to appear"
    for lines, ours, theirs in zip(runs, expected, found, strict=True):
        assert theirs == ours, json.dumps(lines)[:2000]


@pytest.mark.live
def test_the_viewer_tells_a_verdict_in_the_words_of_the_app(browser, home):
    from karoptimus.engine import reference
    chance, reports = random.Random(4090), []
    for _ in range(2000):
        tests = [{"id": name, "status": chance.choice(["OK", "OK", "OK", "NOTE", "FAIL", "NOT_CHECKED"]), "metrics": [],
                  "coverage": chance.choice(["", "processor slowed down 0 times", "processor slowed down 9 times"])}
                 for name in chance.sample(["COOL-03", "CPU-04", "GPU-01", "SSD-01"], chance.randint(1, 4))]
        for test in tests:
            if test["id"] == "COOL-03":
                test["metrics"] = [{"name": "hw_brake", "value": chance.choice([False, False, True, None])}]
        seen = [test["status"] for test in tests]
        status = next((one for one in ("FAIL", "NOTE", "OK") if one in seen), "NOT_CHECKED")
        reports.append({"machine": {"cpu": chance.choice(["Intel(R) Core(TM) i9-14900HX", "AMD Ryzen 9 9950X", "?"])},
                        "run": {"exit_code": chance.choice([0, 0, 0, 1, 2, 3])}, "tests": tests,
                        "verdict": {"status": status, "line": chance.choice(["A line.", "SYNTHETIC: A line."])}})
    browser.open(f"{home}/index.html")
    found = browser.run("import('./js/show.js').then(m => " + json.dumps(reports) + ".map(m.banner))")
    assert found == [list(reference.banner(report)) for report in reports]
    assert sum("1 normal note" in headline for headline, _ in found) > 5


@pytest.mark.live
@pytest.mark.parametrize("disturbed", [[], [3], [12], [19], [30]])
def test_a_short_disturbance_doesnt_spoil_the_proof_of_the_page(browser, home, disturbed):
    """Another program that takes the processor away for a moment is no held-up step and no false value. The crew here
    is made up, so that only the pieces of work named in `disturbed` are slow."""
    browser.open(f"{home}/index.html")
    lines = browser.run("""(async () => {
      const { Check } = await import('./js/check.js'), check = new Check();
      const disturbed = """ + json.dumps(disturbed) + """;
      let piece = 0;
      check.crew = { ask: async (who, job, how) => {
        if (job === "products") return { wrong: how.flip ? 1 : 0 };
        const ms = disturbed.includes(piece++) ? 150 : 10;
        await new Promise(done => setTimeout(done, ms));
        return { done: 10, ms };
      } };
      await check.prove();
      return check.lines;
    })()""")
    proof = judging.judge(web_catalog(), lines, [])["detector_proof"]
    assert len(proof) == 4 and not [fault["class"] for fault in proof if not fault["caught"]], lines


@pytest.mark.live
def test_the_kernels_the_checksum_and_the_estimate_are_right(browser, home):
    browser.open(f"{home}/index.html")
    found = browser.run("""(async () => {
      const { open_kernels, plain_kernels } = await import('./js/kernels.js');
      const { sha256 } = await import('./js/sha256.js'), { match } = await import('./js/estimate.js');
      const fast = await open_kernels(), plain = plain_kernels(), n = 32, size = n * n * 4, same = [];
      for (const k of [fast, plain]) {
        k.room(1 << 20);
        const all = new Float32Array(k.buffer(), 0, 2 * n * n);
        for (let i = 0; i < all.length; i++) all[i] = (i * 7919) % 256 - 128;
        k.gemm(0, size, 2 * size, n);
      }
      const words = (k, from, count) => [...new Uint32Array(k.buffer(), from, count)].join();
      same.push(words(fast, 2 * size, n * n) === words(plain, 2 * size, n * n));
      const counted = [];
      for (const k of [fast, plain]) {
        k.fill(0, 1 << 20, 77, 0xffffffff);
        const clean = k.wrong_bits(0, 1 << 20, 77, 0xffffffff);
        new Uint32Array(k.buffer())[4321] ^= 0x80000001;
        counted.push([clean, k.wrong_bits(0, 1 << 20, 77, 0xffffffff), k.read(0, 1 << 20)]);
      }
      same.push(words(fast, 0, 4096) === words(plain, 0, 4096));
      const sums = Array.from({ length: 200 }, (_, n) => sha256(Uint8Array.from({ length: n }, (_, i) => i * 7 + n)));
      return { path: fast.path, same, counted, sums, match: [match(16, 505.8, true), match(6, 40, false)] };
    })()""")
    assert found["path"] == "WASM SIMD" and found["same"] == [True, True]
    assert found["counted"][0] == found["counted"][1] and found["counted"][0][:2] == [0, 2]
    for n, told in enumerate(found["sums"]):
        assert told == hashlib.sha256(bytes((i * 7 + n) % 256 for i in range(n))).hexdigest()
    on_card, on_processor = found["match"]
    card = matcher.Memory("graphics card", 16, roofline.Machine(505.8, matcher.USUAL_T0_MS, roofline.GPU_ETA_W,
                                                               roofline.KV_SHARE * roofline.GPU_ETA_W), True, False, ())
    known = {model["id"]: model for model in installed_models()}
    # The page speaks about chat only. The other kinds, and models without refusals, are in the app.
    assert len(on_card["candidates"]) == sum(model["list"] != "research" and "chat" in model["kinds"]
                                             and not model.get("unfiltered") for model in known.values())
    for one in on_card["candidates"]:
        ours = matcher.candidate(one["model"], shape(known[one["model"]]), card)
        assert one == pytest.approx(ours, abs=0.11)
    assert all(one["forecast_tok_s"] is None for one in on_processor["candidates"])


def valid(found: dict) -> tuple[dict, dict]:
    """The report of one run and its tests, after everything that has to be true with any hardware."""
    report = json.loads(found["text"])
    check("report", report)
    assert (report["run"]["level"], report["run"]["front_end"]) == ("WEB", "web")
    assert report["run"]["app_version"] == karoptimus.__version__
    told = {test["id"]: test for test in report["tests"]}
    assert told.keys() == SIX
    assert report["detector_proof"]["verified"] and len(report["detector_proof"]["faults"]) == 4
    # The stream is whole: its checksum, its number of lines, no gap, and each line fits the schema of the app.
    stream = found["telemetry"].encode("utf-8")
    assert report["telemetry"]["sha256"] == hashlib.sha256(stream).hexdigest()
    lines = [json.loads(line) for line in stream.splitlines()]
    assert [line["seq"] for line in lines] == list(range(report["telemetry"]["lines"]))
    for line in lines:
        check("telemetry", line)
    # And the judge of the app says the same about these measurements.
    ours = judging.judge(web_catalog(), found["lines"], [])
    assert ours["verdict"]["line"] == report["verdict"]["line"]
    assert {test["id"]: test["status"] for test in ours["tests"]} == {one: told[one]["status"] for one in told}
    return report, told


@pytest.mark.hardware
def test_the_check_with_webgpu_on_a_real_card(home):
    """Two runs in one visit: the second one compares the memory of the card with the first."""
    program = try_web.find_browser()
    assert program, "this test needs a browser of the Chrome family. KAROPTIMUS_BROWSER can name one"
    with contextlib.closing(try_web.Browser(program, try_web.WEBGPU_ON_LINUX)) as with_card:
        _, first = valid(try_web.run_check(with_card, home))
        assert (first["VRAM-04"]["status"], first["VRAM-04"]["reason_code"]) == ("NOT_CHECKED", "NO_BASELINE")
        report, second = valid(try_web.run_check(with_card, home, again=True))
        assert not with_card.complaints()
    assert report["machine"]["gpus"] and "VRAM-04" in second
    assert second["GPU-01"]["status"] == second["VRAM-04"]["status"] == second["AI-01"]["status"] == "OK"
    assert next(one["value"] for one in second["VRAM-04"]["metrics"] if one["name"] == "measured_gb_s") > 100


@pytest.mark.live
@pytest.mark.parametrize("query", ["", "nogpu&plain&short"])
def test_the_whole_check_in_a_browser(browser, home, query):
    """Without a graphics card, as on the machines of GitHub, or with one: the report has to be valid and honest."""
    found = try_web.run_check(browser, home, query, seconds=240)
    report, told = valid(found)
    # Whether a shared machine is fast is not our question. That it calculates correctly is.
    assert told["CPU-02"]["status"] == told["RAM-01"]["status"] == "OK"
    assert browser.run("document.querySelectorAll('#tiles > div').length") == 4
    assert browser.run("document.querySelector('#tiles strong').textContent") == "3 of 3"
    assert browser.run("[...document.querySelectorAll('#steps .got')].map(one => one.textContent)")[:2] == [
        "3 of 3 caught", "0 errors"]
    assert browser.run("document.querySelectorAll('#rows tr').length") == 6
    title = browser.run("document.querySelector('#verdict h2').textContent")
    assert title == ("Your machine's math is spotless ✓" if told["GPU-01"]["status"] == "OK" else
                     "Your processor and memory got every sum right ✓"), "never more than what was really looked at"
    assert browser.run("document.querySelector('#next .pill').textContent").startswith("Download KarOptimus for ")
    # Two ways to help, below the download, and only after a check without a fault. Nothing is sent by itself.
    helps = browser.run("[...document.querySelectorAll('#next .calibrate .pill')].map(one => one.textContent)")
    assert helps == ["★ Star KarOptimus on GitHub", "Share Report ›"]
    assert browser.run("document.querySelector('#next .command code').textContent").startswith("uvx --from ")
    assert browser.run("document.querySelectorAll('#check select').length") == 0, "nobody has to know their memory"
    assert browser.run("document.getElementById('drawer').open") is False, "the details wait until somebody asks"
    assert browser.run("document.getElementById('ready').hidden") is True, "the four steps stand there only once"
    assert not browser.run(audit_live_site.RUN_TOGETHER), "also what a script writes has its spaces"
    if not report["machine"]["gpus"]:
        for name in ("GPU-01", "VRAM-04"):
            assert (told[name]["status"], told[name]["reason_code"]) == ("NOT_CHECKED", "NO_ADAPTER")
        assert all(one["forecast_tok_s"] is None for one in report["match"]["candidates"])
    assert "Estimate only" in told["AI-01"].get("limited", "")
    assert not [address for address in browser.addresses() if not address.startswith((home, "blob:", "about:"))]
    assert not browser.complaints()


@pytest.mark.live
def test_a_browser_that_tells_nothing_still_gives_a_valid_report(browser, home):
    """Firefox and Safari: no size of the memory, no name of the system in one place, often no WebGPU. And on a page
    without https the clipboard is missing too."""
    report, told = valid(try_web.run_check(browser, home, "short", seconds=240, bare=True))
    assert report["machine"]["ram_gb"] == pytest.approx(0.268, abs=0.001) and not report["machine"]["gpus"]
    assert "size of the memory" in report["machine"]["cpu"]
    assert told["CPU-02"]["status"] == told["RAM-01"]["status"] == "OK"
    browser.run("document.querySelector('#get .panel:not([hidden]) .command button').click()")
    assert browser.run("document.querySelector('#get .panel:not([hidden]) .command button').textContent") != "Copy"
    assert not browser.complaints()


@pytest.mark.live
def test_stop_judges_nothing_and_a_flipped_bit_is_found(browser, home):
    browser.open(f"{home}/index.html?nogpu")
    browser.wait("!document.getElementById('start').disabled", 20)
    browser.run("globalThis.karoptimus = undefined; document.getElementById('start').click()")
    # The step that takes 20 s. RAM-01 is over in less than 0.2 s, and that can fall between two looks.
    browser.wait("document.getElementById('now').textContent.includes('COOL-01')", 60)
    browser.run("document.getElementById('stop').click()")
    browser.wait("globalThis.karoptimus !== undefined", 20)
    assert "Stopped by you" in browser.run("document.getElementById('notice').textContent")
    assert browser.run("document.getElementById('report').hidden") is True
    assert browser.run("document.getElementById('module').hidden") is True
    browser.open(f"{home}/index.html")
    for place in (0, 27, 63):
        browser.run(f"document.getElementById('cells').children[{place}].click()")
        said = browser.run("document.getElementById('answer').textContent")
        assert said.startswith("Caught.") and f"row {place // 8 + 1}." in said


@pytest.mark.live
def test_no_number_of_the_matrix_is_a_zero(browser, home):
    """The last bit of a zero is a number so small that no sum can see it, and the page would call that a miracle.
    Here chance gives nothing but zeros at first, and then goes on as usual."""
    bad = browser.ask("Page.addScriptToEvaluateOnNewDocument", source="""
      const usual = crypto.getRandomValues.bind(crypto);
      globalThis.asked = 0;
      crypto.getRandomValues = into => globalThis.asked++ < 128 ? into.fill(32) : usual(into);""")
    try:
        browser.open(f"{home}/index.html")
        assert browser.run("asked") > 128, "chance was never asked"
        numbers = browser.run("[...document.querySelectorAll('#cells button')].map(cell => cell.textContent)")
        assert len(numbers) == 64 and "0" not in numbers
    finally:
        browser.ask("Page.removeScriptToEvaluateOnNewDocument", identifier=bad["identifier"])


@pytest.mark.live
def test_karo_answers_in_two_languages_and_the_engineering_is_one_tap_below(browser, home):
    browser.open(f"{home}/index.html")
    said = browser.run("[...document.querySelectorAll('#karo .said')].map(one => one.innerText)")
    assert len(said) == 2 and min(map(len, said)) > 60
    inside = "document.querySelector('#karo .deeper .facts').checkVisibility({contentVisibilityAuto: true})"
    assert browser.run(inside) is False
    browser.run("document.querySelector('#karo .deeper summary').click()")
    browser.wait(inside, 5)         # a busy machine draws it a moment later
    assert not browser.complaints()


@pytest.mark.live
def test_the_layers_open_with_a_press_and_with_the_keys(browser, home):
    browser.open(f"{home}/index.html")
    names = browser.run("[...document.querySelectorAll('#layer-tabs button')].map(one => one.textContent)")
    assert names == [tab["title"] for tab in LAYERS]
    now = ("[...document.querySelectorAll('#layers .layer:not([hidden])')].map(one => "
           "[one.dataset.name, one.querySelectorAll('li').length])")
    assert browser.run(now) == [["Compute & Math", 5]]
    for place, name in enumerate(names):
        browser.run(f"document.querySelectorAll('#layer-tabs button')[{place}].click()")
        assert browser.run(now) == [[name, 5]]
    walked = browser.run("""(() => {
      const row = document.getElementById('layer-tabs'), seen = [];
      row.children[0].focus();
      for (const key of ['ArrowRight', 'End', 'ArrowRight', 'ArrowLeft', 'Home']) {
        document.activeElement.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
        seen.push([...row.children].indexOf(document.activeElement));
      }
      return [seen, row.querySelectorAll('[tabindex="0"]').length, row.querySelectorAll('[aria-selected=true]').length];
    })()""")
    assert walked == [[1, 4, 0, 4, 0], 1, 1]
    assert browser.run("document.querySelector('.drawer.all').open") is False, "quiet until somebody asks"
    assert not browser.complaints()


@pytest.mark.live
def test_the_link_for_another_pc_is_the_address_of_this_page(browser, home):
    browser.open(f"{home}/index.html")
    told = browser.run("""(async () => {
      let copied = null;
      Object.defineProperty(navigator, 'clipboard', { configurable: true,
        value: { writeText: async text => { copied = text; } } });
      const button = document.getElementById('copy-link'), before = button.textContent;
      button.click();
      await new Promise(done => setTimeout(done, 100));
      const after = button.textContent;
      await new Promise(done => setTimeout(done, 2000));
      return [before, copied, after, button.textContent];
    })()""")
    assert told == ["Copy the link", "https://karoptimus.com/", "Copied ✓", "Copy the link"]


@pytest.mark.live
@pytest.mark.parametrize("page", [*PAGES, "sample-report.html"])
def test_every_page_fits_a_phone_and_a_desk(browser, home, page):
    for name, view in try_web.VIEWS.items():
        browser.view(*view)
        browser.open(f"{home}/{page}")
        assert browser.run(f"document.documentElement.scrollWidth <= {view[0]}"), f"{page} is too wide on {name}"
        assert browser.run("[...document.images].every(image => image.complete || image.loading === 'lazy')")
        assert browser.run("document.querySelectorAll('h1').length") == 1
        if page == "index.html":
            covered = browser.run("""[...document.querySelectorAll('.command.terminal')].filter(one => {
              const words = document.createRange(), button = one.querySelector('button').getBoundingClientRect();
              words.selectNodeContents(one.querySelector('summary'));
              return button.width && (words.getBoundingClientRect().right > button.left || button.height * 1.3 <
                one.getBoundingClientRect().height);
            }).length""")
            assert covered == 0, f"the line for engineers is one line, and its button covers no word on {name}"


def test_the_release_has_notes_for_people():
    """GitHub shows them above the files. Without them the release job would stop."""
    notes = (ROOT / f"docs/releases/v{karoptimus.__version__}.md").read_text(encoding="utf-8")
    base = f"https://github.com/TheMLEngineer/karoptimus/releases/download/v{karoptimus.__version__}/"
    for name in ("karoptimus-windows-x64.zip", "karoptimus-macos-arm64.zip", "karoptimus-linux-x64.tar.gz",
                 "SHA256SUMS.txt"):
        assert base + name in notes
    assert set(re.findall(r"/v(\d+\.\d+\.\d+)/", notes)) == {karoptimus.__version__}
    assert "PolyForm-Noncommercial-1.0.0" in notes and "privacy.html" in notes
    assert "docs/releases/$TAG.md" in (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")


def test_the_front_page_promises_no_more_models_than_the_app_holds():
    from karoptimus.engine import kinds
    from karoptimus.registry.models import installed_companions
    page = plain((WEB / "index.html").read_text(encoding="utf-8").partition("<!-- kinds -->")[2]
                 .partition("<!-- end kinds -->")[0])
    language, others = installed_models(), installed_companions()
    free = sum(bool(one.get("unfiltered")) for one in language)
    assert f"{len(language)} open language models and {len(others)} more" in page and f"{free} of the language" in page
    assert all(kind.title in page for kind in kinds.KINDS) and kinds.UNFILTERED in page


def test_the_map_of_the_front_page_is_the_one_of_the_sample_report():
    page, sample = ((WEB / name).read_text(encoding="utf-8") for name in ("index.html", "sample-report.html"))
    drawings = re.findall(r'<svg class="map(?: tall)?".*?</svg>', page, re.DOTALL)
    assert len(drawings) == 2 and all(one in sample for one in drawings)


# ---- The open format, and the links of all guides ----

def test_every_link_of_every_guide_leads_somewhere():
    """Also the headings. GitHub shows no error for a heading that was renamed, it just stays at the top."""
    told = subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=ROOT, capture_output=True, timeout=30,
                          check=True).stdout
    broken, count = [], 0
    for name in filter(None, told.decode().split("\0")):
        text = re.sub(r"```.*?```", "", (ROOT / name).read_text(encoding="utf-8"), flags=re.DOTALL)
        for link in re.findall(r"\]\(([^)\s]+)\)", text):
            if link.startswith(("https://", "mailto:")):
                continue
            place, _, heading = link.partition("#")
            file, count = ((ROOT / name).parent / place if place else ROOT / name), count + 1
            if not file.exists() or heading and heading not in anchors(file.read_text(encoding="utf-8")):
                broken.append(f"{name}: {link}")
    assert broken == [] and count > 40


def test_the_site_holds_the_same_list_of_hardware_as_the_app():
    told = json.loads((ROOT / "karoptimus/specs/hardware_profiles.json").read_text(encoding="utf-8"))
    text = (WEB / "js/generated.js").read_text(encoding="utf-8")
    here = json.loads(re.search(r"^export const PROCESSORS = (.*);$", text, re.MULTILINE)[1])
    assert here == [[one["match"], one["kind"]] for one in told["processors"]] and len(here) > 5


def a_run() -> bytes:
    from karoptimus.contracts import ocptv_codec
    from karoptimus.contracts.types import EngineeringNote, Measurement, Provenance, Verdict
    return ocptv_codec.write([
        Measurement("VRAM-04", "memory", "Memory speed <img src=x onerror=alert(1)>", 518.4, "GB/s", Verdict.NOTE,
                    Provenance.EMPIRICAL_SOAK, "wgpu", 576.0, "specs_json"),
        Measurement("GPU-01", "gpu", "Math", 0, "count", Verdict.PASS, Provenance.EMPIRICAL_SOAK, "wgpu"),
        Measurement("PCIE-01", "gpu", "Lanes", 0.5, "ratio", Verdict.NOTE, Provenance.SILICON_REGISTER, "nvml"),
        Measurement("COOL-03", "cooling", "Temperature", None, "°C", Verdict.UNAVAILABLE, Provenance.UNAVAILABLE,
                    "android",
                    engineering_note=EngineeringNote("Android keeps the degrees for itself.", "SELinux", "")),
    ], machine_id="a-machine", version="2.0.0", command="karo check", timestamp="2026-12-31T00:00:00Z")


DROP = """(files => { const data = new DataTransfer();
for (const [name, text] of files) data.items.add(new File([text], name));
document.getElementById("drop").dispatchEvent(
  new DragEvent("drop", { dataTransfer: data, bubbles: true, cancelable: true }));
return new Promise(done => setTimeout(() => done(document.getElementById("own").innerText), 400)); })"""


@pytest.mark.live
def test_the_viewer_takes_a_dropped_run_and_never_fills_a_gap(browser, home):
    browser.open(f"{home}/index.html")
    browser.run("document.querySelector('.drawer.own').open = true")
    text = a_run().decode()
    told = browser.run(f"{DROP}({json.dumps([['ocptv.jsonl', text]])})")
    assert "518 GB/s" in told and "Compared with 576 GB/s" in told and "50%" in told and "a-machine" in told
    assert "Android keeps the degrees" in told and "Not checked" in told and "0 °C" not in told
    assert "<img src=x" in told and browser.run("document.querySelectorAll('#own img').length") == 0
    lines = text.splitlines()
    for broken, why in ((lines[:-1], "no end"), (lines[:3] + lines[4:], "missing"), (["{"] * 4, "JSON"),
                        (lines[:2], "whole run")):
        told = browser.run(f"{DROP}({json.dumps([['x.jsonl', chr(10).join(broken)]])})")
        assert "can't be shown" in told and why in told
    assert "Unpack it first" in browser.run(f"{DROP}([['report.zip', 'PK']])")
    many = browser.run(f"{DROP}({json.dumps([[f'gpu-{n}.jsonl', text] for n in range(3)])})")
    assert "3 files" in many and "gpu-2.jsonl" in many


@pytest.mark.live
def test_a_first_visit_says_what_was_measured_and_not_what_is_missing(browser, home):
    browser.open(f"{home}/index.html")
    for name in ("VRAM-04", "RAM-04"):
        test = {"id": name, "status": "NOT_CHECKED", "reason_code": "NO_BASELINE", "coverage": "copies",
                "metrics": [{"name": "measured_gb_s", "value": 518.2, "unit": "GB/s"}]}
        told = browser.run("import('./js/show.js').then(m => m.test_row(" + json.dumps(test) + ").textContent)")
        assert "Measured 518 GB/s · Run again to compare" in told and "NO_BASELINE" not in told
        assert "Not checked" not in told
