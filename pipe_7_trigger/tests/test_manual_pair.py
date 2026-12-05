"""Manual pair flow (run_pipe --phase) with a stub phase-aware detect."""
import json
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import run_pipe

D = tempfile.mkdtemp()
STUB = Path(D) / "stub_detect.py"
STUB.write_text("""import json, os, sys
import numpy as np, cv2
def still(p, square=False):
    img = np.full((480,640,3), 200, dtype=np.uint8)
    if square: img[100:200,100:200]=255
    cv2.imwrite(p, img)
pair = os.environ.get("PAIR_ID","")
ph = sys.argv[sys.argv.index("--phase")+1] if "--phase" in sys.argv else ""
assert pair, "PAIR_ID required"
if ph=="before":
    still(f"still.{pair}.before.jpg"); sys.exit(0)
if ph=="after":
    still(f"still.{pair}.after.jpg", True)
    open(f"boxes.{pair}.after.json","w").write('[[90,90,210,210,0.95,3]]'); sys.exit(0)
sys.exit(9)
""")


REPO = Path(__file__).resolve().parent.parent.parent
MODELS = [str(REPO / "onnx224_retrain" / "model"),
          str(REPO / "onnx224" / "model")]
MODDIR = str(Path(__file__).resolve().parent.parent)


def make_config():
    return {
        "paths": {"python": sys.executable, "detect": str(STUB),
                  "verdict": os.path.join(MODDIR, "verdict.py"),
                  "cwd": D, "run_manifest": f"{D}/run.json",
                  "boxes_template": f"{D}/boxes.{{run_id}}.json",
                  "still_template": f"{D}/still.{{run_id}}.jpg",
                  "pipeline_lock": f"{D}/pipe.lock",
                  "model_dirs": MODELS},
        "timeouts": {"subprocess_s": 60, "pipeline_lock_s": 5},
        "trigger": {}, "gpio": {}, "calibration": {},
        "_supports_phase": True,
        "_model_dirs": MODELS,
    }


def test_manual_pair_e2e():
    cfg = make_config()
    stop = threading.Event()
    assert run_pipe.run_pair_manual(cfg, stop, "before", None) == 0
    recs = list(Path(D).glob("pair.*.before.json"))
    assert len(recs) == 1
    pid = json.loads(recs[0].read_text())["pair_id"]
    rc = run_pipe.run_pair_manual(cfg, stop, "after", pid, 500.0)
    assert rc == 0
    ob = json.loads(Path(D, f"outbox.{pid}.a.json").read_text())
    assert ob["decision"] == "COMMITTED" and ob["accountable"] is True
    assert len(ob["saved"]) == 1


def test_manual_after_needs_pair_id():
    cfg = make_config()
    stop = threading.Event()
    assert run_pipe.run_pair_manual(cfg, stop, "after", None) == 2


def test_manual_rejects_bad_inputs():
    cfg = make_config()
    stop = threading.Event()
    assert run_pipe.run_pair_manual(cfg, stop, "before", "x.before") == 2
    assert run_pipe.run_pair_manual(cfg, stop, "after", "ok",
                                    float("nan")) == 2
    assert run_pipe.run_pair_manual(cfg, stop, "after", "ok", -5.0) == 2
    assert run_pipe.run_pair_manual(cfg, stop, "after", "a/b") == 2


def test_manual_none_delta_passes_through():
    # delta None = weight-unknown: visual match commits without weight gate
    cfg = make_config()
    stop = threading.Event()
    assert run_pipe.run_pair_manual(cfg, stop, "before", "VN1") == 0
    rc = run_pipe.run_pair_manual(cfg, stop, "after", "VN1", None)
    assert rc == 0
    import json as _json
    ob = _json.loads((Path(D) / "outbox.VN1.a.json").read_text())
    assert ob["decision"] == "COMMITTED", ob


def test_manual_pair_refused_without_phase_support():
    cfg = make_config()
    cfg["_supports_phase"] = False
    stop = threading.Event()
    assert run_pipe.run_pair_manual(cfg, stop, "before", None) == 2
