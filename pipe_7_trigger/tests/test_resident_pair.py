"""Resident pair (pair_resident + verdict_pair) tests — local, no Pi.

FakeQueue로 ID큐를 대체: 디렉토리 기반 가짜 큐와 동일한 추상화
(CaptureQueue.capture) 경유. 실 Pi에서는 DirIdQueue로 교체.
"""
import json
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

import pair_resident
import verdict
import verdict_pair
from pair_capture import pair_paths, validate_pair_manifest
from pair_resident import FakeQueue, PairCaptureError, run_resident_pair

REPO = Path(__file__).resolve().parent.parent.parent
MODELS = [str(REPO / "onnx224_retrain" / "model"),
          str(REPO / "onnx224" / "model")]

BG = np.full((480, 640, 3), 200, dtype=np.uint8)


def square():
    f = BG.copy()
    f[100:200, 100:200] = 255
    return f


CAN_BOX = [{"cls": "can", "conf": 0.95,
            "x1": 90 / 640, "y1": 100 / 480,
            "x2": 210 / 640, "y2": 200 / 480}]


def capture_pair(tmp_path, before=(None, None), after=(None, None),
                 delta_g=1000.0, **kw):
    b_img, b_boxes = before
    a_img, a_boxes = after
    q = FakeQueue((b_img if b_img is not None else BG.copy(), b_boxes or []),
                  (a_img if a_img is not None else square(), a_boxes or []))
    res = run_resident_pair(q, str(tmp_path), delta_g, **kw)
    return q, res


def test_manifest_schema_files_and_validate(tmp_path):
    q, res = capture_pair(tmp_path, after=(None, CAN_BOX))
    pid = res["pair_id"]
    pp = pair_paths(str(tmp_path), pid)
    # 파일명 규격: pair_capture와 동일 5종
    for key in ("pair_manifest", "before_still", "after_still",
                "after_boxes"):
        p = Path(pp[key])
        assert p.is_file() and p.stat().st_size > 0, key
    # dedup 입력 보관
    bb = tmp_path / f"boxes.{pid}.b.json"
    assert bb.is_file() and json.loads(bb.read_bytes()) == []
    # run.json AFTER 호환 별칭
    alias = json.loads(Path(pp["run_alias"]).read_bytes())
    assert alias["run_id"] == pid + ".a" and alias["pair_id"] == pid
    # manifest 스키마: run_id 파생 + 순서 + 검증 통과
    m = res["manifest"]
    assert m["pair_id"] == pid
    assert m["before"]["run_id"] == pid + ".b"
    assert m["after"]["run_id"] == pid + ".a"
    assert m["after"]["t_capture"] > m["before"]["t_capture"]
    assert m["delta_g"] == 1000.0
    validate_pair_manifest(m, pp)


def test_sequential_order_and_id_reuse(tmp_path):
    q, res = capture_pair(tmp_path, after=(None, CAN_BOX))
    pid = res["pair_id"]
    # BEFORE -> AFTER 순차, 동시 2요청 없음. pair_id 1회 발급 후 재사용.
    assert q.requests == [pid + ".b", pid + ".a"]
    assert res["before_id"] == pid + ".b"
    assert res["after_id"] == pid + ".a"


def test_strict_committed_e2e_outbox_schema(tmp_path):
    _, res = capture_pair(tmp_path, after=(None, CAN_BOX))
    pid = res["pair_id"]
    rc = verdict_pair.run_strict_pair(str(tmp_path), pid,
                                      out_root=tmp_path, model_dirs=MODELS)
    assert rc == 0
    ob = json.loads((tmp_path / f"outbox.{pid}.a.json").read_text())
    # outbox 스키마: verdict.py와 동일 envelope
    assert ob["id"] == pid + ".a"
    assert ob["decision"] == "COMMITTED" and ob["accountable"] is True
    assert isinstance(ob["saved"], list) and len(ob["saved"]) == 1
    assert Path(ob["saved"][0]).is_file()
    assert ob["reason"] == "ok" and ob["empty_reason"] == "COMMITTED"
    assert ob["classes"] == {"can/dirty": 1}
    assert "fill_pct" in ob  # B안: COMMITTED에만 선택 추가
    assert ob["fill_pct"] is None or isinstance(ob["fill_pct"],
                                               (int, float))
    ev = ob["evidence"]
    for key in ("mask_frac", "max_iou", "n_boxes_after", "delta_g",
                "forced_after", "led_unlocked", "led_assumed_locked"):
        assert key in ev, key


def test_strict_broken_manifest_hold_no_fallback(tmp_path):
    _, res = capture_pair(tmp_path, after=(None, CAN_BOX))
    pid = res["pair_id"]
    (tmp_path / f"still.{pid}.after.jpg").unlink()  # 산출물 파손
    rc = verdict_pair.run_strict_pair(str(tmp_path), pid,
                                      out_root=tmp_path, model_dirs=MODELS)
    assert rc == 2  # 조용한 legacy 폴백 없이 명시적 HOLD
    ob = json.loads((tmp_path / f"outbox.{pid}.a.json").read_text())
    assert ob["decision"] == "HOLD" and ob["accountable"] is False


def test_dedup_before_duplicate_empty(tmp_path):
    # AFTER와 동일한 물체가 BEFORE에 이미 있으면 dedup 제거 -> EMPTY
    _, res = capture_pair(tmp_path, before=(None, CAN_BOX),
                          after=(None, CAN_BOX))
    pid = res["pair_id"]
    rc = verdict_pair.run_strict_pair(str(tmp_path), pid,
                                      out_root=tmp_path, model_dirs=MODELS)
    assert rc == 0
    ob = json.loads((tmp_path / f"outbox.{pid}.a.json").read_text())
    assert ob["decision"] == "EMPTY_NOVEL" and ob["accountable"] is False
    assert ob["saved"] == []


def test_stale_exit3(tmp_path):
    _, res = capture_pair(tmp_path, after=(None, CAN_BOX))
    pid = res["pair_id"]
    mp = tmp_path / f"pair.{pid}.json"
    m = json.loads(mp.read_text())
    m["before"]["t_capture"] = time.time() - 500.0
    m["after"]["t_capture"] = time.time() - 400.0
    mp.write_text(json.dumps(m))
    rc = verdict_pair.run_strict_pair(str(tmp_path), pid,
                                      out_root=tmp_path, model_dirs=MODELS)
    assert rc == 3


def test_fill_estimator_on_after_still(tmp_path):
    _, res = capture_pair(tmp_path, after=(None, CAN_BOX))
    pid = res["pair_id"]
    fill = verdict._fill_pct(str(tmp_path / f"still.{pid}.after.jpg"))
    assert fill is None or (isinstance(fill, float)
                            and 0.0 <= fill <= 100.0)
