# 파이프라인 작업 기록 (2026-11-06 ~ 2026-11-11)

>living 현황판이 "지금 뭐가 남았나"라면, 이 문서는 "지금까지 뭘 했나"다.
> 수치·파일명·판정은 실행·측정 근거가 있는 것만 적는다.

## 연표

### 2026-11-06 — Pi 통합 세션 (`docs/sessions/2026-11-06-recycle-pi-integration.md`)

- Pi 5 4GB + IMX500, ONNX 8종 변환 Pi 실측 전종 p50 22ms(4스레드), 224px 유지·384px 탈락.
- 1차 YOLO filtered_v1 교체 (P 0.892/R 0.846/mAP50 0.907), IMX 변환 205.9s·packerOut 2.3MB → network.rpk 3.1MB, 1280 탑재 불가(L2 초과) → 640 고정.
- 흰통 배경 합성 파이프라인(`synth_build.py`), 흰통 300장 촬영 계획.
- 미구현 선언: 신규투입 분리 `신규=B박스∩차분마스크(IoU 0.3+)+증가만`, LED·노출·WB 잠금, 리드스위치+무게 1순위.

### 2026-11-09 — 파이프 재구축 (`docs/sessions/2026-11-09-pipe-rebuild.md`, 계획서 `docs/superpowers/plans/2026-11-09-pipe-rebuild.md`)

- T1 detect_one(run_id 쌍기록·원자적 rename·flock) / T2 verdict(게이트 exit 2/3/4·공유 flock exit 5) / T3 ONNX 세션 캐시+softmax / T4 구스크립트 폐기.
- 정적 리뷰 통과, 실기 미검증 상태로 기록.

### 2026-11-10 — 로드셀 트리거 + 쌍 설계

- HX711 단일 모듈 병렬합산 결정 (통마다 개별 포기, 총합만). 3개 검증 에이전트 투입 (하드웨어/파이프/기구).
- 산출물: `pipe_7_trigger/{weight_trigger,config,calibrate}.py` + 스펙 `docs/superpowers/specs/2026-11-10-loadcell-trigger-design.md`(300줄) + 설치서 `docs/sessions/2026-11-10-loadcell-install.md`(227줄·체크 66개).
- 검증 결론: VCC 3.3V 필수, 임계 50~75g 권장, 30초 쿨다운 폐기→pending 보존.

### 2026-11-11 오전 — 전후 2장 + verdict 초안

- 4개 에이전트 협의 (상태머신/타이밍/실패모드/차분필터) → `pair_capture.py` + `novel_filter.py` 작성.
- `verdict.py` 초안: pair strict + novel 게이트 + ONNX 캐시 + exit 0/2/3/4/5 + RESULT outbox. 로컬 E2E (can dirty 분류·저장) 통과.
- `change_capture.py` (WHEN 담당) 작성 + 2개 에이전트 검수 → 치명 2건(`out_path` 버그·import) 수정, 로컬 통과.

### 2026-11-11 오후 — Pi 실코드 대조 + 충돌 해소

- `~/pi_mount2` sshfs 확인 → `pi_reference/`에 detect_one/verdict/labels.txt 벤더링.
- 발견: Pi verdict는 bg.jpg 신규판정+glass 9class+exit 6 보유 (로컬과 중복), detect는 `--phase` 없음.
- 수정: 문자열 cls 매핑, 0~1→픽셀, 마스크 공간 스케일 (Hi-Res IoU 0→0.83), BGR→RGB, `--phase` 자동 probe 금지(`pair_enabled` 명시), exit 6 보존, 빈박스 EMPTY.
- Pi 배포 (`7_trigger/`), lgpio 심링크 해결, chip4 확인.
- Pi 실측: detect 단독 정상, 구 verdict 단독 정상, 신 verdict 단독 TRUE_EMPTY 정상, run_pipe legacy HOLD 정상.

### 2026-11-11 저녁 — 하이브리드 보고 + 문서화

- `report_post.py`: outbox/result·summary·overweight·review 폴링 → POST → sent/failed 분리, 기본 비활성.
- 비움 훅 요약 (marker `last_summary.json`, dedupe, 상한), OVERWEIGHT 즉시알림 파일, CARRYOVER 비차단.
- HOLD exit 4 정산 게이트 편입 (무한 재시도 방지).
- `docs/PIPELINE_TASKS.md` (현황판), `docs/pipeline-guide.md` (초보자 설명+에이전트 작성·검수수정 5건), 본 기록 문서, pair 루프 설계서 `docs/superpowers/specs/2026-11-11-pair-loop-design.md` (§2~§12 정정).

### 2026-11-11 밤 — N1/N2/N3 + Pi 동기화

- N1: `pipe_7_trigger/tests/` pytest 92건 전수 통과 (기존 44 + 일반통 등 48).
- N2: `run_pair_manual` (before 기록/after 발행+strict verdict, NaN·예약ID 거부,락 exit 5).
- N3: 영상 사이드채널 데몬 부착 (발화 불변, 증거만 전달, 장애 시 자동 분리).
- Pi 재배포 + 실측: run_pipe legacy HOLD, verdict TRUE_EMPTY, STALE 판정 정상.

## 파일 일람 (repo 기준)

- `pipe_7_trigger/`: weight_trigger, run_pipe, verdict, pair_capture, novel_filter, change_capture, report_post, calibrate + config.json
- `pi_reference/`: Pi 실코드 벤더링본 (읽기용, 수정 금지)
- `docs/`: PIPELINE_TASKS.md, PIPELINE_TODO 아님, pipeline-guide.md, 본 기록, sessions/, superpowers/
- Pi 전용: `/home/automaton/pipe/7_trigger/` (배포본, venv_onnx 실행)

### 2026-11-18 — P4 detect --phase (정본 분리)

- `pi_reference/2_detect/detect_phase.py` 신규: `--phase before`(스틸만, run.json 미발행) / `after`(정본 전체+pair명 복사). `--help`는 촬영 없이 종료 (probe 안전).
- Pi 배포 + 단독 검증: BEFORE/AFTER still+boxes 정상. 수동 pair 종단 TRUE_EMPTY 정상.
- 에이전트 검수 반영: PAIR_ID 정규식 pair_capture와 일치, AFTER 부분발행·동일ID 재시도 잔존물은 수용 전제로 문서화.
- 데몬 자동화는 P2(캘리브레이션) 후 `pair_enabled=true` 전환으로 진행.

## 미해결 목록 (현황판과 동기화)

- P1 납땜 → P2 캘리브레이션 → P3 데몬+실투입 (하드웨어 대기).
- N4 서버 endpoint·스키마 협의, N6 일반통 경로 결정.
- LED 잠금 코드 미존재 (optimistic 가정 중), 6_report 본체 미정.

## 2026-11-18 — N6 일반통 주기촬영 + 조사 종합

- general_fill.py 신규 (5분 주기, rpicam 직접, FILL verbatim 이식, 히스테리시스 85/70, INVALID/DARK/MONO/STALE, 자체 flock, outbox.general-fill-*).
- pytest 92건 전수 통과. Pi 배포+import 확인. systemd 스케줄러 파일 작성.
- 임계값 미결정: 코드 full=85/clear=70 vs 현장 MEMO FULL 88/해제 77/HALF 79 — 실통 재보정 시 확정.
- 섹션별 조사 (6 에이전트): 1차 탐지·2차 분류·파이프·무게·전원/카메라·보고 현황 파악 완료.
