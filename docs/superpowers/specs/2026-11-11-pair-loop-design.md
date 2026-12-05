# 쌍 촬영 루프 (BEFORE→AFTER) 설계서 — 2026-11-11

> 상태: 구현 완료·로컬 E2E 통과·Pi detect `--phase` 없어 비활성 (`pair_enabled=false`).
> 관련: `docs/PIPELINE_TASKS.md`, Pi 실코드 `pi_reference/`, 세션 `docs/sessions/`.

## 1. 목적

무게 트리거 1회 촬영은 기존 쓰레기까지 신규로 분류한다.
BEFORE(배경)→안정대기→AFTER(투입 후) 쌍으로 **새로 들어온 물체만** 판정한다.

## 2. 상태머신

```
IDLE --(+60g 0.3초, floor·리뷰·OVERWEIGHT 통과)--> BEFORE --(still 확정)--> SETTLING
  --(2초 연속안정 [뚜껑조건 미구현] | 10초 타임아웃 강제)--> AFTER
  --(still+박스 확정, manifest 발행)--> VERIFY --(verdict)--> IDLE
```

- BEFORE는 발화 즉시 (안정 기다리면 늦음). YOLO 실행 금지.
- "연속안정" 정의: ① 1초 창 평가 `range≤max(2g,3σ) AND |기울기|≤1g/s` (poll 10Hz·5평균) + ② 그 상태가 `stable_hold_s=2.0초` 유지. 이탈·앵커이탈·샘플갭 시 리셋.
- 타임아웃 2종 (혼동 금지): 레거시 `wait_since+10초` vs pair `settle_since+10초`. EMPTY 재시도마다 settle 기준 갱신.
- AFTER: YOLO 실행 + 쌍 manifest 발행 + verdict.
- OVERWEIGHT(`weight>8000g` 2초 진입 / `<7500g` 2초 해제): 신규 발화 차단 (진행 중 쌍은 정상 종료). 뚜껑 조건은 미구현.
- BEFORE 오염 주의: BEFORE는 "안정 대기 없이 요청"이지 "물체 없는 배경" 보장이 아님. 무게→카메라 지연 사이 투입되면 배경이 오염될 수 있음.

## 3. 쌍 계약

- `pair_id`는 BEFORE 시 1회 발급, EMPTY 정상반환 재시도에서만 유지 (최대 3회). subprocess 오류·타임아웃·크래시는 pair 폐기 후 새 ID로 재시작 (오류 횟수 상한 없음). `new_pair_id()`는 시각+나노초 나머지+pid — 충돌 저감용이며 유일성 미보장.
- 산출물: `still.<pair>.before.jpg` + `still.<pair>.after.jpg` + `boxes.<pair>.after.json` (+ `pair.<pair>.json` manifest). `boxes.*.before.json` 없음.
- `/tmp/pair.<pair>.json`이 VERIFY 유일 입력. AFTER 단계가 `/tmp/run.json` AFTER 호환 별칭 `{run_id:<pair>.a, t_capture, pair_id}`도 발행 (단, 쌍 아티팩트명과 달라 레거시 리더는 깨끗이 실패 — 스키마 주의).
- 재촬영은 AFTER만 (BEFORE 재사용). 동일 pair EMPTY 3회 cap.

## 4. RESULT 정산 게이트

- verdict는 stdout + outbox(`/tmp/outbox.<id>.json`, 원자쓰기)에 RESULT 발행. outbox가 진실원천. 전 payload 공통 키: `decision, accountable, saved, reason, empty_reason, evidence` (COMMITTED `empty_reason="COMMITTED"`, HOLD `empty_reason="HOLD_NO_SAVE"`).
- `accountable=true` (COMMITTED)일 때만 `accounted_weight` 전진. 정산 무게는 AFTER 발사 시점 (촬영 중 추가분은 pending 유지). 식: 매 샘플·정산 `pending=max(0,weight-accounted)`, 제거 시 `accounted=max(0,weight)`, tare 시 전면 리셋.
- EMPTY (accountable=false): streak+1, 발화하한(`refire_floor=weight+60`) 갱신, 3회째 NEEDS_REVIEW 파일(`review-<초>-<마이크로초>-<pid>.json`, state 옆) + `needs_review` 홀드. 신규 +60g 추가 시 REVIEW_REOPEN으로 신규 사건 시작. 우선순위: 리뷰재개방 > floor 억제.
- exit 2/3/4/6·타임아웃·크래시는 정산 없이 pending 보존, streak 미터치. 제거(`weight < accounted-20`)는 active_pair 폐기 + streak/floor/리뷰 초기화 후 제거 정산 우선 (pair delta 음수와 별개).
- outbox 읽기 실패·id 불일치·bool 아님 → 계약오류 exit 2 취급 (정산 금지). exit 0 후 outbox 부재도 동일.

## 5. empty_reason 분류 (우선순위 순)

1. novel 비어있지 않음 → COMMITTED (저장 성공 보장 아님)
2. `light_jump|degraded|forced_after|led_unlocked` → DISTURBANCE
3. `weight_ok=false` + 박스 0개 → WEIGHT_NO_INCREASE / 박스 존재 → MASK_NO_MATCH
4. weight 통과 + 박스 0개 + `mask_frac<=0` → TRUE_EMPTY
5. weight 통과 + 박스 존재 + `max_iou<0.30` + `mask_frac>=0.005` + light 아님 → DETECT_MISS_SUSPECT
6. 박스 0개 → MASK_NO_MATCH, 나머지 → UNKNOWN

- evidence 키 (pair EMPTY 13종): mask_frac, n_boxes_after, n_mask_matched, max_iou, min_iou, min_delta_g, delta_g, weight_ok, light_jump, degraded, forced_after, led_unlocked, led_assumed_locked. COMMITTED는 7종 (mask_frac, max_iou, n_boxes_after, delta_g, forced_after, led_unlocked, led_assumed_locked). 레거시 빈박스 1종 (n_boxes_after).
- 주의: 무게 미달이 먼저 판정되므로 무게증가 없음+박스 없음+변화 없음도 `WEIGHT_NO_INCREASE` (TRUE_EMPTY 아님). 레거시 빈박스는 별도 경로 TRUE_EMPTY.

## 6. 신규성 게이트 (verdict 소유)

- `build_change_mask` (640×480 그레이→블러→absdiff→임계25→open1/close2) + AFTER 박스 IoU≥0.30 + 무게 증가(60g) + 교란 플래그.
- 비교는 변경 픽셀 전체를 합친 단일 bounding rect와의 IoU (개별 컴포넌트 아님). 분리된 변화가 붙으면 IoU 저하 가능.
- 박스 좌표: Pi 0~1 정규화 → AFTER 픽셀 스케일 → 마스크 공간(640×480)으로 맞춰 IoU. 반환 박스는 원본 픽셀 유지 (크롭용).
- 교란(`forced_after`/LED 미잠금/`degraded`)은 COMMIT 차단. 단, 전달된 플래그만 차단 — trigger는 현재 `forced_after`만 전달, LED·조명은 미연결. LED 잠금 코드 미존재 시 optimistic(가정 기록)으로 통과.
- 분류: ONNX 세션 캐시, 입력명 동적, BGR→RGB, CONF_MIN 0.50 2중, unknown 스킵, DIRECT(`carton/battery/general`) 직행.
- 저장: `sorted/<cls>/<pair>.a_<idx>_<cls>_<final>_<conf:.2f>.jpg` 원자쓰기 (`<pair>.a`는 AFTER run_id, idx는 novel 필터 후 순서).

## 7. 잠금·종료코드

- orchestration `pipeline_lock`은 스테이지별 보유 (BEFORE 캡처 / AFTER+VERIFY). settle 동안은 해제 — 수동 실행·카메라 재설정 금지 운영 전제 (BEFORE→VERIFY 연속 보유 아님).
- verdict 내부락은 별도 파일(`/tmp/verdict.lock`). 부모가 자식 락을 잡지 않음. Pi 정본과 달리 detect 공유락을 verdict가 잡지 않음.
- exit (로컬 verdict): 0 성공·EMPTY, 2 계약오류(이미지 누락·파싱 실패·저장 OSError 포함), 3 STALE(300s), 4 저장불명/불확실·outbox 쓰기실패, 5 락경합. 로컬은 6을 반환하지 않음.
- exit (Pi 정본): 1 detect BUSY, 2 NO_RUN, 3 STALE, 4 NO_BOXES, 5 verdict BUSY, 6 NO_STILL.
- run_pipe는 2/3/4/6 보존 (+5 별도), RESULT id·accountable 검증. outbox 부재·불일치도 exit 2.
- `change_capture.py` (lock_reference→update→fire, WHEN 담당)는 현 pair 흐름에서 미호출 고아 — WHAT 판정(verdict novelty)과 분리된 대안 경로로 보존.

## 8. 레거시 폴백

- `pair_enabled=false` (기본): 단일 detect→verdict, `--allow-legacy`, novelty 패스스루. 빈박스는 EMPTY_NOVEL (무한 HOLD 재시도 방지).
- `pair_enabled=true` + detect `--phase` 미지원이면 에러 종료 (조용한 폴백 금지).
- stock Pi detect에 `--help` probe를 자동 실행하지 않음 (probe 자체가 실제 촬영을 일으킴). `pair_enabled=false`일 때는 probe 자체가 나가지 않음.
- 수동 쌍 (`run_pipe --phase`, N2 완료): before=촬영+before-record 발행, after=촬영+pair manifest 발행+strict verdict+RESULT 출력. `--pair-id` 필수(after), `.before` 접미·슬래시 ID 거부, `--delta-g`는 유한 0 이상 (미지정 None=무게 미상 패스스루, 영상 매칭만 검증). 락 경합 exit 5, 서브프로세스 타임아웃은 config 값. 데몬 쌍과 manifest/outbox/RESULT 스키마 공유.

## 9. Pi 전제·미증명 목록 (실기 필요)

- Pi 실행 파일: trigger가 호출하는 verdict는 **`7_trigger/verdict.py` (배포본)** — repo 검토본과 동일성 유지 필수. Pi 정본 `5_verdict/verdict.py`와 혼동 금지.
- Pi 절대경로 (config 기본값): python `/home/automaton/venv_onnx/bin/python`, cwd `/home/automaton/pipe` (run_pipe는 다르면 exit 2), detect `/home/automaton/pipe/2_detect/detect_one.py`, verdict `/home/automaton/pipe/5_verdict/verdict.py` (daemon pair 모드에서만 7_trigger/verdict 사용), model_dirs `[.../7_trigger/model_retrain, .../7_trigger/model]` — Pi 실배치는 `/home/automaton/onnx` 단일로 덮어씀.
- gpio: `chip 4` (일부 커널 0), DT 5/SCK 6, gain 128, sps 10, polarity 1. 확인법: `ls /dev/gpiochip*` + venv lgpio open 테스트.
- 배포 순서: `scp -r` (중첩 금지) → `python3-lgpio` + venv 연동 (symlink 허용) → 핀/chip 편집 → 데몬 정지 후 `calibrate.py --mass-g` (빈통→추→제거) → 기동. `counts_per_g null`이면 데몬 거부, 서명 불일치 시 재교정 강제.
- detect `--phase before|after` + `PAIR_ID` env + 산출물 명명 + 출력 디렉토리(=manifest 부모) — 현 Pi 실코드 없음.
- 박스 스키마 `{cls 문자열, conf, 0~1 xyxy}` 실측 확인 (벤더링본 기준).
- `led_locked`·`degraded` 실측 전달 경로 (현재 optimistic).
- 동일 run_id 재사용 금지: 현재 검사는 직전 ID + 촬영시각 범위만 — 과거 전체 ID 유일성은 생산자 계약 (미보장).
- 전원단절 복구: 원자쓰기·inflight 해제·stale pair 폐기·streak 초기화는 구현, 저장·outbox·정산 전체 트랜잭션은 미보장.
- 2028×1520 Hi-Res IoU: 좌표 변환 구현済, 실기 정확도는 미증명.
- 디스크풀: `save()` 무방어 중단, verdict outbox 실패→exit 4, 저장 실패→exit 2. `/tmp`·`sorted/`·`state.json` 풀 시 복구 순서 미정.

## 10. 검증 증거 (로컬)

## 10. 검증 증거 (로컬)

- PAIR_E2E: BEFORE→AFTER→manifest→verdict COMMITTED (can dirty 0.98) → sorted 저장.
- HIRES IoU 0.83 (2028×1520 + 정규화 박스), PI_STYLE/TRUE_EMPTY/DISTURB/COMMIT 증거 포함.
- 정산: EMPTY 무정산+floor 360, COMMIT 정산+리셋, EMPTY3 리뷰+무흡수, AFTER 발사시점 정산(추가분 pending 잔류).
- Pi 실측: detect 단독 정상, verdict 단독 EMPTY_NOVEL TRUE_EMPTY + outbox 정상.

## 11. 알려진 한계

- at-least-once (exactly-once 아님): 저장·outbox·정산 비원자성, 동일 ID 재사용 시 과거 outbox 오인 가능. outbox id·bool만 검사, 시도 신선도 미검사.
- 부분정산 흡수: COMMITTED가 이전 EMPTY 미정산분을 함께 정산, 경고 로그만 남김 (사건별 원장 미구현).
- 발화 하한: 독립 증가 60g 미만은 단독 발화 조건 미충족 (누적 pending이 60g 도달 시 발화 가능). "30g 미만 미검출"이 아니라 "단독 미발화"가 정확.
- 연속투입: 0.25초 분리 보장 없음. 10Hz·5평균 구조상 근접 투입은 합산 1건 처리.
- `pair_enabled=false` + OVERWEIGHT 진입 시 신규 발화 억제 (진행 중 쌍은 정상 종료).
- 디스크풀·전원단절 전체 트랜잭션 미보장 (§9).

## 12. 용어·인터페이스 표

| 용어 | 의미 |
|---|---|
| BEFORE/AFTER (대문자) | 쌍 상태머신 단계 |
| `--phase before\|after` | detect CLI 단계 인자 (Pi 미구현) |
| before/after 슬롯 | pair manifest 내 `before`/`after` 객체 |
| BEFORE still | `still.<pair>.before.jpg` 아티팩트 |
| pair_id | 사건 ID (`pair-<시각>-<6자리>-<pid>`), 재시도 유지 |
| `<pair>.a` / `<pair>.b` | AFTER/BERORE 파생 run_id (`PIPE_RUN_ID` 전달값) |
| RESULT outbox | `/tmp/outbox.<id>.json` (id=run_id 또는 `<pair>.a`) |
| attempt | 동일 pair 내 재시도 횟수 (=EMPTY streak), 새 pair에서 리셋 |
| VERIFY | AFTER+verdict+정산을 묶는 단계명 (코드 함수 없음) |

- N2(수동 pair): 완료. N4(6_report): outbox+RESULT 구독이 인터페이스 (verdict 직접 호출·GPIO 금지). N6(일반통): blocked, 결정 후 별도 스펙.
- N3(영상 사이드채널): 데몬에 부착식. provider 없으면 완전 무동작(무게 단독과 동일). 있으면 매 샘플 관측+BEFORE 시점에 플래그 스냅샷→manifest degraded→verdict 교란 판정. 발화 조건은 불변(영상 단독 발화 없음), 처리 예외 시 사이드채널만 분리. baseline은 tare·제거·신규 pair마다 리셋.

## 13. 일반통 주기촬영 (N6)

- 주기: 5분마다 1회 촬영·판정 (무게 트리거와 무관한 독립 스케줄).
- 채움률: Pi 정본 FILL_PCT 로직 verbatim 이식 + 중앙값/원시값/light_jump 가드.
- 촬영: 재활용 파이프(detect_one) 경유 금지, rpicam-still 직접 호출 (`--camera` 옵션으로 카메라 지정).
- 잠금: 자체 flock 사용 (재활용 파이프 락과 분리).
- 출력: `outbox.general-fill-*.json` 발행 (`sensor=general_bin`).
- 임계값: 진입 85 / 해제 70 (코드 기본값, 각 2회 연속). 단 MEMO 실측치는 HALF 79 / FULL 88 / 해제 77 — 실통+실물량 재보정 후 확정, 확정 전까지는 가정값.
- 판정 코드: INVALID / DARK / STALE.
- 분리: 재활용 파이프와 카메라·락·파일 완전 분리 (공유 없음).
- 보존: still은 서버 미전송, 로컬 24h 롤링.
