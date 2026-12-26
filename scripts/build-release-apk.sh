#!/usr/bin/env bash
# Builds the LangCall app to share with anyone, anywhere: it talks to the server on Render and
# signs people in with your real Firebase project.
#
# Usage:  scripts/build-release-apk.sh [--play] [server-address]   default: https://lang-call.onrender.com
#
#   --play   build the Android App Bundle (.aab) to upload to Google Play Console, instead of an
#            .apk to share directly. Play requires bundles; see docs/PLAY_STORE.md.
#
# The first run makes the app's signing key, prints its fingerprints and tells you what to set up
# in Firebase. Keep android-app/keystore.jks and android-app/keystore.properties backed up: every
# later version of the app must be signed with the same key, or phones refuse to update it.

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP="$ROOT/android-app"
BUNDLE=""
if [ "${1:-}" = "--play" ]; then BUNDLE=1; shift; fi
SERVER="${1:-https://lang-call.onrender.com}"
SERVER="${SERVER%/}"
PACKAGE="com.techentrance.languageapp"
KEYSTORE="$APP/keystore.jks"
KEYPROPS="$APP/keystore.properties"
FIREBASE_JSON="$APP/app/google-services.json"

case "$SERVER" in
  https://*) ;;
  *) echo "❌ The server address must start with https:// — the shared app only talks to secure servers." >&2; exit 1 ;;
esac

# ── keytool comes with Java; Android Studio bundles one ─────────────────────────
KEYTOOL="$(command -v keytool)"
for k in "${JAVA_HOME:-/nonexistent}/bin/keytool" "/Applications/Android Studio.app/Contents/jbr/Contents/Home/bin/keytool"; do
  [ -n "$KEYTOOL" ] && break
  [ -x "$k" ] && KEYTOOL="$k"
done
[ -n "$KEYTOOL" ] || { echo "❌ keytool not found. Install Java 17 or Android Studio, then re-run." >&2; exit 1; }

# ── 1. The signing key (made once) ───────────────────────────────────────────────
if [ ! -f "$KEYPROPS" ]; then
  if [ -f "$KEYSTORE" ]; then
    echo "❌ $KEYSTORE exists but keystore.properties (its passwords) is missing. Restore it from your backup." >&2
    exit 1
  fi
  echo "Making the app's signing key (first run only) …"
  KS_PASS="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32)"
  export KS_PASS
  ( umask 077
    "$KEYTOOL" -genkeypair -noprompt -keystore "$KEYSTORE" -storetype PKCS12 -alias langcall \
      -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=LangCall" \
      -storepass:env KS_PASS -keypass:env KS_PASS >/dev/null &&
    printf 'storeFile=keystore.jks\nstorePassword=%s\nkeyAlias=langcall\nkeyPassword=%s\n' "$KS_PASS" "$KS_PASS" > "$KEYPROPS"
  ) || { echo "❌ Couldn't make the signing key." >&2; rm -f "$KEYSTORE" "$KEYPROPS"; exit 1; }
  NEW_KEY=1
fi
KS_PASS="$(sed -n 's/^storePassword=//p' "$KEYPROPS")"
export KS_PASS
FINGERPRINTS="$("$KEYTOOL" -list -v -keystore "$KEYSTORE" -alias langcall -storepass:env KS_PASS 2>/dev/null)"
SHA1="$(sed -n 's/^[[:space:]]*SHA1: //p' <<<"$FINGERPRINTS")"
SHA256="$(sed -n 's/^[[:space:]]*SHA256: //p' <<<"$FINGERPRINTS")"
[ -n "$SHA1" ] || { echo "❌ Couldn't read the signing key in $KEYSTORE (wrong password in keystore.properties?)." >&2; exit 1; }

print_fingerprints() {   # $1: indent
  printf '%sSHA-1:    %s\n%sSHA-256:  %s\n' "$1" "$SHA1" "$1" "$SHA256"
}

if [ -n "${NEW_KEY:-}" ]; then
  cat <<EOF
✅ Signing key made:  $KEYSTORE
   Back up keystore.jks AND keystore.properties now (e.g. a password manager or a USB drive).
   Lose them and you can never ship an update to people who installed this app.

EOF
fi

# ── 2. The Firebase project ──────────────────────────────────────────────────────
if [ ! -f "$FIREBASE_JSON" ]; then
  cat >&2 <<EOF
❌ android-app/app/google-services.json is missing, so sign-in wouldn't work for anyone.

Set up Firebase (once, free):
  1. https://console.firebase.google.com → Create a project.
  2. Build → Authentication → Get started → Sign-in method: turn on
     Email/Password, Google and Phone.
  3. Project settings (gear) → Your apps → Add app → Android.
     Package name:  $PACKAGE
     Add both fingerprints of this app's signing key (Project settings → Your apps →
     Add fingerprint; SHA-1 for Google sign-in, SHA-256 for phone-number sign-in):
$(print_fingerprints "       ")
  4. Download google-services.json into android-app/app/ and run this script again.
  5. On Render, set FIREBASE_PROJECT_ID to the project ID (Project settings → General).
EOF
  exit 1
fi

CHECK="$(python3 -I - "$FIREBASE_JSON" "$PACKAGE" "$SHA1" <<'PY'
import json, sys
path, package, sha1 = sys.argv[1], sys.argv[2], sys.argv[3].replace(":", "").lower()
try:
    data = json.load(open(path))
except Exception as e:
    print("bad", e); sys.exit()
clients = [c for c in data.get("client", [])
           if c.get("client_info", {}).get("android_client_info", {}).get("package_name") == package]
if not clients:
    print("wrong-app"); sys.exit()
print("project", data.get("project_info", {}).get("project_id", "?"))
oauth = [o for c in clients for o in c.get("oauth_client", [])]
if not any(o.get("client_type") == 3 for o in oauth):
    print("no-google")
elif not any(o.get("android_info", {}).get("certificate_hash", "").lower() == sha1 for o in oauth):
    print("no-sha1")
PY
)"
case "$CHECK" in
  bad*)      echo "❌ google-services.json isn't valid JSON (${CHECK#bad }). Download it again." >&2; exit 1 ;;
  wrong-app) echo "❌ google-services.json is for a different app. Add an Android app with package $PACKAGE in Firebase and download its file." >&2; exit 1 ;;
esac
PROJECT_ID="$(sed -n 's/^project //p' <<<"$CHECK")"
WARNINGS=""
if grep -q '^no-google' <<<"$CHECK"; then
  WARNINGS+="⚠️  Google sign-in isn't turned on in Firebase yet (Authentication → Sign-in method → Google),
   then download google-services.json again. Until then \"Continue with Google\" won't work.
"
elif grep -q '^no-sha1' <<<"$CHECK"; then
  WARNINGS+="⚠️  This signing key's SHA-1 isn't in google-services.json. Add both fingerprints in Firebase
   (Project settings → Your apps → Add fingerprint), download google-services.json again, rebuild.
   Until then \"Continue with Google\" won't work:
$(print_fingerprints "   ")
"
fi

# ── 3. Is the server up, and running this version of the code? ──────────────────
echo "Checking $SERVER … (a sleeping free Render server can take up to a minute to wake)"
BODY="$(mktemp)"
CODE="$(curl -sS -m 90 -o "$BODY" -w '%{http_code}' "$SERVER/languages" 2>/dev/null)"
if [ "$CODE" = 200 ] && grep -q '"coming_soon"' "$BODY"; then
  :   # up to date
elif [ "$CODE" = 200 ]; then
  WARNINGS+="⚠️  $SERVER is running older server code. Redeploy it so it matches this app
   (Punjabi voice fix, the languages marked \"coming soon\").
"
elif grep -qi 'suspended' "$BODY"; then
  WARNINGS+="⚠️  Render has suspended $SERVER, so the app can't sign anyone in or connect calls.
   Open the service in the Render dashboard and resume it (check billing / free-hours limits).
"
elif [ -z "$CODE" ] || [ "$CODE" = 000 ]; then
  WARNINGS+="⚠️  Couldn't reach $SERVER. Deploy the server on Render before you share the app.
"
else
  WARNINGS+="⚠️  $SERVER answered HTTP $CODE instead of the language list. Check the Render logs.
"
fi
rm -f "$BODY"
if [ "$CODE" = 200 ] && [ "$(curl -sS -m 30 -o /dev/null -w '%{http_code}' "$SERVER/legal" 2>/dev/null)" != 200 ]; then
  WARNINGS+="⚠️  $SERVER has no /legal yet (older server code): no Privacy Policy or Terms pages, no
   consent screen, no complaints. Redeploy the server before you publish — Play needs those pages.
"
fi

# ── 4. Build ─────────────────────────────────────────────────────────────────────
cd "$APP" || exit 1
. "$ROOT/scripts/_gradle.sh"
VERSION="$(sed -n 's/^[[:space:]]*versionName "\(.*\)"/\1/p' app/build.gradle)"
CODE_NUMBER="$(sed -n 's/^[[:space:]]*versionCode \([0-9]*\).*/\1/p' app/build.gradle)"

if [ -n "$BUNDLE" ]; then
  echo "Building the bundle for Google Play ($SERVER) …"
  "$GRADLE" bundleRelease -PserverUrl="$SERVER" -q || { echo "❌ Build failed (see above)." >&2; exit 1; }
  OUT="$APP/app/build/outputs/bundle/release/LangCall-$VERSION.aab"
  cp app/build/outputs/bundle/release/app-release.aab "$OUT"
  cat <<EOF

✅ Built: $OUT
   Server:    $SERVER
   Firebase:  $PROJECT_ID
   Version:   $VERSION (versionCode $CODE_NUMBER)

Upload it in Play Console → Test and release → (Internal / Closed testing or Production) →
Create new release. The first upload turns on Play App Signing: keystore.jks becomes your
*upload* key and Google signs what phones install with its own key. Then:
  • Copy the SHA-1 and SHA-256 of Google's app signing key (Play Console → Test and release →
    App integrity → App signing) into Firebase (Project settings → Your apps → Add fingerprint)
    and download google-services.json again. Without them, Google and phone-number sign-in
    fail for everyone who installs from Play.
  • Every later upload needs a higher versionCode in android-app/app/build.gradle.
The rest of the Play Console checklist (data safety, content rating, permissions) is in
docs/PLAY_STORE.md.
EOF
  [ -n "$WARNINGS" ] && printf '\n%s' "$WARNINGS"
  exit 0
fi

echo "Building the app for $SERVER …"
"$GRADLE" assembleRelease -PserverUrl="$SERVER" -q || { echo "❌ Build failed (see above)." >&2; exit 1; }

OUT="$APP/app/build/outputs/apk/release/LangCall-$VERSION.apk"
cp app/build/outputs/apk/release/app-release.apk "$OUT"

cat <<EOF

✅ Built: $OUT
   Server:    $SERVER
   Firebase:  $PROJECT_ID
   Version:   $VERSION

Share it (WhatsApp, Drive, …). On each phone: open the file and allow "Install unknown apps".
A phone that has the demo build installed must uninstall it first — it was signed with a
different key. For the next update, raise versionCode and versionName in
android-app/app/build.gradle, or phones won't accept it as an update.
EOF
[ -n "$WARNINGS" ] && printf '\n%s' "$WARNINGS"
exit 0
