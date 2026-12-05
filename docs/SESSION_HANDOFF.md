# 세션 핸드오프 (2026-11-18, 토큰 정리 후 계속용)

## 핵심 상태 한 줄
Pi 파이프라인 로컬 완성+실측済. 막힌 곳은 현장(P1 납땜) 1곳뿐.

## repo 구조 (읽을 것만)
- `pipe_7_trigger/` : weight_trigger, run_pipe, verdict, pair_capture, novel_filter,
  change_capture, report_post, calibrate, general_fill.py + config.json + tests/ (92건) + systemd/
- `pi_reference/` : Pi 실코드 벤더링 (읽기 전용)
- `docs/` : PIPELINE_TASKS.md(현황판, 정답지), pipeline-guide.md(초보자용),
  sessions/2026-11-11-pipeline-record.md(전체 기록), superpowers/specs/* (설계서 3종)

## Pi 접속 (2026-11-18 기준)
- WiFi 192.168.21.x 유동적. 안 되면: `ip addr` 확인 → 10.10.10.x면 10.10.10.55 시도 → 둘 다 안 되면 사용자에게 확인 요청.
- 호스트키 불일치 시: 사용자 확인 없이 known_hosts 건드리지 말 것.
- 배포: `scp pipe_7_trigger/<file> automaton@<IP>:/home/automaton/pipe/7_trigger/`

## 결정済 (뒤집지 말 것)
- pair_enabled=false (P2 캘리브레이션 후 true). detect --phase 미지원 시 자동 폴백 없음.
- verdict HEAD glass=9class. by_cls 키는 `cls/final` 네임스페이스.
- RESULT outbox가 정산 진실원천. exit 0 != 커밋.
- 일반통=용량만, 5분 주기, FILL verbatim+중앙값/원시값/light_jump. 임계값 미확정(코드 85/70 vs MEMO 88/77).
- LED optimistic 통과 (코드 미존재). N7 사진보존은 완성 후.

## 다음 할 일 (순서대로)
1. P1 납땜+통장착 (현장, 사용자)
2. 카메라 고정+기준샷 (현장)
3. P2 `calibrate.py --mass-g 1000` (사용자가 Pi에서 실행)
4. P3 데몬 기동+실투입, pair_enabled=true 전환
5. N4 endpoint 확정 시 report_post enabled:true

## 주의 (에이전트 검수에서 확정된 함정)
- stock Pi detect에 `--help` probe 금지 (실제 촬영 발생).
- `dict.get(k, b[i])` 금지 (즉시 평가 KeyError) — norm_box 패턴 유지.
- outbox id·accountable 검증 없이 정산 금지.
- run.json 별칭은 AFTER 호환용, 레거시 리더는 깨진 파일로 실패해야 정상.
