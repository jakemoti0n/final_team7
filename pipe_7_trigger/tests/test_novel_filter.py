"""Unit tests: mask building, IoU matching, increase gate."""
import numpy as np

from novel_filter import (accept_increased_items, build_change_mask,
                          match_new_boxes)


def frame(square=False):
    img = np.full((480, 640, 3), 200, dtype=np.uint8)
    if square:
        img[100:200, 100:200] = 255
    return img


def test_mask_empty_for_identical_frames():
    mask = build_change_mask(frame(), frame())
    assert int((mask > 0).sum()) == 0


def test_mask_nonempty_for_change():
    mask = build_change_mask(frame(), frame(square=True))
    assert int((mask > 0).sum()) > 1000


def test_match_overlapping_box():
    mask = build_change_mask(frame(), frame(square=True))
    matched = match_new_boxes([(90, 90, 210, 210, 0.9, 3)], mask)
    assert len(matched) == 1


def test_match_misses_far_box():
    mask = build_change_mask(frame(), frame(square=True))
    assert match_new_boxes([(400, 400, 500, 500, 0.9, 3)], mask) == []


def test_match_empty_mask_matches_nothing():
    mask = build_change_mask(frame(), frame())
    assert match_new_boxes([(90, 90, 210, 210, 0.9, 3)], mask) == []


def test_gate_accepts_increase():
    boxes = [(90, 90, 210, 210, 0.9, 3)]
    assert accept_increased_items(boxes, 230.0, 60.0, {}) == boxes


def test_gate_rejects_decrease():
    boxes = [(90, 90, 210, 210, 0.9, 3)]
    assert accept_increased_items(boxes, -5.0, 60.0, {}) == []


def test_gate_rejects_below_threshold():
    boxes = [(90, 90, 210, 210, 0.9, 3)]
    assert accept_increased_items(boxes, 10.0, 60.0, {}) == []


def test_gate_rejects_disturbed():
    boxes = [(90, 90, 210, 210, 0.9, 3)]
    assert accept_increased_items(boxes, 230.0, 60.0,
                                 {"shaky": True}) == []
    assert accept_increased_items(boxes, 230.0, 60.0,
                                 {"exposure_jump": True}) == []
    assert accept_increased_items(boxes, 230.0, 60.0,
                                 {"before_contaminated": True}) == []
