"""Normalized rows: [x1, y1, x2, y2, cls, conf]; True means OLD."""
import numpy as np

# Pi: verdict.py의 load_inputs 직후, novel_gate/ONNX 분류 전에 호출한다.
# 이전 run boxes.json과 현재 boxes를 [x1,y1,x2,y2,cls,conf] 행으로 준비한다.
# 기존 Pi 행은 [xyxy,conf,cls]이므로 순서를 바꾸고 각 영상 W/H로 정규화한다.
# old = mark_moved(prev_boxes, current_boxes): 현재 박스 순서의 OLD 플래그다.
# novelty gate 통과 여부 AND not old[i]인 박스만 신규 판정/분류로 넘긴다.

def mark_moved(prev_boxes, new_boxes, iou_tol=0.3) -> list[bool]:
    """Independent matches; confidence only ranks geometrically eligible pairs."""
    if len(prev_boxes) == 0:
        return [False] * len(new_boxes)
    p = np.asarray(prev_boxes, dtype=float)
    pa = np.prod(np.maximum(p[:, 2:4] - p[:, :2], 0), axis=1)
    flags = []
    for b in np.asarray(new_boxes, dtype=float):
        ba = np.prod(np.maximum(b[2:4] - b[:2], 0))
        inter = np.prod(np.maximum(np.minimum(p[:, 2:4], b[2:4]) - np.maximum(p[:, :2], b[:2]), 0), axis=1)
        union = pa + ba - inter
        iou = np.divide(inter, union, out=np.zeros_like(pa), where=union > 0)
        distance = np.linalg.norm((p[:, :2] + p[:, 2:4] - b[:2] - b[2:4]) / 2, axis=1)
        ratio = np.divide(ba, pa, out=np.full_like(pa, np.inf), where=pa > 0)
        valid = (p[:, 4] == b[4]) & ((iou > iou_tol) | ((distance < 0.1) & (ratio >= 0.5) & (ratio <= 2.0)))
        scores = np.where(valid, iou + 0.01 * np.clip(np.minimum(p[:, 5], b[5]), 0, 1), -1)
        flags.append(bool(scores.max() >= 0))
    return flags

if __name__ == "__main__":
    a = [0.10, 0.10, 0.15, 0.15, 0, 0.9]
    b = [0.60, 0.60, 0.80, 0.80, 1, 0.8]
    cases = [
        ("정지", [a], [a], [True]),
        ("이동", [a], [[0.17, 0.10, 0.22, 0.15, 0, 0.1]], [True]),
        ("신규", [a], [a, b, a[:4] + [2, 0.99]], [True, False, False]),
        ("제거", [a, b], [b], [True]),
        ("겹침", [b], [[0.67, 0.67, 0.87, 0.87, 1, 0.01]], [True]),
    ]
    for name, prev, new, expected in cases:
        assert mark_moved(prev, new) == expected, name
        print(f"PASS {name}")
    assert mark_moved([], [a]) == [False]
    assert mark_moved([a], []) == []
    print("전수 통과: synthetic 5/5 + 빈 입력 2/2")
