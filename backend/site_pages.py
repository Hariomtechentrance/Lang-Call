"""LangCall's public website, served by this server: the pages Google Play and Indian law ask for.

  /                 what LangCall is, who runs it, how to reach them
  /privacy          Privacy Policy (DPDP Act 2023, DPDP Rules 2025, IT Act s.43A)
  /terms            Terms of Use, with the rules for calls (IT Rules 2021 rule 3(1)(b))
  /refunds          Refund and cancellation policy for minutes (Consumer Protection Act 2019)
  /grievance        Grievance Officer, complaint form, and /grievance/status (IT Rules rule 3(2))
  /delete-account   delete your account without the app (Google Play account-deletion policy)
  /child-safety     child sexual abuse and exploitation standards (Google Play)
  /notice           the short privacy notice in English, Kannada, Hindi, Tamil, Telugu, Malayalam

The text of each page is in site/<page>.html, with {{placeholders}} for the business details from
config.py. A detail that isn't set shows as a highlighted "[… — set SETTING]", so a page is never
published looking finished when it isn't. Pages run no scripts, except /delete-account (sign-in).
"""
import html
import json
import re
import urllib.parse
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

import config
import grievances
import legal
import ratelimit
from database import get_db

SITE_DIR = Path(__file__).resolve().parent / "site"

# placeholder → (value, what to show while it isn't set)
def _details() -> dict:
    return {
        "company": (config.COMPANY_NAME, "Company legal name — set COMPANY_NAME"),
        "address": (config.COMPANY_ADDRESS, "Registered office address — set COMPANY_ADDRESS"),
        "city": (config.COMPANY_CITY, ""),
        "support_email": (config.SUPPORT_EMAIL, "Support email — set SUPPORT_EMAIL"),
        "support_phone": (config.SUPPORT_PHONE or "—", ""),
        "officer_name": (config.GRIEVANCE_OFFICER_NAME, "Grievance Officer's name — set GRIEVANCE_OFFICER_NAME"),
        "officer_title": (config.GRIEVANCE_OFFICER_TITLE, ""),
        "grievance_email": (config.GRIEVANCE_EMAIL, "Grievance email — set GRIEVANCE_EMAIL or SUPPORT_EMAIL"),
        "site": (config.PUBLIC_URL, "Website address — set PUBLIC_URL"),
        "data_location": (config.DATA_LOCATION, ""),
        "effective_date": (_effective_date(), ""),
        "version": (legal.CONSENT_VERSION, ""),
    }


def _effective_date() -> str:
    return datetime.strptime(legal.CONSENT_VERSION, "%Y-%m-%d").strftime("%-d %B %Y")


_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


def fill(text: str) -> str:
    details = _details()

    def one(m):
        key = m.group(1)
        if key not in details:
            raise KeyError(f"Unknown placeholder {{{{{key}}}}}")
        value, missing = details[key]
        if value:
            return html.escape(value)
        return f'<mark class="todo">[{html.escape(missing)}]</mark>'
    return _PLACEHOLDER.sub(one, text)


NAV = [("/", "Home"), ("/privacy", "Privacy"), ("/terms", "Terms"), ("/refunds", "Refunds"),
       ("/grievance", "Grievances"), ("/delete-account", "Delete account")]


def layout(title: str, body: str, path: str, description: str = "", lang: str = "en",
           script: Optional[str] = None, main_attrs: str = "") -> str:
    current = ' aria-current="page"'
    nav = "".join(f'<a href="{href}"{current if href == path else ""}>{label}</a>' for href, label in NAV)
    script_tag = f'<script type="module" src="/site-assets/{script}"></script>' if script else ""
    return f"""<!DOCTYPE html>
<html lang="{lang}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · LangCall</title>
<meta name="description" content="{html.escape(description or 'LangCall: phone calls translated live between Indian languages.')}">
<link rel="icon" href="/site-assets/icon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/site-assets/site.css">
{script_tag}
</head>
<body>
<header class="top"><div class="wrap">
  <a class="brand" href="/"><img src="/site-assets/icon.svg" alt="" width="28" height="28"> LangCall</a>
  <nav aria-label="Main">{nav}</nav>
</div></header>
<main class="wrap" {main_attrs}>
{body}
</main>
<footer class="foot"><div class="wrap">
  <p><a href="/privacy">Privacy Policy</a> · <a href="/terms">Terms of Use</a> · <a href="/refunds">Refunds</a> ·
     <a href="/grievance">Grievance Officer</a> · <a href="/delete-account">Delete your account</a> ·
     <a href="/child-safety">Child safety</a> · <a href="/notice">Privacy notice: ಕನ್ನಡ · हिन्दी · தமிழ் · తెలుగు · മലയാളം</a></p>
  <p>{fill("LangCall is run by {{company}}, {{address}}. Contact: {{support_email}}.")}</p>
</div></footer>
</body>
</html>"""


def _csp(scripts: bool = False) -> str:
    if not scripts:
        return ("default-src 'self'; script-src 'none'; style-src 'self'; img-src 'self' data:; "
                "base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'")
    # /delete-account: Firebase sign-in (Google's scripts, and reCAPTCHA for the SMS code)
    connect = ["'self'", "https://identitytoolkit.googleapis.com", "https://securetoken.googleapis.com",
               "https://www.googleapis.com", "https://apis.google.com"]
    frames = ["https://apis.google.com", "https://www.google.com", "https://recaptcha.google.com"]
    if config.FIREBASE_AUTH_DOMAIN:
        frames.append(f"https://{config.FIREBASE_AUTH_DOMAIN}")
    emulator = _emulator()
    if emulator:
        connect.append(emulator)
        frames.append(emulator)
    return "; ".join([
        "default-src 'self'",
        "script-src 'self' https://www.gstatic.com https://apis.google.com https://www.google.com",
        "connect-src " + " ".join(connect),
        "frame-src " + " ".join(frames),
        "img-src 'self' data: https://www.gstatic.com",
        "style-src 'self'",
        "base-uri 'none'", "form-action 'self'", "frame-ancestors 'none'", "object-src 'none'",
    ])


def _emulator() -> Optional[str]:
    host = config.FIREBASE_AUTH_EMULATOR_HOST
    return f"http://{host}" if host and not config.IS_PRODUCTION else None


def _html(content: str, scripts: bool = False, status: int = 200) -> HTMLResponse:
    return HTMLResponse(content, status_code=status, headers={
        "Content-Security-Policy": _csp(scripts),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "same-origin",
        "Cache-Control": "no-store" if scripts or status != 200 else "public, max-age=300",
    })


def _read(name: str) -> str:
    return (SITE_DIR / f"{name}.html").read_text(encoding="utf-8")


def _title_of(fragment: str) -> str:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", fragment, re.S)
    return re.sub(r"<[^>]+>", "", m.group(1)).strip() if m else "LangCall"


def _download() -> str:
    if config.PLAY_STORE_URL:
        return (f'<p><a class="button" href="{html.escape(config.PLAY_STORE_URL)}">Get LangCall on Google Play</a></p>')
    return '<p class="badge">Coming soon to Google Play</p>'


def static_page(name: str, path: str, description: str):
    def handler():
        body = fill(_read(name)).replace("<!--DOWNLOAD-->", _download())
        return _html(layout(_title_of(body), body, path, description))
    handler.__name__ = f"page_{name.replace('-', '_')}"
    return handler


# ───────────────────────── grievance form ─────────────────────────

def _category_options(selected: str = "") -> str:
    out = ['<option value="">Choose one…</option>']
    for key, (label, hours) in legal.GRIEVANCE_CATEGORIES.items():
        sel = " selected" if key == selected else ""
        out.append(f'<option value="{key}"{sel}>{html.escape(label)}</option>')
    return "".join(out)


def _deadline(hours: int) -> str:
    return f"{hours} hours" if hours < 48 else f"{hours // 24} days"


def _grievance_page(values: Optional[dict] = None, error: str = "", status: int = 200) -> HTMLResponse:
    v = {k: html.escape(str(x)) for k, x in (values or {}).items()}
    deadlines = "".join(f"<li>{html.escape(label)}: <strong>within {_deadline(hours)}</strong></li>"
                        for label, hours in legal.GRIEVANCE_CATEGORIES.values())
    body = fill(_read("grievance")).replace("<!--DEADLINES-->", deadlines).replace(
        "<!--ERROR-->", f'<p class="alert" role="alert">{html.escape(error)}</p>' if error else "").replace(
        "<!--CATEGORIES-->", _category_options(values.get("category", "") if values else "")).replace(
        "{name}", v.get("name", "")).replace("{email}", v.get("email", "")).replace(
        "{phone}", v.get("phone", "")).replace("{description}", v.get("description", ""))
    return _html(layout("Grievance Officer and complaints", body, "/grievance",
                        "Complain to LangCall's Grievance Officer and track your complaint."), status=status)


async def _form(request: Request) -> dict:
    raw = (await request.body())[:20000].decode("utf-8", "replace")
    return {k: v[0] for k, v in urllib.parse.parse_qs(raw, keep_blank_values=True).items()}


def grievance_form(category: str = Query("", max_length=24)):
    return _grievance_page({"category": category} if category in legal.GRIEVANCE_CATEGORIES else None)


async def grievance_submit(request: Request, db: Session = Depends(get_db)):
    form = await _form(request)
    if form.get("website"):   # a field people can't see: only bots fill it in
        return _grievance_page(error="Something went wrong. Please try again.", status=400)
    try:
        g = await run_in_threadpool(lambda: grievances.create(
            db, name=form.get("name", ""), email=form.get("email", ""), phone=form.get("phone", ""),
            category=form.get("category", ""), description=form.get("description", ""), source="web"))
    except HTTPException as e:
        return _grievance_page(form, error=str(e.detail), status=400)
    view = grievances.public_view(g)
    due = datetime.fromisoformat(view["due_at"]).astimezone(legal_ist()).strftime("%-d %b %Y, %-I:%M %p IST")
    body = f"""<h1>We have received your complaint</h1>
<p class="ticket">Your ticket number: <strong>{g.ticket}</strong></p>
<p>Keep this number. You'll need it, with the email or mobile number you gave, to see our answer on
the <a href="/grievance/status">complaint status page</a>.</p>
<ul><li>About: {html.escape(view['category_label'])}</li>
<li>We will resolve it by: <strong>{due}</strong></li></ul>
<p>{fill("If you need to add something, write to {{grievance_email}} and mention your ticket number.")}</p>"""
    return _html(layout("Complaint received", body, "/grievance"), status=201)


def legal_ist():
    from datetime import timedelta, timezone
    return timezone(timedelta(hours=5, minutes=30), "IST")


def _status_page(result: str = "", ticket: str = "", contact: str = "", status: int = 200) -> HTMLResponse:
    body = f"""<h1>Check your complaint</h1>
<form method="post" action="/grievance/status" class="form">
  <label>Ticket number <input name="ticket" required maxlength="16" value="{html.escape(ticket)}" placeholder="LC-XXXXXXXX" autocomplete="off"></label>
  <label>The email or mobile number you gave <input name="contact" required maxlength="254" value="{html.escape(contact)}"></label>
  <button type="submit">Check status</button>
</form>
{result}"""
    return _html(layout("Check your complaint", body, "/grievance"), status=status)


def status_form():
    return _status_page()


async def status_submit(request: Request, db: Session = Depends(get_db)):
    form = await _form(request)
    ticket, contact = form.get("ticket", "")[:16], form.get("contact", "")[:254]
    g = await run_in_threadpool(lambda: grievances.lookup(db, ticket, contact))
    if not g:
        return _status_page('<p class="alert" role="alert">No complaint with that ticket number and email or mobile number.</p>',
                            ticket, contact, status=404)
    view = grievances.public_view(g)
    ist = legal_ist()
    fmt = lambda iso: datetime.fromisoformat(iso).astimezone(ist).strftime("%-d %b %Y, %-I:%M %p IST") if iso else "—"
    answer = (f'<h3>Our answer</h3><p class="answer">{html.escape(view["response"])}</p>' if view["response"]
              else "<p>We haven't answered yet.</p>")
    result = f"""<section class="card"><h2>{view['ticket']}: {html.escape(view['status_label'])}</h2>
<ul><li>About: {html.escape(view['category_label'])}</li><li>Received: {fmt(view['created_at'])}</li>
<li>Due by: {fmt(view['due_at'])}</li>{f"<li>Resolved: {fmt(view['resolved_at'])}</li>" if view['resolved_at'] else ""}</ul>
{answer}
<p class="small">Not satisfied with our answer? You can appeal to the Grievance Appellate Committee at
<a href="https://gac.gov.in">gac.gov.in</a> within 30 days.</p></section>"""
    return _status_page(result, ticket, contact)


# ───────────────────────── other pages ─────────────────────────

def notice_page(lang: str = Query("en", max_length=8)):
    n = legal.notice(lang)
    current = ' aria-current="page"'
    switch = " · ".join(
        f'<a href="/notice?lang={code}" lang="{code}"{current if code == n["language"] else ""}>{name}</a>'
        for code, name in legal.LANGUAGES.items())
    points = "".join(f"<li>{html.escape(p)}</li>" for p in n["points"])
    body = f"""<p class="langs">{switch}</p>
<h1>{html.escape(n['title'])}</h1>
<p>{html.escape(n['intro'])}</p>
<ul class="notice">{points}</ul>
<p>{html.escape(n['rights'])}</p>
<p><strong>{html.escape(n['age'])}</strong></p>
<p><a href="/privacy">{html.escape(n['privacy'])}</a> · <a href="/terms">{html.escape(n['terms'])}</a></p>"""
    return _html(layout(n["title"], body, "/notice", lang=n["language"]))


def delete_page():
    emulator = _emulator()
    api_key = config.FIREBASE_WEB_API_KEY or ("fake-api-key" if emulator else "")
    cfg = {"ready": bool(api_key and (config.FIREBASE_PROJECT_ID or emulator)),
           "firebase": {"apiKey": api_key, "authDomain": config.FIREBASE_AUTH_DOMAIN,
                        "projectId": config.FIREBASE_PROJECT_ID or "demo-langcall"},
           "emulator": emulator}
    body = fill(_read("delete-account"))
    attrs = f"data-config='{html.escape(json.dumps(cfg), quote=True)}'"
    return _html(layout("Delete your LangCall account", body, "/delete-account",
                        "Delete your LangCall account and data without the app.",
                        script="delete.js", main_attrs=attrs), scripts=True)


def robots():
    return PlainTextResponse("User-agent: *\nDisallow: /admin\nDisallow: /grievance/status\n")


def install(app: FastAPI) -> None:
    app.mount("/site-assets", StaticFiles(directory=SITE_DIR / "assets"), name="site-assets")
    pages = [("home", "/", "LangCall: phone calls translated live between Indian languages."),
             ("privacy", "/privacy", "How LangCall collects, uses and protects your personal data."),
             ("terms", "/terms", "The rules for using LangCall."),
             ("refunds", "/refunds", "Refunds and cancellations for LangCall minutes."),
             ("child-safety", "/child-safety", "LangCall's standards against child sexual abuse and exploitation.")]
    for name, path, desc in pages:
        app.add_api_route(path, static_page(name, path, desc), methods=["GET"], include_in_schema=False)
    app.add_api_route("/grievance", grievance_form, methods=["GET"], include_in_schema=False)
    app.add_api_route("/grievance", grievance_submit, methods=["POST"], include_in_schema=False,
                      dependencies=[ratelimit.per_ip("grievance", 5, 3600), ratelimit.per_ip("grievance_day", 20, 86400)])
    app.add_api_route("/grievance/status", status_form, methods=["GET"], include_in_schema=False)
    app.add_api_route("/grievance/status", status_submit, methods=["POST"], include_in_schema=False,
                      dependencies=[ratelimit.per_ip("grievance_lookup", 30, 3600)])
    app.add_api_route("/notice", notice_page, methods=["GET"], include_in_schema=False)
    app.add_api_route("/delete-account", delete_page, methods=["GET"], include_in_schema=False)
    app.add_api_route("/robots.txt", robots, methods=["GET"], include_in_schema=False)
