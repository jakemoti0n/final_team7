# 작업 세션 2026-11-06 — Pi 5 재활용통 통합

## 하드웨어
- Pi 5 4GB + IMX500 AI Camera, Pi OS, IP 192.168.21.73 (DHCP 변동 가능)
- sshfs `~/pi_mount`로 파일 공유 (끊기면 `fusermount -u` 후 재마운트, 비번 대화형)
- Pi 명령은 사용자가 직접 실행 (어시스턴트는 노트북만 조작)

## 2차 분류기 (ONNX, Pi CPU)
- `onnx224/model` 8종 변환済, Pi 실측 전종 p50 22ms (4스레드)
- 224px 유지, 384px 탈락 확정

## 1차 YOLO (IMX500)
- study best → filtered_v1 best 교체 (P 0.892/R 0.846/mAP50 0.907/mAP50-95 0.832)
- `pulp==2.8.0` 고정 후 `format=imx` 변환 성공 (205.9s, packerOut 2.3MB)
- `imx500-package` → `network.rpk` 3.1MB, modlib `detect_demo.py`로 센서 추론 확인
- 1280 탑재 불가 (L2 8.38MB, 필요 20.6MB) — 640 고정

## 촬영·배경 실험
- 흰통: 640/conf0.1 0검출, FP32도 동일 → 도메인 밖 확정
- 회색천: 위치 10/10, 종류 general 붕괴
- 흰통 LED 근접: plastic 0.89 등 박스 발생, 종류 반타작
- 통 규격 38x18cm(단위 cm), 깊이 38cm, 카메라는 입구보다 위에서 촬영(실유효거리>38cm), LED 5000~6000K + 0.5 임계 + VERDICT 판정 스크립트 적용

## 합성 파이프라인
- rembg 누끼 + 흰통 빈배경(`shot_20261106-132105.jpg`) 바닥 합성, 스케일 통폭 60~70%
- `synth_can3.jpg`에서 can 0.63 정답 (중복박스는 NMS 몫)
- 바닥=하단 foreground, 4면 벽 합성 금지, 벽걸침은 물체높이 20%까지

## 학습 계획
- 흰통 300장 (배분: general 50/can 48/plastic 38/cup 33/carton 33/ paper 24/pet 20/vinyl 20/foam 14/glass 10/battery 10)
- 2028x1520 q95, 원본 혼합 1:3, V100 100ep (동결25→해제75), hsv_h 0.03
- 합성은 실더러움 7:합성 3, 실더러움 홀드아웃 검증 필수

## 신규투입 분리 (미구현)
- 공식: 신규 = B박스 ∩ 차분마스크 (IoU 0.3+), 증가(+)만 신규
- LED·노출·WB 잠금, 안정화 2초, 리드스위치+무게 1순위

## 다음
1. 최종 거리 고정 후 흰통 300장 촬영·라벨
2. V100 파인튜닝 → IMX 재변환 → Pi 검증
3. 전후차분 통합 구현
