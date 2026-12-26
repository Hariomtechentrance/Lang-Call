#!/usr/bin/env bash
# Runs everything a LangCall demo needs on this Mac, for phones on the same Wi-Fi:
#   • Firebase Auth emulator  (port 9099) — sign-in. No real SMS: OTP codes are printed here.
#   • LangCall backend        (port 8000) — calls and live translation.
#
#   • Admin panel             http://localhost:8000/admin — sign in as admin@langcall.test / admin123
#     (a login on the local sign-in emulator only; set ADMIN_EMAILS to use other addresses)
#
# Usage:  scripts/start-local-demo.sh          Ctrl+C stops everything.
# Phones need the app built for this Mac:  scripts/build-demo-apk.sh
# Accounts, call history and logs are kept in ~/.langcall-demo/ between runs. That folder is
# outside the project on purpose: the Desktop is synced by iCloud Drive, which would upload the
# thousands of Python package files and slow the whole Mac down.

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
STATE="$HOME/.langcall-demo"
DATA="$STATE/data"
VENV="$STATE/venv"
PROJECT=demo-langcall
ADMIN_EMAILS="${ADMIN_EMAILS:-admin@langcall.test}"
ADMIN_PASSWORD=admin123
mkdir -p "$DATA"

die() { echo "❌ $*" >&2; exit 1; }

for port in 8000 9099; do
  if lsof -nP -iTCP:$port -sTCP:LISTEN >/dev/null 2>&1; then
    die "Port $port is already in use (is the demo already running?). Stop that first."
  fi
done
command -v firebase >/dev/null || die "Firebase CLI missing. Install it:  npm install -g firebase-tools"

# The speech-recognition library needs Python 3.11 or 3.12 (it uses audioop, removed in 3.13)
if [ ! -x "$VENV/bin/uvicorn" ]; then
  PY="$(command -v python3.12 || command -v python3.11)"
  [ -n "$PY" ] || die "Python 3.11 or 3.12 needed:  brew install python@3.11"
  echo "Setting up the backend in $VENV (first run only, a few minutes)…"
  "$PY" -m venv "$VENV" && "$VENV/bin/pip" install -q --upgrade pip \
    || die "Couldn't create the Python environment (see above)."
fi
# (Re)install packages whenever backend/requirements.txt changes, not just on the first run
REQ_SUM="$(shasum "$ROOT/backend/requirements.txt" | cut -d' ' -f1)"
if [ "$(cat "$VENV/.requirements.sha" 2>/dev/null)" != "$REQ_SUM" ]; then
  echo "Installing the backend's packages (requirements.txt changed)…"
  # --prefer-binary: take the newest version with a ready-made package for this Mac instead of
  # compiling a newer one from source (e.g. bcrypt 5.1 has no Intel-Mac build and needs Rust)
  "$VENV/bin/pip" install -q --prefer-binary -r "$ROOT/backend/requirements.txt" \
    || die "Couldn't install the backend's packages (see above)."
  echo "$REQ_SUM" > "$VENV/.requirements.sha"
fi

IP="$(ipconfig getifaddr en0 || ipconfig getifaddr en1)"
[ -n "$IP" ] || die "This Mac isn't on Wi-Fi/Ethernet — phones won't be able to reach it."

PIDS=""
cleanup() {
  trap - EXIT INT TERM
  echo; echo "Stopping…"
  # shellcheck disable=SC2086
  kill $PIDS 2>/dev/null
  pkill -f "tail -n 0 -F $DATA/backend.log" 2>/dev/null
  wait 2>/dev/null
  echo "Stopped. (Accounts are saved for next time.)"
  exit 0
}
trap cleanup EXIT INT TERM

# ── Firebase Auth emulator (keeps accounts between runs) ──
echo '{"emulators":{"auth":{"port":9099,"host":"0.0.0.0"},"ui":{"enabled":false}}}' > "$DATA/firebase.json"
IMPORT=""
[ -f "$DATA/auth-export/firebase-export-metadata.json" ] && IMPORT="--import=$DATA/auth-export"
# shellcheck disable=SC2086
(cd "$DATA" && exec firebase emulators:start --only auth --project "$PROJECT" $IMPORT \
   --export-on-exit="$DATA/auth-export" >"$DATA/firebase.log" 2>&1) &
PIDS="$PIDS $!"

# ── Backend ──
(cd "$ROOT/backend" && exec env \
   DATABASE_URL="sqlite:///$DATA/langcall-demo.db" \
   FIREBASE_AUTH_EMULATOR_HOST=localhost:9099 FIREBASE_PROJECT_ID="$PROJECT" \
   ADMIN_EMAILS="$ADMIN_EMAILS" \
   "$VENV/bin/uvicorn" main:app --host 0.0.0.0 --port 8000 >"$DATA/backend.log" 2>&1) &
PIDS="$PIDS $!"

printf "Starting"
for _ in $(seq 1 60); do
  curl -s -o /dev/null http://localhost:8000/health && curl -s -o /dev/null http://localhost:9099/ && break
  printf "."; sleep 1
done
echo
curl -s -o /dev/null http://localhost:8000/health || die "Backend didn't start — see $DATA/backend.log"
curl -s -o /dev/null http://localhost:9099/ || die "Sign-in emulator didn't start — see $DATA/firebase.log"

# An admin login on the sign-in emulator for each admin address (email verified, as the panel requires)
"$VENV/bin/python" - "$PROJECT" "$ADMIN_PASSWORD" ${ADMIN_EMAILS//,/ } <<'PYEOF'
import json, sys, urllib.request, urllib.error
project, password, emails = sys.argv[1], sys.argv[2], sys.argv[3:]
base = "http://localhost:9099/identitytoolkit.googleapis.com/v1"
def post(path, body, owner=False):
    req = urllib.request.Request(base + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    if owner:
        req.add_header("Authorization", "Bearer owner")
    try:
        return json.load(urllib.request.urlopen(req))
    except urllib.error.HTTPError as e:
        return json.load(e)
for email in emails:
    r = post("/accounts:signUp?key=fake-api-key", {"email": email, "password": password})
    if "localId" not in r:   # already there: find it, and leave a changed password alone
        r = post(f"/projects/{project}/accounts:lookup", {"email": [email]}, owner=True)
        r = (r.get("users") or [{}])[0]
    if r.get("localId"):
        post(f"/projects/{project}/accounts:update", {"localId": r["localId"], "emailVerified": True}, owner=True)
PYEOF

cat <<EOF

✅ LangCall local demo is running on this Mac: $IP
   • Phones must be on the same Wi-Fi as this Mac.
   • Install the app built for this address:  scripts/build-demo-apk.sh
     (rebuild it if this Mac's address changes)
   • Sign in on each phone with "Continue with mobile number".
     No SMS is sent — the code appears below.
   • Calls are made inside the app: enter the other person's number → Call with translation.
   • Admin panel (on this Mac):  http://localhost:8000/admin
     Sign in with email $(echo "$ADMIN_EMAILS" | cut -d, -f1)  password $ADMIN_PASSWORD

Live log (Ctrl+C to stop):
EOF

# Show what each person said and its translation as calls happen
tail -n 0 -F "$DATA/backend.log" 2>/dev/null \
  | grep --line-buffered -E "\[STT\]|\[TRANSLATE\].* via|\[PIPELINE\]|failed|joined|disconnected|Firebase login" &
PIDS="$PIDS $!"

# Print each new OTP code once
SEEN="$DATA/.otp-seen"; : > "$SEEN"
while true; do
  curl -s "http://localhost:9099/emulator/v1/projects/$PROJECT/verificationCodes" \
    | "$VENV/bin/python" -c '
import json, sys
seen = set(open(sys.argv[1]).read().split())
try:
    codes = json.load(sys.stdin).get("verificationCodes", [])
except Exception:
    codes = []
with open(sys.argv[1], "a") as f:
    for c in codes:
        if c["sessionInfo"] not in seen:
            phone, code = c["phoneNumber"], c["code"]
            print(f"🔑  Sign-in code for {phone}:  {code}", flush=True)
            f.write(c["sessionInfo"] + "\n")
' "$SEEN"
  sleep 1
done
