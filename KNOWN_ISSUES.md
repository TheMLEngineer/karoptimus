# Known issues

Small things that we know and that stop nobody from using version 2.0.2. Each one says what it means for you. What was never tried is in [STATE.md](STATE.md#not-done).

| | What | What it means for you | What would end it |
| --- | --- | --- | --- |
| 1 | karoptimus.com is served by GitHub Pages, and that host sends no security headers of ours: no `Strict-Transport-Security`, no `X-Frame-Options`, no `Permissions-Policy`. | Little. Each page carries its own strict rules in a meta tag, so it loads nothing from other servers and can't send anything. But a meta tag can't forbid that another site shows the page in a frame. The page has no login and no form, so there is nothing to steal that way. | a host that reads [`web/_headers`](web/_headers) or [`web/vercel.json`](web/vercel.json). Both files are ready |
| 2 | Windows and macOS ask at the first start, because the apps have no paid certificate. | One more click. Compare the SHA-256 of the download if you want to be sure. | certificates of both makers |
| 3 | `certifi`, the list of trusted certificate authorities, is under MPL-2.0. That license asks for changes to its own files to be shared. | Nothing. We ship it unchanged, and its source is public. Every other package is under MIT, BSD, Apache-2.0, ISC or PSF. | nothing to do |
| 4 | A management controller that answers extremely slowly is given up after 120 seconds. Other servers go on meanwhile. | One broken controller can make a check of many servers up to two minutes longer. | nothing to do |
| 5 | A report from somebody else may unpack to 50 MB at most. A run of many hours can be larger. | Your own reports open up to 200 MB. Open a larger one of somebody else on the machine that made it. | nothing to do |
| 6 | The link to a license is plain underlined text and lower than the 48 dp that our buttons have. | It's harder to hit with a finger than a button. | a line of its own for the link |
