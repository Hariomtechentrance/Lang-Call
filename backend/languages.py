"""
All supported Indian languages with their STT, translation, and TTS codes.
STT  = Google Web Speech API language code
TR   = Google Translate language code
TTS  = gTTS language code (None = falls back to closest supported language)
"""

LANGUAGES: dict = {
    "hindi":     {"stt": "hi-IN", "tr": "hi", "tts": "hi",  "label": "हिन्दी (Hindi)"},
    "kannada":   {"stt": "kn-IN", "tr": "kn", "tts": "kn",  "label": "ಕನ್ನಡ (Kannada)"},
    "tamil":     {"stt": "ta-IN", "tr": "ta", "tts": "ta",  "label": "தமிழ் (Tamil)"},
    "telugu":    {"stt": "te-IN", "tr": "te", "tts": "te",  "label": "తెలుగు (Telugu)"},
    "bengali":   {"stt": "bn-IN", "tr": "bn", "tts": "bn",  "label": "বাংলা (Bengali)"},
    "marathi":   {"stt": "mr-IN", "tr": "mr", "tts": "mr",  "label": "मराठी (Marathi)"},
    "gujarati":  {"stt": "gu-IN", "tr": "gu", "tts": "gu",  "label": "ગુજરાતી (Gujarati)"},
    "malayalam": {"stt": "ml-IN", "tr": "ml", "tts": "ml",  "label": "മലയാളം (Malayalam)"},
    "punjabi":   {"stt": "pa-IN", "tr": "pa", "tts": "pa",  "label": "ਪੰਜਾਬੀ (Punjabi)"},
    "odia":      {"stt": "or-IN", "tr": "or", "tts": "hi",  "label": "ଓଡ଼ିଆ (Odia)"},      # gTTS has no Odia — TTS→Hindi fallback
    "urdu":      {"stt": "ur-IN", "tr": "ur", "tts": "ur",  "label": "اردو (Urdu)"},
    "assamese":  {"stt": "as-IN", "tr": "as", "tts": "bn",  "label": "অসমীয়া (Assamese)"},  # TTS→Bengali (closest)
    "maithili":  {"stt": "mai",   "tr": "mai","tts": "hi",  "label": "मैथिली (Maithili)"},   # TTS→Hindi fallback
    "konkani":   {"stt": "kok",   "tr": "kok","tts": "mr",  "label": "कोंकणी (Konkani)"},    # TTS→Marathi fallback
    "sindhi":    {"stt": "sd-IN", "tr": "sd", "tts": "ur",  "label": "سنڌي (Sindhi)"},       # TTS→Urdu fallback
    "nepali":    {"stt": "ne-IN", "tr": "ne", "tts": "ne",  "label": "नेपाली (Nepali)"},
    "sanskrit":  {"stt": "sa-IN", "tr": "sa", "tts": "hi",  "label": "संस्कृतम् (Sanskrit)"},# TTS→Hindi fallback
}

# Note: Rajasthani (Marwari) has no ISO code in Google's system — use Hindi
# for translation. Users selecting Hindi will cover Rajasthani speakers.

# Not usable in calls yet (tested 2026-12-25). Translation works, but Google's free speech
# recognition doesn't understand these: it silently treats the speech as English and returns
# nonsense. Most also have no voice of their own (Odia is read by a Hindi voice that can't read
# Odia script). Re-enable once a speech service that covers them (e.g. Sarvam Saaras) is in use.
COMING_SOON = {"odia", "assamese", "maithili", "konkani", "sindhi", "sanskrit"}

LANGUAGE_NAMES = list(LANGUAGES.keys())
AVAILABLE_LANGUAGES = [k for k in LANGUAGES if k not in COMING_SOON]


def get_stt_code(language: str) -> str:
    return LANGUAGES.get(language, LANGUAGES["hindi"])["stt"]


def get_tr_code(language: str) -> str:
    return LANGUAGES.get(language, LANGUAGES["hindi"])["tr"]


def get_tts_code(language: str) -> str:
    return LANGUAGES.get(language, LANGUAGES["hindi"])["tts"]


def is_valid(language: str) -> bool:
    """A language LangCall knows (including ones that are coming soon)."""
    return language in LANGUAGES


def is_available(language: str) -> bool:
    """A language people can choose and call in today."""
    return language in LANGUAGES and language not in COMING_SOON


def unavailable_message(language: str) -> str:
    if language in COMING_SOON:
        return (f"{language.capitalize()} calls are coming soon. "
                f"Please choose another language for now: {', '.join(AVAILABLE_LANGUAGES)}")
    return f"Unsupported language. Supported: {', '.join(AVAILABLE_LANGUAGES)}"
