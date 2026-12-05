#!/usr/bin/env python3
"""Strict pair-only verdict for the resident (Pi 상주 서버형) loop.

verdict.py 로직을 import로 재사용 (manifest 검증, STALE, cross-frame
dedup, novel_gate, ONNX classify, fill, outbox 스키마, exit 코드).
B안 합의대로 legacy 단일 경로 없음: manifest 불일치·파손은 명시적
HOLD(exit 2), 조용한 폴백 금지.

verdict.py CLI와의 동작 차이 (의도적, 목록):
  1. 입력이 PIPE_RUN_ID env가 아닌 run_strict_pair(tmpdir, pair_id) 인자.
  2. pair strict 전용. single 모드·--allow-legacy 없음.
  3. 그 외 판정 순서·상수·outbox/evidence 스키마·exit 코드는 verdict 그대로
     (fail/emit/classify/save 코드를 직접 호출하므로 구성상 동일).
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import sys
import time
from pathlib import Path

try:
    from . import verdict as _verdict
    from .pair_capture import pair_paths, validate_pair_manifest
except ImportError:  # standalone / tests
    import verdict as _verdict
    from pair_capture import pair_paths, validate_pair_manifest

STALE_S = _verdict.STALE_S


def run_strict_pair(tmpdir: str, pair_id: str, *,
                    out_root=None, model_dirs: list | None = None) -> int:
    """Strict pair 판정 1건. exit 코드 = verdict.py와 동일 규격."""
    ident = f"{pair_id}.a"
    tmpdir = str(tmpdir)
    lock_p = Path(tmpdir) / "verdict.lock"
    try:
        lock_f = open(lock_p, "a+")
        try:
            fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return _verdict.fail(5, "LOCK_BUSY", ident, tmpdir)
        with lock_f:
            try:
                paths = pair_paths(tmpdir, pair_id)
            except ValueError as e:
                return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)
            try:
                record = json.loads(
                    Path(paths["pair_manifest"]).read_bytes())
            except (OSError, ValueError) as e:
                return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)
            try:
                validate_pair_manifest(record, paths)
            except (ValueError, KeyError, TypeError) as e:
                return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)
            if record["after"]["run_id"] != ident:
                return _verdict.fail(
                    2, "NO_RUN after.run_id does not match pair",
                    ident, tmpdir)
            try:
                age = time.time() - float(record["after"]["t_capture"])
            except (ValueError, TypeError) as e:
                return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)
            if not math.isfinite(age) or age < -1.0:
                return _verdict.fail(2, "NO_RUN bad t_capture",
                                     ident, tmpdir)
            if age > STALE_S:
                return _verdict.fail(3, f"STALE age={age:.1f}s",
                                     ident, tmpdir)
            try:
                boxes = json.loads(Path(paths["after_boxes"]).read_bytes())
            except (OSError, ValueError) as e:
                return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)
            raw_delta = record.get("delta_g", 0.0)
            try:
                delta = None if raw_delta is None else float(raw_delta)
            except (ValueError, TypeError) as e:
                return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)

            import cv2
            before = cv2.imread(str(paths["before_still"]))
            after = cv2.imread(str(paths["after_still"]))
            if before is None or after is None:
                return _verdict.fail(2, "NO_RUN bad image", ident, tmpdir)
            ah, aw = after.shape[:2]
            # Cross-frame dedup FIRST (normalized space) — verdict와 동일.
            from novel_filter import dedup_by_before as _ddb
            boxes = _ddb(boxes, _verdict._before_boxes(tmpdir, record))
            rows = [_verdict.to_pixels(_verdict.norm_box(b), aw, ah)
                    for b in boxes]
            after_rec = record.get("after", {})
            led_state = after_rec.get("led_locked", True)
            flags = {"shaky": bool(after_rec.get("forced_after", False)),
                     "exposure_jump": False,
                     "before_contaminated": (
                         led_state is False
                         or bool(after_rec.get("degraded"))),
                     "forced_after": bool(after_rec.get("forced_after", False)),
                     "led_unlocked": led_state is False,
                     "degraded": list(after_rec.get("degraded", []))}
            novel, diag = _verdict.novel_gate(before, after, rows,
                                              delta, flags)
            diag["led_unlocked"] = flags["led_unlocked"]
            diag["led_assumed_locked"] = "led_locked" not in after_rec
            if not novel:
                reason = _verdict.classify_empty_reason(novel, diag)
                payload = {"id": paths["after_id"], "decision": "EMPTY_NOVEL",
                           "accountable": False, "saved": [],
                           "reason": reason,
                           "empty_reason": reason, "evidence": diag}
                if not _verdict.emit_decision(tmpdir, payload):
                    return 4
                return 0
            idkey, still_img = paths["after_id"], after
            model_dirs = list(model_dirs or [Path.cwd() / "model"])
            out_root = out_root or Path.cwd()
            h, w = still_img.shape[:2]
            saved = []
            classes: dict = {}
            for idx, b in enumerate(novel):
                x1, y1, x2, y2, yconf, cls_id = b
                if isinstance(cls_id, int) and not isinstance(cls_id, bool):
                    cls = (_verdict.LABELS_11[cls_id]
                           if 0 <= cls_id < len(_verdict.LABELS_11)
                           else f"unknown:{cls_id}")
                else:
                    cls = cls_id
                if cls not in _verdict.HEAD_OF and cls not in _verdict.DIRECT:
                    print(f"WARN unknown skip {cls}", flush=True)
                    continue
                if yconf < _verdict.CONF_MIN:
                    continue
                x1, y1 = max(0, int(x1)), max(0, int(y1))
                x2, y2 = min(w, int(x2)), min(h, int(y2))
                if x2 <= x1 or y2 <= y1:
                    continue
                try:
                    final, conf, _ = _verdict.classify_crop(
                        still_img[y1:y2, x1:x2], cls, model_dirs)
                except Exception as e:
                    print(f"WARN onnx {cls}: {e}", flush=True)
                    continue
                if conf < _verdict.CONF_MIN:
                    continue
                saved.append(_verdict.save_sorted(
                    still_img[y1:y2, x1:x2], cls, final, conf,
                    idkey, idx, out_root))
                key = f"{cls}/{final}"
                classes[key] = classes.get(key, 0) + 1
            if not saved:
                payload = {"id": idkey, "decision": "HOLD",
                           "accountable": False, "saved": [],
                           "reason": "nothing saved (unknown/conf/onnx)",
                           "empty_reason": "HOLD_NO_SAVE",
                           "evidence": diag}
                if not _verdict.emit_decision(tmpdir, payload):
                    return 4
                return 4
            payload = {"id": idkey, "decision": "COMMITTED",
                       "accountable": True, "saved": saved,
                       "classes": classes,
                       "fill_pct": _verdict._fill_pct(paths.get("after_still")),
                       "reason": "ok", "empty_reason": "COMMITTED",
                       "evidence": {"mask_frac": diag.get("mask_frac"),
                                    "max_iou": diag.get("max_iou"),
                                    "n_boxes_after": diag.get("n_boxes_after"),
                                    "delta_g": diag.get("delta_g"),
                                    "forced_after": diag.get("forced_after"),
                                    "led_unlocked": diag.get("led_unlocked"),
                                    "led_assumed_locked": diag.get(
                                        "led_assumed_locked")}}
            if not _verdict.emit_decision(tmpdir, payload):
                return 4
            return 0
    except TimeoutError as e:
        return _verdict.fail(3, f"STALE {e}", ident, tmpdir)
    except (OSError, ValueError, KeyError, TypeError) as e:
        return _verdict.fail(2, f"NO_RUN {e}", ident, tmpdir)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tmpdir", default="/tmp")
    ap.add_argument("--pair-id", required=True)
    ap.add_argument("--out-root", type=Path, default=None)
    ap.add_argument("--model-dir", type=Path, action="append", default=None)
    a = ap.parse_args(argv)
    return run_strict_pair(a.tmpdir, a.pair_id, out_root=a.out_root,
                           model_dirs=list(a.model_dir or []))


if __name__ == "__main__":
    raise SystemExit(main())
