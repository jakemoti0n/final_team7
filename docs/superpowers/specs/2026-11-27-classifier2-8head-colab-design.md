# 2차 분류 8헤드 코랩 파인튠 설계 (2026-11-27)

## 1. 목적·범위
- EfficientNet-Lite0 224 8헤드(`glass_color_9class, pet_state, plastic_state, vinyl_state, paper_state, cup_state, foam_sort, can_state`)를 기존 pth 기점으로 파인튠.
- `DIRECT(carton, battery, general)`는 ONNX 없이 유지, `verdict.py HEAD_OF` 매핑 변경 없음.
- 새 실사샷(YOLO 11클래스 zip 3종)은 상태 라벨이 없어 이번 범위 제외, 나중에 별도 추가.

## 2. 데이터 (섹션 1 승인됨)
- 기저: 외장 `/media/hg/Crucial X6/Ubuntu/classifier2` (≈16만장, glass 이미 9class 완성형).
  - per-class train 5000~8000, val 500~800. 기준(150~500, 목표 1000+) 충족.
- 보충: `~/Desktop/2차파인튠_자료/307_sample_2차` 2249장을 헤드별 train에 5~10% 비율로 혼합.
- val: 기존 val 그대로 + 307은 holdout(누수 방지: 동일 원본이 train/val 양쪽 금지).
- 부족 클래스(`pet/labeled 12` 등)는 가중샘플링/오버샘플링.
- Downloads YOLO zip 3종은 11클래스 박스만 있어 2차 직접 사용 불가로 제외.

## 3. 학습 (섹션 2 승인됨)
- 장소: 구글 코랩 (토큰 약 590, 로컬 RTX 3060 6GB는 폴백).
- 베이스: `onnx224_retrain/model/*.pth` 8개 기점 파인튠 (ImageNet 처음부터 아님).
- 하이퍼파라미터: `runs_224_retrain` config 재현 — timm `efficientnet_lite0.ra_in1k`, 224 bicubic, RGB, mean/std ImageNet, AdamW lr 3e-4, weight_decay 0, batch 64, epochs 30, patience 5, seed 42.
- 증강(train): resize+flip+rotate15+jitter normalize v1. val: resize normalize.
- 백본 freeze 없음 (config 재현: 전체 파인튠). 과적합 시에만 후단 freeze 폴백.
- 코랩 노트북 1개로 8헤드 순차 학습, 헤드별 best val pth 저장.
- 목표: 기존 val 상회 — glass 93 / cup 91 / foam 92 / vinyl 84 / paper 80 / plastic 79 / can 79 / pet 72%.

## 4. 출력·연동 (섹션 3)
- 산출물: 헤드별 `efficientnet_lite0_{head}.pth` + `export_onnx.py` 호환 ONNX(opset 18) + `{head}.json`(classes, image_size 224, mean/std, bicubic) + `verify_report.json`(max_abs_diff <1e-4, top1 일치).
- 파일명·클래스 순서·키(`HEAD_OF`, `cls/final` 네임스페이스) 유지 — `verdict.py` 수정 없이 교체 가능.
- 검증: `bench_onnx.py` p50 측정 + `pipe_7_trigger/tests/test_verdict.py` 회귀 + Pi 실투입 1건 E2E.
- 실패 시 롤백: 기존 `onnx224_retrain/model` 그대로 보관, 교체는 원자적 디렉터리 스왑.

## 5. 리스크
- 307 혼합 시 분포-shift 과적합 → 혼합비율 5~10% 상한, val 하락 시 해당 헤드만 혼합 제외.
- 코랩 업로드 2.8GB 시간 → Drive 마운트 또는 tar 분할 업로드, fingerprint로 무결성 확인.
- glass 9class quota 붕괴 금지 → 307 glass는 unsorted라 9class에 직접 혼합 금지(holdout 평가만).
