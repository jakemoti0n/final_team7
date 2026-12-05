#!/usr/bin/env python3
"""fill_level.py 시험. 사진 없이 돈다.

사용: python3 test_fill_level.py [사진 폴더]
  사진 폴더(fill_threshold.py와 같은 구조)를 주면 단계별 3단계 판정 분포도 출력한다.
"""
import collections
import glob
import json
import os
import sys
import tempfile

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fill_level as F  # noqa: E402


def image_with_smooth(frac, seed=0):
    """매끈한 픽셀 비율이 약 frac(0~1)인 회색 이미지: 위쪽은 평평, 아래쪽은 잡음."""
    rng = np.random.default_rng(seed)
    h, w = 400, 400
    img = rng.integers(0, 256, size=(h, w), dtype=np.uint8)
    flat = int(h * frac)
    img[:flat, :] = 128
    return np.dstack([img] * 3)


def test_smooth_pct():
    assert F.smooth_pct(image_with_smooth(1.0)) == 100.0
    assert F.smooth_pct(image_with_smooth(0.0)) < 5.0
    v = F.smooth_pct(image_with_smooth(0.5))
    assert 45.0 < v < 55.0, v
    with tempfile.TemporaryDirectory() as d:
        import cv2
        p = os.path.join(d, "x.png")
        img = image_with_smooth(0.5)
        cv2.imwrite(p, img)
        assert abs(F.smooth_pct(p) - F.smooth_pct(img)) < 1e-9
        bad = os.path.join(d, "bad.jpg")
        open(bad, "wb").close()
        try:
            F.smooth_pct(bad)
            raise AssertionError("빈 파일은 ValueError여야 함")
        except ValueError:
            pass


def test_level_boundaries():
    L = F.level_of
    assert L(30) == "empty" and L(38) == "empty" and L(38.1) == "filling"
    assert L(62.9) == "filling" and L(63) == "near_full"


def test_level_hysteresis():
    L = F.level_of
    # 거의 가득 → 차는 중: 61 미만
    assert L(62, "near_full") == "near_full" and L(61.0, "near_full") == "near_full"
    assert L(60.9, "near_full") == "filling"
    # 차는 중 → 비어 있음: 37.5 이하 (설치된 통의 빈 상태 37.0이 내려가야 함)
    assert L(37.6, "filling") == "filling" and L(37.5, "filling") == "empty"
    assert L(37.0, "filling") == "empty"
    # 두 칸 내려가기·올라가기
    assert L(37.0, "near_full") == "empty" and L(37.8, "near_full") == "filling"
    assert L(70, "empty") == "near_full" and L(38.2, "empty") == "filling"
    # 모르는 직전 단계는 없음으로 본다 (예전 상태 파일 "half" 등)
    assert L(37.8, "half") == "empty"


def test_update_signals():
    with tempfile.TemporaryDirectory() as d:
        st = os.path.join(d, "fill_state.json")
        seq = [(0.30, "empty", []), (0.45, "filling", ["FILLING"]),
               (0.45, "filling", []), (0.80, "near_full", ["NEAR_FULL"]),
               (0.62, "near_full", []), (0.50, "filling", []),
               (0.30, "empty", []), (0.80, "near_full", ["NEAR_FULL"])]
        for i, (frac, want, sig) in enumerate(seq):
            level, smooth, signals = F.update(st, image_with_smooth(frac, seed=i))
            assert (level, signals) == (want, sig), (i, frac, smooth, level, signals)
            assert json.load(open(st)) == {"level": level, "smooth": smooth}
        # 깨진 상태 파일: 직전 단계 없음 → 비어 있지 않으면 신호
        open(st, "w").write("garbage")
        assert F.update(st, image_with_smooth(0.45))[2] == ["FILLING"]
        open(st, "w").write("garbage")
        assert F.update(st, image_with_smooth(0.30))[2] == []
        # 상태 파일을 쓸 수 없어도 예외 없이 단계를 돌려준다
        assert F.update(os.path.join(d, "no", "dir.json"), image_with_smooth(0.30))[0] == "empty"


def photo_distribution(photo):
    import cv2
    c = collections.defaultdict(collections.Counter)
    for f in glob.glob(os.path.join(photo, "*", "*")):
        if cv2.imread(f) is None:
            continue
        c[os.path.basename(os.path.dirname(f))][F.level_of(F.smooth_pct(f))] += 1
    for k in sorted(c, key=float):
        print(f"  {int(float(k) * 100):3d}% ->", dict(c[k]))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    if len(sys.argv) > 1:
        photo_distribution(sys.argv[1])
    print("ALL_TESTS_OK")
