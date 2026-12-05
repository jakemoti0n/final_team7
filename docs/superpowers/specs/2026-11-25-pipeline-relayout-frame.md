# 파이프라인 폴더 재배치 틀 (초안, 2026-11-25)

> Pi 미접속 상태라 틀만 확정. 세세한 이동·import 수정은 접속 후.

## 원칙
- 단계가Trump 소유한 파일은 그 단계 폴더에 둔다. 7_trigger 만능통 금지.
- 런타임(/tmp)은 그대로, 영속 산출물만 재배치.
- config.json은 단일 유지하되 섹션별 소유 명시 (분할은 후순위).

## 배치표 (초안)
| 파일 | 현재 | 이동처 |
|---|---|---|
| weight_trigger.py, tmp_w_connect | 7_trigger | 1_trigger/ |
| state.json, baseline_*.json | 7_trigger | 1_trigger/ |
| boot_all.sh, *.service/cron | 7_trigger | 1_trigger/boot/ |
| camera_server.py | 7_trigger | 2_capture/ |
| floor_roi.json, baseline_empty.jpg, bg.jpg | 7_trigger | 2_capture/calib/ |
| still 원본 보관 (현재 /tmp+테스트테스트) | 분산 | 2_capture/stills/ (날짜 prefix) |
| verdict.py, tmp_verdict_server | 7_trigger/5_verdict 혼재 | 3_verdict/ 로 통합 |
| sorted/, skipped | 5_verdict | 3_verdict/ (유지) |
| events.jsonl | 7_trigger | 4_events/events.jsonl |
| outbox/, report_post.py | 7_trigger | 4_events/ |
| change_capture.py, novel_filter.py, pair_capture.py | 7_trigger | 3_verdict/change/ (미배선) |
| run_pipe.py, jetson_receiver.py | 7_trigger | 폐기/통합 검토 대상 |

## 단계 (접속 후)
1. 폴더 생성+git 이동 (이력 유지)
2. import 경로 수정 (sys.path, config paths 섹션)
3. boot_all.sh 경로 갱신 + cron 재등록
4. events.jsonl 이중기록 기간(구/신 3일) 후 구 경로 폐기
5. E2E 1건 검증 후 확정
