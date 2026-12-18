"""Generate synthetic shelf photos (full / low / empty) for testing. Output: samples/<shelf_id>_<state>.jpg"""
import random
from pathlib import Path
import cv2, numpy as np

def shelf(filled, facings=12, w=960, h=420, seed=0):
    rnd = random.Random(seed)
    img = np.full((h, w, 3), (225, 225, 222), np.uint8)
    cv2.line(img, (0, h - 30), (w, h - 30), (150, 150, 150), 6)
    cw = w // facings
    for i in filled:
        col = rnd.choice([(40, 40, 200), (200, 120, 30), (30, 160, 60), (30, 170, 220), (160, 40, 150)])
        x0 = i * cw + 8
        cv2.rectangle(img, (x0, 90), (x0 + cw - 16, h - 36), col, -1)
        cv2.rectangle(img, (x0 + 8, 150), (x0 + cw - 24, 220), (245, 245, 245), -1)
    noise = np.random.default_rng(seed).normal(0, 3, img.shape)
    return np.clip(img + noise, 0, 255).astype(np.uint8)

if __name__ == "__main__":
    out = Path(__file__).parent.parent / "samples"; out.mkdir(exist_ok=True)
    rnd = random.Random(1)
    for name, n in [("full", 12), ("low", 4), ("empty", 0)]:
        cv2.imwrite(str(out / f"1_{name}.jpg"), shelf(rnd.sample(range(12), n), seed=n))
    print("wrote samples to", out)
