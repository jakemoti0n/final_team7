"""verdict.py integration tests via subprocess (uses local ONNX models)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parent.parent
VERDICT = str(ROOT / "verdict.py")
MODELS = [str(Path("/home/hg/Documents/Recycle-New/onnx224_retrain/model")),
          str(Path("/home/hg/Documents/Recycle-New/onnx224/model"))]
BG = np.full((480, 640, 3), 200, dtype=np.uint8)


def square():
    f = BG.copy()
    f[100:200, 100:200] = 255
    return f


@pytest.fixture()
def workdir(tmp_path):
    return tmp_path


def write_pair(d: Path, pid, before_img, after_img, boxes, delta=1000.0,
               extra=None):
    rb = {"run_id": pid + ".b", "t_capture": time.time() - 5,
          "still": "", "weight_g": 1.0}
    ra = {"run_id": pid + ".a", "t_capture": time.time(),
          "still": "", "boxes": "", "weight_g": 2.0, "delta_g": delta}
    ra.update(extra or {})
    cv2.imwrite(str(d / f"still.{pid}.before.jpg"), before_img)
    cv2.imwrite(str(d / f"still.{pid}.after.jpg"), after_img)
    (d / f"boxes.{pid}.after.json").write_text(json.dumps(boxes))
    (d / f"pair.{pid}.json").write_text(
        json.dumps({"pair_id": pid, "before": rb, "after": ra,
                    "delta_g": delta}))
    return dict(os.environ, PIPE_RUN_ID=pid + ".a")


def run_verdict(d: Path, pid, *extra):
    cmd = [sys.executable, VERDICT, "--tmpdir", str(d),
           "--out-root", str(d)]
    for m in MODELS:
        cmd += ["--model-dir", m]
    cmd += extra
    env = dict(os.environ, PIPE_RUN_ID=pid + ".a")
    return subprocess.run(cmd, capture_output=True, text=True, env=env,
                          timeout=120)


def outbox(d: Path, pid):
    return json.loads((d / f"outbox.{pid}.a.json").read_text())


def test_true_empty(workdir):
    write_pair(workdir, "E1", BG, BG, [])
    r = run_verdict(workdir, "E1")
    assert r.returncode == 0
    ob = outbox(workdir, "E1")
    assert ob["decision"] == "EMPTY_NOVEL"
    assert ob["empty_reason"] == "TRUE_EMPTY"
    assert ob["accountable"] is False


def test_committed_can_dirty(workdir):
    write_pair(workdir, "C9", BG, square(),
               [{"cls": "can", "conf": 0.95,
                 "x1": 90 / 640, "y1": 100 / 480,
                 "x2": 210 / 640, "y2": 200 / 480}])
    r = run_verdict(workdir, "C9")
    assert r.returncode == 0, r.stdout + r.stderr
    ob = outbox(workdir, "C9")
    assert ob["decision"] == "COMMITTED" and ob["accountable"] is True
    assert ob["evidence"]["led_assumed_locked"] is True
    assert ob["classes"] == {"can/dirty": 1}, ob["classes"]
    assert len(ob["saved"]) == 1 and Path(ob["saved"][0]).is_file()


def test_glass_head_is_9class():
    import json
    meta = json.loads((Path(
        "/home/hg/Documents/Recycle-New/onnx224_retrain/model/"
        "efficientnet_lite0_glass_color_9class.json")).read_text())
    assert len(meta["classes"]) == 9 and "reuse" in meta["classes"]
    cur = json.loads((Path(
        "/home/hg/Documents/Recycle-New/onnx224/model/"
        "efficientnet_lite0_glass_color_4class.json")).read_text())
    assert len(cur["classes"]) == 4


def test_disturbance_forced(workdir):
    write_pair(workdir, "D1", BG, square(),
               [{"cls": "can", "conf": 0.95,
                 "x1": 0.1, "y1": 0.1, "x2": 0.3, "y2": 0.3}],
               extra={"forced_after": True})
    r = run_verdict(workdir, "D1")
    assert r.returncode == 0
    assert outbox(workdir, "D1")["empty_reason"] == "DISTURBANCE"


def test_stale_pair(workdir):
    rb = {"run_id": "S9.b", "t_capture": 100.0, "still": "", "weight_g": 1.0}
    ra = {"run_id": "S9.a", "t_capture": 101.0, "still": "", "boxes": "",
          "weight_g": 2.0, "delta_g": 1000.0}
    cv2.imwrite(str(workdir / "still.S9.before.jpg"), BG)
    cv2.imwrite(str(workdir / "still.S9.after.jpg"), BG)
    (workdir / "boxes.S9.after.json").write_text("[]")
    (workdir / "pair.S9.json").write_text(
        json.dumps({"pair_id": "S9", "before": rb, "after": ra,
                    "delta_g": 1000.0}))
    r = run_verdict(workdir, "S9")
    assert r.returncode == 3


def test_legacy_empty(workdir):
    cv2.imwrite(str(workdir / "still.R1.jpg"), BG)
    (workdir / "boxes.R1.json").write_text("[]")
    (workdir / "run.json").write_text(
        json.dumps({"run_id": "R1", "t_capture": time.time()}))
    env = dict(os.environ, PIPE_RUN_ID="R1")
    cmd = [sys.executable, VERDICT, "--tmpdir", str(workdir),
           "--out-root", str(workdir), "--allow-legacy"]
    for m in MODELS:
        cmd += ["--model-dir", m]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env,
                       timeout=120)
    assert r.returncode == 0
    ob = json.loads((workdir / "outbox.R1.json").read_text())
    assert ob["decision"] == "EMPTY_NOVEL"
