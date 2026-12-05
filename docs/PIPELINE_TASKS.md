# 파이프라인 작업 현황판 (상황마다 갱신)

> 규칙: 완료 시 항목 상태를 바꾸고, 맨 아래 `## 변경 이력`에 날짜+내용 1줄 추가. 과거 기록은 지우지 않는다.

## 0. 현재 상황 요약 (2026-11-11 Pi 실측 후)

- Pi 접속·배포 경로 확립 (`~/pi_mount2`, SSH 키 정상, IP 192.168.21.73).
- detect 단독·verdict 단독 Pi 실측 통과 (빈통 TRUE_EMPTY).
- 로드셀 납땜 중. `counts_per_g` 미측정 → 트리거 데몬 미기동.
- pair 루프는 코드 완성·로컬 검증됨, Pi detect `--phase` 없어 비활성 (`pair_enabled=false`).

## 1. Pi에서 해야 할 일 (하드웨어·현장)

| # | 항목 | 상태 | 비고 |
|---|---|---|---|
| P1 | HX711 납땜 + 통 장착 (중앙 1셀×2, 병렬합산) | 진행중 | VCC 3.3V 또는 레벨변환, E+/E-/A+/A- 색상확인 |
| P2 | `calibrate.py --mass-g 1000` 실행 | 대기 | 빈통 tare → 추 → 제거 순서, counts 자동저장 |
| P3 | 데몬 기동 + 실투입 1회 | 대기 | `weight_trigger.py`, ACCOUNTED 확인 |
| P4 | detect `--phase` + PAIR_ID 패치 | 부분완료 | `detect_phase.py` 배포+단독 검증済, 수동 pair 종단 TRUE_EMPTY 확인. 데몬 자동화는 P2 후 |

## 2. 노트북에서 할 수 있는 일 (코드·문서)

| # | 항목 | 상태 | 비고 |
|---|---|---|---|
| N1 | pytest 회귀 스위트 추가 | 완료 | `pipe_7_trigger/tests/` 92건 통과 (novel/pair/change/verdict/settlement/수동pair/영상훅/일반통) |
| N2 | run_pipe 수동 pair 완성 | 완료 | before 기록/after 발행+strict verdict, pytest 92건 중 수동pair 3건·영상훅 4건·일반통 47건 |
| N3 | change_capture 연동 | 완료 | 데몬 부착식 관측 (발화 조건 불변, 증거만 전달) |
| N4 | 6_report 서버 POST 스캐폴드 | 부분완료 | `report_post.py` outbox 폴링+재시도+성공/실패 분리, endpoint 미정이라 `enabled:false` |
| N5 | pair 루프 스펙 문서화 | 완료 | `docs/superpowers/specs/2026-11-11-pair-loop-design.md` |
| N6 | 일반통 용량 전용 | 구현완료 (현장 검증 대기) | YOLO 불필요, FILL_PCT 로직 재사용. 임계값 미확정: 코드 85/70 vs 실측 MEMO 88/77 — 실통 재보정 시 확정 |
| N7 | 사진 저장·보존 정책 | 보류 (완성 후) | 정상분 24h 롤링+실패만 보존, 일 수MB 목표 |

## 3. 완료됨 (증거 있음)

- ONNX 8종 변환+검증, Pi p50 22ms (11-06 기록).
- YOLO filtered_v1 교체 + IMX 변환 + 센서 확인 (11-06 기록).
- 파이프 재구축 T1~T4 정적 리뷰 (11-09 기록).
- 로드셀 트리거 + 쌍 루프 + RESULT 정산, 로컬 E2E 통과 (11-10/11 세션).
- Pi verdict 호환 (문자열cls, 0~1좌표, 9class, exit6, RGB) + 빈박스 EMPTY.
- Pi 배포 (7_trigger, lgpio 심링크, chip4, config Pi 경로).
- N1 pytest 92건 (novel+pair+change+verdict+settlement+수동pair+영상훅).
- N2 수동 pair (before 기록/after 발행+strict verdict) + N3 영상 사이드채널 (발화 불변·증거 전달).
- N4 하이브리드 보고 (즉시알림+비움 요약, `enabled:false` 대기).
- 문서 4종 (현황판/설명서/설계서/기록).

## 4. 막힌 것·결정 필요

- N4 서버 정보: POST 목적지·형식 미정.
- pair 활성화: P4 detect 패치 후 `pair_enabled=true` 전환 + 실측.
- N7 사진 보존 정책: 완성 후 적용 (정상 24h 롤링+실패만 보존).
- N8 바닥 ROI 자동보정: 보류. 카메라 흔들림·통 미세이동 대비 기준점 4점+전역변화 감시 필요. Otsu 자동검출 시험 실패 (벽 누출, `7_trigger/tmp.floor-calib.DELETE-ME/` 보관). 마운트 고정+노출 잠금 후 수동 4점→자동 순으로 진행.
- N9 상시촬영 워커: 가동중. camera_server.py 승격 (ID 요청/응답, 3.6초·박스 검증됨). 잔여: 자동재시작 금지·부팅 초기화·촬영 타임아웃.
- N10 상주판정 서버: 시험중. tmp_verdict_server_DELETE_ME.py (A안+3건 개선, plastic 정상 분류 검증됨). 잔여: run_pipe 연동·정식 승격.
- 문서: `docs/camera-timing-2026-11-20.md` 시간 단축 전 과정 기록.
- 2026-11-20 EOD: 종단 가동 확인 (무게100→4.2초 촬영→상주판정→events.jsonl). N7/N8/전압감시/고정/보정은 보류.

## 변경 이력

- 2026-11-11: 현황판 신설. Pi 실측(detect/verdict) 통과, P2/P3 대기, N1~N6 정리.
- 2026-11-11: N5 완료 (pair 루프 설계서 작성). 쌍 manifest/RESULT/정산/lock/exit/레거시 명세 확정.
- 2026-11-11: 에이전트 검수 반영 — OVERWEIGHT 발화차단·제거시 pair 폐기·RESULT 스키마 통일·run.json 별칭·리뷰명 고유화·좌표계/문자열cls/RGB·phase 명시·exit6. 설계서 §2~§12 정정.
- 2026-11-11: Pi 재배포+실측 (신규 detect→verdict TRUE_EMPTY 정상, STALE 판정 정상). P2(캘리브레이션) 대기 중.
- 2026-11-11: N4 스캐폴드 완료 (`report_post.py`, mock+실서버 POST 검증). endpoint 확정 시 `enabled:true`만 전환.
- 2026-11-11: 하이브리드 보고 확정 (OVERWEIGHT 즉시알림 파일+비움 시 요약+CARRYOVER/REVIEW 보존). HOLD exit4도 정산 게이트 편입. Pi 재배포+run_pipe 실측 HOLD 정상.
- 2026-11-11: N2/N3 완료 (수동 pair E2E+영상 훅 4건, pytest 44건). Pi 배포 동기화됨.
- 2026-11-16: Pi 파이프라인 종단 실측 성공 (detect→verdict COMMITTED general 저장). 카메라 2대 인식·촬영 정상, 통 장착 각도 미완성.
- 2026-11-11: 문서 3종 확정 (pipeline-guide 초보자 설명+에이전트 작성·검수수정, pair-loop 설계서 정정, 본 pipeline-record 기록).
- 2026-11-11: N1 완료 (pytest 35건). 다음 후보: N2 수동 pair, N3 change 연결.
- 2026-11-11: N2/N3 완료 후 문서 동기화 (§3 완료목록·§5 다음항목 갱신). 잔여: P1~P4 현장, N4 endpoint.
- 2026-11-18: N6 일반통 용량전용 확정(FILL_PCT 재사용), N7 사진보존 보류(완성 후).
- 2026-11-18: N6 구현중 ( general_fill.py + 테스트 + 본 섹션 ).
- 2026-11-18: N6 구현 완료 (pytest 92건, Pi 배포+import 확인). 현장 검증 대기.
- 2026-11-20: HX711 DT를 BCM GPIO5→13으로 변경 (GPIO5가 `uart2-pi5` RXD2 점유). 로컬·Pi config 동기화 후 HX711 10 raw 샘플 정상 읽기 (span 79 count). 배선-모듈 선 확인 및 calibration은 미완료.
- 2026-11-20: events.jsonl 로그 확장 (12필드+skipped, 10MB 회전). N8 바닥 ROI 자동보정 보류 등록.
- 2026-11-18: 문서 정합 수정 (N1·N6 개수/상태, 임계값 미확정 명시).
- 2026-11-18: systemd 스케줄러 파일 작성 (general-fill.service/.timer/README, 에이전트 작성).
