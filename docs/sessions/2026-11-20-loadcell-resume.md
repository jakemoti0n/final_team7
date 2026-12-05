# 2026-11-20 로드셀 세션 인수인계 (비대 세션 대체용)

## Task
- ses_e3b63ab44ffeD4a4SezUC65ddb `다른 세션 확인 통한 업무 파악` 핵심만抽出해 현 세션에서 재개.
- ses_e74a31966ffeg27ts6fmj4FiZJ (85.44 MiB, 64MiB 초과) 는 참조만, 로드 금지.

## Decision
- HX711 DT를 BCM5(물리29) → BCM13(물리33)으로 이동 확정. SCK=GPIO6(물리31) 유지.
- 원인: GPIO5는 `uart2-pi5` 오버레이 RXD2 점유로 claim 실패 (`lgpio.error: unexpected error`).
- 현 세션에서 이어서 할 것: 무게 반응 확인 → 극성/캘리브 → invalid parameters 재발시 새 세션 유지.

## Evidence (numbers with commands)
- `~/.local/share/opencode/log/opencode.log:81378,81385,81392,81399,81679` — `providerID=opencode-go modelID=muse-spark-1.3-contributor session.id=ses_e3b63ab4` `AI_APICallError: invalid parameters` 5회 (01:41~02:13).
- `~/.local/share/opencode/opencode.db` part 합계: ses_e3b63ab4 `4000개 21.88 MiB 입력 13.5M토큰`, ses_e74a31 `3442개 85.44 MiB 입력 6.6M토큰`, 현 ses_e093eeb5 `45개 178KB 입력 22K` 정상.
- `opencode models` — `opencode-go/muse-spark-1.3-contributor` 존재, 모델 자체 정상.
- 세션 최신 텍스트: HX711 원시값 10회 읽기 성공, 변동폭 79~144 count (`-452854~-452998`), 무게 변화 반응 미확인.
- `docs/WORKLOG.md 82줄` + `docs/SESSION_HANDOFF.md 36줄` 대조 완료. WORKLOG §8 FILL 보정은 느낌값, 진짜통 오면 재보정 필요.

## Files touched
- 읽음: `docs/WORKLOG.md`, `docs/SESSION_HANDOFF.md`, `~/.local/share/opencode/log/opencode.log`, `~/.local/share/opencode/opencode.db` (조회만).
- 씀: 본 파일 `docs/sessions/2026-11-20-loadcell-resume.md` (신규).
- 안 건드림: `pipe_7_trigger/config.json` gpio.dout (Pi 적용은 다음 단계).

## Next step
1. Pi 전원 OFF 상태서 DT선 29번→33번 이동 확인 (HX711 `DT/DOUT` 라벨 선만).
2. `config.json` `gpio.dout` 5→13 동기화됐는지 Pi에서 확인.
3. 추 올리며 원시값 변동 확인 → 극성/캘리브 (`calibrate.py --mass-g 1000`는 P2 순서 준수).
4. 토큰 200K 넘기 전 `/compact`, 대용량 출력은 경로만.

## 2026-11-20 추가 진행 (중단점)
- GPIO13 동기 Pi 확인됨. 통 착탈 양방향 응답 확인 (착 +48208, 탈 -8771).
- 미고정 마운트로 바닥 -457048→-444784 표류 (+12264). 절대값 폐기, delta만 유효.
- 20초 다회 투입 5/5 검출 (>150, 쿨다운 1.5초, 3.6·10.6·15.3·21.1·26.8초). 비닐 단건 후보 11:50:28 (+100~150).
- counts_per_g=null 유지. 다음: 재부팅→바닥 20회→고정→1000g 보정→g 임계→데몬. 영상은 후순위.

## 2026-11-20 로그 확장 (완료)
- Pi `7_trigger/events.jsonl` 추가, 건당 12필드+skipped 목록, 10MB gzip 3세대.
- 첫 기록: n_yolo 4·saved 3·skipped glass:0.777 (벽 오검 자동 제외 확인).
- Pi 변경분 백업: `detect_one.py.bak_20261120` (phase 임시), `run_pipe.py.bak_20261120_events`.
- 미반영: 로컬 repo와 Pi 파일 분기 중 (phase/out-root/outbox-dir/events), repo 동기화 필요.

## 2026-11-20 상시촬영 확정 (승인됨)
- 채택: 상주 워커+숏당 스트림+내부 스틸 3.7~4.7초, 박스 검증됨. 60초안 복귀 없음.
- 폐기: 상주 스트림 유지 0.1초안 (박스 0건, 추론 미첨부).
- 조건 3종 (미구현): 자동재시작 금지·부팅 초기화 스크립트·촬영 타임아웃+락 TTL.
- 파일: Pi `7_trigger/tmp_persistent_cam_DELETE_ME.py` (trial), 에이전트 협의 2건 반영.

## 2026-11-20 마감 (EOD)
- 가동: 무게감지(100)→camera_server(5프레임 4.2초)→상주판정→events.jsonl 종단 동작.
- 수치: 6투입 5감지·5촬영, 신규분류 양방향 검증, 벽 오검출 스킵 확인.
- 보류: N7 사진보존·N8 바닥ROI·repo-Pi 동기화·전압감시·마운트 고정·counts_per_g 보정.
- 다음 기동 시: Pi 재부팅 여부 확인→워커 2종 생존 확인→`cat /tmp/cam_status.json`.
