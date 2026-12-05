#!/usr/bin/env python3
"""Pair/single verdict: novelty gate -> ONNX classify -> sorted store.

Contract (agent review 2026-11-11):
- Input: PIPE_RUN_ID env wins. `<pair>.a` -> /tmp/pair.<pair>.json (strict,
  no silent single fallback unless --allow-legacy). Plain run_id ->
  /tmp/run.json legacy single mode (novelty skipped, delta_g=None).
- Novelty gate BEFORE classify (novel_filter reuse, YOLO on AFTER only).
  No match -> EMPTY_NOVEL: exit 0 + RESULT accountable=false, no store.
  Upstream MUST parse RESULT before accounting; exit 0 alone is NOT commit.
- ONNX: per-head session cache, dynamic input name, softmax detail.
  unknown classes skipped (no KeyError). CONF_MIN 0.50 twice (YOLO + final).
- Store: sorted/<cls>/<pair>_<idx>_<cls>_<final>_<conf:.2f>.jpg atomic,
  idx = box order (UNIQUE per pair+object, fixes same-class collision).
- Exits: 0 success-or-empty / 2 contract / 3 STALE(>300s) / 4 nothing-saved
  or save-uncertain / 5 internal-lock busy. Internal flock only
  (/tmp/verdict.lock NB); NEVER touch the orchestration pipeline_lock.
- Future extensions stay OUT (6_report, LED, stats subscribe to RESULT +
  outbox file + logs). Only 2nd-head additions belong here (shared session).

RESULT line (stdout, JSON): {"id":..., "decision":"COMMITTED|EMPTY_NOVEL|HOLD",
  "accountable":bool, "saved":[...], "reason":str}
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import sys
import time
from pathlib import Path

if __package__:
    from .novel_filter import (accept_increased_items, build_change_mask,
                               match_new_boxes)
    from .pair_capture import pair_paths, validate_pair_manifest
else:
    from novel_filter import (accept_increased_items, build_change_mask,
                              match_new_boxes)
    from pair_capture import pair_paths, validate_pair_manifest

CONF_MIN = 0.50
STALE_S = 300.0
MIN_IOU = 0.30
LABELS_11 = ["paper", "carton", "cup", "can", "glass", "pet", "plastic",
             "vinyl", "foam", "battery", "general"]
DIRECT = {"carton", "battery", "general"}
# YOLO cls -> 2nd-stage ONNX head dir name
HEAD_OF = {"glass": "glass_color_9class", "pet": "pet_state",
           "plastic": "plastic_state", "vinyl": "vinyl_state",
           "paper": "paper_state", "cup": "cup_state",
           "foam": "foam_sort", "can": "can_state"}
_SESS: dict = {}
SAFE_RE = re.compile(r"[^\w.-]+")


def emit_result(payload: dict) -> None:
    print("RESULT " + json.dumps(payload, ensure_ascii=False), flush=True)


def write_outbox(tmpdir: str, ident: str, payload: dict) -> str:
    """Atomically publish RESULT for the orchestrator (atomic rename).

    Stdout can evaporate on pipe break; the outbox file is the audit source
    of truth. Same directory, unique tmp name, os.replace publish.
    """
    import tempfile
    base = Path(tmpdir)
    fd, name = tempfile.mkstemp(prefix=f"outbox.{ident}.",
                                suffix=".tmp", dir=str(base))
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(payload, stream, ensure_ascii=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        dst = base / f"outbox.{ident}.json"
        os.replace(name, dst)
        return str(dst)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def emit_decision(tmpdir: str, payload: dict) -> bool:
    """Outbox file FIRST, then stdout. Returns True iff outbox landed.

    A failed outbox write means no audit trail exists: callers must NOT
    report success (return False so they degrade to HOLD/exit 4).
    """
    try:
        write_outbox(tmpdir, str(payload.get("id", "unknown")), payload)
    except OSError as e:
        print(f"WARN outbox: {e}", flush=True)
        return False
    emit_result(payload)
    return True


def fail(code: int, reason: str, id_: str, tmpdir: str = "/tmp") -> int:
    # Never overwrite an existing COMMITTED outbox for the same id:
    # a post-commit crash (e.g. BrokenPipe on stdout) must not flip the
    # audit trail to HOLD. The saved sorted/ files stay regardless.
    try:
        prior = json.loads((Path(tmpdir) / f"outbox.{id_}.json").read_bytes())
        if prior.get("id") == id_ and prior.get("decision") == "COMMITTED" \
                and prior.get("accountable") is True:
            print(f"WARN keep prior COMMITTED outbox for {id_}: {reason}",
                  flush=True)
            print(reason, file=sys.stderr, flush=True)
            return code
    except (OSError, ValueError):
        pass
    payload = {"id": id_, "decision": "HOLD", "accountable": False,
               "saved": [], "reason": reason, "empty_reason": "UNKNOWN",
               "evidence": {}}
    try:
        write_outbox(tmpdir, id_, payload)
    except OSError as e:
        print(f"WARN outbox: {e}", flush=True)
    emit_result(payload)
    print(reason, file=sys.stderr, flush=True)
    return code


def _fill_pct(still_path) -> float | None:
    """채움률 0~100. 실패 시 None (판정 불간섭)."""
    try:
        import sys
        from pathlib import Path
        d = str(Path(__file__).parent)
        if d not in sys.path:
            sys.path.insert(0, d)
        from fill_estimator_C import estimate_fill
        return round(float(estimate_fill(str(still_path))), 1)
    except Exception:
        return None


def load_inputs(tmpdir: str, allow_legacy: bool):
    """Return (mode, record, paths, boxes, delta_g).

    mode: 'pair' | 'single'. Raises ValueError (exit2) / TimeoutError (exit3).
    """
    pipe_id = os.environ.get("PIPE_RUN_ID", "")
    if pipe_id.endswith(".a"):
        pair_id = pipe_id[:-2]
        paths = pair_paths(tmpdir, pair_id)
        raw = Path(paths["pair_manifest"]).read_bytes()
        record = json.loads(raw)
        validate_pair_manifest(record, paths)
        if record["after"]["run_id"] != pipe_id:
            raise ValueError("PIPE_RUN_ID does not match pair manifest")
        age = time.time() - float(record["after"]["t_capture"])
        if not math.isfinite(age) or age < -1.0:
            raise ValueError("bad t_capture")
        if age > STALE_S:
            raise TimeoutError(f"STALE age={age:.1f}s")
        boxes = json.loads(Path(paths["after_boxes"]).read_bytes())
        raw_delta = record.get("delta_g", 0.0)
        delta = None if raw_delta is None else float(raw_delta)
        return ("pair", record, paths, boxes, delta)
    if pipe_id and not allow_legacy:
        raise ValueError("pair manifest required in strict mode")
    manifest = Path(tmpdir) / "run.json"
    record = json.loads(manifest.read_bytes())
    run_id = record.get("run_id", "")
    if pipe_id and run_id != pipe_id:
        raise ValueError("PIPE_RUN_ID does not match run.json")
    boxes_p = Path(tmpdir) / f"boxes.{run_id}.json"
    boxes = json.loads(boxes_p.read_bytes())
    age = time.time() - float(record.get("t_capture", 0))
    if not math.isfinite(age) or age > STALE_S:
        raise TimeoutError(f"STALE age={age:.1f}s")
    paths = {"run_id": run_id, "boxes": str(boxes_p),
             "still": str(Path(tmpdir) / f"still.{run_id}.jpg")}
    return ("single", record, paths, boxes, None)


def mask_stats(mask):
    """Fraction of changed pixels; None bbox when empty."""
    import numpy as np
    frac = float((np.asarray(mask) > 0).mean())
    return frac


def max_iou_vs_mask(boxes_after, change_mask, min_iou=MIN_IOU):
    """Max IoU of any after-box vs merged change rect (0.0 when no overlap)."""
    from novel_filter import _mask_bbox, _iou_xyxy
    rect = _mask_bbox(change_mask)
    if rect is None:
        return 0.0, 0
    best, n = 0.0, 0
    for b in boxes_after:
        n += 1
        v = _iou_xyxy(tuple(b[:4]), rect)
        if v > best:
            best = v
    return best, n


def _before_boxes(tmpdir: str, record: dict) -> list:
    """Load BEFORE-frame boxes (normalized) for cross-frame dedup.

    Missing file or bad content → [] (dedup no-op, mask gate still applies).
    Pi wiring: camera_server publishes boxes.<before_run_id>.json per capture.
    """
    try:
        rid = (record.get("before") or {}).get("run_id")
        if not rid:
            return []
        raw = json.loads((Path(tmpdir) / f"boxes.{rid}.json").read_bytes())
        rows = raw if isinstance(raw, list) else raw.get("boxes", [])
        return [b for b in rows if isinstance(b, (list, dict))]
    except (OSError, ValueError):
        return []


def novel_gate(before_bgr, after_bgr, boxes_after, delta_g, motion_flags=None,
               min_delta_g=60.0, mask_size=(640, 480)):
    """Return (novel, diagnostics dict). Diagnostics feed empty_reason.

    motion_flags replaces the old hardcoded {}: keys light_jump,
    forced_after, led_unlocked, before_contaminated (any true -> DISTURBANCE).

    Coordinate spaces: the change mask lives in mask_size space (default
    640x480) while boxes_after are AFTER-frame pixels (e.g. 2028x1520).
    Matching runs on boxes scaled INTO mask space; the returned novel list
    keeps the ORIGINAL pixel boxes for cropping.
    """
    import cv2
    mask = build_change_mask(before_bgr, after_bgr, size=mask_size)
    ah, aw = after_bgr.shape[:2]
    mw, mh = mask_size
    scaled = [((b[0] / aw * mw), (b[1] / ah * mh),
               (b[2] / aw * mw), (b[3] / ah * mh)) + tuple(b[4:])
              for b in boxes_after]
    frac = mask_stats(mask)
    matched_idx = {i for i, s in enumerate(scaled)
                   if match_new_boxes([s], mask, MIN_IOU)}
    matched = [b for i, b in enumerate(boxes_after) if i in matched_idx]
    best, n = max_iou_vs_mask(scaled, mask, MIN_IOU)
    diag = {"mask_frac": frac, "n_boxes_after": len(boxes_after),
            "n_mask_matched": len(matched), "max_iou": best,
            "min_iou": MIN_IOU, "min_delta_g": min_delta_g,
            "delta_g": delta_g, "weight_ok": (delta_g is not None
                                              and delta_g >= min_delta_g),
            "light_jump": bool((motion_flags or {}).get("light_jump")),
            "degraded": list((motion_flags or {}).get("degraded", [])),
            "forced_after": bool((motion_flags or {}).get("forced_after"))}
    if delta_g is None:  # legacy single: weight unknown, pass through
        return matched, diag
    novel = accept_increased_items(matched, delta_g, min_delta_g,
                                   motion_flags or {})
    return novel, diag


def classify_empty_reason(novel, diag):
    """Map empty outcome to TRUE_EMPTY | WEIGHT_NO_INCREASE | MASK_NO_MATCH
    | DETECT_MISS_SUSPECT | DISTURBANCE | UNKNOWN."""
    if novel:
        return "COMMITTED"
    if (diag["light_jump"] or diag["degraded"] or diag["forced_after"]
            or diag.get("led_unlocked")):
        return "DISTURBANCE"
    if not diag["weight_ok"]:
        return "WEIGHT_NO_INCREASE" if diag["n_boxes_after"] == 0 else "MASK_NO_MATCH"
    if diag["n_boxes_after"] == 0 and diag["mask_frac"] <= 0.0:
        return "TRUE_EMPTY"
    if (diag["n_boxes_after"] > 0 and diag["max_iou"] < diag["min_iou"]
            and diag["mask_frac"] >= 0.005 and not diag["light_jump"]):
        return "DETECT_MISS_SUSPECT"
    if diag["n_boxes_after"] == 0:
        return "MASK_NO_MATCH"
    return "UNKNOWN"


def to_pixels(box, w: int, h: int):
    """Scale 0~1 normalized Pi boxes to pixel space.

    Pi detect_one.py emits 0~1 xyxy (see its header comment). Local matching
    and cropping work in pixels. A box whose coords are ALL <= 1.0 is
    treated as normalized; genuine <=1px boxes at the origin are
    indistinguishable from normalized zeros and scale harmlessly.
    """
    x1, y1, x2, y2, conf, cls = box
    if max(x1, y1, x2, y2) <= 1.0:
        return (x1 * w, y1 * h, x2 * w, y2 * h, conf, cls)
    return box


def norm_box(b):
    """Normalize dict- or tuple-style box to (x1,y1,x2,y2,conf,cls_id).

    Pi detect_one.py emits string labels ({"cls": "plastic", ...}); the
    local 11-class table is the canonical name set, so strings are passed
    through after validation. Integer ids are mapped via LABELS_11.

    NOTE: dict.get(k, b[i]) is WRONG here — the default is evaluated eagerly
    and b[i] raises KeyError on dicts. Branch explicitly instead.
    """
    if isinstance(b, dict):
        cls = b.get("cls", 0)
        if isinstance(cls, str):
            if cls not in LABELS_11:
                cls = f"unknown:{cls}"
        return (b.get("x1", 0), b.get("y1", 0), b.get("x2", 0),
                b.get("y2", 0), b.get("conf", 0.0), cls)
    return (b[0], b[1], b[2], b[3],
            b[4] if len(b) > 4 else 0.0, b[5] if len(b) > 5 else 0)


def softmax(logits):
    import math as _m
    m = max(logits)
    ex = [_m.exp(x - m) for x in logits]
    s = sum(ex)
    return [x / s for x in ex]


def resolve_head_files(head: str, model_dirs: list):
    """Find head .onnx/.json by searching model_dirs in order.

    Allows glass_color_9class to live in onnx224_retrain/model while the
    other 7 heads stay in onnx224/model: pass retrain dir first.
    Raises FileNotFoundError (exit 2 upstream).
    """
    for d in model_dirs:
        onnx = Path(d) / f"efficientnet_lite0_{head}.onnx"
        meta = Path(d) / f"efficientnet_lite0_{head}.json"
        if onnx.is_file() and meta.is_file():
            return (str(onnx), meta)
    raise FileNotFoundError(
        f"head {head} not found in {[str(d) for d in model_dirs]}")


def get_session(head: str, model_dirs: list):
    import onnxruntime as ort
    if head not in _SESS:
        onnx, meta_p = resolve_head_files(head, model_dirs)
        meta = json.loads(meta_p.read_bytes())
        sess = ort.InferenceSession(onnx, providers=["CPUExecutionProvider"])
        _SESS[head] = (sess, meta)
    return _SESS[head]


def classify_crop(crop_bgr, cls: str, model_dirs: list):
    """Return (final, conf, probs). DIRECT classes skip ONNX."""
    import numpy as np
    if cls in DIRECT:
        return (cls, 1.0, [])
    head = HEAD_OF[cls]
    sess, meta = get_session(head, model_dirs)
    import cv2
    size = int(meta["image_size"])
    img = cv2.resize(crop_bgr, (size, size), interpolation=cv2.INTER_CUBIC)
    # Training/model metadata assume PIL RGB order; OpenCV crops are BGR.
    # Pi verdict converts with .convert('RGB') — match it here.
    img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    a = img.astype("float32") / 255.0
    mean = np.asarray(meta["mean"], dtype="float32")
    std = np.asarray(meta["std"], dtype="float32")
    a = (a - mean) / std
    x = np.transpose(a, (2, 0, 1))[None, :]
    name = sess.get_inputs()[0].name
    logits = sess.run(None, {name: x})[0][0].tolist()
    probs = softmax(logits)
    i = int(max(range(len(probs)), key=lambda k: probs[k]))
    classes = meta["classes"]
    if len(classes) != len(probs):
        raise ValueError(f"class count mismatch for {head}")
    return (classes[i], float(probs[i]), probs)


def save_sorted(crop_bgr, cls: str, final: str, conf: float,
                pair_or_run: str, idx: int, out_root: Path) -> str:
    import cv2
    safe = SAFE_RE.sub("_", f"{pair_or_run}_{idx}_{cls}_{final}_{conf:.2f}")
    dst = out_root / "sorted" / cls / (safe + ".jpg")
    dst.parent.mkdir(parents=True, exist_ok=True)
    # NOTE: tmp must keep a .jpg suffix — cv2.imwrite selects the writer
    # from the extension, and ".jpg.tmp" has none.
    tmp = dst.parent / (dst.stem + ".tmp.jpg")
    if not cv2.imwrite(str(tmp), crop_bgr):
        raise IOError(f"imwrite failed: {tmp}")
    os.replace(tmp, dst)
    return str(dst)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--tmpdir", default="/tmp")
    ap.add_argument("--model-dir", type=Path, action="append", default=None,
                    help="헤드 검색 디렉토리, 순서대로 탐색. 반복 지정 가능 "
                         "(예: --model-dir onnx224_retrain/model "
                         "--model-dir onnx224/model)")
    ap.add_argument("--out-root", type=Path, default=None)
    ap.add_argument("--allow-legacy", action="store_true",
                    help="단일 run.json 모드 허용 (기본 strict pair)")
    a = ap.parse_args()
    ident = os.environ.get("PIPE_RUN_ID", "?")
    lock_p = Path(a.tmpdir) / "verdict.lock"
    try:
        lock_f = open(lock_p, "a+")
        try:
            fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return fail(5, "LOCK_BUSY", ident, a.tmpdir)
        with lock_f:
            mode, record, paths, boxes, delta_g = load_inputs(
                a.tmpdir, a.allow_legacy)
            import cv2
            if mode == "pair":
                before = cv2.imread(str(paths["before_still"]))
                after = cv2.imread(str(paths["after_still"]))
                if before is None or after is None:
                    return fail(2, "NO_RUN bad image", ident, a.tmpdir)
                ah, aw = after.shape[:2]
                # Cross-frame dedup FIRST (normalized space): drop after
                # boxes already seen in BEFORE still (any class, IoU>=0.30).
                from novel_filter import dedup_by_before as _ddb
                boxes = _ddb(boxes, _before_boxes(a.tmpdir, record))
                rows = [to_pixels(norm_box(b), aw, ah) for b in boxes]
                # Translate capture conditions into the gate's vocabulary.
                # The gate blocks on shaky|exposure_jump|before_contaminated;
                # without this mapping disturbed captures could COMMIT.
                # Flags live in the AFTER slot (per-attempt capture state),
                # not the pair root. Missing led_locked = lock code not
                # landed yet: assume locked (optimistic) and record it;
                # explicit False blocks as DISTURBANCE.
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
                novel, diag = novel_gate(before, after, rows, delta_g, flags)
                diag["led_unlocked"] = flags["led_unlocked"]
                diag["led_assumed_locked"] = "led_locked" not in after_rec
                if not novel:
                    reason = classify_empty_reason(novel, diag)
                    payload = {"id": paths["after_id"], "decision": "EMPTY_NOVEL",
                               "accountable": False, "saved": [],
                               "reason": reason,
                               "empty_reason": reason, "evidence": diag}
                    if not emit_decision(a.tmpdir, payload):
                        return 4
                    return 0
                idkey, still_img = paths["after_id"], after
            else:
                still_img = cv2.imread(str(paths["still"]))
                if still_img is None:
                    return fail(2, "NO_RUN bad image", ident, a.tmpdir)
                if not boxes:
                    # No detections at all: EMPTY, not HOLD — otherwise the
                    # legacy path would retry forever (exit 4 never counts
                    # toward the EMPTY cap).
                    payload = {"id": paths["run_id"],
                               "decision": "EMPTY_NOVEL",
                               "accountable": False, "saved": [],
                               "reason": "no boxes",
                               "empty_reason": "TRUE_EMPTY",
                               "evidence": {"n_boxes_after": 0}}
                    if not emit_decision(a.tmpdir, payload):
                        return 4
                    return 0
                sh, sw = still_img.shape[:2]
                novel = [to_pixels(norm_box(b), sw, sh) for b in boxes]
                diag = {}
                idkey = paths["run_id"]
            model_dirs = list(a.model_dir or [Path.cwd() / "model"])
            out_root = a.out_root or Path.cwd()
            h, w = still_img.shape[:2]
            saved = []
            classes: dict = {}
            for idx, b in enumerate(novel):
                x1, y1, x2, y2, yconf, cls_id = b
                # norm_box emits validated names, unknown:-prefixed strings,
                # or integer ids. Integers map via LABELS_11 (legacy tuple
                # boxes); anything else is skipped, never KeyError.
                if isinstance(cls_id, int) and not isinstance(cls_id, bool):
                    cls = (LABELS_11[cls_id] if 0 <= cls_id < len(LABELS_11)
                           else f"unknown:{cls_id}")
                else:
                    cls = cls_id
                if cls not in HEAD_OF and cls not in DIRECT:
                    print(f"WARN unknown skip {cls}", flush=True)
                    continue
                if yconf < CONF_MIN:
                    continue
                x1, y1 = max(0, int(x1)), max(0, int(y1))
                x2, y2 = min(w, int(x2)), min(h, int(y2))
                if x2 <= x1 or y2 <= y1:
                    continue
                try:
                    final, conf, _ = classify_crop(
                        still_img[y1:y2, x1:x2], cls, model_dirs)
                except Exception as e:
                    print(f"WARN onnx {cls}: {e}", flush=True)
                    continue
                if conf < CONF_MIN:
                    continue
                saved.append(save_sorted(still_img[y1:y2, x1:x2], cls,
                                         final, conf, idkey, idx, out_root))
                # Namespace by 1st-stage class: bare final labels collide
                # across heads (cup clean vs plastic clean are both "clean").
                key = f"{cls}/{final}"
                classes[key] = classes.get(key, 0) + 1
            if not saved:
                payload = {"id": idkey, "decision": "HOLD",
                           "accountable": False, "saved": [],
                           "reason": "nothing saved (unknown/conf/onnx)",
                           "empty_reason": "HOLD_NO_SAVE",
                           "evidence": diag}
                if not emit_decision(a.tmpdir, payload):
                    return 4
                return 4
            payload = {"id": idkey, "decision": "COMMITTED",
                       "accountable": True, "saved": saved,
                       "classes": classes,
                       "fill_pct": _fill_pct(paths.get(
                           "after_still", paths.get("still"))),
                       "reason": "ok", "empty_reason": "COMMITTED",
                       "evidence": {"mask_frac": diag.get("mask_frac"),
                                    "max_iou": diag.get("max_iou"),
                                    "n_boxes_after": diag.get("n_boxes_after"),
                                    "delta_g": diag.get("delta_g"),
                                    "forced_after": diag.get("forced_after"),
                                    "led_unlocked": diag.get("led_unlocked"),
                                    "led_assumed_locked": diag.get(
                                        "led_assumed_locked")}}
            if not emit_decision(a.tmpdir, payload):
                return 4
            return 0
    except TimeoutError as e:
        return fail(3, f"STALE {e}", ident, a.tmpdir)
    except (OSError, ValueError, KeyError, TypeError) as e:
        return fail(2, f"NO_RUN {e}", ident, a.tmpdir)


if __name__ == "__main__":
    raise SystemExit(main())
