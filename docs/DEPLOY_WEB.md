# Put the website online

`web/` is the finished site: static files, no build step, no server program. Every link inside is relative, so it works in any folder of any host. It's made for `https://karoptimus.com/`.

Look at it first on your own computer, then open <http://localhost:8080>:

```bash
python3 -m http.server -d web 8080
```

The check in the browser needs HTTPS (or `localhost`) for WebGPU and the copy buttons.

## GitHub Pages, next to other pages

This is how karoptimus.com does it. The site has its own repository. KarOptimus lies at the top, the pages about its author in `portfolio/`, and `check/` leads old links to the new place. In that repository, with this one next to it:

```bash
rsync -a --exclude README.md --exclude vercel.json --exclude _headers ../karoptimus/web/ ./ && git add -A && git commit -m "Update KarOptimus" && git push
```

The three files left out are for people who read the source and for other hosts. Without `--delete`, because the top folder holds more than this site. A file that was removed from `web/` has to be removed there by hand. The site needs an empty file `.nojekyll` in its top folder, otherwise GitHub leaves out files whose names begin with an underscore.

The footer and the menu link to `./portfolio/`. Where there is no such folder, take those two links out of `tools/site_frame.py`. The page about the author lies only in the repository of the site and gets the same bar with one command:

```bash
python tools/build_web.py --portfolio ../site/portfolio/index.html
```

## Cloudflare Pages

```bash
npx wrangler pages deploy web --project-name karoptimus
```

## Vercel

```bash
npx vercel deploy web --prod
```

## Nginx

```bash
sudo rsync -a web/ /var/www/karoptimus.com/
```

## What the headers do

Each page carries its own strict rules (`Content-Security-Policy` in a `meta` tag): no connection, no foreign file, no inline script. That works on every host. Some rules can only come from the server, above all the one that forbids other sites to show the page in a frame.

| Host | Reads |
| --- | --- |
| Cloudflare Pages, Netlify | `_headers`, only when `web/` is the top folder of the site |
| Vercel | `vercel.json`, only when `web/` is the top folder of the project |
| GitHub Pages | neither. The rules in the pages still work |
| Nginx | neither. Copy the lines of `_headers` as `add_header` into its settings |

## Check it afterwards

One command walks the whole live site like a visitor, in Chrome and Firefox: every link, also those of this repository's README, the check with all its steps, the matrix, the layers, Karo's voices, the copy buttons, opening a report, three sizes of a screen, and the picture for messengers.

```bash
python tools/audit_live_site.py
```

It ends with exit code 0 only if everything is right. LinkedIn answers no program, so that one link stays for a person. `--archives` also downloads the finished apps and looks inside, and `--browsers none` checks only the addresses.

Before a deployment, let it walk through the folder of the site:

```bash
python tools/audit_live_site.py --folder ../site
```

After a new version, run `python tools/build_web.py --check` and `pytest tests/test_web.py` first. They notice when the pages no longer fit the program. The links to the downloads name the version, so the release has to be complete before the pages go online.
