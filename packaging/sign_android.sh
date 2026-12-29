#!/usr/bin/env bash
# Signs the Android app with a key that only its owner has:   bash packaging/sign_android.sh karoptimus.apk
#
# The first time it makes the key. Java's keytool and Android's apksigner ask for the password themselves. This script
# never sees it, and neither the key nor the password goes into this folder, to GitHub, or anywhere else.
set -euo pipefail

fail() { echo "$1" >&2; exit 1; }
app="${1:-}"
[ -f "$app" ] || fail "Which app? For example: bash packaging/sign_android.sh karoptimus.apk"
[ "$(id -u)" != 0 ] || fail "Please run this without sudo."
key="${KAROPTIMUS_ANDROID_KEY:-$HOME/karoptimus-android-key.jks}"
sdk="${ANDROID_HOME:-$HOME/Android/Sdk}"
signed="$(dirname -- "$app")/karoptimus-android.apk"
command -v keytool > /dev/null || fail "keytool is missing. It belongs to Java 17 or newer."
signer="$(find "$sdk/build-tools" -maxdepth 2 -name apksigner 2> /dev/null | sort -V | tail -1)"
[ -n "$signer" ] || fail "apksigner is missing. It belongs to Android's build-tools, looked for in $sdk"
quiet=-J-enable-native-access=ALL-UNNAMED      # apksigner makes two dashes of it

half="$(mktemp -d "$(dirname -- "$key")/.karoptimus-key.XXXXXX")"
trap 'rm -f -- "$half/key" "$half/why"; rmdir -- "$half"' EXIT
if [ ! -f "$key" ]; then
    echo "1 of 2: your key is made now. Choose a new password with at least 8 characters, and type it twice."
    echo "        Nothing appears while you type. That's how it should be."
    keytool -genkeypair -keystore "$half/key" -storetype PKCS12 -alias karoptimus -keyalg RSA -keysize 4096 \
        -validity 10000 -dname "CN=KarOptimus" || true
    [ -f "$half/key" ] || fail "No key was made. Start again whenever you like."
    chmod 600 "$half/key"
    mv -n -- "$half/key" "$key"
    [ -f "$key" ] || fail "The key could not be put at $key"
else
    echo "1 of 2: your key is there: $key"
fi

echo "2 of 2: the app is signed. Type the password of your key."
rm -f -- "$signed.part"
for try in 1 2 3; do
    "$signer" "$quiet" sign --ks "$key" --ks-key-alias karoptimus --v4-signing-enabled false --out "$signed.part" \
        "$app" 2> "$half/why" && break
    grep -q "password was incorrect\|UnrecoverableKey" "$half/why" || { cat "$half/why" >&2; break; }
    [ "$try" = 3 ] || echo "That wasn't the password of this key. Try it once more."
done
[ -f "$signed.part" ] || fail "The app was not signed. Your key is untouched. Start again whenever you like."
told="$("$signer" "$quiet" verify --print-certs "$signed.part")" || fail "The signature isn't right."
grep -q "certificate DN: CN=KarOptimus$" <<< "$told" || fail "This is signed with another key: $told"
mv -f -- "$signed.part" "$signed"

echo
echo "Done. The signed app: $signed"
grep -m 1 "SHA-256" <<< "$told"
echo
echo "Now keep a copy of $key and its password in two safe places, away from this computer."
echo "Whoever loses them can never update the app again, and whoever finds them can."
