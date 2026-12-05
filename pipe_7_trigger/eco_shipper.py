#!/usr/bin/env python3
"""Eco shipper: outbox -> 60s POST /api/v1/eco. stdlib only, Pi-portable.

Counting rules (Raspberry_Pi_분리수거_성공률_전송_구현_지시서):
- COMMITTED + accountable only. EMPTY_NOVEL/HOLD excluded.
- classes keys are "cls/final". battery -> both. dirty/general -> total only.
- Recounts all outboxes from scratch every cycle (lifetime cumulative).
"""
import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

RECYC = {"paper", "carton", "cup", "can", "glass", "pet", "plastic",
         "vinyl", "foam"}


def split_final(key):
    if "/" in key:
        cls, final = key.split("/", 1)
        return cls.strip(), final.strip()
    return key.strip(), ""


def is_correct(cls, final):
    if cls == "battery":
        return True, True
    if cls == "general":
        return True, False
    if cls not in RECYC:
        return False, False
    if "dirty" in final:
        return True, False
    return True, True


def count_outboxes(outbox_dir):
    total = correct = 0
    warned = []
    for p in sorted(Path(outbox_dir).glob("outbox.*.json")):
        try:
            payload = json.loads(p.read_bytes())
        except (OSError, ValueError):
            continue
        if payload.get("decision") != "COMMITTED":
            continue
        if payload.get("accountable") is not True:
            continue
        for key, n in (payload.get("classes") or {}).items():
            try:
                n = int(n)
            except (TypeError, ValueError):
                continue
            cls, final = split_final(str(key))
            t, c = is_correct(cls, final)
            if not t and not c:
                warned.append(key)
                continue
            total += n
            if c:
                correct += n
    return total, correct, warned


def load_state(state_path):
    try:
        return json.loads(Path(state_path).read_bytes())
    except (OSError, ValueError):
        return {}


def save_state(state_path, state):
    p = Path(state_path)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False))
    os.replace(tmp, p)


def build_body(cfg, total, correct, window_end, quality):
    return {
        "schema_version": 2,
        "robot_id": cfg["robot_id"],
        "observed_at": datetime.now().astimezone().isoformat(
            timespec="seconds"),
        "window_start": cfg["window_start"],
        "window_end": window_end,
        "source": "rpi-sorter",
        "evaluation_method": "ai_bin_inspection",
        "verified_correct_count": correct,
        "verified_total_count": total,
        "quality": quality,
    }


def send(cfg, body):
    req = urllib.request.Request(
        cfg["endpoint"], data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["token"]},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()[:500].decode("utf-8", "replace")
    except Exception as e:
        return -1, f"{type(e).__name__}: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="eco_config.json")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text())
    outbox = Path(cfg["outbox_dir"])
    state = load_state(cfg["state_path"])
    if "window_start" not in state:
        state["window_start"] = datetime.now().astimezone().isoformat(
            timespec="seconds")
        save_state(cfg["state_path"], state)
    cfg = dict(cfg, window_start=state["window_start"])
    while True:
        total, correct, warned = count_outboxes(outbox)
        for w in warned:
            print(f"WARN unknown final: {w}", flush=True)
        window_end = datetime.now().astimezone().isoformat(timespec="seconds")
        quality = "ok"
        try:
            latest = max(p.stat().st_mtime
                         for p in outbox.glob("still.*.jpg"))
            if time.time() - latest > 60:
                quality = "camera_stale"
        except ValueError:
            pass
        body = build_body(cfg, total, correct, window_end, quality)
        status, resp = send(cfg, body)
        print(f"POST total={total} correct={correct} q={quality} "
              f"-> {status} {resp[:120]}", flush=True)
        if a.once:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
