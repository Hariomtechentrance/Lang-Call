"""Complaints to the Grievance Officer: from the website form (site.py), the app (main.py), or
anyone signed in or not. The admin panel lists them with their deadlines (admin.py).

Each complaint gets a ticket number at once (that is the acknowledgement the IT Rules 2021 ask for
within 24 hours) and a deadline from legal.GRIEVANCE_CATEGORIES. The person can check the answer
on /grievance/status with the ticket number and the email or phone number they gave.
"""
import logging
import re
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

import legal
import models
from phone_utils import to_e164

logger = logging.getLogger("langcall")

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$")
_TICKET_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O, 1/I: easy to read out on the phone
STATUSES = ("open", "in_progress", "resolved", "rejected")
STATUS_LABELS = {"open": "Received", "in_progress": "Being looked into", "resolved": "Resolved",
                 "rejected": "Closed without action"}


def _clean(text: Optional[str], limit: int) -> str:
    text = "".join(ch for ch in (text or "") if ch.isprintable() or ch in "\n\t").strip()
    return text[:limit]


def _new_ticket(db: Session) -> str:
    while True:
        ticket = "LC-" + "".join(secrets.choice(_TICKET_ALPHABET) for _ in range(8))
        if not db.query(models.Grievance.id).filter(models.Grievance.ticket == ticket).first():
            return ticket


def create(db: Session, *, name: str, email: Optional[str], phone: Optional[str], category: str,
           description: str, source: str, user: Optional[models.User] = None) -> models.Grievance:
    """Validates and saves a complaint. Raises HTTPException(400) with a plain message."""
    name = _clean(name, 100) or (user.name if user else "")
    email = _clean(email, 254).lower() or (user.email if user and user.email else "")
    phone_raw = _clean(phone, 32)
    phone_e164 = to_e164(phone_raw) if phone_raw else (user.phone if user else None)
    description = _clean(description, 3000)
    if len(name) < 2:
        raise HTTPException(400, "Please give your name.")
    if email and not _EMAIL.match(email):
        raise HTTPException(400, "That email address doesn't look right.")
    if phone_raw and not phone_e164:
        raise HTTPException(400, "That mobile number doesn't look right. Use a 10-digit Indian number.")
    if not email and not phone_e164:
        raise HTTPException(400, "Give an email address or a mobile number, so we can reply to you.")
    if category not in legal.GRIEVANCE_CATEGORIES:
        raise HTTPException(400, "Choose what your complaint is about.")
    if len(description) < 10:
        raise HTTPException(400, "Please describe the problem (at least a sentence).")
    g = models.Grievance(
        ticket=_new_ticket(db), user_id=user.id if user else None, name=name, email=email or None,
        phone=phone_e164, category=category, description=description, status="open", source=source,
        due_at=legal.grievance_due(category))
    db.add(g)
    db.commit()
    db.refresh(g)
    logger.info(f"Grievance {g.ticket} received ({category}, from {source})")
    return g


def lookup(db: Session, ticket: str, contact: str) -> Optional[models.Grievance]:
    """The complaint, if the email or mobile number matches the one it was filed with."""
    ticket = (ticket or "").strip().upper()
    g = db.query(models.Grievance).filter(models.Grievance.ticket == ticket).first()
    if not g:
        return None
    contact = (contact or "").strip()
    if g.email and contact.lower() == g.email:
        return g
    if g.phone and to_e164(contact) == g.phone:
        return g
    return None


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).isoformat()


def public_view(g: models.Grievance) -> dict:
    """What the person who complained may see."""
    return {
        "ticket": g.ticket,
        "category": g.category,
        "category_label": legal.GRIEVANCE_CATEGORIES.get(g.category, ("Other",))[0],
        "status": g.status,
        "status_label": STATUS_LABELS.get(g.status, g.status),
        "response": g.response,
        "created_at": _iso(g.created_at),
        "due_at": _iso(g.due_at),
        "resolved_at": _iso(g.resolved_at),
    }
