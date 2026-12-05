#!/usr/bin/env python3
"""Resident pair capture client (Pi 상주 서버형, 로컬 테스트 가능).

ID큐 기반 BEFORE/AFTER 순차 촬영 + pair manifest 발행. 노트북 수동 순서
(run_pipe.run_pair_manual)와 동일한 단계 순서를 따른다:

  1. pair_id 1회 발급, before_id=<pair>.b / after_id=<pair>.a 파생, 전 과정 재사용
  2. BEFORE 촬영 (ID큐 요청 -> done 대기 -> still+boxes 보관)
  3. settle 대기 (락 없이)
  4. AFTER 촬영 (ID큐 요청 -> done 대기 -> still+boxes 보관)
  5. pair.<pair>.json + run.json(AFTER 호환 별칭) 원자적 발행

파일명 규격은 pair_capture.pair_paths와 동일:
  still.<pair>.before.jpg / still.<pair>.after.jpg /
  boxes.<pair>.after.json / boxes.<before_id>.json (교차 프레임 dedup용) /
  pair.<pair>.json / run.json

ID큐 추상화: CaptureQueue.capture(capture_id)가 스틸(BGR ndarray)과
박스 리스트를 반환. 실 Pi는 DirIdQueue(camera_server ID큐:
<qdir>/req.<id> -> <wdir>/still.<id>.jpg), 로컬 테스트는 FakeQueue.
동시 2요청 금지: capture는 순차 호출되며 앞 done 확인 전 다음 요청 없음.
각 단계 타임아웃 기본 10초. 실패는 PairCaptureError (legacy 폴백은 호출자 판단).
"""
from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

try:
    from .pair_capture import (build_pair_manifest, check_pair_id,
                               new_pair_id, pair_paths)
except ImportError:  # standalone / tests (conftest inserts pipe dir)
    from pair_capture import (build_pair_manifest, check_pair_id,
                              new_pair_id, pair_paths)

#: 단계별 ID큐 대기 상한 (A안: 각 단계 8~10초)
STEP_TIMEOUT_S = 10.0


class PairCaptureError(RuntimeError):
    """BEFORE/AFTER 촬영·검증·발행 실패. reason은 로그용 1줄 영문."""


class CaptureQueue:
    """ID큐 촬영 추상화. capture는 done 확인까지 블로킹한다."""

    def capture(self, capture_id: str, timeout_s: float = STEP_TIMEOUT_S):
        """Return (still_bgr, boxes). 실패 시 PairCaptureError."""
        raise NotImplementedError


class DirIdQueue(CaptureQueue):
    """Pi camera_server ID큐 클라이언트.

    <qdir>/req.<id> 기록 -> <wdir>/still.<id>.jpg (+boxes.<id>.json) 대기.
    서버 산출물은 그대로 두고, 메모리로 읽어 반환한다 (삭제·덮어쓰기 금지).
    """

    def __init__(self, qdir: str, wdir: str, poll_s: float = 0.2):
        self.qdir = Path(qdir)
        self.wdir = Path(wdir)
        self.poll_s = poll_s

    def capture(self, capture_id: str, timeout_s: float = STEP_TIMEOUT_S):
        check_pair_id(capture_id)
        try:
            self.qdir.mkdir(parents=True, exist_ok=True)
            (self.qdir / f"req.{capture_id}").write_text(capture_id + "\n")
        except OSError as e:
            raise PairCaptureError(f"REQ_WRITE_FAIL {capture_id}: {e}")
        still_p = self.wdir / f"still.{capture_id}.jpg"
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            try:
                if still_p.is_file() and still_p.stat().st_size > 0:
                    break
            except OSError:
                pass
            time.sleep(self.poll_s)
        else:
            raise PairCaptureError(f"STILL_TIMEOUT {capture_id}")
        import cv2
        still = cv2.imread(str(still_p))
        if still is None:
            raise PairCaptureError(f"STILL_UNREADABLE {capture_id}")
        boxes_p = self.wdir / f"boxes.{capture_id}.json"
        try:
            raw = json.loads(boxes_p.read_bytes())
            boxes = raw if isinstance(raw, list) else raw.get("boxes", [])
        except (OSError, ValueError):
            boxes = []
        return still, list(boxes)


class FakeQueue(CaptureQueue):
    """디렉토리 기반 가짜 큐 (로컬 테스트용). requests에 호출 순서 기록."""

    def __init__(self, before, after):
        """before/after: (still_bgr, boxes) 튜플."""
        self.slots = {"b": before, "a": after}
        self.requests: list = []

    def capture(self, capture_id: str, timeout_s: float = STEP_TIMEOUT_S):
        self.requests.append(capture_id)
        if not (capture_id.endswith(".b") or capture_id.endswith(".a")):
            raise PairCaptureError(f"BAD_CAPTURE_ID {capture_id!r}")
        still, boxes = self.slots["b" if capture_id.endswith(".b") else "a"]
        import numpy as np
        return np.array(still, copy=True), list(boxes)


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _atomic_write_jpg(path: Path, img) -> None:
    import cv2
    tmp = path.with_name(path.stem + ".tmp.jpg")
    if not cv2.imwrite(str(tmp), img):
        raise PairCaptureError(f"IMWRITE_FAIL {path}")
    os.replace(tmp, path)


@contextmanager
def _stage_lock(lock_path: str | None, timeout_s: float = 5.0):
    """단계별 pipeline_lock 보유 (settle 동안은 호출자가 벗어나 있음).

    lock_path None이면 로컬 모드: 락 없이 통과.
    """
    if lock_path is None:
        yield
        return
    import fcntl
    with open(lock_path, "a+") as stream:
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise PairCaptureError("LOCK_BUSY")
                time.sleep(0.01)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def run_resident_pair(queue: CaptureQueue, tmpdir: str,
                      delta_g: float | None = None, *,
                      pair_id: str | None = None,
                      weight_before: float = 0.0,
                      weight_after: float = 0.0,
                      forced_after: bool = False,
                      led_locked: bool | None = None,
                      degraded: list | None = None,
                      settle_s: float = 0.0,
                      timeout_s: float = STEP_TIMEOUT_S,
                      lock_path: str | None = None) -> dict:
    """ID큐 순차 촬영 후 pair manifest 발행. 성공 시 결과 dict 반환.

    반환: {"pair_id", "before_id", "after_id", "manifest", "paths"}.
    실패는 PairCaptureError (호출자가 legacy 단일 폴백 여부 판단).
    """
    import math
    if delta_g is not None and (not math.isfinite(delta_g) or delta_g < 0):
        raise PairCaptureError(f"BAD_DELTA_G {delta_g!r}")
    pid = pair_id or new_pair_id()
    check_pair_id(pid)
    pp = pair_paths(tmpdir, pid)
    before_id, after_id = pp["before_id"], pp["after_id"]

    # BEFORE (락 하 단계 보유)
    with _stage_lock(lock_path):
        before_still, before_boxes = queue.capture(before_id, timeout_s)
        t_before = time.time()
        _atomic_write_jpg(Path(pp["before_still"]), before_still)
        # 교차 프레임 dedup 입력: verdict._before_boxes가 읽는 경로
        _atomic_write_bytes(
            Path(tmpdir) / f"boxes.{before_id}.json",
            (json.dumps(before_boxes) + "\n").encode())
    before = {"run_id": before_id, "still": str(pp["before_still"]),
              "weight_g": weight_before, "t_capture": t_before}

    # settle: 락 없이 대기
    if settle_s > 0:
        time.sleep(settle_s)

    # AFTER + manifest (락 하 단계 보유)
    with _stage_lock(lock_path):
        after_still, after_boxes = queue.capture(after_id, timeout_s)
        t_after = time.time()
        if not t_after > t_before:
            raise PairCaptureError("STALE t_after <= t_before")
        _atomic_write_jpg(Path(pp["after_still"]), after_still)
        if isinstance(after_boxes, (bytes, str)):
            raw_boxes = (after_boxes if isinstance(after_boxes, bytes)
                         else after_boxes.encode())
        else:
            raw_boxes = (json.dumps(after_boxes) + "\n").encode()
        _atomic_write_bytes(Path(pp["after_boxes"]), raw_boxes)
        manifest = build_pair_manifest(
            pid, before,
            {"run_id": after_id, "t_capture": t_after,
             "still": str(pp["after_still"]),
             "boxes": str(pp["after_boxes"]),
             "weight_g": weight_after},
            delta_g, forced_after=forced_after,
            led_locked=led_locked, degraded=degraded)
        _atomic_write_bytes(
            Path(pp["pair_manifest"]),
            (json.dumps(manifest, indent=2) + "\n").encode())
        # AFTER 호환 별칭 (weight_trigger.run_after_stage와 동일 스키마)
        _atomic_write_bytes(
            Path(pp["run_alias"]),
            (json.dumps({"run_id": after_id, "t_capture": t_after,
                         "pair_id": pid}, indent=2) + "\n").encode())
    return {"pair_id": pid, "before_id": before_id, "after_id": after_id,
            "manifest": manifest,
            "paths": {k: str(v) for k, v in pp.items()}}
