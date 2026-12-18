"""Collect training photos with the laptop camera.
Usage:  python -m vision.collect banana            (label = folder name; use 'empty' for an empty shelf)
Keys:   SPACE = save all zones | 1-9 = save only that zone | a = auto-save all zones | q = quit
Tip: SPACE/auto assume every zone shows this class. For one item, put it in a zone and press that zone's number."""
import argparse, time
import cv2
from .common import RAW, open_camera, zone_boxes, crops

ap = argparse.ArgumentParser()
ap.add_argument("label"); ap.add_argument("--zones", type=int, default=4); ap.add_argument("--camera", type=int, default=0)
a = ap.parse_args()
out = RAW / a.label; out.mkdir(parents=True, exist_ok=True)
cap = open_camera(a.camera)
count, auto, last = len(list(out.glob("*.jpg"))), False, 0

def save(frame, idxs):
    global count
    cs = crops(frame, zone_boxes(frame, a.zones))
    for i in idxs:
        cv2.imwrite(str(out / f"{int(time.time() * 1000)}_{i}.jpg"), cs[i]); count += 1

while True:
    ok, frame = cap.read()
    if not ok: break
    view = frame.copy()
    for i, (x, y, s, _) in enumerate(zone_boxes(frame, a.zones)):
        cv2.rectangle(view, (x, y), (x + s, y + s), (0, 200, 0), 2)
        cv2.putText(view, str(i + 1), (x + 6, y + 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 200, 0), 2)
    cv2.putText(view, f"{a.label}: {count} saved {'[AUTO]' if auto else ''}  SPACE=all  1-9=zone  a=auto  q=quit",
                (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
    cv2.imshow("collect", view)
    k = cv2.waitKey(1) & 0xFF
    if k == ord("q"): break
    elif k == 32: save(frame, range(a.zones))
    elif k == ord("a"): auto = not auto
    elif ord("1") <= k <= ord("9") and k - ord("1") < a.zones: save(frame, [k - ord("1")])
    if auto and time.time() - last > 0.4: save(frame, range(a.zones)); last = time.time()
cap.release(); cv2.destroyAllWindows()
print(f"{count} images in {out}")
