# Privacy policy of KarOptimus

In force from January 2, 2027. It covers the KarOptimus app for Android, Linux, Windows and macOS (package `com.karoptimus.app` on Google Play), its command line, and the browser check on karoptimus.com. The same text is at [karoptimus.com/privacy.html](https://karoptimus.com/privacy.html).

**In short: KarOptimus has no accounts, no ads and no analytics. No report and no measurement is ever sent to us or to anybody else by the program. What it measures stays on your device until you delete it or share it yourself.**

KarOptimus is a source-available project by Karthikeyan Muthu, free for personal use. "We" means this project. It runs no server of its own.

## What stays on your device

| What | Why | Where it can go |
| --- | --- | --- |
| Reports and their raw values: names of the processor and the graphics card, size of the memory, versions of drivers and system, temperatures, speeds | to show you the result and to judge it again later | nowhere, unless you save or share a report yourself |
| Answers of your own servers, if you check a fleet | to compare them with each other | nowhere |
| A log of what the app did, at most 10 MB, without names, paths, addresses, keys and passwords | to find out what went wrong. `Copy Debug Trace` in the settings puts its last lines on your clipboard | nowhere, unless you paste it |
| A history of earlier runs | to compare today with your device's best day | nowhere |
| A random number for this installation | to tell your own runs from others in the history. It's made on your device and says nothing about you | it's inside a report that you share |
| Names of programs that hold much memory | to tell you what to close | they're inside a report that you share. `--no-program-names` leaves them out |
| Questions to the assistant Karo and its answers, also the ones that it reads aloud | Karo is a language model that runs on your own device, and so is its voice | nowhere |
| What you do in AI Studio: chats, photos, recordings and texts that you open, pictures and clips that you make | the models there run on your own computer too. Chats and texts are gone when you close their tab. Pictures and clips lie in the folder of the app for 7 days, and longer only if you save them | nowhere, unless you save or share something yourself |
| What you say into the microphone | to turn it into text for the field where you tapped the microphone. A program on your own device does that. The sound is only ever in the memory and never becomes a file, and it's gone as soon as the text is there | nowhere |

A report never holds your name, your user name, the name of your computer, a serial number, a location or a list of your files.

## Nothing is fetched before you tap

Opening the app loads nothing. The first time you tap **Karo**, it fetches what Karo needs, if you are on Wi-Fi or a cable. Meanwhile the status line says **Setting up your experience** with its progress:

- **Karo's base brain,** a language model of 1.3 or 2.5 GB, whichever suits your device
- **Karo's voice** for English and Hindi, 93 MB
- **The ear for the microphone,** made for English, 33 to 265 MB, and on a PC the small engine that runs it

Every file has to match the SHA-256 that stands in our code, or it's thrown away. In AI Studio a model is fetched when you tap `Get` or `Download & …` under your own question. On mobile data, or a line that your system calls metered, Karo waits until you tap `Download on mobile data`. In offline mode, or without enough room on the drive, nothing is fetched at all. `Cancel` stops a download, and what you cancel or remove never comes back by itself. These downloads carry nothing about you, but the servers see the address of your line, like every website.

After that, Karo, its voice and the microphone need no internet. The badge says **0 bytes sent online**, and the test NIC-05 behind it counts the connections of the AI while it works.

## Which connections the program makes

Whoever answers a connection sees the internet address of your line, as with every website. We never see it. The program sends no report, no measurement and no identifier with any of them.

| When | What | To whom | How to avoid it |
| --- | --- | --- | --- |
| **On by default**, in every check that includes SYS-06 | A request (`HEAD`) without content. Only the date in the answer is used, to see whether your clock is wrong | `www.cloudflare.com` and `www.google.com` | `--offline`, or the switch "Offline mode" in the app |
| Only if you start the tests of the network or the long check | A public file, the source code of NumPy 2.0.0, is loaded and its checksum compared (NIC-01, NIC-02) | `pypi.org` and `files.pythonhosted.org` | don't start these tests, or use offline mode |
| Only if you start the tests of the network or the long check | Small echo requests to your own router (NIC-03) | your router, at home | don't start these tests, or use offline mode |
| Only if you start the tests of the network or the long check | One connection that is opened and closed again without content. It's a planted fault: the program must notice its own connection (NIC-05) | `www.cloudflare.com` | don't start these tests, or use offline mode. There the fault is planted without a packet |
| Only after your first tap on **Karo** | Karo's language model, Karo's voice and the model for the microphone. Their SHA-256 is compared before they're used | `huggingface.co` and its storage servers. On a PC also `github.com`, for the engine of the microphone | don't open Karo, use the switch "Offline mode", or `Cancel` |
| Only after you tap `Get` or `Download & …`, or type that you want a model | The files of the model. Their SHA-256 is compared before they're used | `huggingface.co` and its storage servers | don't download a model |
| Only on a PC, with the first model for pictures, clips, recordings or the microphone | The engine that runs it: stable-diffusion.cpp or whisper.cpp, an exact release whose SHA-256 is compared | `github.com` and its storage servers | don't get such a model, and cancel the one for the microphone |
| Only if you start `karo fleet check` with a list of your own servers | SSH to these servers, and HTTPS to their management controllers if your list names them. Their answers come back to your computer | the servers in your list | don't use the command |
| Only on a PC, when the window is opened for the first time from Python. The finished app has it inside | Flet, the toolkit of the window, loads its own window program once | `github.com` | use the command line, which needs no window |

Some buttons open a page in your own browser: how to share a report, the form for one, "Report a problem" or the page of the project at `github.com`, the license of a model on the page of its makers, or this policy and the terms of use at `karoptimus.com`. Your browser asks for that page, and the program adds nothing about you or your device to the address.

Installing or updating the program is a download too, from Google Play or GitHub. If you install Karo's engine with the command that the window or the guide shows, your installer also asks `abetlen.github.io`, the package index of llama-cpp-python. The program itself never does. Their own rules apply there.

Offline mode closes the program's network completely. Karo, the assistant, has none at any time, and neither has a model in AI Studio: the test NIC-05 counts the connections that they open, and the right number is 0.

## Checks that start by themselves

They're off. If you switch one on, in the settings or with `karoptimus schedule`, the system of your PC starts it, and it makes the same connections as a check that you start yourself. Offline mode counts for it too. Its result stays in a log and a report on your device, and a notification is shown by your own desktop. Switching it off takes the entry in your system away again.

## Details for a problem

"Copy diagnostic details" puts a few lines on your clipboard: the version, your system, the last error, and the place in our code. Names, paths, addresses and serial numbers are taken out first. Nothing is sent. You decide whether you paste them anywhere.

## The browser check on karoptimus.com

The check runs inside your browser. The page forbids itself every connection by a rule that your browser enforces (`connect-src 'none'`), so it can't send a result. It sets no cookies, stores nothing between two visits, uses no analytics and loads nothing from other servers. `web_report.json` is made on your device, and only if you save it does it become a file.

The website is served by GitHub Pages. Like every web server, GitHub sees your internet address when a page is loaded, and [its privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement) applies to that. We get no visitor statistics from it.

## The Android app and its permissions

| Permission | Used for |
| --- | --- |
| `INTERNET` | the connections in the table above, and nothing else |
| `ACCESS_NETWORK_STATE` | to see whether a large download would run over Wi-Fi or cost you money |
| `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_DATA_SYNC` | to let a download go on while you use another app |
| `RECORD_AUDIO` | to hear what you say after you tap the microphone. Android asks you the first time, and everything else in the app works without it |

The app asks for no access to your location, contacts, camera, photos, files or phone number, and it doesn't read an advertising ID. For the data safety form of Google Play this means: no data collected and no data shared.

## The microphone

It's closed until you tap it, on every system. It opens for the field that you see, for two minutes at most, and it closes when you tap the tick or the cross, open another page of the app, start a check, or leave the app on a phone. Newer systems show a sign of their own while it's open.

The words appear in the message field. Nothing is sent to an AI before you press `Send`, and that AI runs on your device too. While your words are written down, the test NIC-05 counts the connections of the program that does it, and the right number is 0.

You can take the permission back at any time: in the settings of your system, under privacy and microphone.

## Sharing is up to you

`Share Report` makes a file without the names of your programs. On a computer it lies in your downloads, and a form at GitHub opens in your browser. The file isn't attached. Whether you drag it into the form is up to you. On a phone it lies in your downloads too, and Android asks you which app may have it. Close that question, and nobody gets it.

If you give a report to somebody, they can read what is in it. [How to share a report](https://github.com/TheMLEngineer/karoptimus/blob/main/docs/CONTRIBUTE_REPORT.md) shows how to look into it first. A report that you post in our public issue tracker is public. If you want it removed, delete it there or ask us to.

## How long, and how to delete

Everything stays until you delete it. On Android, uninstalling the app deletes all its reports, its history and its models, and the app has switched off that Android copies them into a backup. On a PC, uninstalling the program leaves these two folders, which you can delete at any time. On Linux, `uninstall.sh` also takes away the entry and the icons that the app put into `.local/share` in your home folder, and with `--everything` these two folders too:

- reports, history and settings: `.local/state/karoptimus` in your home folder
- models and engines: `.cache/karoptimus` in your home folder

There is nothing for us to delete, because we have nothing.

## Children

KarOptimus is a tool for testing hardware. It isn't made for children, and it collects no data from anybody, whatever their age.

## Changes and questions

If this text changes, the new version is published here with its date, and [the history of this file](https://github.com/TheMLEngineer/karoptimus/commits/main/docs/PRIVACY.md) shows every change. Questions about privacy: write to [privacy@karoptimus.com](mailto:privacy@karoptimus.com), or open an issue at [github.com/TheMLEngineer/karoptimus/issues](https://github.com/TheMLEngineer/karoptimus/issues). Please write no personal data into an issue, because everybody can read it.
