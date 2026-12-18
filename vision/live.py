"""Live recognition from the laptop camera, reporting to the ShelfSense API.
Usage: python -m vision.live --shelf 1 --expect water_bottle        (shelf ids: see Shelf monitoring page)
Keys: p = send now | q = quit. Add --no-post to just watch the recognition."""
import os, argparse, collections, json, time
import cv2
from .common import Classifier, open_camera, zone_boxes, crops

def smooth(hist, preds, min_conf):
    """Majority vote over the last few frames per zone, so labels don't flicker."""
    zones = []
    for i, (lab, conf) in enumerate(preds):
        if lab != "empty" and conf < min_conf: lab = "unknown"
        hist[i].append((lab, conf))
        vote = collections.Counter(l for l, _ in hist[i]).most_common(1)[0][0]
        confs = [c for l, c in hist[i] if l == vote]
        zones.append({"zone": i, "label": vote, "conf": round(sum(confs) / len(confs), 3)})
    return zones

def draw(frame, boxes, zones, expect):
    for (x, y, s, _), z in zip(boxes, zones):
        lab = z["label"]
        col = (150, 150, 150) if lab == "empty" else (0, 200, 255) if lab == "unknown" else (0, 180, 0) if (not expect or lab == expect) else (0, 0, 230)
        cv2.rectangle(frame, (x, y), (x + s, y + s), col, 2)
        cv2.putText(frame, f'{lab} {z["conf"]:.0%}', (x + 4, y + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1, cv2.LINE_AA)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--shelf", type=int, required=True); ap.add_argument("--expect", default="")
    ap.add_argument("--zones", type=int, default=4); ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--api", default="http://localhost:8000"); ap.add_argument("--every", type=float, default=5)
    ap.add_argument("--min-conf", type=float, default=0.6); ap.add_argument("--no-post", action="store_true")
    a = ap.parse_args()
    import requests
    http = requests.Session()   # the API needs a login (admin / admin123 unless changed)
    try: http.post(f"{a.api}/api/login", json={"username": os.getenv("ADMIN_USER", "admin"), "password": os.getenv("ADMIN_PASSWORD", "admin123")}, timeout=5)
    except Exception: pass
    clf, cap = Classifier(), open_camera(a.camera)
    hist = [collections.deque(maxlen=5) for _ in range(a.zones)]
    last, msg = 0, ""
    while True:
        ok, frame = cap.read()
        if not ok: break
        boxes = zone_boxes(frame, a.zones)
        zones = smooth(hist, clf.predict(crops(frame, boxes)), a.min_conf)
        draw(frame, boxes, zones, a.expect)
        k = cv2.waitKey(1) & 0xFF
        warm = all(len(h) >= 3 for h in hist)
        if not a.no_post and warm and (time.time() - last >= a.every or k == ord("p")):
            last = time.time()
            try:
                jpg = cv2.imencode(".jpg", frame)[1].tobytes()
                r = http.post(f"{a.api}/api/scans/detections", data={"shelf_id": a.shelf, "expected": a.expect, "zones": json.dumps(zones)},
                                  files={"file": ("frame.jpg", jpg, "image/jpeg")}, timeout=5)
                j = r.json(); msg = f"sent: {j['scan']['status']} {j['scan']['occupied']}/{j['scan']['total']}" + (" ALERT" if j.get("alert") or j.get("misplaced") else "") if r.ok else f"API error {r.status_code}"
            except Exception as e:
                msg = "API offline"
        cv2.putText(frame, f"shelf {a.shelf} expect={a.expect or '-'} | {msg}", (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        cv2.imshow("ShelfSense live", frame)
        if k == ord("q"): break
    cap.release(); cv2.destroyAllWindows()

if __name__ == "__main__":
    main()
