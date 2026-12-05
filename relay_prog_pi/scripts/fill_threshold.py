#!/usr/bin/env python3
"""단계별 사진 폴더로 채움 지표의 경계를 고른다.

사용:
  python3 fill_threshold.py <사진 폴더> [--only shot_] [--pipe <Pi의 pipe 폴더 사본>]

<사진 폴더> 안에 단계 이름의 하위 폴더를 둔다. 이름은 채움 비율(0~1) 숫자다.
  photo/0/  photo/0.25/  photo/0.5/  photo/0.75/  photo/1/
폴더 이름을 정답으로 삼아, 지표마다
  - 단계별 중앙값과 범위
  - 이웃한 두 단계 사이에서 두 단계 사진을 가장 많이 맞히는 경계(중간점)
  - 그 경계로 전체를 다시 매겼을 때 맞은 장수
를 출력한다. 경계를 고른 사진으로 정확도를 재므로 실제보다 좋게 나온다.

지표:
  smooth  매끈한 픽셀 비율 % (fill_level.smooth_pct). Pi가 지금 쓰는 지표
  dark    어두운 픽셀 비율 % (명도 < 60)
  --pipe를 주면 예전 두 공식도 함께 본다.
  A       판정 서버 공식 (verdict_server_client.fill_pct_bgr, 2026-12-05까지 사용)
  C       추정기 C (7_trigger/fill_estimator_C.py + pipe/fill_empty_ref_picam.json)

--only shot_ : 파일 이름이 shot_ 로 시작하는 사진(AI 카메라)만 쓴다.
              gen_ 은 일반 카메라(IMX708) 사진이라 판정용 사진과 다르다.
"""
import argparse
import glob
import json
import os
import statistics as st
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fill_level  # noqa: E402


def dark_pct(gray):
    return float((gray < 60).mean() * 100.0)


def metric_a(bgr):
    """예전 판정 서버 공식 (verdict_server_client.fill_pct_bgr와 같은 계산)."""
    from PIL import Image
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    small = np.asarray(Image.fromarray(rgb).convert("L").resize((256, 192)))
    sh, sw = small.shape
    ref = float(np.percentile(small[:19, :], 90))
    low = small[int(sh * 0.3):, :]
    high = small[:int(sh * 0.3), int(sw * 0.1):int(sw * 0.9)]
    return 100 * (0.7 * float(1 - (low < ref * 0.55).mean())
                  + 0.3 * float((high < ref * 0.92).mean()))


def best_cuts(rows, m, levels):
    """이웃 단계마다 경계를 고른다. 값이 커질수록 찬다고 보고, 거꾸로면 뒤집는다."""
    meds = [st.median(r[m] for r in rows if r["level"] == lv) for lv in levels]
    sign = 1 if meds[-1] >= meds[0] else -1
    mono = all(sign * (meds[i + 1] - meds[i]) > 0 for i in range(len(meds) - 1))
    cuts = []
    for lo, hi in zip(levels, levels[1:]):
        v_lo = sorted(sign * r[m] for r in rows if r["level"] == lo)
        v_hi = sorted(sign * r[m] for r in rows if r["level"] == hi)
        cand = sorted(set(v_lo + v_hi))
        best = (-1, cand[0])
        for x, y in zip(cand, cand[1:]):
            t = (x + y) / 2
            ok = sum(v <= t for v in v_lo) + sum(v > t for v in v_hi)
            if ok > best[0]:
                best = (ok, t)
        cuts.append((lo, hi, sign * best[1], best[0], len(v_lo) + len(v_hi)))
    return sign, mono, cuts


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photo", help="단계 폴더(0, 0.25, ...)가 든 사진 폴더")
    ap.add_argument("--only", default="", help="파일 이름 앞부분으로 거르기 (예: shot_)")
    ap.add_argument("--pipe", default=None,
                    help="Pi의 ~/pipe 사본. 주면 예전 공식 A·C도 비교")
    a = ap.parse_args()

    metrics = ["smooth", "dark"]
    estimate_fill = ref = None
    if a.pipe:
        sys.path.insert(0, os.path.join(a.pipe, "7_trigger"))
        from fill_estimator_C import estimate_fill  # noqa: E402
        with open(os.path.join(a.pipe, "fill_empty_ref_picam.json")) as f:
            ref = json.load(f)
        metrics = ["A", "C"] + metrics

    dirs = [d for d in os.listdir(a.photo) if os.path.isdir(os.path.join(a.photo, d))]
    try:
        dirs.sort(key=float)
    except ValueError:
        sys.exit("단계 폴더 이름은 숫자(0, 0.25, 0.5, 0.75, 1)여야 합니다: %s" % dirs)

    rows = []
    for d in dirs:
        for f in sorted(glob.glob(os.path.join(a.photo, d, "*"))):
            if a.only and not os.path.basename(f).startswith(a.only):
                continue
            bgr = cv2.imread(f)
            if bgr is None:
                print(f"건너뜀(읽을 수 없음): {f}")
                continue
            gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
            r = dict(level=float(d), file=f, smooth=fill_level.smooth_pct(bgr),
                     dark=dark_pct(gray))
            if a.pipe:
                r["A"] = metric_a(bgr)
                r["C"] = estimate_fill(f, empty_ref=ref)
            rows.append(r)
    levels = sorted({r["level"] for r in rows})
    if len(levels) < 2:
        sys.exit("사진이 든 단계 폴더가 둘 이상 있어야 합니다.")
    print(f"사진 {len(rows)}장, 단계별: " + ", ".join(
        f"{int(lv * 100)}%={sum(r['level'] == lv for r in rows)}" for lv in levels))
    print(f"지금 Pi 경계: EMPTY_MAX={fill_level.EMPTY_MAX} FULL_MIN={fill_level.FULL_MIN}")

    for m in metrics:
        print(f"\n== {m}")
        for lv in levels:
            v = [r[m] for r in rows if r["level"] == lv]
            print(f"  {int(lv * 100):3d}%  중앙 {st.median(v):6.1f}  범위 {min(v):6.1f} – {max(v):6.1f}")
        sign, mono, cuts = best_cuts(rows, m, levels)
        print(f"  중앙값이 단계 순서대로 {'커짐' if sign > 0 else '작아짐'}: "
              f"{'예' if mono else '아니오 (순서가 뒤바뀌는 구간 있음)'}")
        for lo, hi, t, ok, n in cuts:
            print(f"  {int(lo * 100):3d}% | {int(hi * 100):3d}% 경계 {t:6.1f}  두 단계 {n}장 중 {ok}장 맞음")

        def lvl(v):
            k = sum((sign * v) > (sign * c[2]) for c in cuts)
            return levels[min(k, len(levels) - 1)]
        hit = sum(lvl(r[m]) == r["level"] for r in rows)
        near = sum(abs(lvl(r[m]) - r["level"]) <= 0.25 + 1e-9 for r in rows)
        print(f"  전체 {len(rows)}장: 정확히 맞음 {hit} ({hit / len(rows):.0%}), "
              f"한 단계 이내 {near} ({near / len(rows):.0%})")

    # 지금 Pi의 3단계로 한 장씩 매긴 결과 (직전 단계 없이)
    print("\n== 지금 Pi의 3단계 (한 장씩, 직전 단계 없이)")
    for lv in levels:
        c = {}
        for r in rows:
            if r["level"] == lv:
                k = fill_level.level_of(r["smooth"])
                c[k] = c.get(k, 0) + 1
        print(f"  {int(lv * 100):3d}% -> " + ", ".join(f"{k} {n}" for k, n in sorted(c.items())))


if __name__ == "__main__":
    main()
