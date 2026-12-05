#!/usr/bin/env python3
"""Capture a still when object change is detected vs a locked reference.

Flow: lock_reference(background) → update(frame) each poll → on trigger,
caller saves AFTER still and pairs it with the reference (BEFORE).
Verdict-side novelty (novel_filter) still decides per-box novelty; this
module only decides WHEN to shoot.

Designed for Pi (rpicam stills) but camera I/O is injected, so local tests
use synthetic numpy frames. No camera import at module load.
"""
from __future__ import annotations

import argparse
import logging
import time
from collections import deque
from pathlib import Path

LOG = logging.getLogger("change_capture")

if __package__:
    from .novel_filter import build_change_mask
else:
    from novel_filter import build_change_mask


class ChangeDetector:
    """Reference-vs-frame change trigger with consecutive-frame debounce.

    - reference: locked background (BEFORE) BGR frame; set once per event.
    - thresh: absdiff threshold (default 25, matches novel_filter).
    - min_fraction: changed-pixel fraction of full frame to arm (e.g. 0.005).
    - consecutive: frames above fraction required to fire (default 3).
    - lux_guard: reject frames whose mean brightness jumps >15% vs reference
      (lighting change, not an object) → returns 'light' instead of firing.
    """

    def __init__(self, thresh: int = 25, min_fraction: float = 0.005,
                 consecutive: int = 3, size=(640, 480)):
        if not 0 < min_fraction < 1:
            raise ValueError("min_fraction must be in (0,1)")
        if consecutive < 1:
            raise ValueError("consecutive must be >=1")
        self.thresh = int(thresh)
        self.min_fraction = float(min_fraction)
        self.consecutive = int(consecutive)
        self.size = tuple(size)
        self.reference = None
        self.ref_mean = 0.0
        self.hits: deque = deque(maxlen=consecutive)

    def lock_reference(self, frame) -> None:
        """Freeze background; clears debounce history."""
        import cv2
        small = cv2.resize(frame, self.size)
        self.reference = small
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        self.ref_mean = float(gray.mean())
        self.hits.clear()

    def update(self, frame) -> str:
        """Return 'fire' | 'quiet' | 'light' | 'noref'.

        - fire: change fraction exceeded `consecutive` times in a row.
        - light: brightness jump (not an object) → caller holds, no capture.
        """
        if self.reference is None:
            return "noref"
        import cv2
        small = cv2.resize(frame, self.size)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        mean = float(gray.mean())
        if self.ref_mean > 0 and abs(mean - self.ref_mean) / self.ref_mean > 0.15:
            self.hits.clear()
            return "light"
        mask = build_change_mask(self.reference, small,
                                 size=self.size, thresh=self.thresh)
        frac = float((mask > 0).mean())
        self.hits.append(frac >= self.min_fraction)
        if len(self.hits) == self.consecutive and all(self.hits):
            self.hits.clear()
            return "fire"
        return "quiet"


def watch_and_capture(get_frame, save_still, reference, on_event=None,
                      poll_hz: float = 10.0, timeout_s: float = 30.0,
                      **det_kwargs) -> dict:
    """Poll get_frame() until change fires, then save_still() once.

    - get_frame(): returns BGR frame or None on camera failure.
    - save_still(path: Path): caller-provided still saver; must raise on
      failure (a False return is also treated as failure).
    Returns {fired: bool, reason: str, after_path: str|None, elapsed_s: float,
             degraded: list[str]}. timeout/camera_fail never capture.
    """
    import math
    if not math.isfinite(float(timeout_s)) or float(timeout_s) <= 0:
        raise ValueError("timeout_s must be finite and positive")
    if not math.isfinite(float(poll_hz)) or float(poll_hz) <= 0:
        raise ValueError("poll_hz must be finite and positive")
    out_path = det_kwargs.pop("out_path", "/tmp/still.change.after.jpg")
    det = ChangeDetector(**det_kwargs)
    det.lock_reference(reference)
    out = Path(out_path)
    degraded: list = []
    deadline = time.monotonic() + float(timeout_s)
    period = 1.0 / max(0.1, float(poll_hz))
    t0 = time.monotonic()
    while time.monotonic() < deadline:
        frame = get_frame()
        if frame is None:
            return {"fired": False, "reason": "camera_fail",
                    "after_path": None, "elapsed_s": time.monotonic() - t0}
        state = det.update(frame)
        if state == "fire":
            ok = save_still(out)
            if ok is False:
                raise IOError(f"save_still failed: {out}")
            if on_event:
                try:
                    on_event({"after_path": str(out),
                              "elapsed_s": time.monotonic() - t0})
                except Exception:
                    LOG.warning("on_event failed after capture", exc_info=True)
            return {"fired": True, "reason": "change",
                    "after_path": str(out),
                    "elapsed_s": time.monotonic() - t0,
                    "degraded": degraded}
        if state == "light":
            if "light_jump" not in degraded:
                degraded.append("light_jump")
            if on_event:
                try:
                    on_event({"degraded": "light_jump"})
                except Exception:
                    LOG.warning("on_event failed", exc_info=True)
        time.sleep(period)
    return {"fired": False, "reason": "timeout",
            "after_path": None, "elapsed_s": time.monotonic() - t0,
            "degraded": degraded}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--thresh", type=int, default=25)
    ap.add_argument("--min-fraction", type=float, default=0.005)
    ap.add_argument("--consecutive", type=int, default=3)
    ap.add_argument("--poll-hz", type=float, default=10.0)
    ap.add_argument("--timeout-s", type=float, default=30.0)
    ap.add_argument("--out", type=Path, default=Path("/tmp/still.change.after.jpg"))
    ap.add_argument("--demo", action="store_true",
                    help="합성 프레임으로 자가점검 (카메라 없이 실행)")
    a = ap.parse_args()
    import numpy as np
    if a.demo:
        bg = np.zeros((480, 640, 3), dtype=np.uint8)

        def white_square():
            f = bg.copy()
            f[100:200, 100:200, :] = 255
            return f

        frames = [bg, bg, white_square(), white_square(), white_square()]
        it = iter(frames)
        saved = {}

        def fake_save(p):
            saved["path"] = str(p)

        res = watch_and_capture(lambda: next(it, bg), fake_save, bg,
                                poll_hz=a.poll_hz, timeout_s=a.timeout_s,
                                thresh=a.thresh, min_fraction=a.min_fraction,
                                consecutive=a.consecutive,
                                out_path=str(a.out))
        print(res)
        return 0 if res["fired"] else 2
    print("Pi에서는 get_frame/save_still 콜백을 연결해 사용하세요 (데모: --demo).")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
