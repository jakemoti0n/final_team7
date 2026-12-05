"""Unit tests: pair manifest helpers."""
import json
from pathlib import Path

import pytest

from pair_capture import (build_pair_manifest, check_pair_id, new_pair_id,
                          pair_paths, validate_pair_manifest)


def test_new_pair_id_unique_and_safe():
    a, b = new_pair_id(), new_pair_id()
    assert a != b
    check_pair_id(a)
    with pytest.raises(ValueError):
        check_pair_id("../evil")


def test_build_requires_ordering(tmp_path):
    with pytest.raises(ValueError):
        build_pair_manifest("P", {"run_id": "P.b", "t_capture": 2.0},
                            {"run_id": "P.a", "t_capture": 1.0}, 0.0)


def test_build_requires_distinct_ids():
    with pytest.raises(ValueError):
        build_pair_manifest("P", {"run_id": "P.x", "t_capture": 1.0},
                            {"run_id": "P.x", "t_capture": 2.0}, 0.0)


def test_led_flag_omitted_by_default():
    m = build_pair_manifest("P1", {"run_id": "P1.b", "t_capture": 1.0},
                            {"run_id": "P1.a", "t_capture": 2.0}, 5.0)
    assert "led_locked" not in m["after"]
    assert m["after"]["forced_after"] is False
    assert m["after"]["degraded"] == []


def test_led_flag_explicit_false_kept():
    m = build_pair_manifest("P1", {"run_id": "P1.b", "t_capture": 1.0},
                            {"run_id": "P1.a", "t_capture": 2.0}, 5.0,
                            led_locked=False, degraded=["x"])
    assert m["after"]["led_locked"] is False
    assert m["after"]["degraded"] == ["x"]


def test_validate_roundtrip(tmp_path):
    pid = "PX9"
    pp = pair_paths(str(tmp_path), pid)
    before = {"run_id": pp["before_id"], "t_capture": 100.0,
              "still": "b", "weight_g": 1.0}
    after = {"run_id": pp["after_id"], "t_capture": 108.0,
             "still": "a", "boxes": "c", "weight_g": 2.0}
    rec = build_pair_manifest(pid, before, after, 1.0)
    for key in ("before_still", "after_still"):
        p = tmp_path / Path(pp[key]).name
        p.write_bytes(b"x" * 8)
        pp[key] = str(p)
    bp = tmp_path / Path(pp["after_boxes"]).name
    bp.write_text("[]")
    pp["after_boxes"] = str(bp)
    validate_pair_manifest(rec, pp)
    rec["after"]["t_capture"] = 50.0
    with pytest.raises(ValueError):
        validate_pair_manifest(rec, pp)
