"""Counters for the admin panel's Server page, kept in memory since the server started.

  • Speech pipeline: sentences handled, how many failed at each step, and how long each step took.
  • Calls: how many connected, and why the server ended any.
  • Recent warnings and errors from the log (tokens are already redacted by logging_setup).

Nothing here holds what people said: only counts, timings and language names.
"""
import logging
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from typing import Deque, Dict, Optional

STARTED_AT = time.time()
_lock = threading.Lock()

_counts: Counter = Counter()        # sentences, not_understood, translation_failed, voice_failed, delivered
_pairs: Counter = Counter()         # "hindi→tamil" → sentences
_pair_failures: Counter = Counter()
_timings: Dict[str, Deque[float]] = {k: deque(maxlen=500) for k in ("stt", "translate", "tts", "total")}
_calls: Counter = Counter()         # connected, ended:<reason>


def sentence(src: str, tgt: str, outcome: str, stt: float, translate: Optional[float] = None,
             tts: Optional[float] = None) -> None:
    """One sentence went through the pipeline. outcome: delivered | not_understood |
    translation_failed | voice_failed"""
    with _lock:
        _counts["sentences"] += 1
        _counts[outcome] += 1
        pair = f"{src}→{tgt}"
        _pairs[pair] += 1
        if outcome != "delivered":
            _pair_failures[pair] += 1
        _timings["stt"].append(stt)
        if translate is not None:
            _timings["translate"].append(translate)
        if tts is not None:
            _timings["tts"].append(tts)
        if outcome == "delivered":
            _timings["total"].append(stt + (translate or 0) + (tts or 0))


def call_event(name: str) -> None:
    with _lock:
        _calls[name] += 1


def _percentiles(values) -> dict:
    data = sorted(values)
    if not data:
        return {"p50": None, "p95": None, "samples": 0}

    def pick(q):
        return round(data[min(len(data) - 1, int(q * len(data)))], 2)
    return {"p50": pick(0.5), "p95": pick(0.95), "samples": len(data)}


def snapshot() -> dict:
    with _lock:
        sentences = _counts["sentences"]
        return {
            "since": datetime.fromtimestamp(STARTED_AT, timezone.utc).isoformat(),
            "uptime_seconds": int(time.time() - STARTED_AT),
            "sentences": sentences,
            "delivered": _counts["delivered"],
            "not_understood": _counts["not_understood"],
            "translation_failed": _counts["translation_failed"],
            "voice_failed": _counts["voice_failed"],
            "timings": {k: _percentiles(v) for k, v in _timings.items()},
            "pairs": [{"pair": p, "sentences": n, "failed": _pair_failures[p]}
                      for p, n in _pairs.most_common(30)],
            "calls": dict(_calls),
        }


def reset() -> None:
    """Tests only."""
    with _lock:
        _counts.clear()
        _pairs.clear()
        _pair_failures.clear()
        _calls.clear()
        for d in _timings.values():
            d.clear()
        recent_logs.records.clear()


class RecentLogs(logging.Handler):
    """Keeps the latest warnings and errors so the admin panel can show them."""

    def __init__(self, size: int = 200):
        super().__init__(level=logging.WARNING)
        self.records: Deque[dict] = deque(maxlen=size)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage()
            if record.exc_info and record.exc_info[0] is not None:
                message += f" ({record.exc_info[0].__name__})"
            self.records.append({
                "at": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": message[:600],
            })
        except Exception:
            pass

    def latest(self, n: int = 100) -> list:
        return list(self.records)[-n:][::-1]


recent_logs = RecentLogs()
