"""Request rate limits (fixed time windows).

With REDIS_URL set, counts live in Redis: shared by every server instance and kept across
restarts and deploys. Without it, or while Redis is unreachable, counts are kept in this
process's memory, so a Redis outage never takes the API down: limits just become per-instance
for a while.

Limits are per signed-in user where possible. Limits per IP address are kept generous on purpose:
Indian mobile carriers put many thousands of phones behind one shared IP address (CGNAT).
"""
import ipaddress
import logging
import math
import threading
import time
from typing import Dict, Optional, Tuple

from fastapi import Depends, HTTPException, Request

import config
from auth import get_current_user

logger = logging.getLogger(__name__)


class _MemoryCounter:
    def __init__(self):
        self._counts: Dict[str, Tuple[int, float]] = {}   # key → (count, window ends at)
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()

    def hit(self, key: str, window: int) -> Tuple[int, float]:
        now = time.monotonic()
        with self._lock:
            if now - self._last_sweep > 60:   # forget finished windows now and then
                self._counts = {k: v for k, v in self._counts.items() if v[1] > now}
                self._last_sweep = now
            count, ends = self._counts.get(key, (0, now + window))
            if ends <= now:
                count, ends = 0, now + window
            count += 1
            self._counts[key] = (count, ends)
            return count, ends - now


class RateLimiter:
    def __init__(self, redis_url: str = ""):
        self._memory = _MemoryCounter()
        self._redis = None
        self._redis_down_until = 0.0
        if redis_url:
            import redis   # only needed when Redis is configured
            self._redis = redis.Redis.from_url(redis_url, socket_timeout=0.5, socket_connect_timeout=0.5)

    @property
    def backend(self) -> str:
        return "redis" if self._redis is not None else "memory"

    def ping(self) -> Optional[bool]:
        """None = Redis not configured; otherwise whether it answers."""
        if self._redis is None:
            return None
        try:
            return bool(self._redis.ping())
        except Exception:
            return False

    def hit(self, key: str, limit: int, window: int) -> Tuple[bool, int]:
        """Count one request. Returns (allowed, seconds until the window resets)."""
        count, remaining = self._count(key, window)
        return count <= limit, max(1, math.ceil(remaining))

    def _count(self, key: str, window: int) -> Tuple[int, float]:
        if self._redis is not None and time.monotonic() >= self._redis_down_until:
            bucket = int(time.time() // window)
            rkey = f"rl:{key}:{window}:{bucket}"
            try:
                pipe = self._redis.pipeline()
                pipe.incr(rkey)
                pipe.expire(rkey, window + 1)
                count = pipe.execute()[0]
                return int(count), (bucket + 1) * window - time.time()
            except Exception as e:
                # Don't wait on a dead Redis for every request: retry it in 30 s
                self._redis_down_until = time.monotonic() + 30
                logger.warning(f"Redis unavailable for rate limits, using memory for 30 s ({type(e).__name__}: {e})")
        return self._memory.hit(key, window)

    def reset(self) -> None:
        """Tests only."""
        self._memory = _MemoryCounter()


limiter = RateLimiter(config.REDIS_URL)


_warned_no_ip_header = False


def _parse_ip(raw: str):
    try:
        return ipaddress.ip_address(raw.strip())
    except ValueError:
        return None


def client_ip(request) -> str:
    """The caller's address, as a rate-limit key.

    On Render it comes from the header Cloudflare sets (config.CLIENT_IP_HEADERS), not from
    X-Forwarded-For, which the caller can fill with anything. IPv6 addresses count per /64: one
    phone connection gets a whole /64, so per-address limits could be dodged by changing address.
    """
    global _warned_no_ip_header
    ip = None
    for name in config.CLIENT_IP_HEADERS:
        value = request.headers.get(name)
        if value:
            ip = _parse_ip(value.split(",")[0])
            if ip is not None:
                break
    if ip is None and config.CLIENT_IP_HEADERS and not _warned_no_ip_header:
        _warned_no_ip_header = True
        logger.warning(f"None of {', '.join(config.CLIENT_IP_HEADERS)} came with a request: per-IP limits "
                       "use the proxy's address instead. Check CLIENT_IP_HEADER (config.py).")
    if ip is None and request.client:
        ip = _parse_ip(request.client.host)
    if ip is None:
        return request.client.host if request.client else "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:                  # ::ffff:1.2.3.4 is the IPv4 address 1.2.3.4
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def check(key: str, limit: int, window: int) -> None:
    allowed, retry_after = limiter.hit(key, limit, window)
    if not allowed:
        raise HTTPException(429, "Too many requests. Please wait a moment and try again.",
                            headers={"Retry-After": str(retry_after)})


def per_ip(name: str, limit: int, window: int):
    """FastAPI dependency: at most `limit` requests per `window` seconds from one IP address."""
    def _dep(request: Request):
        check(f"{name}:ip:{client_ip(request)}", limit, window)
    return Depends(_dep)


def per_user(name: str, limit: int, window: int):
    """FastAPI dependency: at most `limit` requests per `window` seconds by one signed-in user."""
    def _dep(user=Depends(get_current_user)):
        check(f"{name}:user:{user.id}", limit, window)
    return Depends(_dep)
