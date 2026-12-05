#!/usr/bin/env python3
"""Eco shipper: outbox -> 60s POST /api/v1/eco. stdlib only, Pi-portable.

Counting rules (Raspberry_Pi_분리수거_성공률_전송_구현_지시서):
- COMMITTED + accountable only. EMPTY_NOVEL/HOLD excluded.
- classes keys are "cls/final". battery -> both. dirty/general -> total only.
- Recounts all outboxes from scratch every cycle (lifetime cumulative).
- schema_version 3 adds bin_fill (fill_level.py state, outbox/fill_state.json).
  If the server is older and rejects v3 (422), falls back to v2 and retries v3
  every FALLBACK_S, so the Pi works before and after the server update.
"""
import argparse
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

RECYC = {"paper", "carton", "cup", "can", "glass", "pet", "plastic",
         "vinyl", "foam"}

# camera_server.py가 촬영마다 ts를 고쳐 쓰는 상태 파일. fallback_loop_B가
# 10초마다 촬영하므로 60초 넘게 그대로면 카메라나 루프가 멈춘 것이다.
CAM_STATUS = "/tmp/cam_status.json"
CAM_STALE_S = 60

FILL_LEVELS = ("empty", "filling", "near_full")
FALLBACK_S = 600


def bin_fill(state_path):
    """fill_level.py가 판정 때마다 쓰는 상태 → 계약의 bin_fill. 없거나 이상하면 None(모름)."""
    p = Path(state_path)
    try:
        st = json.loads(p.read_bytes())
        mtime = p.stat().st_mtime
    except (OSError, ValueError):
        return None
    if not isinstance(st, dict) or st.get("level") not in FILL_LEVELS:
        return None
    smooth = st.get("smooth")
    if isinstance(smooth, bool) or not isinstance(smooth, (int, float)) \
            or not 0 <= smooth <= 100:
        smooth = None
    measured = datetime.fromtimestamp(mtime).astimezone().isoformat(
        timespec="seconds")
    return {"level": st["level"], "smooth": smooth, "measured_at": measured}


def contract_rejected(status, resp):
    """서버가 v3 모양을 몰라 거부했는가 (예전 서버). 누적 역행 등 다른 422는 아님."""
    return status == 422 and ("schema_version" in resp or "bin_fill" in resp
                              or "Fields do not match" in resp)


def camera_quality(status_path, now=None):
    """카메라가 최근에 찍었으면 "ok", 아니면 "camera_stale"."""
    now = time.time() if now is None else now
    try:
        st = json.loads(Path(status_path).read_bytes())
        ts = float(st["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        return "camera_stale"
    if st.get("state") != "ready" or now - ts > CAM_STALE_S:
        return "camera_stale"
    return "ok"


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


def build_body(cfg, total, correct, window_end, quality, fill=False):
    body = {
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
    if fill is not False:
        body["schema_version"] = 3
        body["bin_fill"] = fill
    return body


def send(cfg, body):
    req = urllib.request.Request(
        cfg["endpoint"], data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": "Bearer " + cfg["token"]},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read()[:500].decode("utf-8", "replace")
    except urllib.error.HTTPError as e:     # 401·422 등: 코드와 서버 설명을 남긴다
        return e.code, e.read()[:500].decode("utf-8", "replace")
    except Exception as e:
        return -1, f"{type(e).__name__}: {e}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="eco_config.json")
    ap.add_argument("--once", action="store_true")
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text())
    token = str(cfg.get("token", "")).strip()
    if not token or token.startswith("PUT_") or " " in token:
        raise SystemExit(f"{a.config}: token이 비어 있습니다. ECO_TOKEN 값을 넣으세요.")
    outbox = Path(cfg["outbox_dir"])
    state = load_state(cfg["state_path"])
    if "window_start" not in state:
        state["window_start"] = datetime.now().astimezone().isoformat(
            timespec="seconds")
        save_state(cfg["state_path"], state)
    cfg = dict(cfg, window_start=state["window_start"])
    fill_path = cfg.get("fill_state", str(outbox / "fill_state.json"))
    v3_after = 0.0          # 이 시각 전에는 v2로 (예전 서버가 v3를 거부한 뒤)
    while True:
        total, correct, warned = count_outboxes(outbox)
        for w in warned:
            print(f"WARN unknown final: {w}", flush=True)
        window_end = datetime.now().astimezone().isoformat(timespec="seconds")
        quality = camera_quality(cfg.get("camera_status", CAM_STATUS))
        fill = bin_fill(fill_path) if time.time() >= v3_after else False
        body = build_body(cfg, total, correct, window_end, quality, fill)
        status, resp = send(cfg, body)
        if fill is not False and contract_rejected(status, resp):
            print(f"WARN server rejected v3 ({resp[:120]}); "
                  f"sending v2 for {FALLBACK_S}s", flush=True)
            v3_after = time.time() + FALLBACK_S
            fill = False
            body = build_body(cfg, total, correct, window_end, quality)
            status, resp = send(cfg, body)
        level = "-" if fill is False else (fill or {}).get("level", "none")
        print(f"POST total={total} correct={correct} q={quality} "
              f"fill={level} -> {status} {resp[:120]}", flush=True)
        if a.once:
            break
        time.sleep(60)


if __name__ == "__main__":
    main()
