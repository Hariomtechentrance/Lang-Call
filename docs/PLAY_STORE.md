# Publishing LangCall on Google Play

Everything Play Console asks for, with the answers for this app. Work through it top to bottom.
India-specific legal duties (DPDP Act, IT Rules, Karnataka registrations) are in
[INDIA_COMPLIANCE.md](INDIA_COMPLIANCE.md); server setup is in [GO_LIVE.md](GO_LIVE.md).

## What the app already does (version 1.5, versionCode 6)

| Play requirement | Where it is in LangCall |
|---|---|
| Target Android 16 (API 36) | `targetSdk 36`. Android 15+ edge-to-edge handled for every screen (`SystemBars.kt`) |
| 16 KB memory pages (Android 15+) | The only native library (from Firebase/DataStore) is 16 KB-aligned (checked 26 Dec 2026) |
| App Bundle (.aab), Play App Signing | `scripts/build-release-apk.sh --play` |
| Privacy policy page | `PUBLIC_URL/privacy` (+ short notice in 6 languages at `/notice`) |
| Account deletion, in the app **and** on the web | Profile → Delete my account; `PUBLIC_URL/delete-account` |
| Consent before use, 18+ only | Consent screen before the first call (English, ಕನ್ನಡ, हिन्दी, தமிழ், తెలుగు, മലയാളം) |
| Report and block users (Play's user-generated-content rules) | During/after a call: Report (abuse, hate speech, spam, scam, sexual, other) + Block |
| Grievance redressal | Profile → Help & complaints; `PUBLIC_URL/grievance`; admin panel → Complaints |
| Download my data | Profile → Download my data |
| Child safety standards page | `PUBLIC_URL/child-safety` |
| Refund policy | `PUBLIC_URL/refunds` |
| Incoming calls without an always-on service | Push messages (FCM), once `FIREBASE_SERVICE_ACCOUNT` is set on the server |
| Lock-screen ringing permission (Android 14+) | Asked once, works without it (notification only) |
| App icon, store icon, feature graphic | Launcher icon in the app; `docs/play-store/icon-512.png`, `feature-graphic-1024x500.png` |
| Contacts | **Not** read: Android's contact picker hands over only the one number chosen |

## 1. Before you open Play Console

1. **Developer account.** Use an **organisation** account in the company's name (needs a
   D-U-N-S number, free, can take up to 30 days). A *personal* account created after
   13 Nov 2023 must first run a closed test with **12 testers opted in for 14 days in a row**
   before it may publish (internal testing doesn't count).
2. **Company details on the server** (Render → Environment): `COMPANY_NAME`, `COMPANY_ADDRESS`,
   `SUPPORT_EMAIL`, `GRIEVANCE_OFFICER_NAME`, `GRIEVANCE_EMAIL`, `PUBLIC_URL`. Until they are set,
   the Privacy Policy shows yellow placeholders: Play rejects that. Check the admin panel →
   Server → **Launch checklist**: everything green.
3. **A domain** (e.g. langcall.in) pointed at the server, so the policy links don't change if you
   move hosting. Set `PUBLIC_URL` to it.
4. **Push messages for incoming calls:** set `FIREBASE_SERVICE_ACCOUNT` on the server (Firebase →
   Project settings → Service accounts → Generate new private key; paste the whole JSON).
5. **Build:** `scripts/build-release-apk.sh --play https://your-server` → `LangCall-1.5.aab`.
   After the first upload, copy **Play's app-signing SHA-1 and SHA-256** (Play Console → Test and
   release → App integrity) into Firebase and download `google-services.json` again, then rebuild.
   Without that step Google and phone sign-in fail for everyone installing from Play.
6. **Minute packs:** create the in-app products and the Play service account
   ([GO_LIVE.md → Selling minutes](GO_LIVE.md#selling-minutes-google-play)). A merchant
   (payments) profile with the company's bank account and tax details is needed to sell.

## 2. App content (Play Console → Policy → App content)

| Section | Answer |
|---|---|
| Privacy policy | `https://<PUBLIC_URL>/privacy` |
| Ads | No, the app has no ads |
| App access | "All or some functionality is restricted" → give two test logins (below) |
| Content rating | Fill the IARC questionnaire (below) |
| Target audience | **18 and over only**. Not designed for children; no child-appealing content |
| News app | No |
| Data safety | See section 3 |
| Government app | No |
| Financial features | None |
| Health | No |
| Account deletion | In-app: yes. Web link: `https://<PUBLIC_URL>/delete-account` |
| Foreground service permissions | See section 4 |
| Full-screen intent | See section 4 |

**App access: test logins for Google's reviewers.** Reviewers need two accounts to try a call.
Firebase console → Authentication → Sign-in method → Phone → *Phone numbers for testing*:
add two numbers with fixed codes, e.g. `+91 90000 00001` / `111111` and `+91 90000 00002` /
`222222`. In Play Console write: *"Sign in with 'Continue with mobile number' using
+91 90000 00001, code 111111 (second account: +91 90000 00002, code 222222). Accept the Terms on
first launch. To try a call, sign in on two devices and call the other number."* Test numbers
never receive real SMS. Give them free minutes from the admin panel if minutes run out.

**Content rating (IARC).** Category: *Communication*. Users can interact with each other: **Yes**
(voice calls between users). Shares the user's location: No. Digital purchases: **Yes** (minute
packs). Unrestricted internet access/web browsing: No. Violence, sexual content, gambling, drugs,
profanity in the app's own content: No. Expect labels like "Users Interact" and "In-App
Purchases". The app's own rule (18+ only) is stricter than the rating, which is fine.

## 3. Data safety form

What leaves the phone, why, and how. Google services that process data *for* LangCall
(Firebase Auth, Google speech/translation, Google Play) count as service providers, so this data
is **collected** but **not shared**.

| Data type (Play's name) | Collected | Shared | Required? | Purposes | Notes |
|---|---|---|---|---|---|
| Personal info → **Name** | Yes | No | Required | App functionality, Account management | Shown to people you call |
| Personal info → **Email address** | Yes | No | Optional | Account management | Only for email/Google sign-in |
| Personal info → **Phone number** | Yes | No | Required | App functionality, Account management | How others reach you |
| Audio → **Voice or sound recordings** | Yes | No | Required | App functionality | Answer **"processed ephemerally": Yes**. Streamed for translation, never stored |
| Financial info → **Purchase history** | Yes | No | Optional | App functionality | Minute packs. Card/UPI details stay with Google Play |
| App activity → **Other actions** | Yes | No | Required | App functionality | Call history: who, when, how long (not what was said) |
| App activity → **Other user-generated content** | Yes | No | Optional | App functionality, Fraud prevention, security & compliance | Reports and complaints you send |
| App info and performance → **Crash logs**, **Diagnostics** | Yes | No | Required | Analytics | Only if `SENTRY_DSN` is set; app version and phone model with requests |
| Device or other IDs | Yes | No | Required | App functionality | The push-message token used to ring the phone |
| Contacts | **No** | | | | The system picker gives the app one number; the address book is never read |
| Location | **No** | | | | |
| Messages | **No** | | | | Call transcripts stay on the phone |

Security practices: **data is encrypted in transit: Yes** (HTTPS/WSS only). **You can request
that data is deleted: Yes** (in the app and at `/delete-account`). Independent security review:
No (unless you commission one).

## 4. Permission declarations

| Permission | Why LangCall needs it | Play Console |
|---|---|---|
| `RECORD_AUDIO` | Your voice is translated during a call | Covered by Data safety (audio) |
| `POST_NOTIFICATIONS` | Incoming-call and missed-call notifications | Nothing extra |
| `USE_FULL_SCREEN_INTENT` | Ringing screen over the lock screen | **Full-screen intent declaration**: core functionality = *Calling*. The app asks the user if Android hasn't granted it, and falls back to a notification |
| `FOREGROUND_SERVICE_DATA_SYNC` | Fallback when push messages can't be used: keeps the connection that delivers calls | **Foreground service declaration** with a short video. ⚠️ Read below |
| `WAKE_LOCK`, `VIBRATE`, `INTERNET`, `ACCESS_NETWORK_STATE` | Calls, ringing | Nothing extra |

⚠️ **The dataSync service is the most likely review problem.** Google's examples of dataSync
are uploads, downloads, backup and sync, and waiting for calls isn't one of them. With
`FIREBASE_SERVICE_ACCOUNT` set, phones get calls by push and never start that service. Plan:
use closed testing to confirm calls ring by push on testers' phones (including Xiaomi, vivo,
Oppo, Samsung). Then have the service and its permission removed from the release build before
production, so there is nothing to declare. It's a small code change; ask for it.

## 5. Store listing (Play Console → Grow → Store presence → Main store listing)

Category **Communication**. Contact email: the support email. Website: `PUBLIC_URL`.
Countries: **India** first (Production → Countries/regions).

**Graphics.** App icon `docs/play-store/icon-512.png`; feature graphic
`docs/play-store/feature-graphic-1024x500.png`. **Phone screenshots: 4–8**, taken on a real phone
with the release build and test accounts: home screen, a call with translated captions, call
history with transcript, the language picker, the consent screen in Kannada. Don't show real
people's names or numbers.

**English (default)**

- App name (30): `LangCall: Translate Your Calls`
- Short description (80): `Speak Kannada, they hear Hindi. Live voice translation for every call.`
- Full description:

> LangCall lets two people talk on the phone in their own languages. Speak Kannada and the other
> person hears you in Hindi, Tamil, Telugu, Malayalam or another Indian language. They reply in
> theirs, and you hear Kannada.
>
> • Live voice translation for app-to-app calls
> • Hindi, Kannada, Tamil, Telugu, Malayalam, Bengali, Marathi, Gujarati, Punjabi, Urdu and Nepali
> • Captions on screen, and the text of each call saved on your phone only
> • Sign in with your mobile number, Google or email
> • Free minutes to start, then minute packs: only calls you make use minutes, answering is free
> • Block and report anyone who misuses LangCall. Complaints are answered by our Grievance Officer
>
> Your privacy: LangCall never records calls or keeps your voice. The text of your calls stays on
> your phone. You can download your data or delete your account from the app at any time.
>
> LangCall is for people aged 18 and over. Not for emergency calls: in an emergency dial 112.

**Kannada (ಕನ್ನಡ): add as a translation (kn-IN).** Written by Claude: have a native speaker
check it before publishing.

- App name: `LangCall: ಕರೆಗಳ ಅನುವಾದ`
- Short description: `ನೀವು ಕನ್ನಡದಲ್ಲಿ ಮಾತನಾಡಿ, ಅವರು ಹಿಂದಿಯಲ್ಲಿ ಕೇಳುತ್ತಾರೆ. ಕರೆಗಳಿಗೆ ನೇರ ಧ್ವನಿ ಅನುವಾದ.`
- Full description:

> LangCall ಮೂಲಕ ಇಬ್ಬರು ತಮ್ಮ ತಮ್ಮ ಭಾಷೆಯಲ್ಲೇ ಫೋನ್‌ನಲ್ಲಿ ಮಾತನಾಡಬಹುದು. ನೀವು ಕನ್ನಡದಲ್ಲಿ
> ಮಾತನಾಡಿದರೆ, ಇನ್ನೊಬ್ಬರಿಗೆ ಹಿಂದಿ, ತಮಿಳು, ತೆಲುಗು, ಮಲಯಾಳಂ ಅಥವಾ ಇನ್ನೊಂದು ಭಾರತೀಯ ಭಾಷೆಯಲ್ಲಿ
> ಕೇಳಿಸುತ್ತದೆ. ಅವರು ತಮ್ಮ ಭಾಷೆಯಲ್ಲಿ ಉತ್ತರಿಸಿದರೆ, ನಿಮಗೆ ಕನ್ನಡದಲ್ಲಿ ಕೇಳಿಸುತ್ತದೆ.
>
> • ಆ್ಯಪ್‌ನಿಂದ ಆ್ಯಪ್‌ಗೆ ಕರೆಗಳಲ್ಲಿ ನೇರ ಧ್ವನಿ ಅನುವಾದ
> • ಹಿಂದಿ, ಕನ್ನಡ, ತಮಿಳು, ತೆಲುಗು, ಮಲಯಾಳಂ, ಬಂಗಾಳಿ, ಮರಾಠಿ, ಗುಜರಾತಿ, ಪಂಜಾಬಿ, ಉರ್ದು ಮತ್ತು ನೇಪಾಳಿ
> • ಪರದೆಯ ಮೇಲೆ ಉಪಶೀರ್ಷಿಕೆಗಳು; ಪ್ರತಿ ಕರೆಯ ಪಠ್ಯ ನಿಮ್ಮ ಫೋನ್‌ನಲ್ಲಿ ಮಾತ್ರ ಉಳಿಯುತ್ತದೆ
> • ಮೊಬೈಲ್ ಸಂಖ್ಯೆ, Google ಅಥವಾ ಇಮೇಲ್ ಮೂಲಕ ಸೈನ್ ಇನ್
> • ಆರಂಭದಲ್ಲಿ ಉಚಿತ ನಿಮಿಷಗಳು, ನಂತರ ನಿಮಿಷಗಳ ಪ್ಯಾಕ್‌ಗಳು: ನೀವು ಮಾಡುವ ಕರೆಗಳಿಗೆ ಮಾತ್ರ ನಿಮಿಷಗಳು, ಕರೆ ಸ್ವೀಕರಿಸುವುದು ಉಚಿತ
> • ದುರುಪಯೋಗ ಮಾಡುವವರನ್ನು ಬ್ಲಾಕ್ ಮಾಡಿ ಮತ್ತು ವರದಿ ಮಾಡಿ. ದೂರುಗಳಿಗೆ ನಮ್ಮ ಕುಂದುಕೊರತೆ ಅಧಿಕಾರಿ ಉತ್ತರಿಸುತ್ತಾರೆ
>
> ನಿಮ್ಮ ಗೌಪ್ಯತೆ: LangCall ಕರೆಗಳನ್ನು ರೆಕಾರ್ಡ್ ಮಾಡುವುದಿಲ್ಲ, ನಿಮ್ಮ ಧ್ವನಿಯನ್ನು ಇಟ್ಟುಕೊಳ್ಳುವುದಿಲ್ಲ.
> ನಿಮ್ಮ ಕರೆಗಳ ಪಠ್ಯ ನಿಮ್ಮ ಫೋನ್‌ನಲ್ಲೇ ಇರುತ್ತದೆ. ಯಾವಾಗ ಬೇಕಾದರೂ ಆ್ಯಪ್‌ನಿಂದಲೇ ನಿಮ್ಮ ಮಾಹಿತಿಯನ್ನು
> ಡೌನ್‌ಲೋಡ್ ಮಾಡಬಹುದು ಅಥವಾ ಖಾತೆಯನ್ನು ಅಳಿಸಬಹುದು.
>
> LangCall 18 ವರ್ಷ ಮೇಲ್ಪಟ್ಟವರಿಗೆ ಮಾತ್ರ. ತುರ್ತು ಕರೆಗಳಿಗೆ ಅಲ್ಲ: ತುರ್ತು ಸಂದರ್ಭದಲ್ಲಿ 112 ಗೆ ಕರೆ ಮಾಡಿ.

Add Hindi, Tamil, Telugu and Malayalam listings the same way before you expand to Chennai,
Hyderabad and Kochi.

## 6. Testing and release

1. **Internal testing** (up to 100 people, no review wait): upload the .aab, install from the
   opt-in link on 3–4 phones of different makes. Check: sign-in, consent screen, a call each way
   **with the receiving phone locked**, buying a minute pack (use license testers in Play Console
   → Settings → License testing, so nothing is charged), Report, Delete account.
2. **Closed testing**: 12+ testers for 14 days (personal accounts must; worth doing anyway).
   Watch the admin panel for errors and complaints. Play's **pre-launch report** (Test and
   release → Pre-launch report) runs the app on Google's devices: fix crashes it finds.
3. **Production**: start a **staged rollout** (e.g. 10%, then 50%, then 100%) in India only.
4. Every new upload needs a higher `versionCode` in `android-app/app/build.gradle`.

## 7. Why apps like this get rejected, and how LangCall answers

| Reason | LangCall |
|---|---|
| Privacy policy missing details or unreachable | Set the company env vars; open `/privacy` from a phone on mobile data |
| Reviewers can't sign in | App access with Firebase test numbers (section 2) |
| Data safety doesn't match the app | Use the table in section 3; mention ephemeral audio |
| Foreground service not justified | Push messages + remove the fallback service (section 4) |
| User-generated content without reporting/blocking | Report + Block on calls, complaints with deadlines, admin panel |
| Deceptive claims | Say "translation can make mistakes" (the Terms do); don't promise perfect translation |
| Account deletion link missing | `/delete-account` works without the app |
