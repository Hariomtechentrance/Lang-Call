# Launching LangCall in India: Bengaluru first, then Chennai, Hyderabad and Kochi

The laws that apply to a voice-translation calling app run from Karnataka, what LangCall already
does for each, and what the company still has to do.

> **This is not legal advice.** It was prepared from public sources (December 2026) to make
> the lawyer's and CA's review fast. Have a technology lawyer check the Privacy Policy and
> Terms (`backend/site/`), and native speakers check the Kannada, Hindi, Tamil, Telugu and
> Malayalam notices (`backend/legal.py`, `NOTICE`), before launch.

## What the company must supply (nothing launches without these)

| Item | Where it goes | Why |
|---|---|---|
| Registered legal entity (Private Limited / LLP), its name and registered address | `COMPANY_NAME`, `COMPANY_ADDRESS` | Privacy Policy, Terms, Play listing; Consumer Protection rules |
| Grievance Officer: a named person **resident in India**, with an email | `GRIEVANCE_OFFICER_NAME`, `GRIEVANCE_EMAIL` | IT Rules 2021 r.3(2); DPDP Act s.8(10) |
| Customer-care email (and phone, optional) | `SUPPORT_EMAIL`, `SUPPORT_PHONE` | Consumer Protection (E-Commerce) Rules 2020 |
| Domain (e.g. langcall.in) | `PUBLIC_URL` | Stable links for Play and the policies |
| Someone who reads the admin panel's **Complaints** page every day | admin panel | 24-hour acknowledgement and 72/24-hour deadlines below |
| A CERT-In point of contact and an incident plan | internal | 6-hour incident reporting (below) |

The admin panel → Server → **Launch checklist** shows which of these the server still lacks.

## 1. Digital Personal Data Protection Act 2023 and DPDP Rules 2025

The Rules were notified on 13–14 November 2025. Most duties apply from **13 May 2027**, but
building them in now avoids a rebuild later and is what Play's reviewers expect anyway.

| Duty | LangCall |
|---|---|
| Notice before consent, in clear language, available in English or any Eighth Schedule language (s.5, Rule 3) | ✅ Consent screen with the notice in English, Kannada, Hindi, Tamil, Telugu, Malayalam (`/notice?lang=`). The Privacy Policy offers others on request |
| Consent: free, specific, by a clear action; as easy to withdraw as to give (s.6) | ✅ Two unticked boxes + "Agree". Withdraw = delete the account (in-app or web), stated in the notice. Each acceptance is stored (`consent_records`: version, time, language, app) |
| Children: verifiable parental consent for under-18s (s.9) | ✅ LangCall is **18+ only**: age confirmed on the consent screen, Terms say so, Play target audience 18+. No parental-consent flow is needed as long as that holds |
| Purpose limitation, minimum data | ✅ No contacts read, no location, calls not recorded, transcripts stay on the phone |
| Right to access (s.11) | ✅ Profile → Download my data (JSON); admin can export for a written request |
| Right to correction (s.12) | ✅ Change my name; number changes need an OTP |
| Right to erasure (s.12) | ✅ Delete account in-app and at `/delete-account`; data erased at once, except the minimum record below |
| Grievance redressal by the company within **90 days** (Rule 14) | ✅ Complaints page with deadlines (much shorter, see IT Rules) |
| Right to nominate (s.14) | ⚠️ Privacy Policy says "write to the Grievance Officer"; no in-app form yet (fine at this scale) |
| Erase data when the purpose is over (s.8(7)) | ✅ Deleted accounts: only name/number/email kept 180 days (IT Rules), then purged automatically; closed reports/complaints purged after 3 years |
| Keep logs of processing (and the personal data in them) for at least **1 year** (Rules 6(e), 8(3)) | ❌ **To do**: see "Logs" in section 3 |
| Personal data breach: tell affected users and the Data Protection Board without delay; full report to the Board within **72 hours** (s.8(6), Rule 7) | ⚠️ Process only. Write the plan (who decides, who emails users, template). The admin panel can list affected accounts |
| Reasonable security safeguards (s.8(5), Rule 6) | ✅ HTTPS/WSS only, encrypted tokens on the phone, rate limits, revocable sessions, admin audit log, no call audio stored |
| Cross-border transfer (s.16): allowed except to countries the government restricts | ✅ Servers in Singapore (Render), Google services. Nothing restricted today. Policy discloses `DATA_LOCATION` |
| Significant Data Fiduciary duties (DPO, audits, DPIA) | Not now. Only if the government notifies LangCall as one |

## 2. Information Technology Act 2000 and the IT (Intermediary Guidelines and Digital Media Ethics Code) Rules 2021

LangCall carries communication between users, so it is an **intermediary**. To keep "safe
harbour" (s.79), it must follow the due-diligence rules.

| Rule | LangCall |
|---|---|
| r.3(1)(a)–(b): publish rules, privacy policy and user agreement in English or any Eighth Schedule language; tell users not to host/share the listed unlawful content | ✅ Terms list the prohibited content (r.3(1)(b) list incl. obscene, harmful to children, impersonation, threats to sovereignty, misinformation, fraud); hate speech added explicitly |
| r.3(1)(c): remind users of the rules **at least once a year** | ✅ Yearly reminder screen (consent reminder after 365 days); also whenever the Terms change |
| r.3(1)(d): act within **36 hours** of a court order or government notice | ⚠️ Process. Admin panel → user → Suspend works immediately; calls aren't stored, so there is no content to take down, only accounts |
| r.3(1)(g)–(h): keep information on removed content and **registration details for 180 days** after an account is deleted | ✅ `deleted_accounts` archive (name, number, email, Firebase id, dates), purged after 180 days; admin panel → Users → Deleted accounts |
| r.3(1)(j): give information to authorised agencies within **72 hours** of a lawful order | ⚠️ Process. Admin export + call history give what exists (no call content) |
| r.3(1)(l): report cyber incidents to CERT-In | ⚠️ See section 3 |
| r.3(2): **Grievance Officer**; acknowledge complaints within **24 hours**, resolve within **15 days**; unlawful-content removal requests within **72 hours**; non-consensual intimate content within **24 hours** | ✅ Complaint form (app + web) gives a ticket number at once (acknowledgement); deadlines set automatically (72 h abuse/unlawful, 24 h sexual/impersonation, 15 days others); overdue ones turn red in the admin panel |
| r.3A: appeal to the **Grievance Appellate Committee** within 30 days | ✅ Stated on the Grievance page, in the app and Terms (gac.gov.in) |
| r.4: Significant Social Media Intermediary (**50 lakh+ registered users in India**): Chief Compliance Officer, Nodal Contact, Resident Grievance Officer (all resident in India), monthly compliance reports, physical address in India; messaging services must be able to identify the first originator on order | Not now. Plan for it before 50 lakh users |

## 3. CERT-In Directions (28 April 2022)

| Direction | LangCall |
|---|---|
| Report cyber incidents to CERT-In within **6 hours** of noticing them (incident@cert-in.org.in) | ❌ **Process to set up**: name a point of contact, keep CERT-In's reporting form handy |
| Keep logs of all ICT systems for **180 days, stored in India** | ❌ **To do**. Render keeps logs briefly and in Singapore. Send the server logs (Render → Log Streams) to a log store in an Indian region and keep them 1 year (this also covers the DPDP Rules' 1 year). Options: a small VM in DigitalOcean Bangalore, AWS Mumbai/Hyderabad, or Google Cloud Mumbai/Delhi |
| Synchronise clocks with NTP of NIC/NPL (or servers traceable to them) | ⚠️ Hosting providers sync to public NTP; note it in your security policy, or point NTP at `samay1.nic.in` if you run VMs |
| Designate a point of contact with CERT-In | ❌ Company task |

### Hosting choice for a Bengaluru launch

Render (today) has no Indian region: calls go Bengaluru → Singapore → Bengaluru, adding about
60–80 ms each way, and the logs live abroad. Before scaling, move to an Indian region: e.g.
**DigitalOcean App Platform (Bangalore)**, AWS (Mumbai/Hyderabad) or Google Cloud (Mumbai/Delhi).
When you move, set `DATA_LOCATION` to the new place so the Privacy Policy stays true. The speech
and translation calls go to Google's servers wherever they are; a paid provider with an Indian
region (e.g. Sarvam AI in India, or Google Cloud's Mumbai endpoints) keeps voice data in India too.

## 4. Consumer protection (minute packs are a paid service)

| Rule | LangCall |
|---|---|
| Consumer Protection (E-Commerce) Rules 2020: show legal name, address, customer-care and Grievance Officer contacts; acknowledge complaints within **48 hours**, resolve within **1 month** | ✅ On every page footer and the Grievance page (once env vars are set); complaint deadlines are shorter than this |
| Clear price, no hidden charges; refund and cancellation policy | ✅ Prices come from Google Play in rupees incl. tax; `/refunds` (unused packs, technical failures, Google's 48-hour window) |
| Guidelines for Prevention and Regulation of Dark Patterns 2023 (no false urgency, basket sneaking, confirm-shaming, subscription traps, drip pricing) | ✅ One-time packs only, no subscriptions, no countdowns. "Not now" on the consent screen is neutral. Keep it that way in future marketing |
| National Consumer Helpline 1915 | ✅ Mentioned in the Terms |

## 5. Telecom, calls and emergency services

* **Telecommunications Act 2023**: today LangCall is an app-to-app (internet) service. The
  government has not brought such OTT communication apps under telecom licensing (as of TRAI's
  September 2024 view). Watch for rules under the Act.
* ⚠️ **Translating ordinary phone calls** (people who don't have the app, through the normal
  phone network) is a different business: connecting to the phone network needs a licensed
  telecom operator as a partner (or a licence of your own), and lawful-interception and
  call-recording rules apply. Get legal advice before building it.
* **No emergency calling**: Terms and the Play listing say so; dial 112.

## 6. Karnataka (Bengaluru) business registrations

Ask your CA to handle these for the company and office:

| Registration | Notes |
|---|---|
| **Karnataka Shops and Commercial Establishments Act 1961** registration for the office (Labour Department) | Needed even for a small office; renew as required |
| **Professional Tax** (Karnataka Tax on Professions, Trades, Callings and Employments Act 1976): company enrolment and employer registration on the Commercial Taxes portal | Deduct from salaries and file monthly/annually |
| **GST** registration (Karnataka) | Needed above the turnover threshold, and possibly earlier for sales through an online platform: ask your CA how sales through Google Play are taxed. Google's payments profile asks for tax details |
| Startup India / Karnataka Startup Cell recognition (optional) | Tax benefits, Karnataka startup grants (e.g. Elevate) |
| Udyam (MSME) registration (optional) | Useful for some schemes and payments protection |

## 7. Karnataka laws on speech and language

* **Karnataka Hate Speech and Hate Crimes (Prevention) Bill 2025**: passed by the legislature on
  18 December 2025. In January–February 2026 the Governor **reserved it for the President's
  assent**. No assent or notification found as of this writing: check the Karnataka Gazette
  before launch. LangCall is ready either way: hate speech is prohibited in the Terms, is its own
  report reason, and goes to the 72-hour complaint queue.
* **Kannada Language Comprehensive Development Act 2022**: covers government use, signboards,
  education and some business display requirements; no specific rule for apps was found. In
  practice, **Kannada first matters to users in Bengaluru**: the consent notice and Play listing
  are already in Kannada. Next step: translate the whole app's screens (currently English) into
  Kannada, then Tamil, Telugu and Malayalam for the other cities.

## 8. Expanding to Chennai, Hyderabad and Kochi

Central laws above apply everywhere. Per state, ask your CA about the local Shops and
Establishments registration (Tamil Nadu, Telangana, Kerala) and professional tax where it
exists (Tamil Nadu: yes; Telangana: yes; Kerala: levied by local bodies) if you open offices or
hire staff there. For users: the notices already exist in Tamil, Telugu and Malayalam; add the Play
listing in those languages, and the app's screens when translated.

## 9. Before launch: checklist

- [ ] Company details and Grievance Officer set on the server; admin panel Launch checklist green
- [ ] Lawyer reviewed `/privacy`, `/terms`, `/refunds`, `/child-safety`, `/grievance`
- [ ] Native speakers checked the notices in `backend/legal.py` (kn, hi, ta, te, ml) and the Kannada Play listing
- [ ] Logs shipped to India and kept 1 year; CERT-In point of contact and incident plan written
- [ ] Breach plan: who decides, who tells users and the Data Protection Board, within 72 hours
- [ ] Someone checks Complaints daily (24-hour acknowledgement is automatic; answers aren't)
- [ ] `FIREBASE_SERVICE_ACCOUNT` set (push calls); closed test confirms ringing on locked phones
- [ ] Shops & Establishments, professional tax, GST sorted with the CA
- [ ] Karnataka hate speech law status re-checked
