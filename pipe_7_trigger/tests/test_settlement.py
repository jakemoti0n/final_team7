"""Settlement gate unit tests (no hardware): EMPTY/COMMIT/HOLD/fail paths."""
import collections
import importlib.util
import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
spec = importlib.util.spec_from_file_location(
    "wt", str(Path(__file__).resolve().parent.parent / "weight_trigger.py"))
wt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wt)

CFG = {"trigger": {"T_on_g": 60.0, "T_off_g": 20.0,
                   "minimum_interval_s": 1.0, "stable_hold_s": 2.0},
       "timeouts": {"retry_s": 1.0},
       "paths": {"state": str(Path(tempfile.mkdtemp()) / "state.json")}}


def fresh(state=None):
    t = object.__new__(wt.WeightTrigger)
    t.config, t.trigger = CFG, CFG["trigger"]
    base = {"accounted_weight": 0.0, "captured_weight": 300.0,
            "pending": 300.0, "inflight": True, "empty_streak": 0,
            "refire_floor_g": None, "needs_review": None,
            "review_weight_g": None}
    base.update(state or {})
    t.state = base
    t.on_since = t.wait_since = t.next_capture = None
    t.history = collections.deque()
    t.save = lambda: None
    t.reset_stability = lambda: None
    return t


def arm(t, result):
    t.worker = MagicMock()
    t.worker.is_alive.return_value = False
    t.connection = MagicMock()
    t.connection.recv.return_value = result
    return t


def test_empty_no_commit_floor_armed():
    t = arm(fresh(), (True, {"run_id": "R1", "accountable": False,
                             "decision": "EMPTY_NOVEL"}))
    t.finish_capture(300.0, 1.0)
    assert t.state["accounted_weight"] == 0.0
    assert t.state["empty_streak"] == 1
    assert t.state["refire_floor_g"] == 360.0


def test_commit_sets_and_resets():
    t = fresh()
    arm(t, (True, {"run_id": "R2", "accountable": True,
                   "decision": "COMMITTED"}))
    t.finish_capture(300.0, 2.0)
    assert t.state["accounted_weight"] == 300.0
    assert t.state["empty_streak"] == 0
    assert t.state["refire_floor_g"] is None


def test_after_commit_uses_fire_weight_not_sample():
    t = fresh({"accounted_weight": 100.0, "captured_weight": 100.0,
               "after_fire_weight_g": 420.0})
    arm(t, (True, {"stage": "after", "pair_id": "X", "run_id": "X.a",
                   "accountable": True, "decision": "COMMITTED"}))
    t.finish_capture(500.0, 1.0)  # sample drifted during pipeline
    assert t.state["accounted_weight"] == 420.0
    assert t.state["pending"] == 80.0


def test_empty_third_writes_review_no_absorb():
    t = fresh({"accounted_weight": 300.0, "captured_weight": 400.0})
    seen = []
    t.write_review = lambda w, d, a, blocking=True: (
        seen.append((w, d, a, blocking)),
        t.state.update(needs_review="REVIEW", review_weight_g=w))
    for i in range(3):
        arm(t, (True, {"run_id": f"E{i}", "accountable": False,
                       "decision": "EMPTY_NOVEL"}))
        t.finish_capture(400.0, 3.0 + i)
    assert t.state["accounted_weight"] == 300.0
    assert t.state["empty_streak"] == 3
    assert t.state["needs_review"] == "REVIEW"
    assert len(seen) == 1 and seen[0][3] is True


def test_hold_counts_toward_streak():
    t = fresh()
    arm(t, (True, {"run_id": "H1", "accountable": False,
                   "decision": "HOLD"}))
    t.finish_capture(300.0, 1.0)
    assert t.state["empty_streak"] == 1


def test_blind_failure_leaves_streak():
    t = fresh({"empty_streak": 1})
    arm(t, (False, "boom"))
    t.finish_capture(300.0, 1.0)
    assert t.state["empty_streak"] == 1
    assert t.state["accounted_weight"] == 0.0


def test_before_stage_stores_pair_no_accounting():
    t = fresh({})
    arm(t, (True, {"stage": "before", "pair_id": "PX",
                   "still": "/tmp/x.jpg", "t_capture": 1.0}))
    t.finish_capture(300.0, 1.0)
    assert t.state["active_pair"]["pair_id"] == "PX"
    assert t.state["accounted_weight"] == 0.0
