"""Shelf analysis: split the image into one vertical zone per facing and decide if each is occupied.
Baseline = classical CV (edge density + colour saturation). Swap classify_zone() for a CNN later."""
import os
import cv2
import numpy as np

EMPTY_BELOW = float(os.getenv("EMPTY_BELOW", 0.2))   # occupied ratio below this -> empty
LOW_BELOW = float(os.getenv("LOW_BELOW", 0.7))       # below this -> low, else in_stock
EDGE_T = float(os.getenv("EDGE_T", 0.03))            # fraction of edge pixels that implies a product
SAT_T = float(os.getenv("SAT_T", 45))                # mean saturation that implies a product

def classify_zone(edges, sat):
    score = max(edges / EDGE_T, sat / SAT_T)          # >= 1 means product present
    return score >= 1, score

def analyse(img_bytes: bytes, facings: int = 12, rows: int = 1) -> dict:
    """Grid of rows x facings cells; each cell is occupied or not."""
    img = cv2.imdecode(np.frombuffer(img_bytes, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("File is not a valid image")
    facings, rows = max(1, int(facings)), max(1, int(rows))
    img = cv2.resize(img, (960, max(1, int(960 * img.shape[0] / img.shape[1]))))
    blur = cv2.GaussianBlur(img, (5, 5), 0)
    edge_map = cv2.Canny(cv2.cvtColor(blur, cv2.COLOR_BGR2GRAY), 60, 150)
    sat_map = cv2.cvtColor(blur, cv2.COLOR_BGR2HSV)[:, :, 1]
    H, W = img.shape[:2]
    zones = []
    for r in range(rows):
        # skip the bottom 12% of each row: that is usually the shelf rail / price strip, which looks "busy"
        y0, y1 = int(r * H / rows), int((r + 0.88) * H / rows)
        for i in range(facings):
            x0, x1 = int(i * W / facings), int((i + 1) * W / facings)
            e, s = float((edge_map[y0:y1, x0:x1] > 0).mean()), float(sat_map[y0:y1, x0:x1].mean())
            occ, score = classify_zone(e, s)
            zones.append({"zone": len(zones), "row": r, "col": i, "occupied": bool(occ), "score": round(score, 2)})
    total = len(zones)
    occupied = sum(z["occupied"] for z in zones)
    ratio = occupied / total
    status = "empty" if ratio < EMPTY_BELOW else "low" if ratio < LOW_BELOW else "in_stock"
    margin = np.mean([min(abs(z["score"] - 1), 1) for z in zones])  # how far zones sit from the threshold
    return {"occupied": occupied, "total": total, "status": status,
            "confidence": round(float(0.5 + 0.5 * margin), 3), "zones": zones}
