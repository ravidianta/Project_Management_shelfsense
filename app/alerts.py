import os, json, urllib.request, urllib.error
from sqlalchemy import select
from .db import Alert, Scan, Shelf

CONFIRM_SCANS = int(os.getenv("CONFIRM_SCANS", 1))  # set 2 to require two consecutive bad scans (reduces alert fatigue)
SEVERITY = {"empty": "critical", "low": "high", "misplaced": "medium"}

def telegram_config():
    """Token and chat id: saved in Settings first, else the TELEGRAM_TOKEN / TELEGRAM_CHAT_ID env vars."""
    tok, chat = os.getenv("TELEGRAM_TOKEN", ""), os.getenv("TELEGRAM_CHAT_ID", "")
    try:
        from . import settings
        from .db import SessionLocal
        with SessionLocal() as s:
            tok = (settings.get(s, "telegram_token") or tok).strip()
            chat = str(settings.get(s, "telegram_chat_id") or chat).strip()
    except Exception as e:
        print("telegram settings could not be read:", e)
    return tok, chat

def notify(text):
    """Send a Telegram message. Returns None on success, or the error text."""
    tok, chat = telegram_config()
    if not (tok and chat):
        print("telegram skipped: no token / chat id set (Settings page)")
        return "No token or chat ID set"
    try:
        data = json.dumps({"chat_id": chat, "text": text}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data, {"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        print("telegram sent:", text[:60])
        return None
    except urllib.error.HTTPError as e:
        err = f"HTTP {e.code}: {e.read().decode(errors='ignore')[:200]}"
    except Exception as e:
        err = str(e)
    print("telegram failed:", err)
    return err

def evaluate(s, shelf: Shelf, scan: Scan):
    """Create / resolve alerts after a scan. Returns the new Alert or None."""
    open_alerts = s.scalars(select(Alert).where(Alert.shelf_id == shelf.id, Alert.resolved == False)).all()  # noqa: E712
    if scan.status == "in_stock":
        for a in open_alerts:
            if a.kind != "misplaced": a.resolved = True
        return None
    kind = scan.status
    if any(a.kind == kind for a in open_alerts):      # cooldown: one open alert per shelf+kind
        return None
    recent = s.scalars(select(Scan).where(Scan.shelf_id == shelf.id).order_by(Scan.ts.desc(), Scan.id.desc()).limit(CONFIRM_SCANS)).all()
    if len(recent) < CONFIRM_SCANS or any(r.status != kind for r in recent):
        return None
    for a in open_alerts:                              # low -> empty supersedes the older alert
        if a.kind in ("empty", "low"): a.resolved = True
    msg = {"empty": "Empty shelf detected", "low": "Below minimum shelf quantity"}[kind]
    alert = Alert(shelf_id=shelf.id, scan_id=scan.id, kind=kind, severity=SEVERITY[kind],
                  message=f"{msg} ({scan.occupied}/{scan.total} facings)")
    s.add(alert)
    notify(f"[{alert.severity.upper()}] Aisle {shelf.aisle:02d} {shelf.category} / {shelf.product} ({shelf.code}): {alert.message}")
    return alert
