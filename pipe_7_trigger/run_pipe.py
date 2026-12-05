#!/usr/bin/env python3
"""Run detect -> verdict under the shared orchestration lock.

Pi manual execution (never run detect_one.py directly; use run_pipe.py):
  /home/automaton/venv_onnx/bin/python /home/automaton/pipe/7_trigger/run_pipe.py --config /home/automaton/pipe/7_trigger/config.json
  /home/automaton/venv_onnx/bin/python /home/automaton/pipe/7_trigger/run_pipe.py --config /home/automaton/pipe/7_trigger/config.json --timeout-s 60

Every launcher must hold paths.pipeline_lock across detect and verdict.
This lock is separate from the child scripts' internal locks. Exit codes:
0 success, 2 NO_RUN/contract error, 3 STALE, 5 LOCK_BUSY (retry later).
"""

import argparse
import json
from datetime import datetime, timezone
import shutil
import gzip
import logging
import math
import os
from pathlib import Path
import signal
import subprocess
import threading
import time

# Nextion 결과 노출 후 대기 복귀까지 대기 (초)
RESULT_IDLE_S = 3.0
# 분류 종료 후 결과 페이지 노출까지 대기 (초): 고민→결과 사이 호흡
RESULT_DELAY_S = 2.0

if __package__:
    from .pair_capture import (build_pair_manifest, new_pair_id,
                               pair_paths)
    from .weight_trigger import (
        exclusive_lock, load_config, manifest_snapshot, run_command)
else:
    from pair_capture import (build_pair_manifest, new_pair_id,
                              pair_paths)
    from weight_trigger import (
        exclusive_lock, load_config, manifest_snapshot, run_command)


LOG = logging.getLogger("run_pipe")
DEFAULT_CONFIG = Path(__file__).with_name("config.json")

try:
    import nextion_flow as NX
except ImportError:  # Nextion 미설치 환경에서도 파이프라인 정상 동작
    NX = None


def nx_show(fn_name, *args):
    """Nextion 표시. 실패해도 파이프라인에 영향 없음."""
    if NX is None:
        return
    try:
        if getattr(NX, fn_name)(*args) is False:
            LOG.warning("NEXTION_SEND_FAIL %s", fn_name)
    except Exception as e:  # noqa: BLE001 - 표시 실패는 무시
        LOG.warning("NEXTION_SKIP %s: %s", fn_name, e)


def detect_supports_phase(config) -> bool:
    """Probe detect --help for '--phase' so old Pi scripts keep working.

    Future detect_one.py takes --phase before|after; current Pi scripts do
    not. Probe once per invocation with a short timeout; any probe failure
    means legacy mode (no --phase flag).
    """
    try:
        probe = subprocess.run(
            [config["paths"]["python"], config["paths"]["detect"], "--help"],
            cwd=config["paths"]["cwd"], timeout=10,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return "--phase" in (probe.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def run_pair_manual(config, stop, phase: str, pair_id: str | None,
                    delta_g: float | None = None):
    """Manual BEFORE/AFTER pair capture for field tuning (no daemon).

    --phase before [--pair-id]: detect-only still, writes
      /tmp/pair.<id>.before.json {pair_id, still, t_capture} and prints it.
    --phase after --pair-id ID [--delta-g G]: detect-only after still+boxes,
      builds /tmp/pair.<id>.json from the before-record, runs strict verdict,
      prints RESULT. delta None = weight-unknown pass-through (visual-only
      tuning, mask/IoU gate still applies); explicit finite delta >= 0
      additionally enforces the weight gate.
    Requires pair-enabled detect; otherwise exit 2 (no silent fallback).
    """
    import os
    if pair_id is not None and (
            pair_id.endswith(".before") or "/" in pair_id
            or "\\" in pair_id):
        LOG.error("CONTRACT_ERROR: reserved pair_id %r "
                  "(must not end with .before or contain slashes)", pair_id)
        return 2
    if delta_g is not None and (not math.isfinite(delta_g) or delta_g < 0):
        LOG.error("CONTRACT_ERROR: --delta-g must be a finite "
                  "non-negative number")
        return 2
    paths = config["paths"]
    tmpdir = str(Path(paths["run_manifest"]).parent)
    if not config.get("_supports_phase"):
        LOG.error("CONTRACT_ERROR: manual pair requires pair-enabled "
                  "detect (--phase support); refusing plain capture")
        return 2
    try:
        with exclusive_lock(paths["pipeline_lock"],
                            config["timeouts"]["pipeline_lock_s"]):
            sub_timeout = config["timeouts"]["subprocess_s"]
            if phase == "before":
                pid = pair_id or new_pair_id()
                env = os.environ.copy()
                env["PAIR_ID"] = pid
                env["PIPE_RUN_ID"] = pid + ".b"
                proc = subprocess.run(
                    [paths["python"], paths["detect"], "--phase", "before"],
                    cwd=paths["cwd"], env=env, timeout=sub_timeout,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True)
                if proc.returncode:
                    LOG.error("NO_RUN: before detect exit=%s\n%s",
                              proc.returncode, proc.stdout)
                    return 2
                still = pair_paths(tmpdir, pid)["before_still"]
                st = Path(still)
                if not st.is_file() or st.stat().st_size == 0:
                    LOG.error("NO_RUN: missing %s", still)
                    return 2
                rec = {"pair_id": pid, "still": str(still),
                       "t_capture": time.time(), "run_id": pid + ".b"}
                bp = Path(tmpdir) / f"pair.{pid}.before.json"
                bp.write_text(json.dumps(rec, indent=2) + "\n")
                print(json.dumps(rec), flush=True)
                return 0
            # phase == "after"
            if not pair_id:
                LOG.error("CONTRACT_ERROR: --phase after needs --pair-id")
                return 2
            brec_p = Path(tmpdir) / f"pair.{pair_id}.before.json"
            try:
                before = json.loads(brec_p.read_bytes())
                if before.get("pair_id") != pair_id or not all(
                        k in before for k in ("still", "t_capture", "run_id")):
                    raise ValueError("before record mismatch/ incomplete")
            except (OSError, ValueError) as e:
                LOG.error("CONTRACT_ERROR: no before record %s: %s",
                          brec_p, e)
                return 2
            env = os.environ.copy()
            env["PAIR_ID"] = pair_id
            env["PIPE_RUN_ID"] = pair_id + ".a"
            proc = subprocess.run(
                [paths["python"], paths["detect"], "--phase", "after"],
                cwd=paths["cwd"], env=env, timeout=sub_timeout,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True)
            if proc.returncode:
                LOG.error("NO_RUN: after detect exit=%s\n%s",
                          proc.returncode, proc.stdout)
                return 2
            pp = pair_paths(tmpdir, pair_id)
            for key in ("after_still", "after_boxes"):
                p = Path(pp[key])
                if not p.is_file() or p.stat().st_size == 0:
                    LOG.error("NO_RUN: missing %s", p)
                    return 2
            manifest = build_pair_manifest(
                pair_id, {"run_id": pair_id + ".b",
                          "still": before["still"],
                          "weight_g": 0.0,
                          "t_capture": before["t_capture"]},
                {"run_id": pp["after_id"], "t_capture": time.time(),
                 "still": str(pp["after_still"]),
                 "boxes": str(pp["after_boxes"]),
                 "weight_g": 0.0}, delta_g)
            mp = Path(pp["pair_manifest"])
            mtmp = mp.with_name(mp.name + ".tmp")
            mtmp.write_bytes((json.dumps(manifest, indent=2) + "\n").encode())
            os.replace(mtmp, mp)
            vcmd = [paths["python"], paths["verdict"],
                    "--tmpdir", tmpdir,
                    "--out-root", str(Path(paths["cwd"]) / "5_verdict")]
            for md in config.get("_model_dirs", []):
                vcmd += ["--model-dir", md]
            v = subprocess.run(vcmd, cwd=paths["cwd"],
                               env={**os.environ,
                                    "PIPE_RUN_ID": pair_id + ".a"},
                               timeout=config["timeouts"]["subprocess_s"],
                               stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True)
            print(v.stdout, flush=True)
            return v.returncode
    except subprocess.TimeoutExpired:
        LOG.error("NO_RUN: manual pair step timed out")
        return 2
    except TimeoutError as e:
        # exclusive_lock contention: match run_pipeline's LOCK_BUSY=5.
        LOG.warning("LOCK_BUSY: %s; retry after the lock clears", e)
        return 5
    except OSError as e:
        LOG.error("NO_RUN/CONTRACT_ERROR: %s", e)
        return 2


"""Append one events.jsonl line for a finished run (Pi Drone). Dry-run included."""

import gzip
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def build_line(run_id, payload, boxes, zero, still_path, ts=None):
    saved = payload.get("saved") or []
    kept_idx = set()
    for s in saved:
        base = os.path.basename(str(s))
        parts = base.split("_")
        if len(parts) > 1 and parts[1].isdigit():
            kept_idx.add(int(parts[1]))
    skipped = []
    top = None
    for i, b in enumerate(boxes or []):
        key = f"{b.get('cls')}:{b.get('conf')}"
        if top is None or (b.get("conf") or 0) > (top[1] or 0):
            top = (b.get("cls"), b.get("conf"))
        if i not in kept_idx:
            skipped.append(key)
    ev = payload.get("evidence") or {}
    return {
        "run_id": run_id,
        "ts": ts or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "delta_g": ev.get("delta_g"),
        "zero_counts": zero,
        "n_yolo": len(boxes or []),
        "top_yolo": f"{top[0]}:{top[1]}" if top else "none",
        "mask_frac": ev.get("mask_frac"),
        "max_iou": ev.get("max_iou"),
        "decision": payload.get("decision"),
        "accountable": payload.get("accountable"),
        "empty_reason": payload.get("empty_reason", payload.get("reason")),
        "classes": payload.get("classes") or {},
        "saved_count": len(saved),
        "skipped": skipped,
        "still_path": still_path,
    }


def append_event(log_path, line, max_bytes=10_000_000, keep=3):
    log_path = Path(log_path)
    data = (json.dumps(line, ensure_ascii=False) + "\n").encode()
    if log_path.exists() and log_path.stat().st_size + len(data) > max_bytes:
        for i in range(keep - 1, 0, -1):
            src = Path(str(log_path) + f".{i}.gz")
            if src.exists():
                shutil.move(str(src), str(log_path) + f".{i + 1}.gz")
        with open(log_path, "rb") as f, gzip.open(
            str(log_path) + ".1.gz", "wb"
        ) as g:
            shutil.copyfileobj(f, g)
        log_path.unlink()
    with open(log_path, "ab") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    return line




def run_pipeline(config, stop, phase: str | None = None):
    """Preserve the trigger's run binding and classify manual-run failures."""
    paths = config["paths"]
    stage = "pipeline_lock"
    try:
        with exclusive_lock(paths["pipeline_lock"],
                            config["timeouts"]["pipeline_lock_s"]):
            stage = "previous manifest"
            manifest = Path(paths["run_manifest"])
            previous = manifest.read_bytes() if manifest.exists() else None
            try:
                previous_id = (json.loads(previous).get("run_id")
                               if previous else None)
            except (ValueError, AttributeError):
                previous_id = None

            if stop.is_set():
                raise InterruptedError("Stopping before detect")
            stage = "detect"
            started = time.time()
            if phase is None and config.get("use_cam_server", False):
                # N10 camera leg: resident camera_server owns the IMX500.
                # Direct detect_one.py is BUSY while the server lives.
                from cam_client import capture_via_server
                capture_via_server(config, stop)
            else:
                detect_cmd = [paths["python"], paths["detect"]]
                if phase in ("before", "after"):
                    # Explicit-only: never auto-probe stock Pi detect, whose
                    # --help starts a REAL capture (it parses no args).
                    if not config.get("_supports_phase"):
                        if phase == "before":
                            LOG.warning("LEGACY_DETECT: pair disabled; "
                                        "before runs as plain still capture")
                        else:
                            LOG.error("CONTRACT_ERROR: --phase after requires "
                                      "trigger.pair_enabled=true and Pi --phase")
                            return 2
                    else:
                        detect_cmd = detect_cmd + ["--phase", phase]
                run_command(detect_cmd, config, stop)

            stage = "detect manifest"
            record, snapshot = manifest_snapshot(config)
            if (record["run_id"] == previous_id
                    or float(record["t_capture"]) < started - 1.0
                    or float(record["t_capture"]) > time.time() + 1.0):
                LOG.error("STALE: detect did not publish a fresh run_id")
                return 3
            if stop.is_set():
                raise InterruptedError("Stopping before verdict")

            nx_show("show_processing")
            stage = "verdict"
            tmpdir = str(Path(paths["run_manifest"]).parent)
            outbox_dir = Path(paths["cwd"]) / "7_trigger" / "outbox"
            vcmd = [paths["python"], paths["verdict"],
                    "--tmpdir", tmpdir, "--allow-legacy",
                    "--out-root", str(Path(paths["cwd"]) / "5_verdict"),
                    "--outbox-dir", str(outbox_dir)]
            for md in config.get("_model_dirs", []):
                vcmd += ["--model-dir", md]
            run_command(vcmd, config, stop,
                        record["run_id"])
            stage = "verdict manifest"
            after, after_snapshot = manifest_snapshot(config)
            if after["run_id"] != record["run_id"]:
                LOG.error("CONTRACT_ERROR: run_id changed during verdict "
                          "(%s -> %s)", record["run_id"], after["run_id"])
                nx_show("show_idle")
                return 2
            # NOTE: 스냅샷 동일성은 요구하지 않음. verdict가 boxes 정규화
            # rewrite로 mtime/ino를 갱신하므로 strict 비교는 COMMITTED를
            # 전부 CONTRACT_ERROR로 떨어뜨린다 (2026-12-04). 존재+비어있지
            # 않음만 확인.
            for _key in ("boxes_template", "still_template"):
                _p = Path(paths[_key].format(run_id=record["run_id"]))
                try:
                    if not _p.is_file() or _p.stat().st_size == 0:
                        raise OSError("missing artifact: %s" % _p)
                except OSError as _e:
                    LOG.error("CONTRACT_ERROR: %s", _e)
                    nx_show("show_idle")
                    return 2
            # Surface the verdict RESULT (decision/accountable), not just
            # the exit code: exit 0 covers both COMMITTED and EMPTY_NOVEL.
            try:
                outbox_name = f"outbox.{record['run_id']}.json"
                outbox = outbox_dir / outbox_name
                try:
                    raw = outbox.read_bytes()
                except FileNotFoundError:
                    # Older verdict versions publish beside run_manifest.
                    outbox = Path(tmpdir) / outbox_name
                    raw = outbox.read_bytes()
                payload = json.loads(raw)
                if payload.get("id") != record["run_id"]:
                    raise ValueError("RESULT id does not match run_id: "
                                     f"{payload.get('id')}")
                if not isinstance(payload.get("accountable"), bool):
                    raise ValueError("RESULT missing accountable flag")
                print(f"RESULT decision={payload.get('decision')} "
                      f"accountable={payload.get('accountable')} "
                      f"reason={payload.get('reason')}", flush=True)
            except (OSError, ValueError) as e:
                LOG.error("CONTRACT_ERROR: RESULT outbox unreadable, "
                          "save state uncertain — inspect sorted/ before "
                          "retry: %s", e)
                nx_show("show_idle")
                return 2
            append_event(
                Path(paths["cwd"]) / "7_trigger" / "events.jsonl",
                build_line(
                    record["run_id"], payload,
                    json.loads((Path(tmpdir) / (
                        f"boxes.{record['run_id']}.json")).read_bytes()),
                    (lambda p: (json.loads(p.read_bytes()).get(
                        "empty_zero") if p.exists() else None))(
                        Path(paths["state"])),
                    str(Path(tmpdir) / (
                        f"still.{record['run_id']}.jpg"))))
            # Nextion 결과 표시: 분류 종료 후 RESULT_DELAY_S초 뒤 노출.
            # 최상위 신뢰도 박스 기준, 0건이면 틀림(3번).
            # 결과 노출 후 RESULT_IDLE_S초 뒤 대기 화면으로 복귀 (2026-12-04).
            time.sleep(RESULT_DELAY_S)
            try:
                boxes = json.loads((Path(tmpdir) / (
                    f"boxes.{record['run_id']}.json")).read_bytes())
                if boxes:
                    top = max(boxes, key=lambda b: float(b.get("conf", 0)))
                    cls = top.get("cls", 10)
                    if isinstance(cls, str):
                        try:
                            cls = ["paper", "carton", "cup", "can", "glass",
                                   "pet", "plastic", "vinyl", "foam",
                                   "battery", "general"].index(cls)
                        except ValueError:
                            cls = 10
                    nx_show("show_result", int(cls))
                else:
                    nx_show("show_wrong")
                time.sleep(RESULT_IDLE_S)
                nx_show("show_idle")
            except (OSError, ValueError, KeyError, TypeError) as e:
                LOG.warning("NEXTION_SKIP result: %s", e)
                nx_show("show_wrong")
                time.sleep(RESULT_IDLE_S)
                nx_show("show_idle")
            print(record["run_id"], flush=True)
            return 0
    except subprocess.CalledProcessError as error:
        # verdict 단계 이후 실패(HOLD exit 4 포함)도 고민 화면에 방치하지 말고 대기로 복귀.
        if stage in ("verdict", "verdict manifest"):
            nx_show("show_idle")
        if error.returncode == 5:
            LOG.warning("LOCK_BUSY: %s exit=5; 실행을 연기합니다. "
                        "잠금이 해제된 뒤 재시도하세요.", stage)
            return 5
        # Preserve verdict's own codes (2/3/4/6) instead of collapsing to 2:
        # 2 contract, 3 STALE, 4 nothing-saved/uncertain, 6 NO_STILL (Pi).
        # Upstream needs the distinction for retry policy.
        label = {2: "CONTRACT_ERROR", 3: "STALE",
                 4: "HOLD_UNCERTAIN", 5: "LOCK_BUSY",
                 6: "NO_STILL"}.get(error.returncode, "NO_RUN")
        LOG.error("%s: %s exit=%s", label, stage, error.returncode)
        return error.returncode if error.returncode in (2, 3, 4, 6) else 2
    except TimeoutError as error:
        if stage == "pipeline_lock":
            LOG.warning("LOCK_BUSY: %s; 실행을 연기합니다. "
                        "잠금이 해제된 뒤 재시도하세요.", error)
            return 5
        LOG.error("NO_RUN: %s: %s", stage, error)
        return 2
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        LOG.error("NO_RUN/CONTRACT_ERROR: %s: %s", stage, error)
        return 2


def main():
    """Load the shared config and translate shutdown into child-group cleanup."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="공유 설정 파일 (기본: %(default)s)")
    parser.add_argument("--timeout-s", type=float,
                        help="각 subprocess 제한시간 덮어쓰기 (기본: config 값)")
    parser.add_argument("--phase", choices=("before", "after"),
                        help="쌍 촬영 단계: before=촬영만+before 기록, "
                             "after=촬영+pair manifest+strict verdict "
                             "(--pair-id 필수, 데몬 없이 현장 튜닝용)")
    parser.add_argument("--pair-id", default=None,
                        help="수동 쌍 ID (before 생략 시 자동 발급, "
                             "after는 필수)")
    parser.add_argument("--delta-g", type=float, default=None,
                        help="수동 after의 무게 증가량 (미지정 시 0.0 → "
                             "무게 게이트는 EMPTY, 영상 매칭만 확인)")
    parser.add_argument("--model-dir", action="append", default=None,
                        help="verdict 헤드 검색 디렉토리, 순서대로 탐색. "
                             "기본값은 config paths.model_dirs")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        config = load_config(args.config)
        if config["paths"]["cwd"] != "/home/automaton/pipe":
            raise ValueError("paths.cwd must be /home/automaton/pipe")
        if args.timeout_s is not None:
            if not math.isfinite(args.timeout_s) or args.timeout_s <= 0:
                raise ValueError("--timeout-s must be finite and positive")
            config["timeouts"]["subprocess_s"] = args.timeout_s
        config["_model_dirs"] = (
            [str(p) for p in args.model_dir] if args.model_dir
            else [str(p) for p in config["paths"].get("model_dirs", [])])
        # Same explicit rule as the daemon: never auto-probe stock detect.
        config["_supports_phase"] = bool(
            config["trigger"].get("pair_enabled", False))
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        LOG.error("NO_RUN/CONTRACT_ERROR: config: %s", error)
        return 2

    stop = threading.Event()

    def request_stop(signum, frame):
        """Let run_command kill and reap its process group before unlocking."""
        stop.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    if args.phase in ("before", "after"):
        return run_pair_manual(config, stop, args.phase, args.pair_id,
                               args.delta_g)
    return run_pipeline(config, stop, args.phase)


if __name__ == "__main__":
    raise SystemExit(main())
