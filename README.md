# ShelfSense (MVP)

FastAPI + OpenCV + SQLAlchemy (SQLite by default, PostgreSQL via `DATABASE_URL`) + an open-vocabulary AI model (YOLOE, ultralytics). Plain HTML pages are served from `app/static/`.

## Run (Windows PowerShell)
Always run from the folder that contains `requirements.txt`, `app`, `models` and `refs`:

    pip install -r requirements.txt
    python -m uvicorn app.main:app --reload        # http://localhost:8000  (API docs: /docs)

Login: **admin / admin123** (only account; change the password in Settings). If you have an old `shelfsense.db`, it is upgraded automatically and the new "Mixed grocery bay" shelf (id 11) is added. Delete `shelfsense.db` for clean demo data.

## AI shelf scan (new, recommended)
- Model: `models/yoloe-11s-seg.pt` (YOLOE, open-vocabulary). It finds products from a text description, no training and no labelling. CPU is fine (~1 s per photo; the first scan after start takes longer while the model loads).
- Item catalogue (Settings): banana, apple, orange, pringles, water_bottle, soda_can, cereal_box, milk_carton, coffee_bag, chips_bag. Add your own with a short English description. Text embeddings for these are cached in `models/text_pe.pt`; a NEW description downloads the text encoder once (~570 MB, `mobileclip_blt.ts`).
- Products that are not in the catalogue are reported as `unknown` (counted as stock, never as misplaced).
- Full standing shelf: each shelf has rows (boards, top to bottom) x slots (left to right) and a planogram that says which item belongs in each slot (Settings -> Shelves and planograms). The seeded "Mixed grocery bay" is 6 rows x 4 slots with all 10 items (planogram below).
- How it works: detect every product -> group into rows by vertical position (falls back to equal bands) -> split each row into equal slots -> per slot count facings and compare with the planogram -> ok / low / empty / misplaced -> shelf status + alerts. Capacity per slot is estimated from item width (or set "Facings per slot").
- Reference photos in `refs/<item>/` fix wrong names: every AI box is compared with them (SIFT) and renamed when it clearly matches; small stray boxes inside a renamed box are dropped. Tuning: `RELABEL_MIN` (10 good matches).
- Misplaced = a slot mostly filled by another catalogue item, or a wrong item seen at least twice in the slot (single stray boxes are ignored).
- If the AI model can't load, the scan falls back to the colour rules and says so.
- API: `POST /api/scans/ai` (form: shelf_id, file, optional rows, sections). Settings: `GET/PUT /api/settings`. Shelves: `POST /api/shelves`, `PUT/DELETE /api/shelves/{id}`.
- Limits: the model guesses type from text, so look-alikes (milk carton vs cereal box, coffee bag vs chips bag) get mixed up; slots are split evenly across the photo width, so frame the shelf edge-to-edge and straight on.

## Test images
See `test_images/README.md`: sample item photos, 6-row demo shelves and their results, with sources and licences.

## UI
Pages follow the Figma: `login`, `index` (dashboard), `robot`, `shelves`, `alerts`, `reports`, plus `settings` and `help`. Shared styling is `app/static/style.css`; the sidebar, scan pop-up and shelf drawing are in `app/static/app.js`.
- Dashboard: metrics, alerts, robot, and the mixed shelf drawn as a full standing shelf.
- "+ Start new scan": AI shelf scan, Stock check (rows x facings) or Recognise items.
- Shelf monitoring: shelf drawing (boards, slots, item icons, empty/low/misplaced colours), items found, slots needing attention, scanned photo with boxes.
- Robot monitoring: the laptop camera replaces the robot camera (Start camera, Capture and analyse, or Auto-scan) in any of the three modes.
- Settings: model confidence, item catalogue, shelves + planograms (add/edit/delete), change password. Help centre: how-to.
- Every page and API call needs the login (session cookie).

## Camera
Shelf monitoring page -> Live camera: Start camera, then Capture and analyse, or tick Auto-scan (5/10/30/60 s). It scans the shelf chosen in the dropdown (remembered per browser).
Browsers only allow camera access on `http://localhost` or `https`. For a phone, serve over https (e.g. a tunnel such as ngrok or cloudflared) and use Switch front/back for the rear camera.
Aim for a fixed, straight-on view of the shelf; zones are a fixed vertical grid, so tilt and distance affect accuracy.

## Recognise items in a photo (no training)  <- simplest route
Shelf monitoring page -> "Recognise items in a photo": pick a shelf, type the expected item (e.g. pringles), choose zones (default 4), upload a photo.
- Packaged items (Pringles, water bottles...): put 2-3 reference photos per item in `refs/<item_name>/` (see `refs/README.txt`). The system finds every copy in the photo by matching logo/label details (SIFT), no training.
- Banana and apple: colour + shape rules in `app/recognize.py` (`COLOR_ITEMS`). Rough; red/yellow packaging or fruit-coloured backgrounds can confuse them.
- Each zone (vertical slice of the photo) gets the most confident item in it. Stock = zones with the expected item; other known items = misplaced alert; empty zones count as empty.
- The annotated photo (boxes + names) is shown under the form. API: `POST /api/scans/recognize` (form: shelf_id, file, expected, zones).
Tuning: `MIN_INLIERS` (default 12; lower = more sensitive, more false hits), `MATCH_RATIO` (0.75).
Limits: items need a printed label/logo facing the camera, in sharp focus and reasonably large in the photo; a plain clear bottle will not match; strong glare, blur or items very small in frame fail; one label per zone.

## Item recognition with the laptop camera (optional, needs training) (train on your own photos)
The camera view is split into square zones (default 4) in a band across the middle of the frame. A small classifier trained on your photos labels each zone (banana, apple, water_bottle, pringles, empty...). Results feed shelf status, low/empty alerts and misplaced-item alerts.

One-time setup (Windows): `pip uninstall -y opencv-python-headless`, then `pip install -r requirements.txt` and `pip install -r requirements-vision.txt`.
Shelf ids on a fresh DB: 1 Sparkling water, 2 Potato chips, ..., 9 Bananas, 10 Apples, 11 Mixed grocery bay.

1. Collect photos (aim for 100+ crops per class, vary position, angle, lighting, background):
   `python -m vision.collect empty` then `banana`, `apple`, `water_bottle`, `pringles`
   (SPACE = all zones, 1-4 = one zone, a = auto-save, q = quit). Always collect `empty` (the bare shelf/table).
2. Train: `python -m vision.train` (first run downloads small pretrained weights; CPU is fine). Saves `models/shelf_cls.pt`.
3. Run the server (`python -m uvicorn app.main:app`), then in a second terminal:
   `python -m vision.live --shelf 9 --expect banana`  (green = expected item, red = wrong item, orange = unsure). `p` sends now.
Add a new item: collect it, retrain. Use `--zones 3`/`6` or `--camera 1` as needed (use the same zone count for collect and live).
Rules: stock = zones showing the expected item; any other known item raises a "misplaced" alert; low/empty use the usual thresholds.

## Layout
- `app/detector.py`  YOLOE open-vocabulary detector (AI shelf scan)
- `app/planogram.py` detections -> rows x slots -> ok/low/empty/misplaced per slot
- `app/settings.py`  item catalogue, confidence, admin login
- `app/analysis.py`  Stock check: rows x facings grid, edge density + saturation, then Full/Low/Empty by occupied ratio
- `app/alerts.py`    alert rules: severity, one open alert per shelf+kind (cooldown), auto-resolve on restock, optional Telegram
- `app/main.py`      REST API and static pages; `app/db.py` models; `app/seed.py` demo data

## API (maps to the Figma screens)
| Screen | Endpoint |
|---|---|
| Login | `POST /api/login` |
| Dashboard | `GET /api/dashboard` |
| Robot monitoring | `GET /api/robot`, `POST /api/robot/{pause,resume,dock}` |
| Shelf monitoring | `GET /api/shelves?status=&q=`, `GET /api/shelves/{id}`, `POST /api/scans` (form: shelf_id, file), `GET /api/scans/{id}/image` |
| Alerts | `GET /api/alerts?state=all|unresolved|resolved`, `POST /api/alerts/{id}/resolve` |
| Reports | `GET /api/reports`, `GET /api/reports/export` (CSV) |

## Tuning (env vars)
`EMPTY_BELOW` (0.2), `LOW_BELOW` (0.7), `EDGE_T` (0.03), `SAT_T` (45), `CONFIRM_SCANS` (1; use 2 to require two consecutive bad scans),
Telegram: paste the bot token and chat ID in Settings → Telegram alerts (or set `TELEGRAM_TOKEN` + `TELEGRAM_CHAT_ID`), `DATABASE_URL`, `UPLOAD_DIR`.
Thresholds are tuned for the synthetic images; retune on real shelf photos and report a confusion matrix.

## Known gaps
- One admin account with signed session cookies (no user management). Robot is simulated state, not hardware.
- Fixed vertical grid per facing; real shelves need per-camera zone calibration.

## Helper scripts
Simulated camera feed: `python scripts/watch_folder.py samples http://localhost:8000 ai` (file name = `<shelf_id>_*.jpg`; logs in as admin). Synthetic photos: `python scripts/make_samples.py`.
#   P r o j e c t _ M a n a g e m e n t _ s h e l f s e n s e  
 