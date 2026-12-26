"""Logging and error reporting.

Logs never contain session tokens: older app versions put them in WebSocket URLs (?token=…),
and uvicorn's access log writes every URL. What people say on calls is only logged when
LOG_TRANSCRIPTS is on (development default), because call content is personal data.
"""
import logging
import re

import config

_SECRET_IN_URL = re.compile(r"((?:token|id_token|access_token)=)[^&\s\"']+", re.IGNORECASE)


class RedactSecretsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            return True
        if "token=" in message.lower():
            record.msg = _SECRET_IN_URL.sub(r"\1[redacted]", message)
            record.args = ()
        return True


_configured = False


def configure_logging() -> None:
    global _configured
    if _configured:
        return
    _configured = True
    # force=True: a library may already have logged a warning at import time, which would
    # otherwise lock the root logger at WARNING and hide every INFO line (logins, calls)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", force=True)
    redact = RedactSecretsFilter()
    for name in ("uvicorn.access", "uvicorn.error", "uvicorn"):
        logging.getLogger(name).addFilter(redact)
    for handler in logging.getLogger().handlers:
        handler.addFilter(redact)
    # The latest warnings and errors, for the admin panel's Server page
    import metrics
    metrics.recent_logs.addFilter(redact)
    logging.getLogger().addHandler(metrics.recent_logs)
    # Third-party chatter that adds nothing in production logs
    for name in ("alembic.runtime.plugins", "urllib3.connectionpool"):
        logging.getLogger(name).setLevel(logging.WARNING)


def init_sentry() -> None:
    """Crash and error reports to Sentry when SENTRY_DSN is set (free tier is enough to start)."""
    if not config.SENTRY_DSN:
        return
    import sentry_sdk
    sentry_sdk.init(
        dsn=config.SENTRY_DSN,
        environment=config.APP_ENV,
        send_default_pii=False,       # no IP addresses, headers or bodies: they hold tokens and phone numbers
        traces_sample_rate=0.05,
    )
    logging.getLogger(__name__).info("Sentry error reporting on")
