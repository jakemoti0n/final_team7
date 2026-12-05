"""Independent general-bin contract tests; collection never imports general_fill.

Images are grayscale arrays of shape (192, 256), i.e. width 256 / height 192.
ROI convention: split at int(height * .30), central columns
int(width * .10):int(width * .90). Expected values are hand-derived.

Integration assumptions where the supplied contract leaves an API unspecified:
* validate_frame(frame) -> dict with valid (bool) and reason (str).
  Reasons are NONE, DARK, MONO; valid frames have no required reason value.
* decode_frame(encoded_bytes) -> grayscale ndarray, or None on decode failure;
  decoding uses PIL.Image.open, which is the boundary mocked below.
* should_alert(prev_state, state, valid=True) -> bool: only entry into FULL alerts.
* write_outbox(outbox_dir, sensor, fill_pct, alert, thresholds) writes a JSON
  event directly under outbox_dir. Its return value is deliberately ignored.
* A nonqualifying or invalid observation resets consecutive hits to zero.

These are fixed integration assumptions, not signature-discovery fallbacks.
Missing modules/functions fail at execution; nothing is skipped or xfailed.
Uniform images test compute_fill arithmetic separately from validity screening.
"""

import importlib
import io
import json

import numpy as np
import pytest
from PIL import Image, UnidentifiedImageError


@pytest.fixture
def general_fill():
    # No implementation import at module scope, including during --collect-only.
    return importlib.import_module("general_fill")


@pytest.mark.parametrize("name", ["compute_fill", "classify_state", "should_alert"])
def test_required_module_functions_exist(general_fill, name):
    assert callable(getattr(general_fill, name))


@pytest.mark.parametrize("brightness", [40, 100, 200, 255])
def test_uniform_bright_image_has_seventy_percent_fill(general_fill, brightness):
    result = general_fill.compute_fill(np.full((192, 256), brightness, np.uint8))
    assert {"fill_pct", "low_cover", "high_occ", "ref"} <= result.keys()
    assert result["ref"] == pytest.approx(brightness)
    assert result["low_cover"] == pytest.approx(1.0)
    assert result["high_occ"] == pytest.approx(0.0)
    assert result["fill_pct"] == pytest.approx(70.0)


@pytest.mark.parametrize(
    "lower_value,upper_value,low,high,fill",
    [(0, 200, 0.0, 0.0, 0.0), (200, 200, 1.0, 0.0, 70.0),
     (0, 0, 0.0, 38 / 57, 20.0), (200, 0, 1.0, 38 / 57, 90.0)],
)
def test_fill_uses_separate_weighted_regions(
    general_fill, lower_value, upper_value, low, high, fill
):
    frame = np.full((192, 256), lower_value, np.uint8)
    frame[:57] = upper_value
    frame[:19] = 200  # Reference rows also belong to the upper ROI.
    result = general_fill.compute_fill(frame)
    assert result["ref"] == pytest.approx(200.0)
    assert result["low_cover"] == pytest.approx(low)
    assert result["high_occ"] == pytest.approx(high)
    assert result["fill_pct"] == pytest.approx(fill)


def test_upper_region_ignores_outer_ten_percent_columns(general_fill):
    frame = np.full((192, 256), 200, np.uint8)
    frame[19:57, :25] = 0
    frame[19:57, 230:] = 0
    result = general_fill.compute_fill(frame)
    assert result["high_occ"] == pytest.approx(0.0)
    assert result["fill_pct"] == pytest.approx(70.0)


def test_ref_is_top_nineteen_row_p90_not_mean_or_global_percentile(general_fill):
    frame = np.full((192, 256), 250, np.uint8)
    frame[:19] = 100
    frame[:19, :64] = 200  # 25% at 200: p90 is exactly 200, mean is 125.
    result = general_fill.compute_fill(frame)
    assert result["ref"] == pytest.approx(200.0)


@pytest.mark.parametrize("value,expected", [(109, 0.0), (110, 1.0), (111, 1.0)])
def test_lower_brightness_threshold_is_inclusive(general_fill, value, expected):
    frame = np.full((192, 256), 200, np.uint8)
    frame[57:] = value  # ref * .55 == 110
    assert general_fill.compute_fill(frame)["low_cover"] == pytest.approx(expected)


@pytest.mark.parametrize("value,expected", [(183, 38 / 57), (184, 0.0), (185, 0.0)])
def test_upper_darkness_threshold_is_strict(general_fill, value, expected):
    frame = np.full((192, 256), 200, np.uint8)
    frame[19:57, 25:230] = value  # ref * .92 == 184
    assert general_fill.compute_fill(frame)["high_occ"] == pytest.approx(expected)


def test_partial_lower_coverage_has_fractional_weight(general_fill):
    frame = np.full((192, 256), 200, np.uint8)
    frame[57:, :128] = 0
    result = general_fill.compute_fill(frame)
    assert result["low_cover"] == pytest.approx(0.5)
    assert result["high_occ"] == pytest.approx(0.0)
    assert result["fill_pct"] == pytest.approx(35.0)


@pytest.mark.parametrize(
    "initial,observations,expected",
    [
        ("NORMAL", [85, 85], [("NORMAL", 1), ("FULL", 0)]),
        ("NORMAL", [100, 100], [("NORMAL", 1), ("FULL", 0)]),
        ("FULL", [70, 70], [("FULL", 1), ("NORMAL", 0)]),
        ("FULL", [0, 0], [("FULL", 1), ("NORMAL", 0)]),
        ("NORMAL", [84.999, 84.999], [("NORMAL", 0), ("NORMAL", 0)]),
        ("FULL", [70.001, 70.001], [("FULL", 0), ("FULL", 0)]),
        ("NORMAL", [85, 80, 85, 85],
         [("NORMAL", 1), ("NORMAL", 0), ("NORMAL", 1), ("FULL", 0)]),
        ("FULL", [70, 80, 70, 70],
         [("FULL", 1), ("FULL", 0), ("FULL", 1), ("NORMAL", 0)]),
    ],
)
def test_hysteresis_requires_two_consecutive_hits(
    general_fill, initial, observations, expected
):
    state, hits = initial, 0
    actual = []
    for fill in observations:
        state, hits = general_fill.classify_state(state, hits, fill, True)
        actual.append((state, hits))
    assert actual == expected


@pytest.mark.parametrize("state,fill", [("NORMAL", 100), ("FULL", 0)])
def test_invalid_frame_preserves_state_and_breaks_streak(general_fill, state, fill):
    assert general_fill.classify_state(state, 1, fill, False) == (state, 0)
    assert general_fill.classify_state(state, 0, fill, True) == (state, 1)


def test_custom_full_thresholds_are_honored(general_fill):
    assert general_fill.classify_state("NORMAL", 1, 90, True, full_on=90,
                                       full_off=60) == ("FULL", 0)
    assert general_fill.classify_state("FULL", 1, 60, True, full_on=90,
                                       full_off=60) == ("NORMAL", 0)
    assert general_fill.classify_state("NORMAL", 0, 89, True, full_on=90,
                                       full_off=60) == ("NORMAL", 0)
    assert general_fill.classify_state("FULL", 0, 61, True, full_on=90,
                                       full_off=60) == ("FULL", 0)


def test_none_frame_is_invalid(general_fill):
    result = general_fill.validate_frame(None)
    assert result["valid"] is False
    assert result["reason"] == "NONE"


def test_dark_nonuniform_frame_is_invalid(general_fill):
    frame = np.tile(np.array([0, 19], np.uint8), (192, 128))
    # std=9.5 avoids accidentally exercising the monochrome rejection.
    result = general_fill.validate_frame(frame)
    assert result["valid"] is False
    assert result["reason"] == "DARK"


@pytest.mark.parametrize("values", [(128, 128), (126, 130)])
def test_non_dark_frame_with_std_below_three_is_invalid(general_fill, values):
    frame = np.tile(np.array(values, np.uint8), (192, 128))
    result = general_fill.validate_frame(frame)
    assert result["valid"] is False
    assert result["reason"] == "MONO"


@pytest.mark.parametrize("values", [(0, 20), (125, 131)])
def test_validity_thresholds_are_strict(general_fill, values):
    # p95=20 (std=10) and std=3 (p95=131) must not be rejected.
    frame = np.tile(np.array(values, np.uint8), (192, 128))
    assert general_fill.validate_frame(frame)["valid"] is True


def test_decode_synthetic_png_in_memory(general_fill):
    frame = np.tile(np.array([40, 200], np.uint8), (192, 128))
    encoded = io.BytesIO()
    Image.fromarray(frame).save(encoded, format="PNG")
    decoded = general_fill.decode_frame(encoded.getvalue())
    np.testing.assert_array_equal(decoded, frame)


def test_decode_failure_is_invalid_without_camera_or_files(general_fill, monkeypatch):
    def fail_decode(*args, **kwargs):
        raise UnidentifiedImageError("synthetic decode failure")

    monkeypatch.setattr(Image, "open", fail_decode)
    decoded = general_fill.decode_frame(b"not-an-image")
    assert decoded is None
    assert general_fill.validate_frame(decoded)["valid"] is False


@pytest.mark.parametrize(
    "previous,current,valid,expected",
    [("NORMAL", "FULL", True, True), ("FULL", "FULL", True, False),
     ("FULL", "NORMAL", True, False), ("NORMAL", "NORMAL", True, False),
     ("NORMAL", "FULL", False, False)],
)
def test_alert_only_on_valid_entry_into_full(
    general_fill, previous, current, valid, expected
):
    assert general_fill.should_alert(previous, current, valid=valid) is expected


def test_outbox_event_contains_required_schema_keys(general_fill, tmp_path):
    general_fill.write_outbox(
        outbox_dir=tmp_path,
        sensor="general-test",
        fill_pct=90.0,
        alert=True,
        thresholds={"full_on": 85, "full_off": 70},
    )
    paths = list(tmp_path.glob("*.json"))
    assert len(paths) == 1, "One observation must produce one JSON event"
    event = json.loads(paths[0].read_text(encoding="utf-8"))
    assert {"id", "sensor", "type", "ts", "fill_pct", "alert", "thresholds"} <= event.keys()
    assert event["sensor"] == "general-test"
    assert event["fill_pct"] == pytest.approx(90.0)
    assert event["alert"] is True
    assert event["thresholds"] == {"full_on": 85, "full_off": 70}


def _full_frame():
    frame = np.full((480, 640, 3), 200, dtype=np.uint8)
    frame[19:120, :] = 100  # dark band inside the high/low windows
    return frame


def _run_two_cycles(general_fill, tmp_path, monkeypatch, make_frame):
    import types
    monkeypatch.setattr(general_fill, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(general_fill, "HISTORY_FILE", tmp_path / "history.json")
    monkeypatch.setattr(general_fill, "OUTBOX_DIR", tmp_path)
    monkeypatch.setattr(general_fill.time, "time", lambda: 1000000.0)
    calls = {"n": 0}

    def fake_capture(camera, timeout, path):
        calls["n"] += 1
        Image.fromarray(make_frame()).save(path)
        return 1000000.0 + calls["n"]

    monkeypatch.setattr(general_fill, "capture", fake_capture)
    args = types.SimpleNamespace(camera=1, interval=300.0, timeout=30.0,
                                 full=85.0, clear=70.0)
    general_fill.run_cycle(args)  # prime: first hit, alert NONE
    general_fill.run_cycle(args)
    first = json.loads(
        sorted(tmp_path.glob("outbox.*.json"))[-1].read_text())
    general_fill.run_cycle(args)
    second = json.loads(
        sorted(tmp_path.glob("outbox.*.json"))[-1].read_text())
    return first, second


def test_full_alert_fires_once_on_entry(general_fill, tmp_path, monkeypatch,
                                        capsys):
    first, second = _run_two_cycles(general_fill, tmp_path, monkeypatch,
                                    _full_frame)
    assert first["alert"] == "FULL", first
    assert second["alert"] == "NONE", second  # still FULL, no re-alert
    assert second["state"] == "FULL"


def test_invalid_cycle_breaks_streak_in_run_cycle(general_fill, tmp_path,
                                                  monkeypatch):
    import types
    monkeypatch.setattr(general_fill, "STATE_FILE",
                        tmp_path / "state.json")
    monkeypatch.setattr(general_fill, "HISTORY_FILE",
                        tmp_path / "history.json")
    monkeypatch.setattr(general_fill, "OUTBOX_DIR", tmp_path)
    (tmp_path / "state.json").write_text(
        json.dumps({"state": "NORMAL", "hits": 1}))
    monkeypatch.setattr(general_fill, "capture",
                        lambda *a: (_ for _ in ()).throw(
                            OSError("no camera")))
    args = types.SimpleNamespace(camera=1, interval=300.0, timeout=30.0,
                                 full=85.0, clear=70.0)
    general_fill.run_cycle(args)
    state = json.loads((tmp_path / "state.json").read_text())
    assert state == {"state": "NORMAL", "hits": 0}, state


def test_still_file_removed_after_cycle(general_fill, tmp_path, monkeypatch):
    import types
    leftovers_before = set(tmp_path.glob("general-fill-*.jpg"))
    monkeypatch.setattr(general_fill, "STATE_FILE",
                        tmp_path / "state.json")
    monkeypatch.setattr(general_fill, "HISTORY_FILE",
                        tmp_path / "history.json")
    monkeypatch.setattr(general_fill, "OUTBOX_DIR", tmp_path)
    import time as _time
    real_time = _time.time
    frames = iter([np.full((480, 640, 3), 200, dtype=np.uint8)] * 3)

    def fake_capture(camera, timeout, path):
        Image.fromarray(next(frames)).save(path)
        return real_time()

    monkeypatch.setattr(general_fill, "capture", fake_capture)
    args = types.SimpleNamespace(camera=1, interval=300.0, timeout=30.0,
                                 full=85.0, clear=70.0)
    general_fill.run_cycle(args)
    assert set(tmp_path.glob("general-fill-*.jpg")) == leftovers_before
