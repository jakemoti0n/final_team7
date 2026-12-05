#!/usr/bin/env python3
"""Change-mask + YOLO-box novelty filter (verdict-owned).

Rule: novel = after_box ∩ change_mask IoU >= 0.30 AND weight increased.
Only stills+weight required; YOLO runs on AFTER frame only.
CPU budget estimate (Pi 5, 640x480): ~5-15ms/event, verify on device.
"""
from __future__ import annotations


def build_change_mask(before_bgr, after_bgr, size=(640, 480), thresh: int = 25):
    """Return uint8 change mask (0/255). Same view/resolution assumed.

    Steps: resize → gray → GaussianBlur(5x5) → absdiff → threshold →
    open(3x3)x1 → close(3x3)x2. LED/exposure/WB must be locked by caller.
    """
    import cv2
    before = cv2.resize(before_bgr, size)
    after = cv2.resize(after_bgr, size)
    gb = cv2.cvtColor(before, cv2.COLOR_BGR2GRAY)
    ga = cv2.cvtColor(after, cv2.COLOR_BGR2GRAY)
    gb = cv2.GaussianBlur(gb, (5, 5), 0)
    ga = cv2.GaussianBlur(ga, (5, 5), 0)
    diff = cv2.absdiff(gb, ga)
    _, mask = cv2.threshold(diff, int(thresh), 255, cv2.THRESH_BINARY)
    k3 = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k3, iterations=1)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k3, iterations=2)
    return mask


def _iou_xyxy(a, b) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    aa = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    bb = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    union = aa + bb - inter
    return inter / union if union > 0 else 0.0


def _mask_bbox(mask):
    """Bounding rect of all nonzero mask pixels, or None if empty."""
    import cv2
    ys, xs = (mask > 0).nonzero() if hasattr(mask, "nonzero") else (None, None)
    if xs is None:
        nz = cv2.findNonZero(mask)
        if nz is None:
            return None
        x, y, w, h = cv2.boundingRect(nz)
        return (float(x), float(y), float(x + w), float(y + h))
    if len(xs) == 0:
        return None
    return (float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1))


def _xyxy_norm(b):
    """Accept [x1,y1,x2,y2,...] or {cx,cy,w,h} / {x1,y1,x2,y2} dict."""
    if isinstance(b, dict):
        if all(k in b for k in ("cx", "cy", "w", "h")):
            cx, cy, w, h = (float(b[k]) for k in ("cx", "cy", "w", "h"))
            return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
        return (float(b["x1"]), float(b["y1"]),
                float(b["x2"]), float(b["y2"]))
    return (float(b[0]), float(b[1]), float(b[2]), float(b[3]))


def dedup_by_before(boxes_after, boxes_before, min_iou: float = 0.30):
    """Drop after boxes overlapping any before box (IoU>=min_iou, any class).

    Same object seen in BEFORE still counts as duplicate even if the class
    label changed (cup->pet). Returns survivors only.
    """
    if not boxes_before:
        return list(boxes_after)
    bbs = [_xyxy_norm(o) for o in boxes_before]
    return [b for b in boxes_after
            if max((_iou_xyxy(_xyxy_norm(b), o) for o in bbs),
                   default=0.0) < min_iou]


def match_new_boxes(boxes_after, change_mask, min_iou: float = 0.30):
    """Return subset of after boxes overlapping change region (IoU>=min_iou).

    boxes_after: iterable of (x1,y1,x2,y2[,score,cls]). Mask-box IoU uses the
    merged change bbox; multiple components share one merged rect (documented
    limitation: large merged component can depress IoU).
    """
    rect = _mask_bbox(change_mask)
    if rect is None:
        return []
    return [b for b in boxes_after if _iou_xyxy(tuple(b[:4]), rect) >= min_iou]


def accept_increased_items(matches, weight_delta_g: float,
                           min_weight_delta_g: float,
                           motion_flags: dict | None = None):
    """Gate matches on weight increase; degraded/ambiguous → hold (empty).

    - weight decrease → [] (removal, never novel)
    - no increase above threshold → [] (shift/lighting drift)
    - motion_flags {shaky, exposure_jump, before_contaminated} any true → []
      (caller retries or tags degraded; never auto-accept)
    """
    flags = motion_flags or {}
    if weight_delta_g < float(min_weight_delta_g):
        return []
    if any(flags.get(k) for k in ("shaky", "exposure_jump", "before_contaminated")):
        return []
    return list(matches)
