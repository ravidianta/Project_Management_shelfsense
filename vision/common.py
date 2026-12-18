"""Shared helpers for collecting data, training and running the live camera."""
import os
from pathlib import Path
import cv2

ROOT = Path(__file__).parent.parent
RAW = ROOT / "data" / "raw"          # collected crops: data/raw/<class>/*.jpg
SPLIT = ROOT / "data" / "split"      # train/val folders made by train.py
MODEL = ROOT / "models" / "shelf_cls.pt"
IMG = 128                            # classifier input size

def open_camera(index=0):
    cap = cv2.VideoCapture(index, cv2.CAP_DSHOW) if os.name == "nt" else cv2.VideoCapture(index)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open camera {index}. Close other apps using it, or try --camera 1")
    return cap

def zone_boxes(frame, n):
    """n square zones side by side in a horizontal band across the middle of the frame."""
    h, w = frame.shape[:2]
    s = w // n
    y = max(0, (h - s) // 2)
    return [(i * s, y, s, s) for i in range(n)]

def crops(frame, boxes):
    return [frame[y:y + s, x:x + s] for x, y, s, _ in boxes]

class Classifier:
    """Wraps a YOLOv8 classification model. Replace this class to try another model."""
    def __init__(self, path=MODEL):
        if not Path(path).exists():
            raise SystemExit("No trained model found. Run: python -m vision.train")
        from ultralytics import YOLO
        self.m = YOLO(str(path))

    def predict(self, images):
        return [(r.names[r.probs.top1], float(r.probs.top1conf))
                for r in self.m.predict(images, imgsz=IMG, verbose=False)]
