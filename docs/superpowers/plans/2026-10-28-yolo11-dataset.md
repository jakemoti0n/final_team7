# YOLO 1차 검출 데이터셋 구축 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 개방데이터 29종을 11종으로 매핑해 YOLO11n 1차 학습용 데이터셋을 만든다

**Architecture:** JSON 파싱→29→11 매핑→YOLO txt 변환→data.yaml 생성, 원본 보존 후 매핑표로 정책대응

**Tech Stack:** Python 3.10+, Ultralytics YOLO11n, JSON, YAML

**Spec:** docs/superpowers/specs/2026-10-28-recycle-bin-sorting-design.md

## Global Constraints
- 원본 29종 삭제 금지, 매핑표로만 축소
- YOLO bbox는 정규화 xywh, 좌표 클리핑 필수
- A2/A3/B2 극소량은 train에서 제외, val 비율 유지
- C앱 고해상도는 letterbox 640 기준 유지

## Review Focus
- 빈 objects JSON이 YOLO 빈 txt로 변환되는가, 학습시 제외되지 않는가
- bbox가 이미지 경계를 벗어난 경우 클리핑되는가
- class_name 오타/미정의 라벨이 섞여 크래시나는가
- 한글 경로/공백 경로에서 zip 읽기가 깨지는가
- 동일 이미지명이 A/B/C zip간 충돌하는가

---

### Task 1: 매핑표 모듈

**Files:**
- Create: `src/mapping/label_map.py`
- Test: `tests/test_label_map.py`

**Interfaces:**
- Consumes: 없음
- Produces: `LABEL29_TO_11: dict[str,str]`, `TARGET_NAMES: list[str]`, `map_label(c: str) -> str` — Task 2가 사용

- [ ] **Step 1: Write the failing test**

```python
def test_map_29_to_11():
    assert map_label("c_1") == "paper"
    assert map_label("c_5_01_01") == "pet"  # 오염/다중은 재질로 환원
    assert map_label("c_9") == "battery"

def test_target_order_fixed():
    assert TARGET_NAMES == ["paper","carton","cup","can","glass","pet","plastic","vinyl","foam","battery","general"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_label_map.py -v`
Expected: FAIL with "map_label not defined"

- [ ] **Step 3: Implement `map_label(c: str) -> str` in `src/mapping/label_map.py`**

29종 전수 딕셔너리 + 미정의 시 ValueError

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_label_map.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/mapping/label_map.py tests/test_label_map.py
git commit -m "feat: add 29 to 11 label mapping"
```

### Task 2: JSON→YOLO 변환기

**Files:**
- Create: `src/data/convert_aihub_to_yolo.py`
- Test: `tests/test_convert.py`

**Interfaces:**
- Consumes: `map_label` from Task 1
- Produces: `convert_json(obj: dict, img_w: int, img_h: int) -> list[str]`, `convert_zip(zip_path: str, out_dir: str) -> int` — Task 3이 사용

- [ ] **Step 1: Write the failing test**

```python
def test_convert_clips_and_normalizes():
    lines = convert_json({"objects":[{"class_name":"c_3","annotation":{"coord":{"x":-10,"y":0,"width":200,"height":100}}}],"Image":"a.jpg"}, 1000, 500)
    assert len(lines) == 1
    cid, cx, cy, w, h = map(float, lines[0].split())
    assert 0.0 <= cx <= 1.0 and 0.0 <= cy <= 1.0

def test_empty_objects_gives_empty_txt():
    assert convert_json({"objects":[],"Image":"b.jpg"}, 640, 640) == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_convert.py -v`
Expected: FAIL with "convert_json not defined"

- [ ] **Step 3: Implement `convert_json` + `convert_zip` in `src/data/convert_aihub_to_yolo.py`**

Info.RESOLUTION 파싱, bbox 클리핑 후 정규화, 빈 objects는 빈 txt 생성, 이미지명 충돌시 접두사 A/B/C 유지

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_convert.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/data/convert_aihub_to_yolo.py tests/test_convert.py
git commit -m "feat: add aihub json to yolo converter"
```

### Task 3: 데이터셋 빌드 + data.yaml

**Files:**
- Create: `src/data/build_dataset.py`, `configs/recycle11.yaml`
- Test: `tests/test_build.py`

**Interfaces:**
- Consumes: `convert_zip` from Task 2
- Produces: `datasets/recycle11/{train,val}/images|labels`, `configs/recycle11.yaml` — YOLO 학습이 사용

- [ ] **Step 1: Write the failing test**

```python
def test_yaml_has_11_names():
    import yaml
    d = yaml.safe_load(open("configs/recycle11.yaml"))
    assert d["nc"] == 11
    assert d["names"][10] == "general"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_build.py -v`
Expected: FAIL with file not found

- [ ] **Step 3: Implement `build_dataset` in `src/data/build_dataset.py`**

Training/Validation zip 순회, A2/A3/B2 제외 옵션, train/val 분리 유지, data.yaml 생성 (path, train, val, nc, names)

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/test_build.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/data/build_dataset.py configs/recycle11.yaml tests/test_build.py
git commit -m "feat: add dataset builder and recycle11 yaml"
```
