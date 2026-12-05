"""통 채움 3단계: 비어 있음(empty) / 차는 중(filling) / 거의 가득(near_full).

지표는 하나, 「매끈한 픽셀 비율」(smooth, %)이다. 그레이스케일 Sobel 구배 크기가
8 미만인 픽셀의 비율로, fill_estimator_C._smooth_fraction과 같은 계산이다.
통에 물건이 쌓여 카메라에 가까워질수록 초점이 흐려지고 큰 면이 화면을 채워 값이 커진다.

경계 (2026-12-05, ~/Desktop/photo 0/25/50/75/100% 69장, fill_threshold.py):
  0% 28.1–36.7, 25% 39.7–65.1, 50% 52.2–77.1, 75% 51.9–84.3, 100% 64.5–89.7
  EMPTY_MAX 38  : 0%와 25%를 34장 모두 가름
  FULL_MIN  63  : 75%와 100% 경계(62.6). 50/75%는 겹쳐서 가르지 않는다
단계가 경계 근처에서 깜빡이지 않도록, 내려갈 때는 여유 폭만큼 더 내려가야 바뀐다.
  거의 가득 → 차는 중 : FULL_MIN - HYST_FULL(2) 미만
  차는 중 → 비어 있음 : EMPTY_MAX - HYST_EMPTY(0.5) 이하
  빈 쪽 여유가 작은 까닭: 설치된 통에서 빈 통 37.0(촬영마다 거의 같음), 병 하나
  38.2–38.9로 차이가 2보다 작다(2026-12-05 실측). 여유를 2로 두면 비운 뒤에도
  「비어 있음」으로 내려가지 못한다.
"""
import json
import os

import cv2
import numpy as np

EMPTY_MAX = 38.0
FULL_MIN = 63.0
HYST_FULL = 2.0
HYST_EMPTY = 0.5
SMOOTH_GRAD_THR = 8.0
LEVELS = ("empty", "filling", "near_full")
# 단계가 올라갈 때 한 번 내는 신호
RISE_SIGNAL = {"filling": "FILLING", "near_full": "NEAR_FULL"}


def smooth_pct(image):
    """매끈한 픽셀 비율(%). image는 BGR 배열 또는 파일 경로."""
    if isinstance(image, (str, os.PathLike)):
        image = cv2.imread(str(image), cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("cannot decode image")
    gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    g = gray.astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return float(np.mean(np.sqrt(gx * gx + gy * gy) < SMOOTH_GRAD_THR) * 100.0)


def level_of(smooth, prev=None):
    """smooth 값의 단계. prev(직전 단계)가 있으면 내려갈 때만 여유 폭을 적용한다."""
    if smooth >= FULL_MIN:
        raw = "near_full"
    elif smooth > EMPTY_MAX:
        raw = "filling"
    else:
        raw = "empty"
    if prev not in LEVELS or LEVELS.index(raw) >= LEVELS.index(prev):
        return raw
    # 내려가는 경우: 한 칸씩, 각 경계보다 여유 폭만큼 더 낮아야 내려간다
    level = prev
    if level == "near_full" and smooth < FULL_MIN - HYST_FULL:
        level = "filling"
    if level == "filling" and smooth <= EMPTY_MAX - HYST_EMPTY:
        level = "empty"
    return level


def update(state_path, image):
    """단계를 구하고 state_path에 저장한다. (단계, smooth, 신호 목록)을 돌려준다.

    신호는 단계가 올라갈 때만 한 번: FILLING, NEAR_FULL(비어 있음에서 바로
    거의 가득으로 가면 NEAR_FULL 하나). 상태 파일을 못 읽으면 직전 단계 없음으로 본다.
    """
    smooth = round(smooth_pct(image), 1)
    try:
        prev = json.loads(open(state_path).read()).get("level")
    except (OSError, ValueError, AttributeError):
        prev = None
    level = level_of(smooth, prev)
    signals = []
    if prev in LEVELS and LEVELS.index(level) > LEVELS.index(prev):
        signals.append(RISE_SIGNAL[level])
    elif prev not in LEVELS and level != "empty":
        signals.append(RISE_SIGNAL[level])
    tmp = str(state_path) + ".tmp"
    try:
        with open(tmp, "w") as f:
            json.dump({"level": level, "smooth": smooth}, f)
        os.replace(tmp, state_path)
    except OSError:
        pass
    return level, smooth, signals
