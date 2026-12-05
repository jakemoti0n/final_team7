# Pi 파이프라인 재구축 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 촬영→검출→크롭→분류→판정→종류별 저장을 단일 실행으로 묶고 검증 6건을 제거한다.

**Architecture:** detect_one이 박스+스틸을 run_id로 쌍 기록, verdict는 쌍 검증 후 판정. flock 단일실행, 원자적 쓰기, ONNX 세션 캐시.

**Tech Stack:** Python 3.13, modlib, onnxruntime, rpicam-still, fcntl/flock

**Spec:** docs/sessions/2026-11-06-recycle-pi-integration.md + 본 계획서 (검증 리포트: 세션 내 에이전트 2종)

## Global Constraints

- Pi 경로는 절대 (`/home/automaton/...`), pipe 내부는 상대 (`Path(__file__).parent.parent`).
- ONNX 입력 224, BICUBIC, 정규화는 각 헤드 json의 mean/std.
- 칩 확신 하한 CONF_MIN=0.50.
- 1차 11종 = labels.txt 순서와 일치.

## Review Focus

- 0건 검출 시 빈 박스+새 스틸 쌍이 저장되고 verdict가 정상 종료하는가.
- detect와 verdict가 동시 실행되면 두 번째가 즉시 종료되는가.
- boxes.json 기록 중 verdict가 읽으면 깨진 JSON 대신 이전 완성본을 보는가.
- 스틸과 박스의 시각 차가 300초를 넘으면 verdict가 거부하는가.
- unknown 클래스가 와도 전체 중단 없이 건너뛰는가.

---

### Task 1: 쌍 기록 detect (신선도+원자성)

**Files:**
- Modify: `/home/automaton/pipe/2_detect/detect_one.py`
- Modify: `/home/automaton/imx500/detect_demo.py` (구 스크립트: flock 참여 + 0건 시 빈 박스 기록 + deploy overwrite=False... 단, 구 스크립트는 폐기 권장 — 본 태스크는 detect_one만 수정)

**Interfaces:**
- Consumes: modlib Detections(bbox 0~1 xyxy, confidence, class_id), labels.txt
- Produces: `/tmp/run.json` {run_id, t_capture}, `/tmp/boxes.<run_id>.json`, `/tmp/still.<run_id>.jpg`, 원자적 rename

- [ ] **Step 1: run_id 생성 + flock 유지 확인** — `detect_one.py`에 실행 시작 시 `run_id=time.strftime('%Y%m%d-%H%M%S')` 생성, 기존 flock 유지.
- [ ] **Step 2: 박스를 임시파일+rename으로 기록** — `/tmp/boxes.<run_id>.json.tmp`에 쓰고 `os.replace`로 확정. 0건이면 `[]` 기록.
- [ ] **Step 3: 스틸을 run_id명으로 촬영** — `/tmp/still.<run_id>.jpg`, 완성 후 `/tmp/run.json`에 `{run_id}` 기록 (완성 표시).
- [ ] **Step 4: Pi에서 실행 검증** — `~/venv_onnx/bin/python ~/pipe/2_detect/detect_one.py`, `/tmp/run.json`+박스+스틸 3종 존재 확인.
- [ ] **Step 5: Commit** — 변경 파일을 git에 기록 (Pi 작업물은 제외, 계획서만 커밋).

### Task 2: 쌍 검증 verdict (신선도 게이트)

**Files:**
- Modify: `/home/automaton/pipe/5_verdict/verdict.py`

**Interfaces:**
- Consumes: `/tmp/run.json` → boxes+still 쌍 경로
- Produces: `5_verdict/sorted/<cls>/<run_id>_<cls>_<final>.jpg` + 판정 로그

- [ ] **Step 1: run.json 읽기 추가** — `/tmp/run.json` 없으면 `NO_RUN` 출력 후 exit 2. 스틸 단독 재촬영 로직 삭제 (detect 소유).
- [ ] **Step 2: 쌍 신선도 게이트** — run_id 시각과 현재 300초 초과 시 `STALE` 출력 후 exit 3.
- [ ] **Step 3: unknown 클래스 스킵** — HEAD/DIRECT에 없는 cls는 경고 후 계속, KeyError 금지.
- [ ] **Step 4: 저장명에 run_id+conf 포함** — 덮어쓰기 방지 (`f'{run_id}_{cls}_{final}_{conf:.2f}.jpg'`).
- [ ] **Step 5: Pi에서 실행 검증** — Task 1 산출물로 실행, ELAPSED+판정 출력 확인.

### Task 3: verdict 성능+정확도 (세션 캐시+softmax)

**Files:**
- Modify: `/home/automaton/pipe/5_verdict/verdict.py`

**Interfaces:**
- Consumes: Task 2의 쌍 검증 구조
- Produces: 동일 출력 + 확률 표기

- [ ] **Step 1: ONNX 세션 캐시** — 헤드별 `InferenceSession`을 dict에 1회 생성 후 재사용.
- [ ] **Step 2: softmax 확률 출력** — detail을 softmax 확률로 변경 (argmax 불변).
- [ ] **Step 3: Pi에서 실행 검증** — 동일 입력 2회 실행, 2회차가 빨라졌는지 ELAPSED 비교는 무의미하므로(촬영 포함) 세션 재사용 코드 존재로 확인.

### Task 4: 구 스크립트 폐기 + 문서화

**Files:**
- Modify: `/home/automaton/imx500/detect_demo.py` → `detect_demo.py.bak`로 이동 (Pi에서 `mv`).
- Create: `docs/sessions/2026-11-09-pipe-rebuild.md` (로컬 repo)

- [ ] **Step 1: 구 스크립트 백업 이동** — Pi에서 `mv ~/imx500/detect_demo.py ~/imx500/detect_demo.py.bak`.
- [ ] **Step 2: 구조도+실행 순서 기록** — 계획서의 구조를 세션 문서에 저장.
- [ ] **Step 3: Commit** — `git add docs/sessions/2026-11-09-pipe-rebuild.md`, 커밋.
