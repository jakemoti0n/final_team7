#!/usr/bin/env python3
"""Before/after pair manifest helpers; single pair_id per physical event.

Contract (from 4-agent review 2026-11-11):
- pair_id issued once at BEFORE, all retries reuse it; per-attempt run_ids derived.
- Artifacts: still.<pair>.before.jpg + still.<pair>.after.jpg + boxes.<pair>.after.json
- No boxes.*.before.json (saves YOLO call on background).
- Pair manifest /tmp/pair.<pair>.json is the sole VERIFY input; /tmp/run.json
  kept as AFTER-compatible alias {run_id:<pair>.a, t_capture, pair_id}.
- Slots UNIQUE(pair_id, phase); result UNIQUE(pair_id). Same key+same content
  returns prior success; same key+different content is a conflict (no overwrite).
- Locking: pipeline_lock is held per stage (BEFORE capture, AFTER+VERIFY),
  NOT continuously across the settle window (settle lasts up to 10s; holding
  the lock would stall all other launchers). Operational premise: no manual
  runs or camera reconfig during an open pair. Manual launchers must use
  run_pipe.py (same lock), never raw scripts.
"""
import json
import re
import time
from pathlib import Path

PAIR_RE = re.compile(r"^[A-Za-z0-9][\w.-]{0,63}$")


def new_pair_id(prefix="pair") -> str:
    """Collision-resistant pair id: YYYYMMDD-HHMMSS-microsec-pid."""
    return f"{prefix}-{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time_ns() % 1_000_000):06d}-{__import__('os').getpid()}"


def check_pair_id(pair_id: str) -> str:
    if not isinstance(pair_id, str) or not PAIR_RE.fullmatch(pair_id):
        raise ValueError(f"Unsafe pair_id: {pair_id!r}")
    return pair_id


def pair_paths(tmpdir: str, pair_id: str) -> dict:
    """Return canonical artifact paths for a pair."""
    check_pair_id(pair_id)
    base = Path(tmpdir)
    return {
        "pair_manifest": base / f"pair.{pair_id}.json",
        "run_alias": base / "run.json",
        "before_still": base / f"still.{pair_id}.before.jpg",
        "after_still": base / f"still.{pair_id}.after.jpg",
        "after_boxes": base / f"boxes.{pair_id}.after.json",
        "before_id": f"{pair_id}.b",
        "after_id": f"{pair_id}.a",
    }


def build_pair_manifest(pair_id: str, before: dict, after: dict,
                        delta_g: float | None, forced_after: bool = False,
                        led_locked: bool | None = None,
                        degraded: list | None = None) -> dict:
    """Assemble pair manifest; caller fills before/after dicts with run_id,
    t_capture, still, weight_g (+boxes for after). Capture conditions that
    the verdict novelty gate needs (forced_after, led_locked, degraded) are
    stored in the AFTER slot. Raises on bad ordering.

    led_locked=None (default) OMITS the key: LED/exposure lock code does not
    exist yet, and verdict treats a missing key as locked (optimistic) while
    recording the assumption in evidence. Pass an explicit bool once the
    lock actuator lands; False blocks the pair as DISTURBANCE.
    """
    check_pair_id(pair_id)
    if not (isinstance(before.get("t_capture"), (int, float))
            and isinstance(after.get("t_capture"), (int, float))):
        raise ValueError("t_capture missing in before/after")
    if not after["t_capture"] > before["t_capture"]:
        raise ValueError("t_after must exceed t_before")
    if before.get("run_id") == after.get("run_id"):
        raise ValueError("before/after run_ids must differ")
    after = dict(after)
    after["forced_after"] = bool(forced_after)
    if led_locked is not None:
        after["led_locked"] = bool(led_locked)
    after["degraded"] = list(degraded or [])
    return {
        "pair_id": pair_id,
        "before": before,
        "after": after,
        # None = weight unknown (manual/visual-only tuning): the novelty
        # gate passes visual matches through without a weight threshold.
        "delta_g": None if delta_g is None else float(delta_g),
        "forced_after": bool(forced_after),
        "led_locked": None if led_locked is None else bool(led_locked),
    }


def validate_pair_manifest(record: dict, paths: dict) -> None:
    """Check manifest/artifact binding: existence, size, ids, ordering."""
    pair_id = check_pair_id(record.get("pair_id", ""))
    before, after = record["before"], record["after"]
    if before["run_id"] != paths["before_id"] or after["run_id"] != paths["after_id"]:
        raise ValueError("run_id does not derive from pair_id")
    if not after["t_capture"] > before["t_capture"]:
        raise ValueError("t_after must exceed t_before")
    for key in ("before_still", "after_still", "after_boxes"):
        p = Path(paths[key])
        st = p.stat()
        if not p.is_file() or st.st_size == 0:
            raise ValueError(f"Missing artifact: {p}")
    json.loads(Path(paths["after_boxes"]).read_bytes())
