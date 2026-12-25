#!/usr/bin/env bash
# Builds the LangCall app for real phones on this Wi-Fi, talking to the demo running on this Mac
# (scripts/start-local-demo.sh).
#
# Usage:  scripts/build-demo-apk.sh [mac-address]    default: this Mac's current Wi-Fi address
# Rebuild if the Mac's address changes (routers can hand out a new one after a restart).

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IP="${1:-$(ipconfig getifaddr en0 || ipconfig getifaddr en1)}"
[ -n "$IP" ] || { echo "❌ This Mac isn't on Wi-Fi/Ethernet." >&2; exit 1; }

cd "$ROOT/android-app" || exit 1
. "$ROOT/scripts/_gradle.sh"

echo "Building the app for a demo server at $IP …"
"$GRADLE" assembleDebug -PdevHost="$IP" -q || { echo "❌ Build failed (see above)." >&2; exit 1; }

OUT="$ROOT/android-app/app/build/outputs/apk/debug/LangCall-demo.apk"
cp app/build/outputs/apk/debug/app-debug.apk "$OUT"
cat <<EOF

✅ Built: $OUT
   (for a demo server at $IP — this Mac)

Install it:
   • Phone connected by USB (USB debugging on):  adb install -r "$OUT"
   • Or send the file to a friend (WhatsApp, Drive, …), open it on their Android phone
     and allow "Install unknown apps" when asked.
EOF
