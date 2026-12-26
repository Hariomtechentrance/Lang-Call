# Turning on real sign-in (Firebase) — one-time setup, about 15 minutes

LangCall's login (email + password, "Continue with Google", mobile number + OTP, forgot password)
runs on **Firebase Authentication** from Google. Until you do these steps the app runs in
**test mode** against a local sign-in emulator (no real SMS or emails).

## 1. Create the Firebase project (free)
1. Go to https://console.firebase.google.com and sign in with the company Google account.
2. **Add project** → name it `LangCall` → Google Analytics can be off → **Create**.

## 2. Register the Android app
1. In the project, click the **Android** icon ("Add app").
2. **Android package name:** `com.techentrance.languageapp` (must match exactly).
3. **Debug signing certificate SHA-1** (this Mac's debug key):
   `33:38:1D:06:44:44:C8:4C:2B:AF:A6:B8:F2:47:59:7D:89:70:35:CA`
4. Click **Register app**, then **Download google-services.json**.
5. Put that file here: `android-app/app/google-services.json`. Rebuilding the app switches it
   from test mode to the real project automatically.
6. Back in **Project settings → Your apps → Android app → Add fingerprint**, also add the SHA-256:
   `C1:36:C2:8E:78:05:7B:F4:9F:E3:18:55:19:5C:4C:F5:EB:0F:68:B9:DB:CB:DB:CB:A6:AF:24:9F:50:0E:6D:41`
   Later, add the SHA-1 and SHA-256 of the key you sign Play Store releases with (Play Console →
   App integrity shows them). Google and phone sign-in fail on builds signed with an unlisted key.

## 3. Turn on the sign-in methods
**Build → Authentication → Get started → Sign-in method**, then enable:
- **Email/Password** (leave "Email link" off).
- **Google**: pick a support email, **Save**. After saving, **download google-services.json
  again** and replace the old one (it now contains the Google sign-in client id).
- **Phone**.

Under **Authentication → Settings**, keep **"Link accounts that use the same email"** (default).

## 4. Phone OTP needs the pay-as-you-go plan
Firebase only sends real SMS on the **Blaze** (pay-as-you-go) plan. In Google's published
pricing, SMS to India costs about **US$0.07 each, and the first 10 per day are free**. Check the
current rate at https://cloud.google.com/identity-platform/pricing.
- Upgrade: bottom-left **Spark → Upgrade → Blaze**, add a billing account.
- Set a budget alert (Google Cloud console → Billing → Budgets) so costs can't surprise you.
- **Free testing:** Authentication → Sign-in method → Phone → **Phone numbers for testing**:
  add e.g. `+91 99999 00001` with code `123456`. These never send an SMS or cost anything.

## 5. Tell the server which project to trust
On Render (dashboard → the `langcall-api` service → **Environment**) add:
- `FIREBASE_PROJECT_ID` = your project id (shown in Firebase **Project settings**, e.g. `langcall-1a2b3`).

The server only needs the project id. It does not need any secret key file.

## 6. Old app versions
The very first app versions signed in with a LangCall password (`/auth/register`, `/auth/login`).
In production those endpoints are **off by default**: people on an old version see "Please update
the app". Their accounts are kept: signing up again with the same verified email (or verifying the
same mobile number) reconnects them, call history included. To switch the old endpoints back on
for a while, add `ALLOW_LEGACY_PASSWORD_AUTH` = `true` on Render.

---

### Optional polish
- **Email templates:** Authentication → Templates. Set the sender name to "LangCall" and translate
  the verification / reset emails into Hindi if you like.
- **Authorized domains:** only needed if you later add a website login.
