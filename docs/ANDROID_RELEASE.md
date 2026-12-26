# Android: building, checking and signing the app

The app is the window of `app_flet/` with the Android adapter of `karoptimus/adapters/android/`, packed by [`flet build`](https://flet.dev/docs/publish/android/). Its settings stand in `pyproject.toml` under `[tool.flet]`.

| What | Value |
| --- | --- |
| Name of the package | `com.karoptimus.app` |
| Oldest Android | 8 (API 26) |
| Made for | Android 16 (API 36) |
| Chips | `arm64-v8a` for phones, `x86_64` for Chromebooks and emulators |
| Permissions | `INTERNET`, `ACCESS_NETWORK_STATE`, `FOREGROUND_SERVICE`, `FOREGROUND_SERVICE_DATA_SYNC` |
| Screen | turns, folds and resizes freely. The menu stands at the bottom on phones, and at the side from 600 dp on |

No language model is in the app. The app downloads one only after a tap, and asks again if the line costs money by the megabyte.

## Build

GitHub does it: [`android-build.yml`](../.github/workflows/android-build.yml) runs on every push to `milestone-5` and can be started by hand once it's on `main`. Its result `android` holds `karoptimus.apk`, `karoptimus.aab` and `SHA256SUMS.txt`. Both are signed with a debug key, so they are for trying only: Google Play refuses them. Every build makes a new debug key, so one build can't update another. Remove the old app first, with its reports and models.

On your own machine you need Java 17 and about 10 GB of room. The first build asks you to accept Google's licenses and fetches Flutter, Android's tools and the NDK.

```bash
uvx --python 3.13 --from "flet[cli]==1.2.0" flet build apk --python-version 3.13 --artifact karoptimus
```

## Check

```bash
python tools/check_android.py karoptimus.apk karoptimus.aab --aapt2 "$ANDROID_HOME/build-tools/36.0.0/aapt2"
```

It says that every native library is made for memory pages of 16 KB, also those inside zips, that the libraries of the `.apk` begin at multiples of 16 KB, and that the package asks for the four permissions above and for nothing else. For a second opinion on one library:

```bash
readelf -lW libpython3.13.so | grep LOAD
```

The last column has to say `0x4000`.

## Sign a release

The key decides who may publish updates. If it's lost, or if somebody else has it, that can't be repaired easily. It's made once, on your own machine, and never goes into this repository or to GitHub.

Make the key. `keytool` belongs to Java and asks for a password:

```bash
keytool -genkeypair -v -keystore ~/karoptimus-upload.jks -storetype PKCS12 -alias upload -keyalg RSA -keysize 4096 -validity 10000
```

Keep a copy of the file and the password in two safe places. Then let the build use it. The two `read` lines keep the password off the screen and out of the history of your shell:

```bash
export FLET_ANDROID_SIGNING_KEY_STORE="$HOME/karoptimus-upload.jks" FLET_ANDROID_SIGNING_KEY_ALIAS=upload
```

```bash
read -rs FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD && export FLET_ANDROID_SIGNING_KEY_STORE_PASSWORD
```

```bash
flet build aab --python-version 3.13 --artifact karoptimus --build-number 1
```

```bash
flet build apk --python-version 3.13 --artifact karoptimus --build-number 1
```

`--build-number` has to grow with every upload. Look who signed the result:

```bash
"$ANDROID_HOME/build-tools/36.0.0/apksigner" verify --print-certs build/apk/karoptimus.apk
```

```bash
jarsigner -verify -verbose:summary build/aab/karoptimus.aab
```

With Play App Signing, Google signs what people get with a key of its own, and yours only proves that an upload comes from you. So the `.apk` from this page and the app from Google Play carry different signatures, and one can't update the other. Say so next to the download.

## What the app can and can't check

39 of the 71 tests run on a phone, 16 of them with limits that the report names. 32 don't, each with its reason: no adapter for graphics yet (12), hidden by the sandbox (6), one memory for everything (5), no PCIe link (5), no fan (1), a test that wears the storage (1), too little memory for a second server (1), and eight hours without anybody looking (1).

A run needs the screen: Android slows down apps that nobody sees, and then the speeds would be wrong. So the screen stays on, and a run stops without a verdict if you leave the app. Downloads go on in the background. The app doesn't ask for the right to show notifications, so from Android 13 on you find a running download in the list of active apps, not in the notification drawer.

## Before closed testing on Google Play (step 32)

Looked up on December 26, 2026. Google changes these rules, so read the linked pages again on the day.

Ready:

- [x] The app is made for API 36, which new apps have needed [since August 31, 2026](https://support.google.com/googleplay/android-developer/answer/11926878).
- [x] Every native library fits memory pages of 16 KB. Four permissions, none of them for location, contacts, camera or storage.
- [x] The guide for the key and the signed build is above.

Only the owner of the account can do these:

- [ ] A Play Console account, with the identity confirmed.
- [ ] The upload key, made as above, and the first signed `.aab`.
- [ ] A page with the privacy policy, on the web. The form about data safety asks for it. What it can say: no report and no measurement leaves the phone, unless somebody exports a file. The app does make these connections, and each server sees the address of the line. Every check, the quick one too, asks `www.cloudflare.com` and `www.google.com` for the time (SYS-06). The tests of the network load a public file from PyPI. A language model comes from Hugging Face, after a tap.
- [ ] The [form about foreground services](https://support.google.com/googleplay/android-developer/answer/13392821), with a short video: tap on "Download", leave the app, and show that the download goes on. The type is `dataSync`.
- [ ] The other forms: content rating, target audience, ads (none), and what the app does.
- [ ] Icon in 512x512, a banner in 1024x500, and at least two pictures of the screen from a real phone.
- [ ] Testers. A personal account made after November 13, 2023 needs [at least 12 testers for 14 days without a gap](https://support.google.com/googleplay/android-developer/answer/14151465), before it may ask for production. With 16 to 20 invited, a few may drop out.

For the `.apk` as a direct download:

- [ ] Google is starting to demand that [every developer is verified](https://developer.android.com/developer-verification/guides), also outside Google Play: since September 2026 in Brazil, Indonesia, Singapore and Thailand, and in the rest of the world from 2027 on. Register the name `com.karoptimus.app` with its key there.
- [ ] A test on real phones first, one of them with pages of 16 KB. So far the app has only run on an emulator.
