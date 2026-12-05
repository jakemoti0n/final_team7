# 세션 기록 — 2026-11-09 파이프 재구축

## 한 일
- Pi 파이프라인 4태스크 SDD로 재구축 (plan: docs/superpowers/plans/2026-11-09-pipe-rebuild.md).
- T1 detect_one: run_id(마이크로초+pid) 쌍 기록, 원자적 rename, t_capture, overwrite=False, flock.
- T2 verdict: run.json 게이트(exit 2/3/4), 공유 flock(exit 5), 저장명 idx, unknown 스킵.
- T3 verdict: ONNX 세션 캐시, 입력명 동적, softmax detail.
- T4: detect_demo.py → .bak, SSH 직결 검증(COMPILE_OK).

## 검증 상태
- 정적 리뷰 통과 (T1 fix 1회, T2 fix 1회, T3 clean).
- 실기 실행 미검증 — Pi에서 첫 detect_one+verdict 실행 필요.

## 실행 순서 (Pi)
```bash
~/venv_onnx/bin/python ~/pipe/2_detect/detect_one.py
~/venv_onnx/bin/python ~/pipe/5_verdict/verdict.py
```

## 잔여
- 6_report (서버 POST) 보류, 7_trigger (로드셀·채움감지) 예정.
- 학습 쪽(c_4 매핑, 투명 파인튜닝)은 다른 담당으로 이관됨.

## 2026-11-09 파이프 검증 추가
- verdict 박스 좌표 출력 추가.
- 잔여: general 현장 사진 보강.
