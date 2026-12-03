"""YOLO-World open-vocabulary detector mapped to canonical farm animals.

Supports two backends seamlessly:
- Local PyTorch (`ultralytics.YOLOWorld`) when running on a local farm PC with `.pt` weights.
- Lightweight Serverless ONNX (`onnxruntime` on pre-baked `yolov8s-worldv2.onnx`) on Vercel / cloud
  or whenever `ultralytics` / `.pt` weights are not installed.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

from .config import BUNDLED_DATA_DIR, DATA_DIR, IS_SERVERLESS
from .detector_types import Detection

log = logging.getLogger("krshibandhu.detector")

# Text prompts -> canonical class. Several prompts improve recall for rare species.
PROMPTS: Dict[str, List[str]] = {
    "nilgai": ["nilgai", "blue bull antelope", "antelope"],
    "boar": ["wild boar", "pig"],
    "deer": ["deer", "blackbuck", "spotted deer"],
    "monkey": ["monkey", "macaque", "langur"],
    "bird": ["parrot", "bird"],
    "cattle": ["cow", "buffalo", "bull"],
    "dog": ["dog", "jackal", "fox"],
    "person": ["person"],
}


def flatten_prompts(prompts: Dict[str, List[str]] = PROMPTS) -> Tuple[List[str], List[str]]:
    labels, canon = [], []
    for c, ps in prompts.items():
        for p in ps:
            labels.append(p)
            canon.append(c)
    return labels, canon


def best_per_class(dets: List[Detection]) -> List[Detection]:
    """Keep detections, but drop duplicate boxes of same canonical class that overlap heavily."""
    dets = sorted(dets, key=lambda d: d.confidence, reverse=True)
    kept: List[Detection] = []
    for d in dets:
        if any(k.label == d.label and _iou(k.box, d.box) > 0.5 for k in kept):
            continue
        kept.append(d)
    return kept


def _iou(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1, ix2, iy2 = max(ax1, bx1), max(ay1, by1), min(ax2, bx2), min(ay2, by2)
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    union = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - inter
    return inter / union if union > 0 else 0.0


class OnnxDetector:
    """Zero-PyTorch detector using onnxruntime on pre-baked yolov8s-worldv2.onnx."""

    def __init__(self, onnx_path: Path, imgsz: int = 480):
        import onnxruntime as ort

        self.imgsz = imgsz
        self.labels, self.canon = flatten_prompts()
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        self.session = ort.InferenceSession(
            str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"]
        )
        self.input_name = self.session.get_inputs()[0].name
        log.info("ONNX YOLO-World ready (%s, %d prompts)", onnx_path.name, len(self.labels))

    def warmup(self):
        dummy = np.zeros((1, 3, self.imgsz, self.imgsz), dtype=np.float32)
        self.session.run(None, {self.input_name: dummy})

    def _letterbox(self, frame: np.ndarray) -> Tuple[np.ndarray, float, float, float]:
        h, w = frame.shape[:2]
        scale = min(self.imgsz / h, self.imgsz / w)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        resized = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_LINEAR)
        dw, dh = (self.imgsz - nw) / 2.0, (self.imgsz - nh) / 2.0
        top, bottom = int(round(dh - 0.1)), int(round(dh + 0.1))
        left, right = int(round(dw - 0.1)), int(round(dw + 0.1))
        padded = cv2.copyMakeBorder(
            resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(114, 114, 114)
        )
        rgb = cv2.cvtColor(padded, cv2.COLOR_BGR2RGB)
        blob = rgb.transpose(2, 0, 1).astype(np.float32) / 255.0
        return np.expand_dims(blob, 0), scale, float(left), float(top)

    def detect(self, frame: np.ndarray, conf: float = 0.35) -> List[Detection]:
        h0, w0 = frame.shape[:2]
        blob, scale, pad_x, pad_y = self._letterbox(frame)
        preds = self.session.run(None, {self.input_name: blob})[0]  # (1, 4 + num_classes, N)
        pred = preds[0].T  # (N, 4 + num_classes)
        boxes_xywh = pred[:, :4]
        scores_all = pred[:, 4:]
        cls_ids = np.argmax(scores_all, axis=1)
        confs = scores_all[np.arange(len(pred)), cls_ids]

        mask = confs >= conf
        if not np.any(mask):
            return []

        boxes_xywh = boxes_xywh[mask]
        confs = confs[mask]
        cls_ids = cls_ids[mask]

        cx, cy, bw, bh = boxes_xywh[:, 0], boxes_xywh[:, 1], boxes_xywh[:, 2], boxes_xywh[:, 3]
        x1 = np.clip((cx - bw / 2.0 - pad_x) / scale, 0, w0)
        y1 = np.clip((cy - bh / 2.0 - pad_y) / scale, 0, h0)
        x2 = np.clip((cx + bw / 2.0 - pad_x) / scale, 0, w0)
        y2 = np.clip((cy + bh / 2.0 - pad_y) / scale, 0, h0)

        nms_boxes = np.stack([x1, y1, x2 - x1, y2 - y1], axis=1).tolist()
        indices = cv2.dnn.NMSBoxes(nms_boxes, confs.tolist(), score_threshold=conf, nms_threshold=0.45)
        out: List[Detection] = []
        if len(indices) == 0:
            return out
        for idx in np.array(indices).flatten():
            k = int(cls_ids[idx])
            if k >= len(self.canon):
                continue
            box = (int(round(x1[idx])), int(round(y1[idx])), int(round(x2[idx])), int(round(y2[idx])))
            out.append(Detection(self.canon[k], float(confs[idx]), box, self.labels[k]))
        return best_per_class(out)


class Detector:
    def __init__(self, weights: str = "yolov8s-worldv2.pt", imgsz: int = 480):
        self.imgsz = imgsz
        self.labels, self.canon = flatten_prompts()
        self._onnx: OnnxDetector | None = None

        onnx_candidates = [
            BUNDLED_DATA_DIR / "models" / "yolov8s-worldv2.onnx",
            DATA_DIR / "models" / "yolov8s-worldv2.onnx",
        ]
        onnx_path = next((p for p in onnx_candidates if p.exists()), None)

        use_onnx = IS_SERVERLESS
        if not use_onnx:
            try:
                import ultralytics  # noqa: F401
            except ImportError:
                use_onnx = True

        if use_onnx and onnx_path is not None:
            self._onnx = OnnxDetector(onnx_path, imgsz=imgsz)
            return

        from ultralytics import YOLOWorld  # heavy import, deferred for local farm PC

        models_dir = DATA_DIR / "models"
        try:
            models_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        local = next(
            (p for p in (BUNDLED_DATA_DIR / "models" / weights, models_dir / weights) if p.exists()),
            models_dir / weights,
        )
        self.model = YOLOWorld(str(local) if local.exists() else weights)
        if not local.exists():
            try:
                Path(weights).replace(local) if Path(weights).exists() else None
            except Exception:
                pass
        self.model.set_classes(self.labels)
        log.info("YOLO-World (PyTorch) ready with %d prompts", len(self.labels))

    def warmup(self):
        if self._onnx is not None:
            self._onnx.warmup()
            return
        self.model.predict(np.zeros((self.imgsz, self.imgsz, 3), dtype="uint8"),
                           imgsz=self.imgsz, verbose=False)

    def detect(self, frame, conf: float = 0.35) -> List[Detection]:
        if self._onnx is not None:
            return self._onnx.detect(frame, conf=conf)
        r = self.model.predict(frame, imgsz=self.imgsz, conf=conf, verbose=False)[0]
        out: List[Detection] = []
        if r.boxes is None:
            return out
        for xyxy, c, k in zip(r.boxes.xyxy.tolist(), r.boxes.conf.tolist(), r.boxes.cls.tolist()):
            k = int(k)
            if k >= len(self.canon):
                continue
            out.append(Detection(self.canon[k], float(c), tuple(int(v) for v in xyxy), self.labels[k]))
        return best_per_class(out)
