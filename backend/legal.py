"""What LangCall tells people before they use it, and the rules for complaints.

- CONSENT_VERSION: bump it whenever the Terms of Use or Privacy Policy change in a way people must
  agree to again. Everyone is then asked to accept again on their next app start.
- NOTICE: the short, stand-alone privacy notice the DPDP Act s.5 and DPDP Rules 2025 rule 3 ask for
  (what data, why, how to withdraw consent, how to complain), in English and the languages of the
  South Indian launch cities. The app shows it on the consent screen; /notice shows it on the web.
  The translations were written for this app and must be checked by a native speaker (and the
  whole text by a lawyer) before launch.
- GRIEVANCE_CATEGORIES: complaint types and their deadlines under the IT Rules 2021 (rule 3(2)):
  acknowledge within 24 hours (done at once, with a ticket number), resolve within 15 days;
  72 hours for removal of unlawful content; 24 hours for intimate images or impersonation.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional

import config

CONSENT_VERSION = "2026-12-26"
CONSENT_REMIND_DAYS = 365        # IT Rules 2021 rule 3(1)(c): remind users of the rules once a year
DELETED_ACCOUNT_KEEP_DAYS = 180  # IT Rules 2021 rule 3(1)(h)

GRIEVANCE_CATEGORIES = {
    # key: (label, hours to resolve)
    "content": ("Abuse, threats or unlawful content on a call", 72),
    "intimate": ("Sexual content or impersonation involving me", 24),
    "privacy": ("My personal data (access, correction, deletion, consent)", 15 * 24),
    "deletion": ("Delete my account", 15 * 24),
    "payment": ("Minutes, payment or refund", 15 * 24),
    "account": ("Sign-in or account problem", 15 * 24),
    "other": ("Something else", 15 * 24),
}


def grievance_due(category: str, now: Optional[datetime] = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now + timedelta(hours=GRIEVANCE_CATEGORIES.get(category, GRIEVANCE_CATEGORIES["other"])[1])


def needs_consent(user) -> bool:
    return config.REQUIRE_CONSENT and user.consent_version != CONSENT_VERSION


def needs_reminder(user, now: Optional[datetime] = None) -> bool:
    """Accepted the current version, but more than a year ago: show the yearly reminder."""
    if needs_consent(user) or not user.consent_at:
        return False
    at = user.consent_at if user.consent_at.tzinfo else user.consent_at.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - at > timedelta(days=CONSENT_REMIND_DAYS)


LANGUAGES = {"en": "English", "kn": "ಕನ್ನಡ", "hi": "हिन्दी", "ta": "தமிழ்", "te": "తెలుగు", "ml": "മലയാളം"}
# The app's language names (preferred_language) → notice language
APP_LANGUAGE_TO_NOTICE = {"kannada": "kn", "hindi": "hi", "tamil": "ta", "telugu": "te", "malayalam": "ml"}

NOTICE = {
    "en": {
        "title": "How LangCall uses your data",
        "intro": "{company} runs LangCall. Before you start, please read what we collect and why.",
        "points": [
            "Your mobile number, name and email (if you sign in with email or Google): to create your account and let people call you.",
            "Your voice during a call: sent to Google's speech and translation services to translate it for the other person. We don't record calls or keep the audio. The text of your calls stays only on your phone.",
            "Call details (who, when, how long), your minutes and purchases: for your call history, billing and refunds.",
            "Reports and complaints you send, your app version and phone model: for safety and support.",
        ],
        "rights": "You can download your data, correct your name, and withdraw consent at any time by deleting your account (Profile → Delete my account). Questions or complaints: our Grievance Officer at {grievance}. You may also complain to the Data Protection Board of India.",
        "age": "LangCall is only for people aged 18 or older.",
        "check_age": "I am 18 years old or older",
        "check_terms": "I agree to the Terms of Use and the Privacy Policy",
        "agree": "Agree and continue",
        "decline": "Not now",
        "terms": "Terms of Use",
        "privacy": "Privacy Policy",
        "reminder_title": "A yearly reminder of our rules",
        "reminder_intro": "Once a year we remind everyone how LangCall works and what is not allowed on calls: abuse, threats, hate speech, fraud, sexual content and anything illegal.",
    },
    "kn": {
        "title": "LangCall ನಿಮ್ಮ ಮಾಹಿತಿಯನ್ನು ಹೇಗೆ ಬಳಸುತ್ತದೆ",
        "intro": "LangCall ಅನ್ನು {company} ನಡೆಸುತ್ತದೆ. ಪ್ರಾರಂಭಿಸುವ ಮೊದಲು, ನಾವು ಏನನ್ನು ಸಂಗ್ರಹಿಸುತ್ತೇವೆ ಮತ್ತು ಏಕೆ ಎಂಬುದನ್ನು ದಯವಿಟ್ಟು ಓದಿ.",
        "points": [
            "ನಿಮ್ಮ ಮೊಬೈಲ್ ಸಂಖ್ಯೆ, ಹೆಸರು ಮತ್ತು ಇಮೇಲ್ (ಇಮೇಲ್ ಅಥವಾ Google ಮೂಲಕ ಸೈನ್ ಇನ್ ಮಾಡಿದರೆ): ನಿಮ್ಮ ಖಾತೆಯನ್ನು ರಚಿಸಲು ಮತ್ತು ಇತರರು ನಿಮಗೆ ಕರೆ ಮಾಡಲು.",
            "ಕರೆಯ ಸಮಯದಲ್ಲಿ ನಿಮ್ಮ ಧ್ವನಿ: ಇನ್ನೊಬ್ಬರಿಗಾಗಿ ಅನುವಾದಿಸಲು Google ನ ಧ್ವನಿ ಮತ್ತು ಅನುವಾದ ಸೇವೆಗಳಿಗೆ ಕಳುಹಿಸಲಾಗುತ್ತದೆ. ನಾವು ಕರೆಗಳನ್ನು ರೆಕಾರ್ಡ್ ಮಾಡುವುದಿಲ್ಲ ಅಥವಾ ಧ್ವನಿಯನ್ನು ಇಟ್ಟುಕೊಳ್ಳುವುದಿಲ್ಲ. ನಿಮ್ಮ ಕರೆಗಳ ಪಠ್ಯ ನಿಮ್ಮ ಫೋನ್‌ನಲ್ಲಿ ಮಾತ್ರ ಉಳಿಯುತ್ತದೆ.",
            "ಕರೆಯ ವಿವರಗಳು (ಯಾರು, ಯಾವಾಗ, ಎಷ್ಟು ಹೊತ್ತು), ನಿಮ್ಮ ನಿಮಿಷಗಳು ಮತ್ತು ಖರೀದಿಗಳು: ಕರೆ ಇತಿಹಾಸ, ಬಿಲ್ಲಿಂಗ್ ಮತ್ತು ಮರುಪಾವತಿಗಾಗಿ.",
            "ನೀವು ಕಳುಹಿಸುವ ವರದಿಗಳು ಮತ್ತು ದೂರುಗಳು, ನಿಮ್ಮ ಆ್ಯಪ್ ಆವೃತ್ತಿ ಮತ್ತು ಫೋನ್ ಮಾದರಿ: ಸುರಕ್ಷತೆ ಮತ್ತು ಸಹಾಯಕ್ಕಾಗಿ.",
        ],
        "rights": "ನೀವು ನಿಮ್ಮ ಮಾಹಿತಿಯನ್ನು ಡೌನ್‌ಲೋಡ್ ಮಾಡಬಹುದು, ನಿಮ್ಮ ಹೆಸರನ್ನು ಸರಿಪಡಿಸಬಹುದು ಮತ್ತು ನಿಮ್ಮ ಖಾತೆಯನ್ನು ಅಳಿಸುವ ಮೂಲಕ (Profile → Delete my account) ಯಾವಾಗ ಬೇಕಾದರೂ ನಿಮ್ಮ ಒಪ್ಪಿಗೆಯನ್ನು ಹಿಂಪಡೆಯಬಹುದು. ಪ್ರಶ್ನೆಗಳು ಅಥವಾ ದೂರುಗಳಿಗೆ: ನಮ್ಮ ಕುಂದುಕೊರತೆ ಅಧಿಕಾರಿ — {grievance}. ನೀವು ಭಾರತದ ಡೇಟಾ ಸಂರಕ್ಷಣಾ ಮಂಡಳಿಗೂ ದೂರು ನೀಡಬಹುದು.",
        "age": "LangCall 18 ವರ್ಷ ಅಥವಾ ಅದಕ್ಕಿಂತ ಹೆಚ್ಚು ವಯಸ್ಸಿನವರಿಗೆ ಮಾತ್ರ.",
        "check_age": "ನನಗೆ 18 ವರ್ಷ ಅಥವಾ ಅದಕ್ಕಿಂತ ಹೆಚ್ಚು ವಯಸ್ಸಾಗಿದೆ",
        "check_terms": "ನಾನು ಬಳಕೆಯ ನಿಯಮಗಳು ಮತ್ತು ಗೌಪ್ಯತಾ ನೀತಿಗೆ ಒಪ್ಪುತ್ತೇನೆ",
        "agree": "ಒಪ್ಪಿ ಮುಂದುವರಿಸಿ",
        "decline": "ಈಗ ಬೇಡ",
        "terms": "ಬಳಕೆಯ ನಿಯಮಗಳು",
        "privacy": "ಗೌಪ್ಯತಾ ನೀತಿ",
        "reminder_title": "ನಮ್ಮ ನಿಯಮಗಳ ವಾರ್ಷಿಕ ಜ್ಞಾಪನೆ",
        "reminder_intro": "ವರ್ಷಕ್ಕೊಮ್ಮೆ LangCall ಹೇಗೆ ಕೆಲಸ ಮಾಡುತ್ತದೆ ಮತ್ತು ಕರೆಗಳಲ್ಲಿ ಏನನ್ನು ಅನುಮತಿಸಲಾಗುವುದಿಲ್ಲ ಎಂಬುದನ್ನು ನಾವು ಎಲ್ಲರಿಗೂ ನೆನಪಿಸುತ್ತೇವೆ: ನಿಂದನೆ, ಬೆದರಿಕೆ, ದ್ವೇಷ ಭಾಷಣ, ವಂಚನೆ, ಲೈಂಗಿಕ ವಿಷಯ ಮತ್ತು ಕಾನೂನುಬಾಹಿರವಾದ ಯಾವುದೇ ವಿಷಯ.",
    },
    "hi": {
        "title": "LangCall आपकी जानकारी का उपयोग कैसे करता है",
        "intro": "LangCall को {company} चलाती है। शुरू करने से पहले कृपया पढ़ें कि हम क्या जानकारी लेते हैं और क्यों।",
        "points": [
            "आपका मोबाइल नंबर, नाम और ईमेल (अगर आप ईमेल या Google से साइन इन करते हैं): आपका खाता बनाने और दूसरों को आपको कॉल करने देने के लिए।",
            "कॉल के दौरान आपकी आवाज़: दूसरे व्यक्ति के लिए अनुवाद करने हेतु Google की वॉइस और अनुवाद सेवाओं को भेजी जाती है। हम कॉल रिकॉर्ड नहीं करते और आवाज़ नहीं रखते। आपकी कॉल का लिखित पाठ सिर्फ़ आपके फ़ोन पर रहता है।",
            "कॉल की जानकारी (किससे, कब, कितनी देर), आपके मिनट और खरीदारी: कॉल हिस्ट्री, बिलिंग और रिफ़ंड के लिए।",
            "आपकी भेजी गई रिपोर्ट और शिकायतें, आपके ऐप का वर्ज़न और फ़ोन मॉडल: सुरक्षा और सहायता के लिए।",
        ],
        "rights": "आप अपनी जानकारी डाउनलोड कर सकते हैं, अपना नाम सुधार सकते हैं, और अपना खाता हटाकर (Profile → Delete my account) कभी भी अपनी सहमति वापस ले सकते हैं। सवाल या शिकायत के लिए: हमारे शिकायत अधिकारी — {grievance}। आप भारत के डेटा संरक्षण बोर्ड से भी शिकायत कर सकते हैं।",
        "age": "LangCall सिर्फ़ 18 वर्ष या उससे अधिक उम्र के लोगों के लिए है।",
        "check_age": "मेरी उम्र 18 वर्ष या उससे अधिक है",
        "check_terms": "मैं उपयोग की शर्तों और गोपनीयता नीति से सहमत हूँ",
        "agree": "सहमत हूँ, आगे बढ़ें",
        "decline": "अभी नहीं",
        "terms": "उपयोग की शर्तें",
        "privacy": "गोपनीयता नीति",
        "reminder_title": "हमारे नियमों की सालाना याद",
        "reminder_intro": "साल में एक बार हम सबको याद दिलाते हैं कि LangCall कैसे काम करता है और कॉल पर क्या मना है: गाली-गलौज, धमकी, नफ़रत भरी बातें, धोखाधड़ी, यौन सामग्री और कोई भी गैरकानूनी चीज़।",
    },
    "ta": {
        "title": "LangCall உங்கள் தகவலை எப்படிப் பயன்படுத்துகிறது",
        "intro": "LangCall-ஐ {company} நடத்துகிறது. தொடங்குவதற்கு முன், நாங்கள் எதைச் சேகரிக்கிறோம், ஏன் என்பதைப் படியுங்கள்.",
        "points": [
            "உங்கள் மொபைல் எண், பெயர் மற்றும் மின்னஞ்சல் (மின்னஞ்சல் அல்லது Google மூலம் உள்நுழைந்தால்): உங்கள் கணக்கை உருவாக்கவும் மற்றவர்கள் உங்களை அழைக்கவும்.",
            "அழைப்பின் போது உங்கள் குரல்: மற்றவருக்காக மொழிபெயர்க்க Google-இன் குரல் மற்றும் மொழிபெயர்ப்பு சேவைகளுக்கு அனுப்பப்படுகிறது. நாங்கள் அழைப்புகளைப் பதிவு செய்வதில்லை, குரலை வைத்திருப்பதில்லை. உங்கள் அழைப்புகளின் உரை உங்கள் தொலைபேசியில் மட்டுமே இருக்கும்.",
            "அழைப்பு விவரங்கள் (யாருடன், எப்போது, எவ்வளவு நேரம்), உங்கள் நிமிடங்கள் மற்றும் வாங்குதல்கள்: அழைப்பு வரலாறு, கட்டணம் மற்றும் பணத்தைத் திருப்பித் தருவதற்காக.",
            "நீங்கள் அனுப்பும் புகார்கள் மற்றும் அறிக்கைகள், உங்கள் ஆப் பதிப்பு மற்றும் தொலைபேசி மாடல்: பாதுகாப்பு மற்றும் உதவிக்காக.",
        ],
        "rights": "உங்கள் தகவலைப் பதிவிறக்கலாம், உங்கள் பெயரைத் திருத்தலாம், உங்கள் கணக்கை நீக்குவதன் மூலம் (Profile → Delete my account) எப்போது வேண்டுமானாலும் உங்கள் ஒப்புதலைத் திரும்பப் பெறலாம். கேள்விகள் அல்லது புகார்களுக்கு: எங்கள் குறைதீர்ப்பு அலுவலர் — {grievance}. இந்திய தரவு பாதுகாப்பு வாரியத்திடமும் புகார் செய்யலாம்.",
        "age": "LangCall 18 வயது அல்லது அதற்கு மேற்பட்டவர்களுக்கு மட்டுமே.",
        "check_age": "எனக்கு 18 வயது அல்லது அதற்கு மேல் ஆகிறது",
        "check_terms": "பயன்பாட்டு விதிமுறைகள் மற்றும் தனியுரிமைக் கொள்கையை ஏற்கிறேன்",
        "agree": "ஏற்று தொடரவும்",
        "decline": "இப்போது வேண்டாம்",
        "terms": "பயன்பாட்டு விதிமுறைகள்",
        "privacy": "தனியுரிமைக் கொள்கை",
        "reminder_title": "எங்கள் விதிகளின் ஆண்டு நினைவூட்டல்",
        "reminder_intro": "ஆண்டுக்கு ஒருமுறை LangCall எப்படி வேலை செய்கிறது, அழைப்புகளில் எவை அனுமதிக்கப்படாது என்பதை அனைவருக்கும் நினைவூட்டுகிறோம்: திட்டுதல், மிரட்டல், வெறுப்புப் பேச்சு, மோசடி, பாலியல் உள்ளடக்கம் மற்றும் சட்டவிரோதமான எதுவும்.",
    },
    "te": {
        "title": "LangCall మీ సమాచారాన్ని ఎలా ఉపయోగిస్తుంది",
        "intro": "LangCall‌ను {company} నడుపుతుంది. ప్రారంభించే ముందు, మేము ఏమి సేకరిస్తాము, ఎందుకు అనేది దయచేసి చదవండి.",
        "points": [
            "మీ మొబైల్ నంబర్, పేరు మరియు ఇమెయిల్ (ఇమెయిల్ లేదా Google తో సైన్ ఇన్ చేస్తే): మీ ఖాతాను సృష్టించడానికి మరియు ఇతరులు మీకు కాల్ చేయడానికి.",
            "కాల్ సమయంలో మీ గొంతు: అవతలి వ్యక్తి కోసం అనువదించడానికి Google వాయిస్ మరియు అనువాద సేవలకు పంపబడుతుంది. మేము కాల్స్‌ను రికార్డ్ చేయము, ఆడియోను ఉంచుకోము. మీ కాల్స్ పాఠ్యం మీ ఫోన్‌లో మాత్రమే ఉంటుంది.",
            "కాల్ వివరాలు (ఎవరితో, ఎప్పుడు, ఎంతసేపు), మీ నిమిషాలు మరియు కొనుగోళ్లు: కాల్ చరిత్ర, బిల్లింగ్ మరియు రీఫండ్‌ల కోసం.",
            "మీరు పంపే రిపోర్టులు మరియు ఫిర్యాదులు, మీ యాప్ వెర్షన్ మరియు ఫోన్ మోడల్: భద్రత మరియు సహాయం కోసం.",
        ],
        "rights": "మీరు మీ సమాచారాన్ని డౌన్‌లోడ్ చేసుకోవచ్చు, మీ పేరును సరిచేయవచ్చు, మీ ఖాతాను తొలగించడం ద్వారా (Profile → Delete my account) ఎప్పుడైనా మీ సమ్మతిని ఉపసంహరించుకోవచ్చు. ప్రశ్నలు లేదా ఫిర్యాదుల కోసం: మా ఫిర్యాదుల అధికారి — {grievance}. మీరు భారత డేటా రక్షణ బోర్డుకు కూడా ఫిర్యాదు చేయవచ్చు.",
        "age": "LangCall 18 ఏళ్లు లేదా అంతకంటే ఎక్కువ వయస్సు ఉన్నవారికి మాత్రమే.",
        "check_age": "నా వయస్సు 18 ఏళ్లు లేదా అంతకంటే ఎక్కువ",
        "check_terms": "నేను వినియోగ నిబంధనలు మరియు గోప్యతా విధానానికి అంగీకరిస్తున్నాను",
        "agree": "అంగీకరించి కొనసాగించండి",
        "decline": "ఇప్పుడు వద్దు",
        "terms": "వినియోగ నిబంధనలు",
        "privacy": "గోప్యతా విధానం",
        "reminder_title": "మా నియమాలపై వార్షిక రిమైండర్",
        "reminder_intro": "ఏడాదికి ఒకసారి LangCall ఎలా పనిచేస్తుందో, కాల్స్‌లో ఏవి అనుమతించబడవో అందరికీ గుర్తు చేస్తాము: దూషణ, బెదిరింపులు, ద్వేషపూరిత ప్రసంగం, మోసం, లైంగిక విషయాలు మరియు చట్టవిరుద్ధమైన ఏదైనా.",
    },
    "ml": {
        "title": "LangCall നിങ്ങളുടെ വിവരങ്ങൾ എങ്ങനെ ഉപയോഗിക്കുന്നു",
        "intro": "LangCall നടത്തുന്നത് {company} ആണ്. തുടങ്ങുന്നതിന് മുമ്പ്, ഞങ്ങൾ എന്ത് ശേഖരിക്കുന്നു, എന്തിന് എന്ന് ദയവായി വായിക്കുക.",
        "points": [
            "നിങ്ങളുടെ മൊബൈൽ നമ്പർ, പേര്, ഇമെയിൽ (ഇമെയിൽ അല്ലെങ്കിൽ Google വഴി സൈൻ ഇൻ ചെയ്താൽ): നിങ്ങളുടെ അക്കൗണ്ട് ഉണ്ടാക്കാനും മറ്റുള്ളവർക്ക് നിങ്ങളെ വിളിക്കാനും.",
            "കോളിനിടെ നിങ്ങളുടെ ശബ്ദം: മറ്റേയാൾക്കായി വിവർത്തനം ചെയ്യാൻ Google-ന്റെ ശബ്ദ, വിവർത്തന സേവനങ്ങളിലേക്ക് അയയ്ക്കുന്നു. ഞങ്ങൾ കോളുകൾ റെക്കോർഡ് ചെയ്യുകയോ ശബ്ദം സൂക്ഷിക്കുകയോ ചെയ്യുന്നില്ല. നിങ്ങളുടെ കോളുകളുടെ വാചകം നിങ്ങളുടെ ഫോണിൽ മാത്രമേ ഉണ്ടാകൂ.",
            "കോൾ വിവരങ്ങൾ (ആരുമായി, എപ്പോൾ, എത്ര നേരം), നിങ്ങളുടെ മിനിറ്റുകൾ, വാങ്ങലുകൾ: കോൾ ചരിത്രം, ബില്ലിംഗ്, റീഫണ്ട് എന്നിവയ്ക്കായി.",
            "നിങ്ങൾ അയയ്ക്കുന്ന റിപ്പോർട്ടുകളും പരാതികളും, നിങ്ങളുടെ ആപ്പ് പതിപ്പും ഫോൺ മോഡലും: സുരക്ഷയ്ക്കും സഹായത്തിനും.",
        ],
        "rights": "നിങ്ങൾക്ക് നിങ്ങളുടെ വിവരങ്ങൾ ഡൗൺലോഡ് ചെയ്യാം, പേര് തിരുത്താം, അക്കൗണ്ട് ഇല്ലാതാക്കി (Profile → Delete my account) എപ്പോൾ വേണമെങ്കിലും സമ്മതം പിൻവലിക്കാം. ചോദ്യങ്ങൾക്കോ പരാതികൾക്കോ: ഞങ്ങളുടെ പരാതി പരിഹാര ഓഫീസർ — {grievance}. ഇന്ത്യയിലെ ഡാറ്റ പ്രൊട്ടക്ഷൻ ബോർഡിലും പരാതി നൽകാം.",
        "age": "LangCall 18 വയസ്സോ അതിൽ കൂടുതലോ ഉള്ളവർക്ക് മാത്രം.",
        "check_age": "എനിക്ക് 18 വയസ്സോ അതിൽ കൂടുതലോ ഉണ്ട്",
        "check_terms": "ഉപയോഗ നിബന്ധനകളും സ്വകാര്യതാ നയവും ഞാൻ അംഗീകരിക്കുന്നു",
        "agree": "അംഗീകരിച്ച് തുടരുക",
        "decline": "ഇപ്പോൾ വേണ്ട",
        "terms": "ഉപയോഗ നിബന്ധനകൾ",
        "privacy": "സ്വകാര്യതാ നയം",
        "reminder_title": "ഞങ്ങളുടെ നിയമങ്ങളുടെ വാർഷിക ഓർമ്മപ്പെടുത്തൽ",
        "reminder_intro": "വർഷത്തിലൊരിക്കൽ LangCall എങ്ങനെ പ്രവർത്തിക്കുന്നുവെന്നും കോളുകളിൽ എന്തൊക്കെ അനുവദനീയമല്ലെന്നും ഞങ്ങൾ എല്ലാവരെയും ഓർമ്മിപ്പിക്കുന്നു: അധിക്ഷേപം, ഭീഷണി, വിദ്വേഷ പ്രസംഗം, തട്ടിപ്പ്, ലൈംഗിക ഉള്ളടക്കം, നിയമവിരുദ്ധമായ എന്തും.",
    },
}


def public_url(path: str = "") -> str:
    return (config.PUBLIC_URL or "") + path


def company() -> str:
    return config.COMPANY_NAME or "the company that runs LangCall"


def grievance_contact() -> str:
    parts = [p for p in (config.GRIEVANCE_EMAIL, public_url("/grievance") if config.PUBLIC_URL else "") if p]
    return " · ".join(parts) or "the Grievance page on our website"


def notice(lang: str) -> dict:
    """The notice in one language, with the business details filled in, plus links."""
    lang = lang if lang in NOTICE else "en"
    text = dict(NOTICE[lang])
    fill = {"company": company(), "grievance": grievance_contact()}
    for key in ("intro", "rights"):
        text[key] = text[key].format(**fill)
    text["points"] = list(text["points"])
    text.update(language=lang, version=CONSENT_VERSION, languages=LANGUAGES, links=links())
    return text


def links() -> dict:
    """Paths of the public pages on this server (the app joins them to its server address)."""
    return {"privacy": "/privacy", "terms": "/terms", "refunds": "/refunds", "grievance": "/grievance",
            "delete_account": "/delete-account", "child_safety": "/child-safety", "notice": "/notice"}
