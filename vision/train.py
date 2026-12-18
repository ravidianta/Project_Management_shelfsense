"""Train the zone classifier on everything in data/raw/.   Usage: python -m vision.train [--epochs 25]
First run downloads the small pretrained yolov8n-cls weights, then fine-tunes them on your photos."""
import argparse, random, shutil
from .common import ROOT, RAW, SPLIT, MODEL, IMG

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--epochs", type=int, default=25); ap.add_argument("--val", type=float, default=0.2)
    a = ap.parse_args()
    classes = [d for d in sorted(RAW.glob("*")) if d.is_dir() and any(d.glob("*.jpg"))]
    if len(classes) < 2: raise SystemExit("Need at least 2 classes in data/raw/ (collect e.g. 'banana' and 'empty').")
    if SPLIT.exists(): shutil.rmtree(SPLIT)
    random.seed(0)
    for d in classes:
        files = sorted(d.glob("*.jpg")); random.shuffle(files)
        nval = max(1, int(len(files) * a.val))
        for i, f in enumerate(files):
            dst = SPLIT / ("val" if i < nval else "train") / d.name; dst.mkdir(parents=True, exist_ok=True); shutil.copy(f, dst / f.name)
        print(f"{d.name}: {len(files)} images" + ("  <-- collect more (aim for 100+)" if len(files) < 60 else ""))
    from ultralytics import YOLO
    m = YOLO("yolov8n-cls.pt")
    m.train(data=str(SPLIT), epochs=a.epochs, imgsz=IMG, project=str(ROOT / "runs"), name="shelf", exist_ok=True, workers=0)
    MODEL.parent.mkdir(exist_ok=True); shutil.copy(m.trainer.best, MODEL)
    print("Saved", MODEL)

if __name__ == "__main__":
    main()
