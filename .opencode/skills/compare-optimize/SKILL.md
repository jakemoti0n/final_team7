---
name: compare-optimize
description: Use before any heavy batch or long-running work (bulk image conversion, dataset builds, mass inference). Compare approaches, benchmark on samples, then implement the winner.
---

# Compare-Before-Build

대용량 배치 작업 전에 복수안을 비교하고 실측으로 승자를 정한다. 감으로 고르지 않는다.

## 트리거
- 1만건 이상 파일 처리, 10분 초과 예상 작업, 반복 실행 예정 스크립트
- 이미 변환·빌드한 적 있는 동일 계열 작업의 2회차 이후 실행

## 절차
1. **후보 2개 이상.** LANCZOS/BILINEAR, 워커 수, 캐시 유무 등 변수별로 2개 이상 안을 적는다.
2. **표본 벤치마크.** 전체가 아니라 5~20개 표본으로 시간·용량·품질을 실측한다. 결과 수치(장당 초, 용량)를 기록한다.
3. **승자 선정.** 품질 동등이면 빠른 것, 품질 차이 있으면 YOLO 640 기준 영향도로 판단한다.
4. **본실행.** 승자안으로 전체 실행 + 진행률(`완료/전체 %`) + 재실행 가능(skip) + 실패 집계. 백그라운드·감시 유닛 사용.

## 금지
- 표본 실측 없는 필터·워커·품질 변경
- 핸들·버퍼를 fork 상속으로 공유 (워커별 initializer에서 오픈)
- 완료 검증 없는 종료 (개수·표본 디코드 확인)
