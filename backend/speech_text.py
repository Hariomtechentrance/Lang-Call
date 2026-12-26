"""Turns a translated sentence into text the voice reads correctly.

The caption keeps the text exactly as translated; only what is spoken changes. Measured with
Google's voices (spoken, then recognised back), 2026-12-26:

* "5:00" is read as a clock time, and several voices add a time of day the speaker never said:
  "நான் 5:00 மணிக்கு வருவேன்" is read "காலை 5:00…" (5 *in the morning*), likewise Bengali "ভোর",
  Urdu "صبح کے". Speech recognition writes "पाँच बजे" (five o'clock) as "5:00", so this happened
  to every time anyone mentioned. "5 மணிக்கு" and "5 30" are read as said.
* Codes and phone numbers are read as one huge number: OTP "482913" becomes "four lakh
  eighty-two thousand nine hundred thirteen". Digits with spaces are read one by one.
* "₹1500" is misread by the Hindi voice; "1500 रुपये" is read correctly.
* The Urdu voice garbles spaced digits but reads digit *words* perfectly (checked by having
  Hindi recognition, which knows the same spoken words, transcribe it: "482913" exactly).
* Bengali "5:00 এ" reads awkwardly once the ":00" goes; "5টায়" is how it is said.
"""
import re
import unicodedata

# The word for rupees, placed after the amount as each language says it
RUPEES = {
    "hindi": "रुपये", "marathi": "रुपये", "nepali": "रुपैयाँ", "gujarati": "રૂપિયા",
    "punjabi": "ਰੁਪਏ", "bengali": "টাকা", "tamil": "ரூபாய்", "telugu": "రూపాయలు",
    "kannada": "ರೂಪಾಯಿ", "malayalam": "രൂപ", "urdu": "روپے", "odia": "ଟଙ୍କା", "assamese": "টকা",
    "maithili": "रुपैया", "konkani": "रुपया", "sindhi": "رپيا", "sanskrit": "रूप्यकाणि",
}

# Voices that read digits better as words (see above)
DIGIT_WORDS = {
    "urdu": "صفر ایک دو تین چار پانچ چھ سات آٹھ نو".split(),
}

# Digits (any script: \d matches Devanagari, Bengali, … digits too), optionally in groups
# separated by one space or hyphen, as people say phone numbers: "98765 43210", "+91-98765-43210"
_DIGIT_RUN = re.compile(r"(?<![\d.,:])\d+(?:[ \-]\d+)*(?![\d.,:])")
# A code announced as such. Translations mostly keep "OTP" in Latin script ("OTP হল 482913");
# speech recognition writes it in the speaker's script, sometimes letter by letter ("ஓ டி பி").
# (No \b after these words: one ending in a vowel sign has no word boundary there.)
_CODE_WORDS = [
    "otp", "pin", "code", "cvv", "upi pin",
    "ओ ?टी ?पी", "पिन", "कोड",                       # Hindi, Marathi, Nepali
    "ও ?টি ?পি", "পিন", "কোড",                        # Bengali
    "ஓ ?டி ?பி", "பின்",                              # Tamil
    "ఓ ?టి ?పి", "ఓటీపీ", "పిన్",                     # Telugu
    "ಓ ?ಟಿ ?ಪಿ", "ಒಟಿಪಿ", "ಪಿನ್",                     # Kannada
    "ഓ ?ടി ?പി", "ഒടിപി", "പിൻ",                      # Malayalam
    "ઓ ?ટી ?પી", "પિન",                               # Gujarati
    "ਓ ?ਟੀ ?ਪੀ", "ਪਿੰਨ", "ਪਿਨ",                        # Punjabi
    "او ?ٹی ?پی", "پن",                               # Urdu
]
_CODE = re.compile(r"(?i)(?<!\w)(" + "|".join(_CODE_WORDS) + r")(?![a-z])(\W+\w+){0,4}?\W+(\d{4,8})(?![\d.,:])")
_BENGALI_TIME = re.compile(r"(?<![\d.,:])(\d{1,2}):[0০]{2}\s*(?:এ|তে)(?=[\s,.।?!]|$)")
_TIME = re.compile(r"(?<![\d.,:])(\d{1,2}):(\d{2})(?![\d.,:])")
_CURRENCY = re.compile(r"(?:₹|\bRs\.?|\bINR)\s?(\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
_SPACES = re.compile(r"\s+")

LONG_NUMBER = 7       # this many digits or more: a phone, account or Aadhaar number


def _one_by_one(digits: str, language: str = "") -> str:
    """'9876543210' → '9 8 7 6 5, 4 3 2 1 0' (a short pause between groups, like people say them)."""
    n = len(digits)
    size = 5 if n == 10 else 4 if n % 4 == 0 else 3
    groups = [digits[i:i + size] for i in range(0, n, size)] if n > 6 else [digits]
    words = DIGIT_WORDS.get(language)
    if words:
        return "، ".join(" ".join(words[unicodedata.digit(c)] for c in g) for g in groups)
    return ", ".join(" ".join(g) for g in groups)


def speakable(text: str, language: str) -> str:
    if not text:
        return text
    rupees = RUPEES.get(language, "रुपये")
    # Amounts first, so a big one ("₹1500000") is read as an amount, not digit by digit
    s = _CURRENCY.sub(lambda m: f"{m.group(1)} {rupees}", text)

    def long_number(m: re.Match) -> str:
        run = m.group(0)
        groups = re.split(r"[ \-]", run)
        if sum(len(g) for g in groups) < LONG_NUMBER or s[m.end():].lstrip().startswith(rupees):
            return run
        return (", " if language not in DIGIT_WORDS else "، ").join(_one_by_one(g, language) for g in groups)

    s = _DIGIT_RUN.sub(long_number, s)
    s = _CODE.sub(lambda m: m.group(0)[: m.start(3) - m.start(0)] + _one_by_one(m.group(3), language), s)
    if language == "bengali":
        s = _BENGALI_TIME.sub(lambda m: f"{m.group(1)}টায়", s)
    # int() reads any script's digits: Marathi translations write times as "५:००"
    s = _TIME.sub(lambda m: m.group(1) if int(m.group(2)) == 0 else f"{m.group(1)} {m.group(2)}", s)
    return _SPACES.sub(" ", s).strip()
