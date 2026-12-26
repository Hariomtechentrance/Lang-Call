"""Text translation with fallbacks.

Free translation endpoints rate-limit by IP address (HTTP 429 "too many requests"),
so one provider failing must not stop a call. Providers are tried in order; one that
fails is skipped for a short cool-down so every sentence doesn't wait on it again.
A provider that is merely slow is raced: after HEDGE_AFTER seconds the next one is asked
as well and the first good answer wins, so a stalled request never holds a sentence up
for the whole timeout.

These are free, unofficial endpoints: fine for development and demos. For production
switch to a paid API with an SLA (Google Cloud Translation or Sarvam AI).
"""
import logging
import threading
import time
from collections import OrderedDict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Callable, Dict, List, Optional, Tuple

from deep_translator import GoogleTranslator

import config
import speech_http
from languages import get_tr_code

logger = logging.getLogger(__name__)

TIMEOUT = 6           # seconds per provider attempt
COOLDOWN = 60         # seconds to skip a provider after it fails
HEDGE_AFTER = 1.5     # a new sentence normally takes 0.5–1.2 s; past this, ask the next provider too


def _google_gtx(text: str, src: str, tgt: str) -> str:
    r = speech_http.request(
        "GET", speech_http.TRANSLATE_HOST + "translate_a/single",
        params={"client": "gtx", "sl": src, "tl": tgt, "dt": "t", "q": text},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    # [[["translated part", "original part", ...], ...], ...]
    return "".join(part[0] for part in r.json()[0] if part and part[0])


def _google_dict(text: str, src: str, tgt: str) -> str:
    """Chrome's translate-selection endpoint: the same translations, served separately."""
    r = speech_http.request(
        "GET", "https://clients5.google.com/translate_a/t",
        params={"client": "dict-chrome-ex", "sl": src, "tl": tgt, "q": text},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    data = r.json()      # ["translation"]  (or [["translation", "detected-lang"]])
    first = data[0] if data else ""
    return first if isinstance(first, str) else (first[0] if first else "")


def _google_web(text: str, src: str, tgt: str) -> str:
    return GoogleTranslator(source=src, target=tgt).translate(text) or ""


def _mymemory(text: str, src: str, tgt: str) -> str:
    r = speech_http.request(
        "GET", "https://api.mymemory.translated.net/get",
        params={"q": text, "langpair": f"{src}|{tgt}"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    data = r.json()
    # Quota and input errors come back as HTTP 200 with the message in translatedText
    if str(data.get("responseStatus")) != "200":
        raise RuntimeError(f"MyMemory {data.get('responseStatus')}: {data.get('responseDetails')}")
    return data["responseData"]["translatedText"] or ""


PROVIDERS: List[Tuple[str, Callable[[str, str, str], str]]] = [
    ("google-gtx", _google_gtx),
    ("google-dict", _google_dict),
    ("google-web", _google_web),
    ("mymemory", _mymemory),
]
_skip_until: Dict[str, float] = {}
_pool = ThreadPoolExecutor(max_workers=max(8, config.PIPELINE_WORKERS), thread_name_prefix="translate")

# Short, common phrases ("हाँ", "ठीक है", "धन्यवाद") come up in every call: keep their translation.
# Only short ones, so the cache holds greetings and replies, not what people tell each other.
CACHE_MAX_CHARS = 40
CACHE_SIZE = 2000
_cache: "OrderedDict[tuple, str]" = OrderedDict()
_cache_lock = threading.Lock()


def warm_up() -> None:
    """Open the connections to the speech services ahead of time (see speech_http.warm_up)."""
    speech_http.warm_up()


def _first_answer(text: str, src: str, tgt: str) -> Tuple[Optional[str], Optional[str]]:
    now = time.monotonic()
    # Providers in their cool-down go last instead of being dropped: if all are cooling, still try
    queue = sorted(PROVIDERS, key=lambda p: _skip_until.get(p[0], 0) > now)
    running = {}

    def start_next():
        name, provider = queue.pop(0)
        running[_pool.submit(provider, text, src, tgt)] = name

    start_next()
    while running:
        done, _ = wait(running, timeout=HEDGE_AFTER if queue else None, return_when=FIRST_COMPLETED)
        if not done:
            start_next()           # the one(s) running are slow: race the next provider
            continue
        for future in done:
            name = running.pop(future)
            try:
                result = (future.result() or "").strip()
            except Exception as e:
                _skip_until[name] = time.monotonic() + COOLDOWN
                logger.warning(f"[TRANSLATE] {name} failed ({type(e).__name__}: {e}); trying next")
                result = ""
            if result:
                _skip_until.pop(name, None)
                return name, result
            if queue:
                start_next()
    return None, None


def translate_text(text: str, source_language: str, target_language: str) -> Optional[str]:
    """Translate text. Returns None when every provider fails, so callers never pass the
    untranslated sentence off as a translation."""
    if not text.strip():
        return ""

    src = get_tr_code(source_language)
    tgt = get_tr_code(target_language)
    if src == tgt:
        return text

    key = (src, tgt, text.strip())
    if len(key[2]) <= CACHE_MAX_CHARS:
        with _cache_lock:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key]

    name, result = _first_answer(text, src, tgt)
    if result is None:
        logger.error(f"[TRANSLATE] {source_language}→{target_language}: every provider failed")
        return None
    if config.LOG_TRANSCRIPTS:   # call content is personal data: off in production
        logger.info(f"[TRANSLATE] {source_language}→{target_language} via {name}: {result}")
    if len(key[2]) <= CACHE_MAX_CHARS:
        with _cache_lock:
            _cache[key] = result
            while len(_cache) > CACHE_SIZE:
                _cache.popitem(last=False)
    return result
