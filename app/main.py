import csv, io, json, os, uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
import cv2
import numpy as np
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Depends, Request, Response
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from . import analysis, alerts, recognize, detector, planogram, settings
from .db import SessionLocal, Shelf, Scan, Alert, now, migrate
from .seed import seed

BASE = Path(__file__).parent
UPLOADS = Path(os.getenv("UPLOAD_DIR", BASE.parent / "uploads")); UPLOADS.mkdir(parents=True, exist_ok=True)
ROBOT = {"id": "SS-BOT-001", "name": "Shelf Bot 01", "aisle": 4, "task": "Shelf scanning", "battery": 78,
         "network": "Connected", "status": "scanning"}  # simulated robot state

@asynccontextmanager
async def lifespan(app):
    migrate()
    with SessionLocal() as s:
        seed(s)
    yield

app = FastAPI(title="ShelfSense API", lifespan=lifespan)

def get_db():
    with SessionLocal() as s:
        yield s

def iso(dt): return dt.isoformat() + "Z"

def latest_scan(s, shelf_id):
    return s.scalars(select(Scan).where(Scan.shelf_id == shelf_id).order_by(Scan.ts.desc(), Scan.id.desc())).first()

def scan_out(sc):
    return {"id": sc.id, "ts": iso(sc.ts), "occupied": sc.occupied, "total": sc.total, "status": sc.status,
            "confidence": sc.confidence, "has_image": bool(sc.image_path)}

def shelf_out(s, sh):
    sc = latest_scan(s, sh.id)
    return {"id": sh.id, "aisle": sh.aisle, "category": sh.category, "code": sh.code, "product": sh.product,
            "total": sc.total if sc else sh.total_facings, "occupied": sc.occupied if sc else None, "status": sc.status if sc else "unknown",
            "confidence": sc.confidence if sc else None, "last_scan": iso(sc.ts) if sc else None,
            "scan_id": sc.id if sc else None, "rows": sh.rows or 1, "sections": sh.sections or 1,
            "planogram": json.loads(sh.planogram or "[]"), "facings_per_slot": sh.facings_per_slot or 0, "facings": sh.total_facings}

def alert_out(s, a):
    sh = s.get(Shelf, a.shelf_id)
    return {"id": a.id, "scan_id": a.scan_id, "kind": a.kind, "severity": a.severity, "message": a.message, "ts": iso(a.ts),
            "resolved": a.resolved, "aisle": sh.aisle, "category": sh.category, "product": sh.product, "shelf_code": sh.code}

# ---------- Auth: one admin account (admin / admin123 by default, change it in Settings) ----------
PUBLIC = {"/login.html", "/style.css", "/app.js", "/api/login", "/api/logout", "/favicon.ico"}

@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC or path.startswith("/docs") or path == "/openapi.json":
        return await call_next(request)
    token = request.cookies.get("session") or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
    with SessionLocal() as s:
        ok = bool(token) and settings.check_token(s, token)
    if ok: return await call_next(request)
    if path.startswith("/api/"): return JSONResponse({"detail": "Not signed in"}, status_code=401)
    return RedirectResponse("/login.html")

@app.post("/api/login")
def login(body: dict, response: Response, s=Depends(get_db)):
    user = str(body.get("username") or body.get("email") or "")
    if not settings.check_password(s, user, str(body.get("password", ""))):
        raise HTTPException(401, "Wrong username or password")
    token = settings.make_token(s, hours=24 * 30 if body.get("remember") else settings.SESSION_HOURS)
    response.set_cookie("session", token, httponly=True, samesite="lax", max_age=3600 * 24 * 30 if body.get("remember") else None)
    return {"token": token, "name": "Admin", "store": "Central Store"}

@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("session")
    return {"ok": True}

@app.get("/api/me")
def me():
    return {"name": "Admin", "username": settings.ADMIN_USER, "store": "Central Store"}

# ---------- Dashboard ----------
@app.get("/api/dashboard")
def dashboard(s=Depends(get_db)):
    shelves = [shelf_out(s, sh) for sh in s.scalars(select(Shelf))]
    n = len(shelves) or 1
    empty = sum(x["status"] == "empty" for x in shelves); low = sum(x["status"] == "low" for x in shelves)
    today = now().replace(hour=0, minute=0, second=0, microsecond=0)
    all_aisles = {x["aisle"] for x in shelves}
    done = {s.get(Shelf, sc.shelf_id).aisle for sc in s.scalars(select(Scan).where(Scan.ts >= today))}
    recent = s.scalars(select(Alert).order_by(Alert.ts.desc()).limit(5)).all()
    last = s.scalars(select(Scan).order_by(Scan.ts.desc())).first()
    return {"last_scan": iso(last.ts) if last else None, "products_monitored": sum(x["total"] for x in shelves), "aisles": len(all_aisles),
            "in_stock_pct": round(100 * sum(x["status"] == "in_stock" for x in shelves) / n),
            "needs_attention": empty + low, "empty": empty, "low": low, "robot": ROBOT,
            "recent_alerts": [alert_out(s, a) for a in recent],
            "scan_progress": {"pct": round(100 * len(done) / max(len(all_aisles), 1)), "aisles_done": len(done), "aisles_total": len(all_aisles)}}

# ---------- Robot ----------
@app.get("/api/robot")
def robot(s=Depends(get_db)):
    aisles = sorted({sh.aisle for sh in s.scalars(select(Shelf))})
    return {**ROBOT, "aisles": aisles}

@app.post("/api/robot/{action}")
def robot_action(action: str):
    if action == "pause": ROBOT.update(status="paused", task="Paused")
    elif action == "resume": ROBOT.update(status="scanning", task="Shelf scanning")
    elif action == "dock": ROBOT.update(status="docked", task="Returning to dock", aisle=0)
    else: raise HTTPException(404, "Unknown action")
    return ROBOT

# ---------- Shelves & scans ----------
@app.get("/api/shelves")
def shelves(status: str | None = None, q: str | None = None, s=Depends(get_db)):
    out = [shelf_out(s, sh) for sh in s.scalars(select(Shelf).order_by(Shelf.aisle))]
    if status: out = [x for x in out if x["status"] == status]
    if q: out = [x for x in out if q.lower() in (x["product"] + x["category"]).lower()]
    return out

@app.get("/api/shelves/{shelf_id}")
def shelf_detail(shelf_id: int, s=Depends(get_db)):
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    hist = s.scalars(select(Scan).where(Scan.shelf_id == shelf_id).order_by(Scan.ts.desc(), Scan.id.desc()).limit(10)).all()
    return {**shelf_out(s, sh), "zones": json.loads(hist[0].zones) if hist else [], "history": [scan_out(h) for h in hist]}

def _apply_shelf(sh, body):
    for k in ("aisle", "rows", "sections", "facings_per_slot"):
        if k in body: setattr(sh, k, max(0 if k == "facings_per_slot" else 1, int(body[k])))
    if "facings" in body: sh.total_facings = max(1, int(body["facings"]))
    for k in ("category", "code", "product"):
        if k in body and str(body[k]).strip(): setattr(sh, k, str(body[k]).strip()[:100])
    if "planogram" in body:
        plan = body["planogram"]
        if not (isinstance(plan, list) and all(isinstance(r, list) for r in plan)): raise HTTPException(400, "planogram must be a list of rows")
        sh.planogram = json.dumps([[str(x or "") for x in r][:sh.sections] for r in plan][:sh.rows])

@app.post("/api/shelves")
def add_shelf(body: dict, s=Depends(get_db)):
    sh = Shelf(aisle=1, category="New", code="X1", product="New shelf", total_facings=12, rows=1, sections=1, planogram="[]")
    _apply_shelf(sh, body); s.add(sh); s.commit()
    return shelf_out(s, sh)

@app.put("/api/shelves/{shelf_id}")
def edit_shelf(shelf_id: int, body: dict, s=Depends(get_db)):
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    _apply_shelf(sh, body); s.commit()
    return shelf_out(s, sh)

@app.delete("/api/shelves/{shelf_id}")
def delete_shelf(shelf_id: int, s=Depends(get_db)):
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    for a in s.scalars(select(Alert).where(Alert.shelf_id == shelf_id)): s.delete(a)
    s.flush()
    for sc in s.scalars(select(Scan).where(Scan.shelf_id == shelf_id)): s.delete(sc)
    s.flush(); s.delete(sh); s.commit()
    return {"ok": True}

@app.post("/api/scans")
async def create_scan(shelf_id: int = Form(...), file: UploadFile = File(...), facings: int = Form(0), rows: int = Form(0),
                      s=Depends(get_db)):
    """Stock check (classic CV): rows x facings grid, each cell occupied or not. 0 = use the shelf's settings."""
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    data = await file.read()
    try:
        res = analysis.analyse(data, facings or sh.total_facings, rows or sh.rows or 1)
    except ValueError as e:
        raise HTTPException(400, str(e))
    prev = latest_scan(s, shelf_id)
    path = UPLOADS / f"{uuid.uuid4().hex}.jpg"; path.write_bytes(data)
    sc = Scan(shelf_id=shelf_id, occupied=res["occupied"], total=res["total"], status=res["status"],
              confidence=res["confidence"], image_path=str(path), zones=json.dumps(res["zones"]))
    s.add(sc); s.flush()
    alert = alerts.evaluate(s, sh, sc)
    s.commit()
    return {"scan": scan_out(sc), "zones": res["zones"], "change": (sc.occupied - prev.occupied) if prev else 0,
            "alert": alert_out(s, alert) if alert else None}

def _store(s, sh, zs, occ, total, wrong, image=None, check_misplaced=True, dedupe=False):
    """Save a scan from per-zone results, then raise/resolve stock and misplaced alerts."""
    ratio = occ / max(total, 1)
    status = "empty" if ratio < analysis.EMPTY_BELOW else "low" if ratio < analysis.LOW_BELOW else "in_stock"
    prev = latest_scan(s, sh.id)
    if dedupe and prev and (now() - prev.ts).total_seconds() < 60 and [z.get("label") for z in json.loads(prev.zones)] == [z["label"] for z in zs]:
        return {"scan": scan_out(prev), "zones": zs, "change": 0, "alert": None, "misplaced": None, "unchanged": True}
    path = None
    if image: path = UPLOADS / f"{uuid.uuid4().hex}.jpg"; path.write_bytes(image)
    confs = [z.get("conf", 0) for z in zs if z["label"] != "empty"]
    sc = Scan(shelf_id=sh.id, occupied=occ, total=total, status=status, confidence=round(sum(confs) / len(confs), 3) if confs else 0.5,
              image_path=str(path) if path else None, zones=json.dumps(zs))
    s.add(sc); s.flush()
    alert = alerts.evaluate(s, sh, sc)
    open_mis = s.scalars(select(Alert).where(Alert.shelf_id == sh.id, Alert.kind == "misplaced", Alert.resolved == False)).first()  # noqa: E712
    mis = None
    if wrong and not open_mis:
        where = sorted({f"row {z['row'] + 1} slot {z['col'] + 1}" for z in zs if z.get("wrong")})
        mis = Alert(shelf_id=sh.id, scan_id=sc.id, kind="misplaced", severity="medium",
                    message=(f"Misplaced item(s) on {sh.product}: {', '.join(wrong)}" + (f" ({', '.join(where[:4])})" if where else ""))[:200])
        s.add(mis); alerts.notify(f"[MEDIUM] Aisle {sh.aisle:02d} {sh.product}: {mis.message}")
    elif check_misplaced and not wrong and open_mis:
        open_mis.resolved = True
    s.commit()
    return {"scan": scan_out(sc), "zones": zs, "change": (occ - prev.occupied) if prev else 0,
            "alert": alert_out(s, alert) if alert else None, "misplaced": alert_out(s, mis) if mis else None}

def _record(s, sh, zs, exp, data=None, dedupe=False):
    """Per-zone labels [{zone, label, conf}] (one item per zone) -> scan + alerts."""
    wrong = sorted({z["label"] for z in zs if exp and z["label"] not in ("empty", "unknown", exp)})
    for z in zs:
        z["occupied"] = (z["label"] == exp) if exp else z["label"] != "empty"
        z["state"] = "ok" if z["occupied"] else "empty" if z["label"] in ("empty", "unknown") else "misplaced"
        z["row"], z["col"], z["count"], z["capacity"] = 0, z.get("zone", 0), int(z["occupied"]), 1
        z["wrong"] = [z["label"]] if z["state"] == "misplaced" else []
    return _store(s, sh, zs, sum(z["occupied"] for z in zs), len(zs), wrong, data, check_misplaced=bool(exp), dedupe=dedupe)

@app.post("/api/scans/detections")
async def detections(shelf_id: int = Form(...), zones: str = Form(...), expected: str = Form(""),
                     file: UploadFile | None = File(None), s=Depends(get_db)):
    """Per-zone labels from the live camera script: [{zone, label, conf}]. Label 'empty' = nothing there."""
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    try:
        zs = json.loads(zones); assert isinstance(zs, list) and zs and all("label" in z for z in zs)
    except Exception:
        raise HTTPException(400, "zones must be a JSON list of {zone, label, conf}")
    data = await file.read() if file is not None else None
    return _record(s, sh, zs, expected.strip() or None, data, dedupe=True)

@app.post("/api/scans/recognize")
async def recognize_scan(shelf_id: int = Form(...), file: UploadFile = File(...), expected: str = Form(""),
                         zones: int = Form(4), s=Depends(get_db)):
    """Photo -> items found (reference matching + colour rules) -> per-zone labels -> status and alerts."""
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    try:
        res = recognize.recognize(await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e))
    n, W, zs = max(1, min(zones, 24)), res["width"], []
    for i in range(n):
        here = [d for d in res["detections"] if i * W / n <= d["box"][0] + d["box"][2] / 2 < (i + 1) * W / n]
        best = max(here, key=lambda d: d["score"]) if here else None
        zs.append({"zone": i, "label": best["label"] if best else "empty", "conf": best["score"] if best else 0})
    out = _record(s, sh, zs, expected.strip() or None, res["image"])
    return {**out, "detections": res["detections"]}

def _inside(a, b):
    """Fraction of box a that lies inside box b."""
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    iw, ih = min(ax + aw, bx + bw) - max(ax, bx), min(ay + ah, by + bh) - max(ay, by)
    return max(0, iw) * max(0, ih) / max(aw * ah, 1)

def _merge_refs(ai, refs):
    """Reference-photo matches (refs/<item>/) are very precise. They win over the AI: an AI box that overlaps a
    reference match is dropped (also small boxes inside it, e.g. a printed apple on a chips bag)."""
    if ai:   # a reference match far bigger than a normal product is a bad homography: ignore it
        import statistics
        med = statistics.median(d["box"][2] * d["box"][3] for d in ai)
        refs = [r for r in refs if r["box"][2] * r["box"][3] <= 4 * med]
    keep = [d for d in ai if not any(recognize._iou(d["box"], r["box"]) > 0.3 or _inside(d["box"], r["box"]) > 0.6 for r in refs)]
    return keep + refs

@app.post("/api/scans/ai")
async def ai_scan(shelf_id: int = Form(...), file: UploadFile = File(...), rows: int = Form(0), sections: int = Form(0),
                  s=Depends(get_db)):
    """Full-shelf AI scan: YOLOE finds every product, then items are placed on the shelf's rows x slots planogram."""
    sh = s.get(Shelf, shelf_id)
    if not sh: raise HTTPException(404, "Shelf not found")
    img = cv2.imdecode(np.frombuffer(await file.read(), np.uint8), cv2.IMREAD_COLOR)
    if img is None: raise HTTPException(400, "File is not a valid image")
    img = recognize._resize(img, 1280)
    cat, note = settings.catalog(s), None
    try:
        dets = detector.detect(img, cat, settings.OTHER_PROMPTS, settings.get(s, "conf"), settings.get(s, "imgsz"))
        method = "ai"
    except Exception as e:   # model missing / failed: fall back to colour rules + reference photos
        dets, method, note = recognize._colour_items(img, []), "fallback", f"AI model unavailable, used colour rules instead ({e})"
    dets = _merge_refs(recognize.relabel(img, dets), recognize.reference_detections(img))
    H, W = img.shape[:2]
    known = {c["key"] for c in cat} | set(recognize.known_items())
    zs, info = planogram.build(dets, W, H, rows or sh.rows or 1, sections or sh.sections or 1,
                               json.loads(sh.planogram or "[]"), sh.facings_per_slot or 0, known)
    has_plan = any(x for r in json.loads(sh.planogram or "[]") for x in r)
    out = _store(s, sh, zs, info["occupied"], info["total"], info["wrong"], recognize.draw(img, dets, info["wrong"]), check_misplaced=has_plan)
    found = {}
    for d in dets: found[d["label"]] = found.get(d["label"], 0) + 1
    return {**out, "detections": dets, "found": found, "bands": info["bands"], "method": method, "note": note}

@app.get("/api/items")
def items(s=Depends(get_db)):
    return {"items": sorted({c["key"] for c in settings.catalog(s)} | set(recognize.known_items())),
            "catalog": settings.catalog(s)}

# ---------- Settings ----------
@app.get("/api/settings")
def get_settings(s=Depends(get_db)):
    return {"catalog": settings.catalog(s), "conf": settings.get(s, "conf"), "imgsz": settings.get(s, "imgsz"),
            "username": settings.ADMIN_USER, "model": detector.status(), "references": sorted(recognize.load_refs()),
            "thresholds": {"empty_below": analysis.EMPTY_BELOW, "low_below": analysis.LOW_BELOW},
            "telegram": _telegram_out()}

def _telegram_out():
    tok, chat = alerts.telegram_config()
    return {"chat_id": chat, "token_set": bool(tok), "token_hint": (tok[:6] + "..." + tok[-4:]) if len(tok) > 12 else ""}

@app.put("/api/settings")
def put_settings(body: dict, s=Depends(get_db)):
    if "catalog" in body:
        cat, seen = [], set()
        for c in body["catalog"]:
            key = "_".join(str(c.get("key", "")).strip().lower().split())
            if not key or key in seen or key in ("empty", "unknown"): continue
            seen.add(key); cat.append({"key": key, "prompt": str(c.get("prompt") or key.replace("_", " ")).strip(), "icon": str(c.get("icon") or "📦")[:4]})
        if not cat: raise HTTPException(400, "The catalogue needs at least one item")
        settings.put(s, "catalog", cat)
    if "conf" in body: settings.put(s, "conf", min(0.9, max(0.02, float(body["conf"]))))
    if "imgsz" in body: settings.put(s, "imgsz", int(body["imgsz"]) // 32 * 32 or 640)
    if body.get("telegram_token") is not None and str(body["telegram_token"]).strip():
        settings.put(s, "telegram_token", str(body["telegram_token"]).strip().strip("<>").strip())
    if body.get("telegram_chat_id") is not None:
        settings.put(s, "telegram_chat_id", str(body["telegram_chat_id"]).strip())
    s.commit()
    return get_settings(s)

@app.post("/api/settings/telegram-test")
def telegram_test():
    err = alerts.notify("ShelfSense test message: Telegram alerts are working.")
    if err: raise HTTPException(400, "Telegram said: " + err)
    return {"ok": True}

@app.post("/api/settings/password")
def change_password(body: dict, s=Depends(get_db)):
    if not settings.check_password(s, settings.ADMIN_USER, str(body.get("current", ""))):
        raise HTTPException(400, "Current password is wrong")
    if len(str(body.get("new", ""))) < 6: raise HTTPException(400, "New password needs at least 6 characters")
    settings.set_password(s, str(body["new"])); s.commit()
    return {"ok": True}

@app.get("/api/scans/{scan_id}/image")
def scan_image(scan_id: int, s=Depends(get_db)):
    sc = s.get(Scan, scan_id)
    if not sc or not sc.image_path: raise HTTPException(404, "No image for this scan")
    return FileResponse(sc.image_path, media_type="image/jpeg")

# ---------- Alerts ----------
@app.get("/api/alerts")
def list_alerts(state: str = "all", s=Depends(get_db)):
    q = select(Alert).order_by(Alert.ts.desc())
    if state == "unresolved": q = q.where(Alert.resolved == False)  # noqa: E712
    if state == "resolved": q = q.where(Alert.resolved == True)     # noqa: E712
    rows = [alert_out(s, a) for a in s.scalars(q)]
    open_ = [a for a in rows if not a["resolved"]]
    counts = {"critical": sum(a["severity"] == "critical" for a in open_), "high": sum(a["severity"] == "high" for a in open_),
              "other": sum(a["severity"] == "medium" for a in open_)}
    return {"counts": counts, "alerts": rows}

@app.post("/api/alerts/{alert_id}/resolve")
def resolve(alert_id: int, s=Depends(get_db)):
    a = s.get(Alert, alert_id)
    if not a: raise HTTPException(404, "Alert not found")
    a.resolved = True; s.commit()
    return alert_out(s, a)

# ---------- Reports ----------
@app.get("/api/reports")
def reports(s=Depends(get_db)):
    since = now() - timedelta(days=7)
    scans = s.scalars(select(Scan).where(Scan.ts >= since).order_by(Scan.ts)).all()
    by_day = {}
    for sc in scans: by_day.setdefault(sc.ts.date().isoformat(), []).append(sc.occupied / sc.total)
    trend = [{"date": d, "availability": round(100 * sum(v) / len(v), 1)} for d, v in sorted(by_day.items())]
    al = s.scalars(select(Alert).where(Alert.ts >= since)).all()
    avg = round(100 * sum(sc.occupied / sc.total for sc in scans) / max(len(scans), 1), 1)
    recent = s.scalars(select(Scan).order_by(Scan.ts.desc(), Scan.id.desc()).limit(8)).all()
    return {"trend": trend,
            "summary": {"total_scans": len(scans), "aisles_covered": len({s.get(Shelf, x.shelf_id).aisle for x in scans}),
                        "issues_detected": len(al), "issues_resolved": sum(a.resolved for a in al), "avg_availability": avg},
            "recent_scans": [{**scan_out(x), "aisle": s.get(Shelf, x.shelf_id).aisle, "product": s.get(Shelf, x.shelf_id).product} for x in recent]}

@app.get("/api/reports/export")
def export(s=Depends(get_db)):
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow(["scan_id", "time_utc", "aisle", "shelf", "product", "occupied", "total", "status", "confidence"])
    for sc in s.scalars(select(Scan).order_by(Scan.ts.desc())):
        sh = s.get(Shelf, sc.shelf_id)
        w.writerow([sc.id, iso(sc.ts), sh.aisle, sh.code, sh.product, sc.occupied, sc.total, sc.status, sc.confidence])
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=shelfsense_report.csv"})

# HTML pages
app.mount("/", StaticFiles(directory=BASE / "static", html=True), name="static")
