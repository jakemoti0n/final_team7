# 307 추가학습(라벨별 200장) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 307 train에서 11종 매핑 기준 라벨별 200장씩 뽑아 신각도 실사+합성과 혼합 파인튜닝한다

**Architecture:** TL zip 인덱싱→라벨별 200 이미지 샘플링→29→11 매핑 YOLO 변환→신각도셋과 혼합→yolo11n 저LR 파인튠→신구 val 평가→IMX500 변환·배포

**Tech Stack:** Python 3.10+, Ultralytics YOLO11n 640, ONNX, IMX500 pbtxt

**Spec:** docs/superpowers/specs/2026-10-28-recycle-bin-sorting-design.md

## Global Constraints
- 원본 29종 삭제 금지, 매핑표로만 11종 축소
- YOLO bbox 정규화 xywh, 경계 클리핑 필수, overflow>0.01 집계
- 신각도 바닥 폴리곤 `[[0.440,0.480],[0.668,0.492],[0.680,1.0],[0.380,1.0]]` 안쪽만 합성 배치
- general은 307에 없음, `/media/hg/Crucial X6/Ubuntu/general_holdout_test`(344장·박스 505·cls 10) 활용
- C 지배 편향 방지, 소스(A/B/C) 캡 적용
- 파인튜닝은 저LR·소epoch, 구각도 혼합 망각 방지

## Review Focus
- 멀티라벨 이미지 중복 집계로 특정 이미지가 한 클래스에 편중되는가
- battery/c_9 극소 클래스가 200장을 채우지 못하는데 무리하게 중복 복제하는가
- x==0 general 변환 오류(과거 3,902건)가 재발하는가
- A/B/C zip간 동일 파일명 충돌로 덮어쓰기가 발생하는가
- 한글·공백·`.irx*` 미완 zip 경로에서 리더가 크래시나는가

---

### Task 1: 307 인덱스 + 라벨별 200장 샘플링

**Files:**
- Create: `scripts/sample_307_200per.py`
- Create: `data/307_sample/manifest.csv`
- Test: `tests/test_sample_307.py`

**Interfaces:**
- Consumes: 307 TL zip (`.../01-1.정식개방데이터/Training/02.라벨링데이터/TL_*.zip`), 29→11 매핑표
- Produces: `sample_image_list(key, src, y11, json_path) -> list`, `manifest.csv(image_key, src_zip, y11_labels, n_box)` — Task 2가 사용

- [ ] **Step 1: Write the failing test**

```python
def test_manifest_counts():
    rows = read_manifest("data/307_sample/manifest.csv")
    assert count_per_label(rows, "plastic") == 200
    assert count_per_label(rows, "battery") <= 200  # 부족 허용

def test_no_filename_collision():
    assert no_duplicate_image_key("data/307_sample/manifest.csv")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_sample_307.py -v`
Expected: FAIL with "manifest not found"

- [ ] **Step 3: Implement `scripts/sample_307_200per.py`**

전 TL zip 순회→objects class_name→11종 매핑→이미지키=`{src}_{basename}`→라벨별 셔플(seed=42)→라벨별 200장 탐욕 선택(이미 선택된 이미지 재사용 우선으로 dedupe)→소스캡(A/B/C 각 라벨당 최대 60%)→manifest.csv 기록. battery 미달시 있는 만큼만, 부족분은 Task 3 합성으로 표기.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_sample_307.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/sample_307_200per.py tests/test_sample_307.py
git commit -m "feat: sample 200 per label from 307 train"
```

### Task 2: 29→11 매핑 YOLO 변환 + 검증

**Files:**
- Create: `scripts/convert_307_to_yolo.py`
- Create: `data/307_sample/labels/` + `data/307_sample/images/`
- Test: `tests/test_convert_307.py`

**Interfaces:**
- Consumes: `manifest.csv`, TL json coord(x,y,width,height), 원천 jpg(zip TS_*)
- Produces: `yolo_txt(cls_xywh_norm)` 파일 — Task 3이 혼합

- [ ] **Step 1: Write the failing test**

```python
def test_yolo_format():
    assert line_to_parts("5 0.5 0.5 0.2 0.3")[0] == 5

def test_no_overflow():
    assert max_overflow("data/307_sample/labels") <= 0.01

def test_general_x_zero_absent():
    assert no_zero_x_general("data/307_sample/labels")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_convert_307.py -v`
Expected: FAIL with "labels dir not found"

- [ ] **Step 3: Implement `convert_307_to_yolo.py` in `scripts/convert_307_to_yolo.py`**

매핑: `c_1/c_1_01→paper, c_2_01→carton, c_2_02/c_2_02_01→cup, c_3/c_3_01→can, c_4_*→glass, c_5_*→pet, c_6/c_6_01→plastic, c_7/c_7_01→vinyl, c_8_*→foam, c_9→battery`, 미정의 ValueError. 픽셀→정규화, 클리핑, 원천 zip에서 jpg 추출시 키 매칭, 빈 objects→빈 txt 유지.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_convert_307.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/convert_307_to_yolo.py tests/test_convert_307.py
git commit -m "feat: convert 307 sample to yolo11"
```

### Task 3: 신각도 혼합셋 구성

**Files:**
- Modify: `synth_build.py`
- Create: `data/mix_ft/data.yaml`
- Test: `tests/test_mix_dataset.py`

**Interfaces:**
- Consumes: Task 2 산출물 + 신각도 실사(`pi_mount2/calib/oneshot/`+추가수집) + 합성 + 기존 recycle11 train
- Produces: `data/mix_ft/{train,val}/images|labels`, `data.yaml` — Task 4가 학습

- [ ] **Step 1: Write the failing test**

```python
def test_mix_has_both_domains():
    assert has_source("data/mix_ft", "307") and has_source("data/mix_ft", "new_angle")

def test_floor_roi_respected():
    assert all_centers_inside("data/mix_ft", [[0.440,0.480],[0.668,0.492],[0.680,1.0],[0.380,1.0]])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_mix_dataset.py -v`
Expected: FAIL with "mix dir not found"

- [ ] **Step 3: Implement 혼합 구성**

307 10종×200(약 2,000) + general_holdout 344장(cls 10·505박스) + 신각도 실사(클래스당 50~100 목표) + 합성(부족분, 바닥 폴리곤 중심 `x 0.35~0.68 y 0.48~0.70`) + 구각도 일부(망각 방지 20%)→train, 신/구 val 분리 기록.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_mix_dataset.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add data/mix_ft/data.yaml tests/test_mix_dataset.py
git commit -m "feat: build mixed fine-tune dataset"
```

### Task 4: 저LR 파인튠 + 신구 val 평가

**Files:**
- Create: `scripts/train_ft_307mix.py`
- Create: `runs/ft_307mix/metrics.txt`
- Test: `tests/test_ft_metrics.py`

**Interfaces:**
- Consumes: `data/mix_ft/data.yaml`, `best_f1.pt`
- Produces: `best_ft.pt`, `metrics.txt(mAP, recall)` — Task 5가 변환

- [ ] **Step 1: Write the failing test**

```python
def test_metrics_exist():
    m = read_metrics("runs/ft_307mix/metrics.txt")
    assert m["map50_new"] >= 0.70 and m["map50_old"] >= 0.60
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_ft_metrics.py -v`
Expected: FAIL with "metrics not found"

- [ ] **Step 3: Implement `train_ft_307mix.py`**

yolo11n load `best_f1.pt`, imgsz=640, epochs=30~50, lr0=0.001, backbone freeze 10 epoch 후 전체 해제, 신/구 val 분리 평가·contaminated recall 기록.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_ft_metrics.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add scripts/train_ft_307mix.py runs/ft_307mix/metrics.txt
git commit -m "feat: fine-tune with 307 mix"
```

### Task 5: 변환·배포 검증

**Files:**
- Modify: `yolo11/recycle11_study/export_onnx.py`
- Create: `best_f1_imx_model/ft_model.pbtxt`
- Test: `tests/test_deploy_e2e.py`

**Interfaces:**
- Consumes: `best_ft.pt`
- Produces: Pi E2E `CAM+VERDICT ≤8s` 확인

- [ ] **Step 1: Write the failing test**

```python
def test_e2e_budget():
    assert e2e_seconds() <= 8.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_deploy_e2e.py -v`
Expected: FAIL with "model not deployed"

- [ ] **Step 3: Implement 변환·배포**

ONNX→IMX500 변환, `recycle11.json` 교체, Pi `camera_server`+`verdict` E2E 측정 기록.

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_deploy_e2e.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add yolo11/recycle11_study/export_onnx.py
git commit -m "feat: deploy fine-tuned model"
```
