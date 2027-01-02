# Android: building, checking and signing the app

The app is the window of `karoptimus/shells/app/` with the Android adapter of `karoptimus/adapters/android/`, packed by [`flet build`](https://flet.dev/docs/publish/android/). Its settings stand in `pyproject.toml` under `[tool.flet]`.

| What | Value |
| --- | --- |
| Name of the package | `com.karoptimus.app` |
| Oldest Android | 8 (API 26) |
| Made for | Android 16 (API 36) |
| Chips | `arm64-v8a` for phones, `x86_64` for Chromebooks and emulators |
| Permissions | `INTERNET`, `ACCESS_NETWORK_STATE`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_DATA_SYNC`, and `RECORD_AUDIO`, which Android asks about when somebody taps the microphone |
| Screen | turns, folds and resizes freely. The menu stands at the bottom on phones, and at the side from 600 dp on |

No model is in the app. The app downloads one only after a tap, and asks again if the line costs money by the megabyte.

The engine that turns speech into text is in the app, because an Android app may not start programs that it has downloaded. [`packaging/build_ears.py`](../packaging/build_ears.py) builds it with Android's NDK from one exact commit of whisper.cpp, compared by its full name, and `flet build` packs it.

## Build

GitHub does it: [`android-build.yml`](../.github/workflows/android-build.yml) runs on every push to a branch whose name begins with `android-`, and it can be started by hand. Its result `android` holds `karoptimus.apk`, `karoptimus.aab` and `SHA256SUMS.txt`. Both are signed with a debug key, so they are for trying only: Google Play refuses them, and they never go into a release. Every build makes a new debug key, so one build can't update another. Remove the old app first, with its reports and models.

On your own machine you need Java 17 and about 10 GB of room. The first build asks you to accept Google's licenses and fetches Flutter, Android's tools and the NDK.

```bash
python packaging/build_ears.py out/ears && PIP_FIND_LINKS="$PWD/out/ears" uvx --python 3.13 --from "flet[cli]==1.2.0" flet build apk --python-version 3.13 --artifact karoptimus
```

## Check

```bash
python tools/check_android.py karoptimus.apk karoptimus.aab --aapt2 "$ANDROID_HOME/build-tools/36.0.0/aapt2"
```

It says that every native library is made for memory pages of 16 KB, also those inside zips, that the libraries of the `.apk` begin at multiples of 16 KB, and that the package asks for the five permissions above and for nothing else. For a second opinion on one library:

```bash
readelf -lW libpython3.13.so | grep LOAD
```

The last column has to say `0x4000`.

## Sign a release

The key decides who may publish updates. If it's lost, or if somebody else has it, that can't be repaired easily. It's made once, on your own machine, and never goes into this repository or to GitHub.

Take the checked `karoptimus.apk` from GitHub and sign it. You need Java 17 or newer and Android's build-tools:

```bash
bash packaging/sign_android.sh karoptimus.apk
```

The first time it makes the key, `~/karoptimus-android-key.jks`, and asks for a new password twice. Then it signs the app and writes `karoptimus-android.apk` beside the old file. Java's `keytool` and Android's `apksigner` ask for the password themselves, so no script of ours sees it. Keep a copy of the key and the password in two safe places, away from this computer.

Check the signed app like the other one, and look who signed it. It has to say `CN=KarOptimus`:

```bash
python tools/check_android.py karoptimus-android.apk --aapt2 "$ANDROID_HOME/build-tools/36.0.0/aapt2"
```

```bash
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify --print-certs karoptimus-android.apk
```

GitHub makes the release with the files for the other systems. The Android app follows by hand, with its line in the list of checksums. In the folder of the signed app:

```bash
gh release download v2.0.0 --pattern SHA256SUMS.txt && sha256sum karoptimus-android.apk >> SHA256SUMS.txt && gh release upload v2.0.0 karoptimus-android.apk SHA256SUMS.txt --clobber
```

For Google Play, sign the `.aab` with the same key:

```bash
jarsigner -keystore ~/karoptimus-android-key.jks karoptimus.aab karoptimus
```

The number of the build has to grow with every upload to Google Play. It's `build_number` in `pyproject.toml`.

When you set up Play App Signing, choose [your own key](https://support.google.com/googleplay/android-developer/answer/9842756) and not one that Google makes. Then the app from the website and the one from Google Play carry the same signature, and each can update the other. With a key of Google's, people would have to remove one before they install the other.

## What the app can and can't check

39 of the 71 tests run on a phone, 16 of them with limits that the report names. 32 don't, each with its reason: no adapter for graphics yet (12), hidden by the sandbox (6), one memory for everything (5), no PCIe link (5), no fan (1), a test that wears the storage (1), too little memory for a second server (1), and eight hours without anybody looking (1).

A run needs the screen: Android slows down apps that nobody sees, and then the speeds would be wrong. So the screen stays on, and a run stops without a verdict if you leave the app. Downloads go on in the background. The app doesn't ask for the right to show notifications, so from Android 13 on you find a running download in the list of active apps, not in the notification drawer.

## Before closed testing on Google Play

Looked up on December 26, 2026. Google changes these rules, so read the linked pages again on the day.

Ready:

- [x] The app is made for API 36, which new apps have needed [since August 31, 2026](https://support.google.com/googleplay/android-developer/answer/11926878).
- [x] Every native library fits memory pages of 16 KB. Five permissions, none of them for location, contacts, camera or storage. The one for the microphone is asked for only after a tap on it.
- [x] The guide for the key and the signed build is above.

Only the owner of the account can do these:

- [ ] A Play Console account, with the identity confirmed.
- [ ] The first `.aab`, signed with the key from above.
- [ ] The form about data safety. It asks for the address of the privacy policy, which is `https://karoptimus.com/privacy.html`, made from [PRIVACY.md](PRIVACY.md). For that form: no data collected and no data shared, as I read the definitions of Google. Speech is written down on the phone and never leaves it. Read them again on the day. The clock check, the network tests and the downloads send nothing about the person, but every server sees the address of the line.
- [ ] The [form about foreground services](https://support.google.com/googleplay/android-developer/answer/13392821), with a short video: tap on "Download", leave the app, and show that the download goes on. The type is `dataSync`.
- [ ] The other forms: content rating, target audience, ads (none), and what the app does.
- [ ] Icon in 512x512, a banner in 1024x500, and at least two pictures of the screen from a real phone.
- [ ] Testers. A personal account made after November 13, 2023 needs [at least 12 testers for 14 days without a gap](https://support.google.com/googleplay/android-developer/answer/14151465), before it may ask for production. With 16 to 20 invited, a few may drop out.

For the `.apk` on the website, which is a beta:

- [ ] Google is starting to demand that [every developer is verified](https://developer.android.com/developer-verification/guides), also outside Google Play: since September 2026 in Brazil, Indonesia, Singapore and Thailand, and in the rest of the world from 2027 on. Register the name `com.karoptimus.app` with its key there.
- [ ] A test on real phones, one of them with pages of 16 KB. Version 1.2.4 ran on one real phone, and what went wrong there has been repaired since. That repair has only run on emulators.
