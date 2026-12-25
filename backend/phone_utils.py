"""Phone number normalisation.

Every phone number is stored and compared in E.164 form (e.g. +919876543210) so that
"98765 43210", "09876543210", "919876543210" and "+91 98765-43210" all mean the same person.
Firebase phone sign-in already returns E.164, so verified numbers match lookups exactly.
"""
import re
from typing import Optional

DEFAULT_COUNTRY_CODE = "91"  # India


def to_e164(raw: Optional[str], default_cc: str = DEFAULT_COUNTRY_CODE) -> Optional[str]:
    """Return the number in E.164 form, or None if it cannot be a valid phone number."""
    if not raw:
        return None
    s = re.sub(r"[\s\-\(\)\.]", "", raw.strip())
    if s.startswith("00"):          # international prefix written as 00
        s = "+" + s[2:]
    if s.startswith("+"):
        digits = s[1:]
        if not digits.isdigit() or not (8 <= len(digits) <= 15):
            return None
        return "+" + digits
    if not s.isdigit():
        return None
    if default_cc == "91":
        if len(s) == 10 and s[0] in "6789":          # Indian mobile without country code
            return "+91" + s
        if len(s) == 11 and s.startswith("0"):       # trunk prefix 0
            return "+91" + s[1:]
        if len(s) == 12 and s.startswith("91"):      # country code without +
            return "+" + s
        return None
    if 7 <= len(s) <= 12:
        return "+" + default_cc + s.lstrip("0")
    return None
