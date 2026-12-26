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
   optional (free error reports from sentry.io; leave empty for now).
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
- [ ] Render logs show no `ERROR` lines and no call transcripts

## Running it

- **Logs:** Render → langcall-api → Logs. Every hour a `Stats:` line shows active calls and connected phones.
- **Suspend an abusive account** (Render → langcall-db → Shell):
  `UPDATE users SET disabled_at = now() WHERE phone = '+919876543210';` takes effect on their next request.
  Undo with `disabled_at = NULL`.
- **Deploys** need no downtime planning: migrations run before traffic switches over, and phones
  reconnect and carry on (a call in progress pauses for a few seconds).
- **Schema changes:** `cd backend && alembic revision -m "what changed"`, write `upgrade()`, deploy.
  Keep them additive (new nullable columns, new tables): the old version runs against the new
  schema for a minute during each deploy.
- **Rotating SECRET_KEY** is safe: every session ends, and the apps renew theirs silently.
- **Capacity:** one process holds all live calls. When it gets busy, move to a bigger Render
  instance. Running several instances needs call rooms moved into Redis first (not done yet).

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
- Give someone minutes (support, a goodwill credit), Render → langcall-db → Shell:
  ```sql
  BEGIN;
  UPDATE users SET balance_seconds = balance_seconds + 600 WHERE phone = '+919876543210';
  INSERT INTO wallet_entries (user_id, kind, seconds, label)
    SELECT id, 'adjustment', 600, '10 minutes from LangCall' FROM users WHERE phone = '+919876543210';
  COMMIT;
  ```
- Make every call free for a while: `BILLING_ENABLED=false` (minutes are kept, not used).
- New pack sizes: add the product in Play Console *and* to `MINUTE_PACKS` (e.g. `minutes_60:60`).

## Known limits — read before you announce widely

1. **Speech, translation and voice use free, unofficial Google endpoints.** They are rate-limited
   per server IP address and can change or stop without notice. Under real traffic expect failed
   sentences. This is the biggest production risk. Next step: a paid provider (Sarvam AI is strong
   on Indian languages; Google Cloud is the alternative), which needs an account and API key from you.
2. **Incoming calls depend on a background connection.** Phone makers (vivo, Xiaomi, Oppo) kill
   background apps aggressively, so calls can be missed until push notifications (FCM) are added.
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

| Requirement | Status |
|---|---|
| In-app account deletion | ✅ done (Profile → Delete my account) |
| Minute packs: in-app products + service account | ❌ see [Selling minutes](#selling-minutes-google-play) |
| Target Android 16 (API 36) for new apps | ❌ app targets 34. Needs edge-to-edge layout fixes |
| Background service rules (Android 15 limits "dataSync" services to 6 h/day) | ❌ replace with FCM push |
| Privacy policy URL + account-deletion web page | ❌ needs your company's text |
| Data safety form (mic audio, phone number, email) | ❌ fill in Play Console |
| Personal developer accounts: closed test, 12 testers, 14 days | ⏳ starts once the above are done. Organisation accounts are exempt but need a D-U-N-S number |
| Legal check: call content and phone numbers are personal data (DPDP Act) | ⏳ lawyer review recommended |
