# Going live — LangCall production runbook

What "live" means today: the **server runs on paid, always-on hosting with a real database**, and
people install the **signed APK you share directly** (WhatsApp, Drive, your website).
The Google Play Store comes later — see [Before the Play Store](#before-the-play-store).

## How it fits together

```
Android app ──HTTPS / WSS──▶  Render web service (FastAPI, 1 process, Singapore)
   │                              ├── PostgreSQL (Render)     accounts, calls, blocks
   │                              ├── Redis (Render Key Value) rate-limit counters
   │                              ├── Google speech / translate / voice (free endpoints)
   │                              └── Google Play Developer API   checks minute-pack purchases
   ├── Firebase Authentication: email + verification, Google, mobile OTP, forgot password
   └── Google Play Billing: buying minute packs (Play Store copies only)
```

| Piece | What it does | Where |
|---|---|---|
| **Database** | PostgreSQL. Schema changes are versioned migrations that run by themselves at start-up | `backend/migrations/`, `backend/db_migrate.py` |
| **Authentication** (who you are) | Firebase signs people in; the server checks the Firebase token and issues its own 7-day session. The app renews sessions silently | `backend/firebase_service.py`, `auth.py`; app `auth/SessionRefresher.kt` |
| **Authorization** (what you may do) | Every request is tied to one account. You can only see your own profile and history, only join calls you are part of, and other people's email/number are never shown. Logout revokes all sessions. Accounts can be suspended | `backend/main.py`, `auth.py` |
| **Redis** | Shared rate limits (survive restarts). If Redis is down the server keeps working with in-memory limits | `backend/ratelimit.py` |
| **Minutes** (revenue) | 10 free minutes per mobile number, then minute packs bought on Google Play. The caller pays per second while both are connected; answering is free | `backend/wallet.py`, `play_billing.py`; app `WalletActivity.kt`, `billing/PlayBilling.kt` |
| **Admin panel** | A web page at `/admin` for LangCall's team: users, live calls, call history, reports, minutes, audit log, server health. Only the email addresses in `ADMIN_EMAILS` can sign in | `backend/admin.py`, `backend/admin/`; app `ReportDialog.kt` |
| **Config safety** | In production the server refuses to start with a weak key, SQLite, no Firebase project, the test sign-in emulator, free test top-ups, or an unreadable Google Play key | `backend/config.py` |

## Steps for today (about 1–2 hours, mostly waiting for builds)

### 1. Real Firebase project (sign-in) — ~20 min
Follow [FIREBASE_SETUP.md](FIREBASE_SETUP.md). Also:
- Add the **release** key's SHA-1 and SHA-256 (`scripts/build-release-apk.sh` prints them) to the
  Firebase Android app. Without them, Google and phone sign-in fail on the shared APK.
- Upgrade to **Blaze** for real SMS and set a **budget alert** first.

### 2. Server on Render — ~20 min
1. Get this branch onto the branch Render deploys (normally `main`).
2. Render dashboard → **New → Blueprint** → choose the repo, and set **Blueprint Path** to
   `backend/render.yaml` (Render looks at the top of the repo otherwise). It shows the cost of each
   item before creating anything:
   - `langcall-api`: Starter web service, about **US$7/month**. Always on: the free plan sleeps
     after 15 minutes, which disconnects every phone waiting for calls.
   - `langcall-db`: PostgreSQL Basic 256 MB, about **US$6/month**. Free databases are deleted after 30 days.
   - `langcall-redis`: Key Value, **free**.
3. When asked, fill in **FIREBASE_PROJECT_ID** (Firebase → Project settings). `SENTRY_DSN` is
   optional (free error reports from sentry.io; leave empty for now). For the admin panel, fill in
   **ADMIN_EMAILS** and **FIREBASE_WEB_API_KEY** too ([Admin panel](#admin-panel) says where they
   come from); you can also leave them empty and add them later.
   For the public website and the law (Privacy Policy, Terms, Grievance Officer page), fill in
   **COMPANY_NAME, COMPANY_ADDRESS, SUPPORT_EMAIL, GRIEVANCE_OFFICER_NAME, GRIEVANCE_EMAIL and
   PUBLIC_URL**. Until then those pages show yellow placeholders. For incoming calls by push
   message, paste a Firebase service-account key into **FIREBASE_SERVICE_ACCOUNT** (Firebase →
   Project settings → Service accounts → Generate new private key). Details:
   [INDIA_COMPLIANCE.md](INDIA_COMPLIANCE.md).
4. The old suspended `lang-call` service: delete it once the new one works. Its free database has
   most likely expired already. If it hasn't and it holds real users, tell me first and I'll move them.
5. Check it: `curl https://<your-service>.onrender.com/ready` must answer
   `{"status":"ok","database":true,"redis":true}`.
   If the deploy fails, the log's first `FATAL:` line names the missing setting.

### 3. Build and share the app — ~15 min
```
scripts/build-release-apk.sh https://<your-service>.onrender.com
```
It checks that `google-services.json` matches, that the server is up and running current code, and
signs the APK with `android-app/keystore.jks`. **Back up `keystore.jks` and `keystore.properties`
somewhere safe (not only this Mac)**: without them you can never ship an update to installed apps.

### 4. Smoke test on two real phones — ~15 min
- [ ] Sign up with mobile OTP on phone A, with Google on phone B
- [ ] B verifies its mobile number; A calls B; both hear translations; End call works on both
- [ ] Call history shows the call on both phones
- [ ] Both phones show "⏱ 10 min left"; after the call only the caller's minutes went down
- [ ] Profile → Delete my account works (use a throwaway account)
- [ ] During a call, phone B taps **⚑ Report** → "Spam", leaves "Also block" ticked → the call ends,
      and the report shows under **Reports** in the admin panel
- [ ] First launch shows the consent screen (try the ಕನ್ನಡ button); calls work only after "Agree"
- [ ] With phone B **locked**, A calls B: B rings (by push message once FIREBASE_SERVICE_ACCOUNT is set)
- [ ] Profile → Help & complaints → send one; it appears under **Complaints** in the admin panel
- [ ] `https://<your-service>.onrender.com/privacy` and `/delete-account` open on a phone
- [ ] Render logs show no `ERROR` lines and no call transcripts
- [ ] Render logs don't say `None of cf-connecting-ip, true-client-ip came with a request` (if they do,
      per-IP limits can't see real addresses: see [Security](#security))

## Running it

- **Logs:** Render → langcall-api → Logs. Every hour a `Stats:` line shows active calls and connected phones.
- **Users, reports, live calls, minutes:** the [admin panel](#admin-panel) at `/admin`.
- **Deploys** need no downtime planning: migrations run before traffic switches over, and phones
  reconnect and carry on (a call in progress pauses for a few seconds).
- **Schema changes:** `cd backend && alembic revision -m "what changed"`, write `upgrade()`, deploy.
  Keep them additive (new nullable columns, new tables): the old version runs against the new
  schema for a minute during each deploy.
- **Rotating SECRET_KEY** is safe: every session ends, and the apps renew theirs silently.
- **Capacity:** one process holds all live calls. When it gets busy, move to a bigger Render
  instance. Running several instances needs call rooms moved into Redis first (not done yet).

## Security

Checked on 26 December 2026 (an endpoint-by-endpoint review plus a live attack run; the attacks are
tests in `backend/tests/test_security_review.py`, so they run on every change).

What protects what:
- **Every endpoint needs a sign-in** except the public pages, sign-in itself, the complaint form,
  `/legal`, `/languages`, `/health` and `/ready`. A test walks every route and fails if a new one
  is left open by mistake.
- **Sessions**: the server signs its own tokens (SECRET_KEY); signing out, a suspension or a
  password change ends every session at once. Admin sessions are a separate cookie (HttpOnly,
  SameSite=Strict, HTTPS only) and every admin request also needs a header other websites can't
  send. Removing an address from `ADMIN_EMAILS` ends that admin's access at their next click; to
  end every session of everyone at once, rotate `SECRET_KEY`.
- **Who can do what**: only the two people on a call can join its room, save it or report it; only
  the person called can answer or decline. Looking up a number needs a mobile number of your own (as calling does),
  and is limited to 20 a minute and 300 a day per account.
- **Rate limits per IP** (sign-in, complaints) read the caller's address from the header Cloudflare
  sets in front of Render (`CF-Connecting-IP`, then `True-Client-IP`): Render's proxy passes on
  whatever `X-Forwarded-For` a caller sends, so that header could be faked. If your host is not
  behind Cloudflare, set `CLIENT_IP_HEADER` to the header your host sets (or to an empty value).
- **Costs**: a phone can send at most real-time audio (a little more for a few seconds after a bad
  network moment), so a modified app can't run up speech-service bills. Calls end at
  `MAX_CALL_MINUTES`.
- **Size limits**: request bodies over 64 KB are refused (also ones sent in chunks), WebSocket
  messages over 1 MB too.
- **Web pages**: the public pages run no scripts at all; the admin panel and `/delete-account` run
  only their own scripts and Google's sign-in (Content-Security-Policy). Everything people typed is
  shown as text, never as HTML.
- **The app**: release builds talk HTTPS only, to the server built in (the server can't be
  changed in the app), trust only the phone's built-in certificates, keep no backups of app data,
  and don't log tokens.

Known and accepted:
- Old app versions may still put the session token in the WebSocket address (`?token=`), where
  access logs can see it. Current versions send it in a header. Turn the fallback off once
  nobody uses the old versions.
- The legacy email + password endpoints say whether an email has an account. They are off in
  production (`ALLOW_LEGACY_PASSWORD_AUTH`).
- Call durations in Call history come from the phones (clamped to the call limit). Minutes are
  charged by the server's own clock, not from these.

## Selling minutes (Google Play)

**How it works**
- Every mobile number gets **10 free minutes**, once (`FREE_MINUTES`). Deleting the account and
  signing up again with the same number gives none: the server keeps a one-way hash of numbers
  that had them (mention this in the privacy policy: it is kept to prevent abuse).
- **The caller pays, by the second, only while both people are connected.** Ringing and answering
  are free. The caller sees the minutes left on the call screen, is warned with a minute left, and
  the call ends at zero (the other person sees "<name>'s minutes ran out. Call them back…").
- Minute packs are **Google Play in-app products**. Google sets the price the buyer sees; the server
  only knows product id → minutes (`MINUTE_PACKS`, default `minutes_30`, `minutes_120`, `minutes_500`).
  Every purchase is checked with Google before minutes are added, counts once, must have been made
  from the same LangCall account, and is then marked used at Google (so it can't be refunded
  automatically while the minutes stay).
- Every change is a row in `wallet_entries`; the app's Minutes screen shows the latest 30.

**The APK you share directly can't sell minutes.** Google Play Billing only works in copies
installed from Google Play. Those users get their 10 free minutes; after that, until LangCall is on
the Play Store, either add minutes by hand (below) or set `BILLING_ENABLED=false` so calls are free.

**Set-up** (needs the app in Play Console with at least an internal-testing release)
1. Play Console → your app → Monetize → Products → **In-app products** → create `minutes_30`,
   `minutes_120`, `minutes_500` (one-time products) and set their prices.
2. Play Console: enrol in the **15% service fee** programme (first US$1M a year). Otherwise Google takes 30%.
3. Google Cloud console (your Firebase project is fine) → APIs & Services → enable
   **Google Play Android Developer API**. IAM → Service accounts → create one (no roles) →
   Keys → Add key → JSON. Keep the file private.
4. Play Console → **Users and permissions** → Invite new users → the service account's email →
   app access: "View financial data, orders and cancellation survey responses" and
   "Manage orders and subscriptions". Google can take up to a day to let it in.
5. Render → langcall-api → Environment → `GOOGLE_PLAY_SERVICE_ACCOUNT` = the whole JSON → save.
   The start-up log line then says `Google Play purchases=on`.
6. Test without paying: Play Console → Settings → License testing → add your Gmail, install from
   the internal-testing link, buy a pack. It shows as "Bought 30 minutes (test purchase)".

**Running it**
- Give someone minutes (support, a goodwill credit): admin panel → Users → the person →
  **Give or take minutes**. They see it on their Minutes screen as "10 minutes from LangCall".
- Make every call free for a while: `BILLING_ENABLED=false` (minutes are kept, not used).
- New pack sizes: add the product in Play Console *and* to `MINUTE_PACKS` (e.g. `minutes_60:60`).

## Admin panel

A web page on the server itself: `https://<your-service>.onrender.com/admin`. It works on a laptop
or a phone browser. Nobody can use it until you list who may sign in.

**Set-up** (~10 min)
1. Firebase console → Project settings → General → Your apps → **Add app → Web** (`</>`), name it
   "LangCall admin", no hosting. Copy the `apiKey` value it shows. (This key is meant to be public:
   it only names your Firebase project. Access is decided by the steps below.)
2. Firebase → Authentication → **Settings → Authorized domains** → Add domain →
   `<your-service>.onrender.com`. Without this, "Sign in with Google" fails on the admin page.
3. Firebase → Authentication → Sign-in method: **Google** must be on (it already is for the app).
   **Email/Password** also works, but only for an address whose email has been verified.
4. Render → langcall-api → Environment:
   - `ADMIN_EMAILS` = the addresses allowed in, comma-separated, e.g. `you@gmail.com,partner@company.com`
   - `FIREBASE_WEB_API_KEY` = the `apiKey` from step 1

   Save. After the redeploy the start-up log line says `admin panel=on (2 admin(s))`.
5. Open `/admin` → **Sign in with Google** with one of those addresses.

To remove someone, delete their address from `ADMIN_EMAILS` and save: once Render has restarted,
their next click signs them out.
Admin sign-ins last 12 hours (`ADMIN_SESSION_HOURS`).

**What it shows and does**
| Page | What's there |
|---|---|
| **Overview** | Users (new today and this week, active, suspended), calls and talk minutes today, live calls now, minutes bought and used, open reports, a 14-day chart of calls, and how often translation works |
| **Users** | Search by name, email, mobile number or `#id`; filter by online, suspended or reported. Each person: their calls (when, with whom, how long — never what was said), minutes history, reports about them and by them, app version and phone model, last seen. Actions: **Suspend / Restore**, **Give or take minutes**, **Delete account** |
| **Live calls** | Every call happening now (who, languages, how long). **End call** stops one at once: both people hear "This call was ended by LangCall." |
| **Calls** | Call history for everyone: completed, or not answered (missed, declined, no answer) |
| **Reports** | What people reported from the app (reason, their words, which call). **Suspend** the reported person (closes every open report about them), **Resolve** or **Dismiss** |
| **Audit log** | Every admin action: who did what to whom, and when |
| **Server** | Database and Redis status, translation and speech timings, recent warnings and errors |

**Suspend or delete?**
- **Suspend** (the usual step): the app signs them out within seconds, any call they are on ends,
  and they can't sign back in, not even with a new account on the same mobile number. Their
  history stays for you to look at. **Restore** undoes it.
- **Delete** removes the account and its data for good, as "Delete my account" in the app does. Use
  it when someone asks you to delete their data. It can't be undone, and the same number could sign
  up again: suspend first if that's the worry.
- Neither removes the person's Firebase sign-in itself (the server has no Firebase admin
  credentials). If that's ever needed: Firebase → Authentication → Users → the person → Disable.

**Reports from the app.** In a call, **⚑ Report** sits next to End; in Call history every call has a
Report link. People choose a reason (abusive, spam, scam, sexual, something else), can add a few
words, and can block the person at the same time (blocking during a call ends it). Only someone who
was on that call can report it, and repeat reports about the same person are merged into one.

**Privacy.** The panel never shows what was said on a call (transcripts stay on the phones). It
does store, and your privacy policy should mention: reports and their text, when each person was
last active, and which app version and phone model they use.

## Known limits — read before you announce widely

1. **Speech, translation and voice use free, unofficial Google endpoints.** They are rate-limited
   per server IP address and can change or stop without notice. Under real traffic expect failed
   sentences. This is the biggest production risk. Next step: a paid provider (Sarvam AI is strong
   on Indian languages; Google Cloud is the alternative), which needs an account and API key from you.
2. **Incoming calls need push messages to be reliable.** The app (1.5+) and server support FCM
   push; it is on once the server has `FIREBASE_SERVICE_ACCOUNT` and the app is built with the real
   `google-services.json`. Without it, phones fall back to a background connection, which phone
   makers (vivo, Xiaomi, Oppo) kill and Android 15+ stops after 6 hours a day. Push delivery has
   not been tested on real phones yet: check it in closed testing.
3. One account = one phone at a time for incoming calls: the most recent phone to connect gets them.
4. **Speech quality differs by language** (measured 2026-12-26 on everyday sentences, all 11
   languages). Recognition gets most sentences word-perfect in Hindi, Kannada, Tamil, Telugu,
   Bengali, Marathi, Gujarati, Malayalam, Punjabi and Urdu. **Nepali is clearly the weakest**: words
   misheard in most sentences, and numbers often wrong. Say so if you announce Nepali support.
   Translation of a new sentence takes 0.5–1.5 s: that is Google's processing, not the server.
   Numbers, times, phone numbers, OTPs and rupee amounts are rewritten before they are spoken
   (`backend/speech_text.py`) because the voices otherwise misread them, e.g. "5:00" became
   "5 in the morning" in seven languages.
5. **Refunds don't take minutes back yet.** If you refund a purchase in Play Console (or Google
   does after a dispute), the minutes stay. Next step: Google's Voided Purchases API.
6. **Charging money on the free speech endpoints (limit 1) is a business risk**: they are not
   licensed for commercial use and can be cut off. Move to a paid provider before selling at scale.

## Before the Play Store

Full walkthrough, with the Data safety answers and store listing text:
[PLAY_STORE.md](PLAY_STORE.md). Indian legal duties: [INDIA_COMPLIANCE.md](INDIA_COMPLIANCE.md).

| Requirement | Status |
|---|---|
| In-app account deletion + web deletion page | ✅ Profile → Delete my account; `/delete-account` |
| Target Android 16 (API 36), edge-to-edge, 16 KB pages | ✅ app 1.5 |
| App Bundle for upload | ✅ `scripts/build-release-apk.sh --play` |
| Privacy policy, Terms, refunds, child safety, grievance pages | ✅ built; ❌ need your company details (env vars) and a lawyer's review |
| Consent screen (18+, Terms + Privacy, 6 languages) and yearly reminder | ✅ |
| Incoming calls by push instead of an all-day background service | ✅ code; ❌ set `FIREBASE_SERVICE_ACCOUNT`, test on real phones, then remove the fallback service |
| Minute packs: in-app products + service account | ❌ see [Selling minutes](#selling-minutes-google-play) |
| Data safety form, content rating, permission declarations | ❌ fill in Play Console with the answers in PLAY_STORE.md |
| Personal developer accounts: closed test, 12 testers, 14 days | ⏳ Organisation accounts are exempt but need a D-U-N-S number |
| Logs kept 180 days in India (CERT-In) | ❌ see INDIA_COMPLIANCE.md, section 3 |
