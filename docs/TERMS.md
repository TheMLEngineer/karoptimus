# Terms of use of KarOptimus

In force from January 2, 2027. They cover the KarOptimus app for Android, Linux, Windows and macOS, its command line `karoptimus` and `karo`, and the browser check on karoptimus.com. The same text is at [karoptimus.com/terms.html](https://karoptimus.com/terms.html).

**In short: KarOptimus is free for personal use and comes as it is, without any warranty. A check under load works your hardware hard, and you decide whether to start it. What an AI on your device writes or draws can be wrong, and you are responsible for what you do with it.**

KarOptimus is a source-available project by Karthikeyan Muthu. "We" means this project. What you may do with the code is in the [PolyForm Noncommercial License 1.0.0](https://github.com/TheMLEngineer/karoptimus/blob/main/LICENSE). Where these terms and that license differ about the code, the license counts.

## As it is, without a warranty

KarOptimus is provided "AS IS", without warranty of any kind, express or implied. Nobody promises that it finds every fault, that its results are complete, or that it fits a certain purpose. As far as the law allows, we are not liable for any damage that comes from using it or from not being able to use it. That includes lost data, lost time and damaged hardware. Nothing here takes away a right that the law of your country gives you and that can't be given up.

A result says what was measured, for how long and on which day. An OK is no promise for tomorrow, and it's no opinion of the maker of your hardware.

## Tests under load are at your own risk

Most tests bring the processor, the graphics card, the memory or the drive to the limits they are rated for, as a game or a long render does. The long ones keep that up for an hour or more. KarOptimus watches the temperatures and stops early, but it can only watch what the device tells it.

- Hardware that is old, damaged, dusty, overclocked or badly cooled can fail under such a load. Start a check only if you accept that.
- Save your work first. Keep the vents free, and plug a laptop in.
- Run it only on devices that are yours, or whose owner has allowed it.

## Many servers

`karo fleet check` starts work on other machines. Whoever starts it is alone responsible for these points, before the first run:

- that they may log in to these servers over SSH and read their management controllers
- that the power strips (PDUs), the supply and the cooling of each rack carry the load of the nodes that work at once. `max_concurrent_per_rack` sets how many that are, and 4 is a cautious guess of ours and no measurement of your rack
- that it happens in a maintenance window, and that nobody else's work runs on these servers

`--read-only` reads every server and puts no load on any of them.

## Not for anything that a life depends on

KarOptimus isn't made, tested or approved for medical devices, aircraft, vehicles, power plants, or any other system where a mistake can hurt somebody. Don't decide about such a system with it.

## What an AI on your device makes

Karo and the models in AI Studio run on your own device. They were made by other people, and KarOptimus neither trained nor changed them. Every text, answer, code, picture and clip is made right there. We never see it.

- A model can be wrong and sound certain. Check what matters before you act on it. Nothing it says is medical, legal or financial advice.
- You are responsible for what you ask for, for what you do with the result, and for keeping to the law and to the rights of others.
- Models marked as unfiltered come without the usual refusals. They stay hidden until you switch them on.

## The models and their licenses

We don't store or pass on any model. Your device fetches the file that you choose straight from Hugging Face, and its makers decide under which license. The name of that license stands beside the button, with a link to its text. By using a model you accept its license. Some of them forbid certain uses or business.

The same goes for Karo's own language model, its voice and the ear for the microphone.

## Names of others

NVIDIA, GeForce, RTX, AMD, Radeon, Intel, Apple, Mac, Google, Android, Windows, Open Compute Project, Hugging Face, Anthropic, Claude and the names of the models belong to their owners. They stand here only to say what KarOptimus was tried on, what it works with, or who made something. None of these companies and organizations has checked, approved or recommended KarOptimus, and it's not part of any of them. "OCPTV-compatible" means that its files follow the published format of the Open Compute Project. It's no certificate.

## Privacy

What stays on your device and which connections there are is in the [privacy policy](https://karoptimus.com/privacy.html).

## Changes and questions

If these terms change, the new date stands at the top, and the old versions stay in the [history of this file](https://github.com/TheMLEngineer/karoptimus/commits/main/docs/TERMS.md). Questions go to [hello@karoptimus.com](mailto:hello@karoptimus.com).
