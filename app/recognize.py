"""Recognise products in a still photo WITHOUT training.
1) Packaged items (pringles, water_bottle, ...): SIFT feature matching against reference photos in refs/<item>/ (finds several copies).
2) Banana / apple: simple HSV colour + shape rules (rough). Tune COLOR_ITEMS below."""
import os
from pathlib import Path
import cv2
import numpy as np

REFS = Path(__file__).parent.parent / "refs"
MIN_INLIERS = int(os.getenv("MIN_INLIERS", 12))   # matched points needed to accept an item (lower = more sensitive)
RATIO = float(os.getenv("MATCH_RATIO", 0.75))     # Lowe ratio test
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
COLOR_ITEMS = {  # HSV ranges (OpenCV: H 0-180), min_area as fraction of image, aspect = long/short side of the blob
    "banana": {"ranges": [((20, 90, 110), (36, 255, 255))], "min_area": 0.01, "aspect": (1.5, 6.0), "solidity": 0.75},
    "apple": {"ranges": [((0, 120, 70), (8, 255, 255)), ((172, 120, 70), (180, 255, 255))], "min_area": 0.008, "aspect": (1.0, 1.4), "solidity": 0.85},
}
_sift, _bf = cv2.SIFT_create(nfeatures=2000), cv2.BFMatcher()
_cache = {"sig": None, "refs": {}}

def _resize(img, max_side):
    h, w = img.shape[:2]; s = max_side / max(h, w)
    return cv2.resize(img, (int(w * s), int(h * s))) if s < 1 else img

def load_refs():
    files = sorted(p for d in REFS.glob("*") if d.is_dir() for p in d.iterdir() if p.suffix.lower() in IMG_EXT) if REFS.exists() else []
    sig = tuple((str(p), p.stat().st_mtime) for p in files)
    if sig == _cache["sig"]: return _cache["refs"]
    refs = {}
    for p in files:
        img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
        if img is None: continue
        img = _resize(img, 500)
        kp, des = _sift.detectAndCompute(img, None)
        if des is None or len(kp) < MIN_INLIERS:
            print(f"[recognize] {p} has too few features: use a sharper, closer photo of the label"); continue
        refs.setdefault(p.parent.name, []).append((np.float32([k.pt for k in kp]), des, img.shape[:2]))
    _cache.update(sig=sig, refs=refs)
    return refs

def known_items():
    return sorted(set(load_refs()) | set(COLOR_ITEMS))

def _instances(ref, pts, des, shape):
    """Find every copy of one reference in the scene: match, fit homography, remove, repeat."""
    kp_r, des_r, (rh, rw) = ref
    H_, W_ = shape; alive = np.ones(len(pts), bool); out = []
    corners = np.float32([[0, 0], [rw, 0], [rw, rh], [0, rh]]).reshape(-1, 1, 2)
    for _ in range(10):
        idx = np.flatnonzero(alive)
        if len(idx) < MIN_INLIERS: break
        knn = _bf.knnMatch(des[idx], des_r, k=2)           # scene -> reference, so identical copies don't fail the ratio test
        good = [m[0] for m in knn if len(m) == 2 and m[0].distance < RATIO * m[1].distance]
        if len(good) < MIN_INLIERS: break
        dst = pts[idx[[m.queryIdx for m in good]]].reshape(-1, 1, 2)
        src = kp_r[[m.trainIdx for m in good]].reshape(-1, 1, 2)
        Hm, inl = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        if Hm is None or inl.sum() < MIN_INLIERS: break
        inl = inl.ravel() == 1
        quad = cv2.perspectiveTransform(corners, Hm).reshape(-1, 2).astype(np.float32)
        area = cv2.contourArea(quad)
        ok = cv2.isContourConvex(quad.reshape(-1, 1, 2)) and 0.002 * W_ * H_ < area < 0.9 * W_ * H_
        poly = quad if ok else cv2.boxPoints(cv2.minAreaRect(dst.reshape(-1, 2)[inl])).astype(np.float32)
        alive[idx[[m.queryIdx for m in good]][inl]] = False
        for j in idx:
            if cv2.pointPolygonTest(poly.reshape(-1, 1, 2), (float(pts[j][0]), float(pts[j][1])), False) >= 0: alive[j] = False
        if ok:
            x, y, w, h = cv2.boundingRect(poly.astype(np.int32)); out.append({"box": [x, y, w, h], "inliers": int(inl.sum())})
    return out

def _iou(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    iw, ih = min(ax + aw, bx + bw) - max(ax, bx), min(ay + ah, by + bh) - max(ay, by)
    inter = max(0, iw) * max(0, ih)
    return inter / (aw * ah + bw * bh - inter + 1e-9)

def _nms(dets, thr=0.4):
    keep = []
    for d in sorted(dets, key=lambda d: -d["score"]):
        if all(_iou(d["box"], k["box"]) < thr for k in keep): keep.append(d)
    return keep

def _colour_items(img, existing):
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(cv2.GaussianBlur(img, (7, 7), 0), cv2.COLOR_BGR2HSV)
    free = np.full((h, w), 255, np.uint8)
    for d in existing:
        x, y, bw, bh = d["box"]; free[max(0, y):max(0, y + bh), max(0, x):max(0, x + bw)] = 0
    out = []
    for name, rule in COLOR_ITEMS.items():
        m = np.zeros((h, w), np.uint8)
        for lo, hi in rule["ranges"]: m |= cv2.inRange(hsv, np.array(lo), np.array(hi))
        m = cv2.bitwise_and(m, free)
        m = cv2.morphologyEx(cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8)), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        for c in cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
            area = cv2.contourArea(c)
            if area < rule["min_area"] * w * h: continue
            _, (rw, rh), _ = cv2.minAreaRect(c)
            aspect = max(rw, rh) / max(1.0, min(rw, rh)); solidity = area / max(1.0, cv2.contourArea(cv2.convexHull(c)))
            if rule["aspect"][0] <= aspect <= rule["aspect"][1] and solidity >= rule["solidity"]:
                out.append({"label": name, "box": list(cv2.boundingRect(c)), "score": 0.5, "method": "colour"})
    return out

def recognize(img_bytes):
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None: raise ValueError("File is not a valid image")
    img = _resize(img, 960)
    dets = reference_detections(img)
    dets += _colour_items(img, dets)
    return {"width": img.shape[1], "height": img.shape[0], "detections": dets, "image": draw(img, dets)}

def reference_detections(img):
    """SIFT matches of the reference photos in refs/<item>/ (empty list if there are no reference photos)."""
    refs = load_refs()
    if not refs: return []
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    kp, des = _sift.detectAndCompute(gray, None)
    dets = []
    if des is not None and len(kp) >= 2:
        pts = np.float32([k.pt for k in kp])
        for item, rs in refs.items():
            for ref in rs:
                dets += [{"label": item, "box": i["box"], "score": round(min(1.0, i["inliers"] / 40), 3), "method": "reference"} for i in _instances(ref, pts, des, gray.shape)]
    return _nms(dets)

COLOURS = {"reference": (0, 180, 0), "colour": (0, 200, 255), "ai": (180, 120, 0)}

def draw(img, dets, bad=()):
    """Boxes + names on a copy of the photo. Items listed in bad are drawn red."""
    out = img.copy()
    for d in dets:
        x, y, w, h = d["box"]
        col = (40, 40, 220) if d.get("bad", d["label"] in bad) else (150, 150, 150) if d["label"] == "unknown" else COLOURS.get(d["method"], (0, 200, 255))
        cv2.rectangle(out, (x, y), (x + w, y + h), col, 2)
        cv2.putText(out, f'{d["label"]} {d["score"]:.0%}', (x + 3, y + 14), cv2.FONT_HERSHEY_SIMPLEX, 0.45, col, 1, cv2.LINE_AA)
    return cv2.imencode(".jpg", out)[1].tobytes()

RELABEL_MIN = int(os.getenv("RELABEL_MIN", 10))   # good matches needed to rename an AI box after a reference item

def relabel(img, dets):
    """Check each AI box against the reference photos (refs/<item>/). If the crop matches a reference clearly,
    the box gets that item's name. Small boxes inside a renamed box (e.g. a printed apple on a chips bag) are dropped."""
    refs = load_refs()
    if not refs: return dets
    for d in dets:
        x, y, w, h = d["box"]
        if w < 24 or h < 24: continue
        crop = cv2.cvtColor(img[max(0, y):y + h, max(0, x):x + w], cv2.COLOR_BGR2GRAY)
        crop = cv2.resize(crop, None, fx=300 / max(w, h), fy=300 / max(w, h)) if max(w, h) < 300 else crop
        _, des = _sift.detectAndCompute(crop, None)
        if des is None or len(des) < 8: continue
        scores = {}
        for item, rs in refs.items():
            best = 0
            for _, des_r, _ in rs:
                knn = _bf.knnMatch(des, des_r, k=2)
                best = max(best, sum(1 for m in knn if len(m) == 2 and m[0].distance < RATIO * m[1].distance))
            scores[item] = best
        top = sorted(scores.items(), key=lambda kv: -kv[1])
        if top[0][1] >= RELABEL_MIN and (len(top) == 1 or top[0][1] >= 1.5 * top[1][1]):
            d["label"], d["method"], d["score"] = top[0][0], "reference", round(min(1.0, top[0][1] / 40), 3)
    named = [d for d in dets if d["method"] == "reference"]
    return [d for d in dets if d["method"] == "reference" or not any(
        _iou(d["box"], r["box"]) > 0.5 or _inside(d["box"], r["box"]) > 0.6 for r in named)]

def _inside(a, b):
    ax, ay, aw, ah = a; bx, by, bw, bh = b
    iw, ih = min(ax + aw, bx + bw) - max(ax, bx), min(ay + ah, by + bh) - max(ay, by)
    return max(0, iw) * max(0, ih) / max(aw * ah, 1)
