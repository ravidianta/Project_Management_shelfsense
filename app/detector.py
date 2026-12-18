"""AI shelf detector: YOLOE open-vocabulary model (ultralytics). No training needed.
You give it item names / text prompts (the catalogue in Settings) and it finds every matching product in a shelf photo.
Text prompts are turned into embeddings once and cached in models/text_pe.pt, so the large text encoder
(mobileclip, ~570 MB) is only downloaded if you add a new item in Settings."""
import os, threading
from pathlib import Path
import cv2
import numpy as np

ROOT = Path(__file__).parent.parent
MODEL_PATH = Path(os.getenv("YOLOE_MODEL", ROOT / "models" / "yoloe-11s-seg.pt"))
PE_CACHE = ROOT / "models" / "text_pe.pt"
_lock = threading.Lock()
_state = {"model": None, "prompts": None, "error": None}

def status():
    try:
        import ultralytics  # noqa: F401
    except ImportError:
        return {"ok": False, "reason": "ultralytics is not installed (pip install -r requirements.txt)"}
    if _state["error"]: return {"ok": False, "reason": _state["error"]}
    return {"ok": True, "model": MODEL_PATH.name, "loaded": _state["model"] is not None}

def _text_pe(model, prompts):
    import torch
    cache = torch.load(PE_CACHE) if PE_CACHE.exists() else {}
    missing = [p for p in prompts if p not in cache]
    if missing:  # needs the text encoder (downloads mobileclip once)
        pe = model.get_text_pe(missing)
        for i, p in enumerate(missing): cache[p] = pe[0, i].clone()
        PE_CACHE.parent.mkdir(exist_ok=True); torch.save(cache, PE_CACHE)
    return torch.stack([cache[p] for p in prompts]).unsqueeze(0)

def _model(prompts):
    with _lock:
        if _state["model"] is None:
            from ultralytics import YOLOE
            if not MODEL_PATH.exists() and MODEL_PATH.parent == ROOT / "models":
                MODEL_PATH.parent.mkdir(exist_ok=True)
                cwd = os.getcwd(); os.chdir(MODEL_PATH.parent)   # ultralytics downloads into the working folder
                try: _state["model"] = YOLOE(MODEL_PATH.name)
                finally: os.chdir(cwd)
            else:
                _state["model"] = YOLOE(str(MODEL_PATH))
        m = _state["model"]
        if _state["prompts"] != prompts:
            m.set_classes(list(prompts), _text_pe(m, list(prompts)))
            _state["prompts"] = prompts
        return m

def detect(img, catalog, others, conf=0.15, imgsz=1280):
    """img: BGR array. Returns [{label, box[x,y,w,h], score, method}] where label is a catalogue key or 'unknown'."""
    keys = [c["key"] for c in catalog]
    prompts = tuple([c["prompt"] for c in catalog] + list(others))
    try:
        m = _model(prompts)
        with _lock:
            r = m.predict(img, conf=conf, imgsz=imgsz, iou=0.5, agnostic_nms=True, max_det=400, verbose=False)[0]
        _state["error"] = None
    except Exception as e:  # keep the API alive; the caller falls back to the classic method
        _state["error"] = f"{type(e).__name__}: {e}"
        raise RuntimeError(_state["error"])
    out = []
    for (x1, y1, x2, y2), c, p in zip(r.boxes.xyxy.tolist(), r.boxes.cls.tolist(), r.boxes.conf.tolist()):
        c = int(c)
        out.append({"label": keys[c] if c < len(keys) else "unknown", "box": [int(x1), int(y1), int(x2 - x1), int(y2 - y1)],
                    "score": round(float(p), 3), "method": "ai"})
    return out
