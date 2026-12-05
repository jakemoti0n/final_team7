"""통 채움률 추정기 (독립 구현 C).

규칙 (규칙 기반, 학습 없음, opencv+numpy만):
  1) 빈~50% : 어둠 비율(명도 60 미만 픽셀 분율)을 0~50%로 선형 매핑.
     - D_EMPTY = 1.1%  -> 0      (빈 세트 11장 실측 평균 1.10%, 범위 0.85~1.35%)
     - D_HALF  = 23.8% -> 50     (절반 세트 10장 실측 평균 23.84%, 범위 19.78~27.72%)
  2) 50% 래치 : 어둠 기반 출력은 50에서 포화(상한 50). 일단 50에 닿으면 그 이상은
     대형-박스 규칙으로만 100까지 전이 (= 어둠 경로로는 50 밑으로 다시 계산되지 않음).
  3) 대형 박스 1개가 화면 점유율 BOX_FULL_FRAC(30%) 이상이면 100(가득).
     - YOLO 박스 리스트가 주어지면: 단일 박스 최대 점유율로 직접 판정.
     - 박스 없이 이미지 1장만 주어지면: 근접 대형 물체 프록시로 판정.
       가득 세트는 촬영 조건이 달라 어둠 비율이 역전됨(2.85~20.36%, 절반 범위와 겹침).
       실측 결과, 근접 촬영(가득)은 화면의 매끈한(저구배) 표면이 넓고,
       통 내벽 격자/중거리 쓰레기(빈/절반)는 질감이 거칠다는 점에 착안:
         FULL <=> (dark <= 21.7%) AND (smooth >= 34.6%)
         - dark   : 명도 60 미만 분율. 경계 여유: 가득 최대 20.36% / 절반(매끈측) 최소 22.98%
         - smooth : Sobel 구배 크기 < 8 픽셀 분율. 경계 여유: 절반(어둠측) 최대 33.29% / 가득 최소 35.94%
         - 빈 세트는 smooth 13.9~19.1%로 멀리 제외됨.
       임계값은 양쪽 인접 실측값의 중간점(최대 마진점)으로 선정.

입력: 이미지 경로 1개 (+선택: YOLO 박스 리스트)
출력: 0~100 숫자 1개(float)
"""

import os

import cv2
import numpy as np

# ---- 어둠 비율 기준 (실측) ----
DARK_THR = 60          # 명도 임계값 (어둠 판정)
D_EMPTY = 1.1          # 빈 기준 어둠비율 (%) -> 0
D_HALF = 23.8          # 절반 기준 어둠비율 (%) -> 50 (래치점)

# ---- 대형 박스(단일 박스 화면 점유율) 기준 ----
BOX_FULL_FRAC = 0.30   # 단일 박스 점유율 30% 이상이면 가득(100%)

# ---- 이미지 단독 경로용 근접-대형물체 프록시 임계값 (실측 선정) ----
PROXY_DARK_MAX = 21.7    # dark(%) 상한: 가득 최대 20.36 / 절반 최소(매끈측) 22.98의 중간점
PROXY_SMOOTH_MIN = 34.6  # smooth(%) 하한: 절반 최대(어둠측) 33.29 / 가득 최소 35.94의 중간점
SMOOTH_GRAD_THR = 8.0    # Sobel 구배 크기 임계값


def _read_gray(image_path):
    if not os.path.isfile(image_path):
        raise FileNotFoundError(image_path)
    img = cv2.imread(image_path, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("cannot decode image: %s" % image_path)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _dark_ratio(gray):
    """명도 DARK_THR 미만 픽셀 분율 (%)"""
    return float((gray < DARK_THR).mean() * 100.0)


def _smooth_fraction(gray):
    """Sobel 구배 크기가 SMOOTH_GRAD_THR 미만인 픽셀 분율 (0~1)"""
    g = gray.astype(np.float32)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    gm = np.sqrt(gx * gx + gy * gy)
    return float(np.mean(gm < SMOOTH_GRAD_THR))


def _box_fraction(box, img_w, img_h):
    """박스 1개의 화면 점유율(0~1). 실패 시 None.

    허용 형식:
      - [x1, y1, x2, y2] (xyxy; 0~1 정규화 또는 픽셀 절대값, 자동 판별)
      - [x, y, w, h]     (xyxy로 해석 불가할 때 대체 해석: x2<=x1 또는 y2<=y1인 경우)
      - dict: {x1,y1,x2,y2} / {x,y,w,h} / {cx,cy,w,h} (+선택 conf, cls 등 무시)
    """
    try:
        if isinstance(box, dict):
            ks = set(box.keys())
            if {"x1", "y1", "x2", "y2"} <= ks:
                x1, y1, x2, y2 = (float(box[k]) for k in ("x1", "y1", "x2", "y2"))
            elif {"x", "y", "w", "h"} <= ks:
                x, y, w, h = (float(box[k]) for k in ("x", "y", "w", "h"))
                x1, y1, x2, y2 = x, y, x + w, y + h
            elif {"cx", "cy", "w", "h"} <= ks:
                cx, cy, w, h = (float(box[k]) for k in ("cx", "cy", "w", "h"))
                x1, y1, x2, y2 = cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2
            else:
                return None
        else:
            x1, y1, x2, y2 = (float(v) for v in list(box)[:4])
            if x2 <= x1 or y2 <= y1:
                # xywh(또는 cxcywh가 아닌)로 재해석 시도
                x, y, w, h = x1, y1, x2, y2
                if w <= 0 or h <= 0:
                    return None
                x1, y1, x2, y2 = x, y, x + w, y + h
        if x2 <= x1 or y2 <= y1:
            return None
        if max(abs(x1), abs(y1), abs(x2), abs(y2)) <= 1.0 + 1e-9:
            area = (x2 - x1) * (y2 - y1)  # 정규화 좌표: 그대로 분율
        else:
            area = (x2 - x1) * (y2 - y1) / float(img_w * img_h)
        return float(np.clip(area, 0.0, 1.0))
    except Exception:
        return None


def _max_box_fraction(boxes, img_w, img_h):
    best = 0.0
    for b in boxes:
        f = _box_fraction(b, img_w, img_h)
        if f is not None and f > best:
            best = f
    return best


def estimate_fill(image_path, boxes=None, empty_ref=None):
    """통 채움률 추정 (0~100 float).

    :param image_path: 이미지 파일 경로
    :param boxes: 선택. YOLO 박스 리스트(형식은 _box_fraction 참조).
                  단일 박스 최대 점유율이 30% 이상이면 100.0 반환.
    :param empty_ref: 선택. 카메라별 빈통 기준 dict.
                  {"dark": 빈통 어둠비율, "smooth_full_min": 가득 프록시 하한}.
                  없으면 폰카메라 실측 기본값 사용.
    """
    gray = _read_gray(image_path)
    h, w = gray.shape[:2]
    ref = empty_ref or {}
    d_empty = float(ref.get("dark", D_EMPTY))
    d_half = float(ref.get("dark_half", D_HALF))
    smooth_min = float(ref.get("smooth_full_min", PROXY_SMOOTH_MIN))

    # 1) YOLO 박스 경로: 단일 박스 점유율 규칙 (측정 불가 시 이미지 경로로 대체)
    if boxes is not None:
        try:
            if _max_box_fraction(list(boxes), w, h) >= BOX_FULL_FRAC:
                return 100.0
        except TypeError:
            pass  # iterable이 아니면 이미지 경로로 계속

    dark = _dark_ratio(gray)

    # 2) 이미지 단독 대형-물체 프록시: 조건 만족 시 가득(100%)
    #    (가득 세트 어둠 역전 실측에 따른 예외 규칙 — 0 판정보다 먼저 검사.
    #     Pi캠 실측(0/50/100): smooth 72가 가득↔절반 경계
    #     (절반 최대 71.1 / 가득 76.6~89.7 중 4장, 어둠 상한 없음 — 근접=가득).
    #     ref에 "proxy_dark_max": null 이면 어둠 상한을 적용하지 않음.)
    proxy_dark_max = ref.get("proxy_dark_max", PROXY_DARK_MAX)
    if (proxy_dark_max is None or dark <= float(proxy_dark_max)) \
            and _smooth_fraction(gray) * 100.0 >= smooth_min:
        return 100.0

    zero_max = float(ref.get("dark_zero_max", d_empty))
    if dark <= zero_max:
        return 0.0

    # 3) 어둠 비율 -> 0~50 선형 매핑 + 50 래치(상한)
    span = max(d_half - d_empty, 0.1)
    base = 50.0 * (dark - d_empty) / span
    return float(np.clip(base, 0.0, 50.0))
