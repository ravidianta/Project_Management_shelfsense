"""Simulates a camera feed: posts any new image dropped in a folder to the API.
File name must start with the shelf id, e.g. 11_anything.jpg  ->  shelf 11.
Usage: python scripts/watch_folder.py samples http://localhost:8000 [ai|check]   (logs in as admin/admin123;
set ADMIN_USER / ADMIN_PASSWORD if you changed the password)"""
import os, sys, time
from pathlib import Path
import requests

folder, api = Path(sys.argv[1]), sys.argv[2].rstrip("/")
mode = sys.argv[3] if len(sys.argv) > 3 else "check"
http = requests.Session()
r = http.post(f"{api}/api/login", json={"username": os.getenv("ADMIN_USER", "admin"), "password": os.getenv("ADMIN_PASSWORD", "admin123")})
if not r.ok: sys.exit(f"Login failed: {r.text}")
seen = set()
while True:
    for f in sorted(folder.glob("*.jpg")):
        if f in seen: continue
        seen.add(f)
        r = http.post(f"{api}/api/scans/ai" if mode == "ai" else f"{api}/api/scans", data={"shelf_id": int(f.name.split("_")[0])}, files={"file": f.open("rb")})
        print(f.name, r.status_code, r.json().get("scan", r.text))
    time.sleep(2)
