"""통 채움률 추정기 — 독립 구현 B.

규칙 기반(OpenCV + NumPy만, 학습 없음), 단일 이미지 순수 함수.
래치(50% 유지)는 하드웨어/호출자 책임이며, 본 함수는 순간값만 반환한다.

판정 규칙:
  1) YOLO 박스 리스트가 주어지고, 단일 박스 최대 화면 점유율 >= X(=0.70) → 100.
  2) 박스 미제공 시 OpenCV 폴백: (엣지밀도 < 0.07) AND (V채널 표준편차 < 65)
     AND (평탄영역 최대 블롭 bbox 점유율 >= X=0.70) → 100 (대형 단일 객체 ≒ 가득).
  3) 그 외: 저채도(회색역) 비율 g = mean(S < 40) 를
     fill = 50 * (0.75 - g) / (0.75 - 0.55) 로 0~50 구간에 매핑, [0, 65] 클립.

임계값 근거(검증 31장 실측):
  - 빈 11장: 저채도율 0.712~0.739, 엣지밀도 0.084~0.092, V-std 52~61.
  - 절반 10장: 저채도율 0.214~0.590, 엣지밀도 0.007~0.062, V-std 69~79.
  - 가득 10장: 어둠비율(V<80) 0.026~0.222로 절반(0.243~0.317)보다 낮음 → 어둠/회색
    단일 지표로 가득 분리 불가, 대형객체 게이트 필수.
    가득 실측: 엣지밀도 최대 0.062, V-std 최대 63, 평탄블롭 bbox 최소 0.746
    → 마진을 두고 EDGE_T=0.07, VSTD_T=65, X=0.70 선정.
    (빈은 엣지 게이트에서 전량 제외, 절반은 V-std 게이트에서 전량 제외)
"""

import cv2
import numpy as np

GRAY_SAT_T = 40        # 저채도(회색역) 판정 S 임계값
G_EMPTY_REF = 0.75     # 저채도율 → 0% 기준점 (빈 실측 최대 0.739 + 마진)
G_HALF_REF = 0.55      # 저채도율 → 50% 기준점 (절반 실측 최대 0.590이 35 이상되도록)
BASE_CAP = 65.0        # 비-가득 판정 시 상한 (래치 경계 여유)
EDGE_T = 0.07          # 가득 게이트: 엣지밀도 상한 (가득 실측 최대 0.062)
VSTD_T = 65.0          # 가득 게이트: V 표준편차 상한 (가득 최대 63 / 절반 최소 69)
OCC_X = 0.70           # 가득 게이트: 단일 객체 화면 점유율 (가득 실측 최소 0.746)


def _largest_smooth_bbox_ratio(gray: np.ndarray, edge: np.ndarray) -> float:
    """엣지膨脹 반전 마스크의 최대 컴포넌트 bbox 화면 점유율."""
    h, w = gray.shape
    dil = cv2.dilate(edge, np.ones((9, 9), np.uint8), iterations=2)
    smooth = np.uint8(dil == 0) * 255
    cnts, _ = cv2.findContours(smooth, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return 0.0
    c = max(cnts, key=cv2.contourArea)
    _, _, bw, bh = cv2.boundingRect(c)
    return float(bw * bh) / float(h * w)


def _max_box_ratio(boxes, img_h: int, img_w: int) -> float:
    """YOLO 박스 리스트의 최대 화면 점유율.

    지원 형식: 각 박스는 [x1, y1, x2, y2] (픽셀 또는 0~1 정규화 자동 판별),
    또는 x1/y1/x2/y2 키의 dict, 또는 ultralytics Boxes 객체(duck-typing).
    """
    if boxes is None:
        return 0.0
    # ultralytics Boxes duck-typing (torch를 import하지 않음)
    try:
        if hasattr(boxes, "xyn") or hasattr(boxes, "xyxyn"):
            xyn = boxes.xyn if hasattr(boxes, "xyn") else boxes.xyxyn
            import numpy as _np  # 이미 numpy만 사용
            arr = _np.asarray(xyn.cpu().numpy() if hasattr(xyn, "cpu") else xyn,
                              dtype=float).reshape(-1, 4)
            return float(max((b[2] - b[0]) * (b[3] - b[1]) for b in arr)) if len(arr) else 0.0
        if hasattr(boxes, "xyxy"):
            xyxy = boxes.xyxy
            arr = np.asarray(xyxy.cpu().numpy() if hasattr(xyxy, "cpu") else xyxy,
                             dtype=float).reshape(-1, 4)
            boxes = [row for row in arr]
    except Exception:
        pass
    best = 0.0
    for b in boxes:
        try:
            if isinstance(b, dict):
                x1, y1, x2, y2 = float(b["x1"]), float(b["y1"]), float(b["x2"]), float(b["y2"])
            else:
                x1, y1, x2, y2 = (float(v) for v in list(b)[:4])
        except Exception:
            continue
        if x2 < x1:
            x1, x2 = x2, x1
        if y2 < y1:
            y1, y2 = y2, y1
        if max(x1, y1, x2, y2) <= 1.0 and min(x1, y1) >= 0.0:
            area = (x2 - x1) * (y2 - y1)  # 정규화 좌표
        else:
            area = (x2 - x1) * (y2 - y1) / float(img_h * img_w)
        if area > best:
            best = area
    return float(best)


def estimate_fill(image_path, boxes=None) -> float:
    """단일 이미지의 통 채움률 순간값 추정. 0~100 float 반환 (래치 없음)."""
    img = cv2.imread(str(image_path))
    if img is None:
        raise FileNotFoundError(f"image not found: {image_path}")
    h, w = img.shape[:2]

    # 규칙 1: YOLO 대형 박스 → 가득
    if boxes is not None and _max_box_ratio(boxes, h, w) >= OCC_X:
        return 100.0

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    sat = hsv[:, :, 1]
    val = hsv[:, :, 2].astype(np.float64)

    # 규칙 2 (0~50%): 회색역 저채도 비율
    gray_ratio = float(np.mean(sat < GRAY_SAT_T))

    # 규칙 3 (50%↑ 대형 객체 → 가득) OpenCV 폴백 게이트
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    edge = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150)
    edge_density = float(np.mean(edge > 0))
    v_std = float(np.std(val))
    occ = _largest_smooth_bbox_ratio(gray, edge)
    if edge_density < EDGE_T and v_std < VSTD_T and occ >= OCC_X:
        return 100.0

    if gray_ratio >= G_EMPTY_REF:
        return 0.0
    fill = 50.0 * (G_EMPTY_REF - gray_ratio) / (G_EMPTY_REF - G_HALF_REF)
    return float(np.clip(fill, 0.0, BASE_CAP))
