"""통 채움률 추정기 (독립 구현 A).

규칙 (학습 금지, 규칙 기반, stdlib+opencv+numpy만 사용):
  1) 빈~50% : 회색역(저채도 비율)으로 0~50% 추정.
  2) 50% 래치: 45% 이상은 50으로 스냅, 이후 하락하지 않음(단일 호출 내 스냅 +
     스트림용 별도 래치 래퍼 제공).
  3) 50% 이상(통 바닥 메시가 가려진 상태)에서 대형 박스
     (단일 박스 화면 점유율 X% 이상, X=25) 검출 시 가득(100%).

입력: 이미지 경로 1개 (+선택: YOLO 박스 리스트).
출력: 0~100 숫자 1개(float).

YOLO 박스가 주어지면 그 최대 점유율로 가득 판정, 없으면 이미지 전용
프록시(메시 가시율 + 단일 균일면적)로 판정한다.
"""

import os

import cv2
import numpy as np

# ---- 규칙 상수 ----
EMPTY_GRAY_REF = 0.90   # 빈 통 중심 ROI 저채도 비율 기준값
GRAY_SLOPE = 142.0      # fill = SLOPE * (REF - gray), 0~50 클립
LATCH_SNAP = 45.0        # 이 이상은 50으로 스냅(래치)
FULL_GATE_MESH_C = 0.10  # 통 바닥 메시가 이 미만이면 '50% 이상'으로 간주
SIDE_MESH_THRESH = 0.038  # 측면 메시 가시율 임계 (미만이면 근접·가득)
UNIFORM_THRESH = 0.45     # 단일 균일면(흰색/고채도) 최대 CC 임계
LARGE_BOX_X = 0.25        # 단일 박스 화면 점유율 X (25%)

_latched = False  # 스트림용 프로세스 내 래치 상태 (기본 estimate_fill은 무상태)


def reset_latch():
    """스트림 래치 상태 초기화."""
    global _latched
    _latched = False


def _low_sat_ratio(hsv_roi):
    """저채도(S<50) 픽셀 비율."""
    return float((hsv_roi[:, :, 1] < 50).mean())


def _mesh_map(img):
    """암회색(S<60,V<130) + 고주파 질감(Laplacian>8) 마스크."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    s = hsv[:, :, 1].astype(np.int32)
    v = hsv[:, :, 2].astype(np.int32)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    lap = np.abs(cv2.Laplacian(gray, cv2.CV_64F))
    return ((s < 60) & (v < 130) & (lap > 8))


def _image_cues(img):
    h, w = img.shape[:2]
    x0, x1 = int(w * 0.12), int(w * 0.88)
    hsv_roi = cv2.cvtColor(img[:, x0:x1], cv2.COLOR_BGR2HSV)
    gray_ratio = _low_sat_ratio(hsv_roi)

    mesh = _mesh_map(img)
    mesh_c = float(mesh[:, int(w * 0.30):int(w * 0.70)].mean())
    mesh_l = float(mesh[:, int(w * 0.02):int(w * 0.14)].mean())
    mesh_r = float(mesh[:, int(w * 0.86):int(w * 0.98)].mean())

    hsv_small = cv2.cvtColor(cv2.resize(img, (160, 120)), cv2.COLOR_BGR2HSV)
    ss, vv = hsv_small[:, :, 1], hsv_small[:, :, 2]
    white = ((ss < 60) & (vv > 150)).astype(np.uint8) * 255
    n, _, st, _ = cv2.connectedComponentsWithStats(white, 8)
    white_cc = float(st[1:, cv2.CC_STAT_AREA].max() / white.size) if n > 1 else 0.0
    sat = ((ss > 120)).astype(np.uint8) * 255
    n2, _, st2, _ = cv2.connectedComponentsWithStats(sat, 8)
    sat_cc = float(st2[1:, cv2.CC_STAT_AREA].max() / sat.size) if n2 > 1 else 0.0
    return gray_ratio, mesh_c, max(mesh_l, mesh_r), max(white_cc, sat_cc)


def _max_box_ratio(boxes, img_w, img_h):
    """박스 리스트에서 최대 화면 점유율. xyxy/xywh/정규화/절대값 자동 판별."""
    best = 0.0
    for b in boxes:
        try:
            if isinstance(b, dict):
                if all(k in b for k in ("x1", "y1", "x2", "y2")):
                    x1, y1, x2, y2 = b["x1"], b["y1"], b["x2"], b["y2"]
                elif all(k in b for k in ("x", "y", "w", "h")):
                    x, y, ww, hh = b["x"], b["y"], b["w"], b["h"]
                    x1, y1, x2, y2 = x, y, x + ww, y + hh
                else:
                    continue
            else:
                b = list(b)
                if len(b) == 6:  # (cls, ...) 포함형
                    b = b[-4:]
                elif len(b) == 5:  # (cls, xc, yc, w, h) YOLO형
                    _, xc, yc, ww, hh = b
                    best = max(best, float(ww * hh))
                    continue
                if len(b) != 4:
                    continue
                a0, a1, a2, a3 = (float(v) for v in b)
                if a2 <= 1.0 and a3 <= 1.0 and a2 > a0 and a3 > a1:
                    x1, y1, x2, y2 = a0, a1, a2, a3  # 정규화 xyxy
                elif a0 <= 1.0 and a1 <= 1.0 and a2 <= 1.0 and a3 <= 1.0:
                    x1, y1, x2, y2 = a0, a1, a0 + a2, a1 + a3  # 정규화 xywh
                else:
                    if a2 > a0 and a3 > a1 and a2 <= img_w and a3 <= img_h:
                        x1, y1, x2, y2 = a0, a1, a2, a3  # 절대 xyxy
                    else:
                        x1, y1, x2, y2 = a0, a1, a0 + a2, a1 + a3  # 절대 xywh
                if max(abs(x1), abs(y1), abs(x2), abs(y2)) <= 1.0:
                    area = (x2 - x1) * (y2 - y1)
                else:
                    area = (x2 - x1) * (y2 - y1) / (img_w * img_h)
                best = max(best, float(area))
                continue
            # dict 경로
            if max(abs(x1), abs(y1), abs(x2), abs(y2)) <= 2.0:
                area = (x2 - x1) * (y2 - y1)
            else:
                area = (x2 - x1) * (y2 - y1) / (img_w * img_h)
            best = max(best, float(area))
        except Exception:
            continue
    return max(0.0, best)


def estimate_fill(image_path, boxes=None):
    """이미지 1장의 통 채움률을 0~100 float으로 반환.

    boxes가 주어지면 최대 박스 점유율이 LARGE_BOX_X(0.25) 이상일 때 100.
    boxes가 없으면 이미지 프록시(메시 소실 + 단일 균일면)로 100 판정.
    """
    if not os.path.isfile(image_path):
        raise FileNotFoundError(image_path)
    img = cv2.imread(image_path, cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("unreadable image: %s" % image_path)
    h, w = img.shape[:2]

    gray_ratio, mesh_c, side_mesh, uniform_max = _image_cues(img)

    # 1) 회색역 -> 0~50
    base = GRAY_SLOPE * (EMPTY_GRAY_REF - gray_ratio)
    base = float(min(50.0, max(0.0, base)))

    # 2) 50% 래치: 스냅 (하락 없음)
    if base >= LATCH_SNAP:
        base = 50.0

    # 3) 가득(100%): 대형 단일 박스
    full = False
    if boxes is not None:
        try:
            br = _max_box_ratio(list(boxes), w, h)
        except TypeError:
            br = 0.0
        if br >= LARGE_BOX_X:
            full = True
    else:
        above_half = mesh_c < FULL_GATE_MESH_C  # 통 바닥이 가려짐 = 50% 이상
        close_up = (side_mesh < SIDE_MESH_THRESH) or (uniform_max >= UNIFORM_THRESH)
        if above_half and close_up:
            full = True

    return 100.0 if full else float(base)


def estimate_fill_latched(image_path, boxes=None):
    """스트림용: 한번 50 이상이면 이후 50 미만으로 하락하지 않는 래치 버전."""
    global _latched
    v = estimate_fill(image_path, boxes)
    if v >= 50.0:
        _latched = True
    if _latched and v < 50.0:
        return 50.0
    return float(v)


if __name__ == "__main__":
    import sys

    for p in sys.argv[1:]:
        print(p, estimate_fill(p))
