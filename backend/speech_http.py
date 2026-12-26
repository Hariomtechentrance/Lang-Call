"""One pooled HTTPS connection set for the speech services: recognition, translation and voice.

Every sentence of a call makes three requests to Google. Reusing open connections instead of
opening a new one each time saves a TLS handshake (~0.2–0.5 s) per request. Certificates are
always checked: gTTS, the voice library used before, turned certificate checks off, and the
speech-recognition library sent call audio over plain HTTP.
"""
import logging
import time
from typing import Dict
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

import config

logger = logging.getLogger(__name__)

session = requests.Session()
session.mount("https://", HTTPAdapter(pool_connections=8, pool_maxsize=max(10, config.PIPELINE_WORKERS)))
session.headers["User-Agent"] = "Mozilla/5.0 (LangCall)"

STT_HOST = "https://www.google.com/"
TRANSLATE_HOST = "https://translate.googleapis.com/"
TTS_HOST = "https://translate.google.com/"

_last_used: Dict[str, float] = {}
WARM_FOR = 8      # an open connection this recent is still alive; older ones may have been dropped


def _origin(url: str) -> str:
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc}/"


def request(method: str, url: str, retry_stale: bool = True, **kwargs) -> requests.Response:
    """A request over the shared pool. A kept-alive connection the server has quietly closed
    fails at once with a connection error: that is retried once on a fresh connection."""
    try:
        r = session.request(method, url, **kwargs)
    except requests.ConnectionError:
        if not retry_stale:
            raise
        r = session.request(method, url, **kwargs)
    _last_used[_origin(url)] = time.monotonic()
    return r


def warm_up() -> None:
    """Open connections ahead of time. Called when someone starts speaking, so by the time
    their sentence is finished the handshakes to all three services are already done."""
    now = time.monotonic()
    for host in (STT_HOST, TRANSLATE_HOST, TTS_HOST):
        if now - _last_used.get(host, 0) < WARM_FOR:
            continue
        try:
            request("HEAD", host, retry_stale=False, timeout=4, allow_redirects=False)
        except Exception as e:
            logger.debug(f"warm-up of {host} failed: {e}")
