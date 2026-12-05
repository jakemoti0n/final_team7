"""Unit tests: change detector + watch_and_capture state machine."""
import numpy as np

from change_capture import ChangeDetector, watch_and_capture

BG = np.full((480, 640, 3), 200, dtype=np.uint8)


def square():
    f = BG.copy()
    f[100:200, 100:200] = 255
    return f


def test_quiet_on_identical():
    d = ChangeDetector()
    d.lock_reference(BG)
    assert [d.update(BG) for _ in range(3)] == ["quiet"] * 3


def test_noref_before_lock():
    assert ChangeDetector().update(BG) == "noref"


def test_fire_after_consecutive():
    d = ChangeDetector()
    d.lock_reference(BG)
    assert [d.update(square()) for _ in range(3)] == ["quiet", "quiet", "fire"]


def test_light_jump_resets():
    bright = np.full((480, 640, 3), 255, dtype=np.uint8)
    d = ChangeDetector()
    d.lock_reference(BG)
    assert d.update(square()) == "quiet"
    assert d.update(bright) == "light"
    # streak was cleared: needs 3 fresh consecutive hits again
    assert d.update(square()) == "quiet"
    assert d.update(square()) == "quiet"
    assert d.update(square()) == "fire"


def test_watch_fires_and_saves(tmp_path):
    out = tmp_path / "after.jpg"
    frames = iter([BG, BG, square(), square(), square()])
    res = watch_and_capture(lambda: next(frames, BG),
                            lambda p: out.write_bytes(b"x"),
                            BG, poll_hz=1000, timeout_s=5,
                            out_path=str(out))
    assert res["fired"] is True and res["reason"] == "change"


def test_watch_timeout_without_change():
    res = watch_and_capture(lambda: BG.copy(), lambda p: None, BG,
                            poll_hz=1000, timeout_s=0.2)
    assert res == {"fired": False, "reason": "timeout",
                   "after_path": None, "elapsed_s": res["elapsed_s"],
                   "degraded": []}


def test_watch_camera_fail():
    res = watch_and_capture(lambda: None, lambda p: None, BG,
                            poll_hz=1000, timeout_s=5)
    assert res["reason"] == "camera_fail" and res["fired"] is False
