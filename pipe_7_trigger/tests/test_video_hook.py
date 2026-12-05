"""Video side-channel wiring: provider attach, flags, pair manifest."""
import collections
import importlib.util
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
spec = importlib.util.spec_from_file_location(
    "wtv", str(Path(__file__).resolve().parent.parent / "weight_trigger.py"))
wt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wt)

BG = np.full((480, 640, 3), 200, dtype=np.uint8)


def sq():
    f = BG.copy()
    f[100:200, 100:200] = 255
    return f


CFG = {"trigger": {"T_on_g": 60.0, "T_off_g": 20.0,
                   "minimum_interval_s": 1.0, "stable_hold_s": 2.0},
       "timeouts": {"retry_s": 1.0},
       "paths": {"state": str(Path(tempfile.mkdtemp()) / "state.json")}}


def fresh():
    t = object.__new__(wt.WeightTrigger)
    t.config, t.trigger = CFG, CFG["trigger"]
    t.state = {"accounted_weight": 0.0, "captured_weight": 0.0,
               "pending": 0.0, "inflight": False, "empty_streak": 0,
               "refire_floor_g": None, "needs_review": None,
               "review_weight_g": None}
    t.on_since = t.wait_since = t.next_capture = None
    t.history = collections.deque()
    t.save = lambda: None
    t.reset_stability = lambda: None
    t.frame_provider = None
    t.change_detector = None
    t.video_changed = False
    t.video_degraded = []
    return t


def test_no_provider_noop():
    t = fresh()
    t.poll_video(100.0, 0.0)  # must not raise, must not set flags
    assert t.video_changed is False and t.video_degraded == []


def test_provider_detects_change():
    t = fresh()
    frames = iter([BG, BG, sq(), sq(), sq()])
    t.set_frame_provider(lambda: next(frames, BG))
    for _ in range(5):
        t.poll_video(100.0, 0.0)
    assert t.video_changed is True


def test_provider_failure_detaches():
    t = fresh()
    t.set_frame_provider(lambda: BG)
    t.poll_video(0.0, 0.0)
    def boom():
        raise IOError("cam gone")
    t.set_frame_provider(boom)
    t.poll_video(0.0, 0.0)  # detaches instead of raising
    assert t.frame_provider is None and t.change_detector is None


def test_reset_baseline_clears_flags():
    t = fresh()
    t.set_frame_provider(lambda: BG)
    t.poll_video(0.0, 0.0)
    t.video_changed = True
    t.video_degraded = ["light_jump"]
    t.reset_video_baseline(BG.copy())
    assert t.video_changed is False and t.video_degraded == []
    t.set_frame_provider(None)
    assert t.frame_provider is None
