# karoptimus.com

A static site without a framework, a build server or a package from others. Nothing here loads a file from another server, and each page forbids itself every connection (`connect-src 'none'`), so the browser check can't send its result anywhere.

Look at it on your own computer, from the folder above this one:

```bash
python3 -m http.server -d web 8080
```

On Windows the program is called `python`. Then open <http://localhost:8080>. WebGPU and the copy buttons need either `localhost` or HTTPS.

| File | What it is |
| --- | --- |
| `index.html` | the whole product page, in this order: the 30-second check, what it's for with Karo in English and Hindi, the app in three pictures, the microphone, the kinds of AI, how it works, the evidence, every layer with its measured results and the list of all 71 tests, the downloads, and two ways to help |
| `privacy.html` | the privacy policy, made from `docs/PRIVACY.md` |
| `sample-report.html` | a real report from an RTX 4090 laptop: the page of `docs/` as a part of this site, with the bar, the way back and always dark. `tools/sample_report.py` makes both |
| `KarOptimus-flow-chart.webp` | the flow chart of `spec/KarOptimus-flow-chart.png` in full size and 15 colours, 217 KB instead of 1.24 MB |
| `og-card.png`, `apple-touch-icon.png`, `favicon.svg` | the picture next to a shared link and the icons, drawn by `tools/draw_cards.py` from the letter K in `karoptimus/report/mark.py` |
| `talk-tap.webp`, `talk-speak.webp`, `talk-read.webp` | the microphone in the Android app, photographed on an emulated phone while a public test recording was played into it |
| `app-health.webp`, `app-studio.webp`, `app-chat.webp` | the window, photographed by `tools/gui_smoke.py --sharp` on the RTX 4090 laptop |
| `check/` | the old addresses. Each page there leads to the new one |
| `robots.txt` | lets search engines and messengers read everything, so that a shared link shows its picture |
| `_headers`, `vercel.json` | rules for hosts that let a site set its headers |

It's made for `https://karoptimus.com/`. Every link inside is relative, so the same files work in any folder. Two things aren't: the lines for link previews need whole addresses, and `./portfolio/` belongs to the site and isn't in this repository. How to put it online: [docs/DEPLOY_WEB.md](../docs/DEPLOY_WEB.md).

## The check

One button starts it, and it asks nothing. What a browser tells about the machine is read quietly, and what it keeps to itself is left out.

| Test | In the browser | Without WebGPU |
| --- | --- | --- |
| GPU-01 | products of whole numbers in FP32 on the card, each checked with 20 random sums | `NOT_CHECKED:NO_ADAPTER` |
| VRAM-04 | copies inside the card, up to 256 MiB. A browser hides the card's name, so there is no rated speed. The first run says what it measured, and the second one is compared with it | `NOT_CHECKED:NO_ADAPTER` |
| CPU-02 | exact products on up to 8 cores | the same |
| RAM-01 | 256 MiB written and compared, also upside down | the same |
| AI-01 | made-up weights read once for each word, forecast from two smaller sizes. No language model runs | on the processor |
| COOL-01 | 10 s of full work against the next 10 s | on the processor |

The processor's work is WebAssembly with SIMD. Where a browser doesn't allow that, plain JavaScript does the same, slower and with the same bits.

`?nogpu` leaves the graphics card out, `?plain` leaves WebAssembly out, and `?short` makes the heat run 2 s long for the tests.

## The viewer

"Open a report that you already have" takes files by drop or by choice, up to 200 at once: `web_report.json` of the check, `report.json` of the app, and `ocptv.jsonl`, the open format of the Open Compute Project that every bundle and every node of `karo fleet check` writes. It shows what a file says and judges nothing again.

## What is made from other files

`js/generated.js` holds the marks, what is usual for which hardware (straight from `karoptimus/specs/hardware_profiles.json`, the file that the app reads too), the reasons, the models, the shaders and the WebAssembly, `privacy.html` the text of the policy, and `index.html` Karo's map, the kinds of AI, the layers from `tools/layers.yaml` and the list of all tests. The bar and the foot of every page stand once in `tools/site_frame.py`. After a change of one of their sources:

```bash
python tools/build_web.py
```

Karo's answers on the page are real ones, shortened. The whole answers are in [study 5](../docs/case-studies.md#5-one-voice-in-two-languages-december-30-2026), and a test compares both. The results of the layers stand word for word in [study 7](../docs/case-studies.md#7-every-layer-once-december-2026), with the run that each one comes from.

`tests/test_web.py` fails if somebody forgets it. The same file compares the judge of this site with the one of the app on 400 made-up runs, in a real browser.
