# 쓰레기통 내부 분류 모델 설계 (A안 통별 분리형)

날짜: 2026-10-28
상태: 초안 검토 요청

## 1. 목표
- Pi5 + 일반카메라(일반통) + IMX500(재활용통) 2대 구성으로 최종 통합까지 가능하게 함
- 투입 판정 + 통 안 누적 비율 + 디스플레이 영상 재생까지 포함
- 개방데이터 우선, 세부라벨 유지 + 후처리 규칙으로 정책 변경 대응

## 2. 아키텍처
- 일반통: Pi5 + 일반카메라, 경량 YOLO 2종(general, recyclable_mixed) + 전후차분 + 적재율 추정
  - 역할: 일반 vs 재활용 혼입 여부 + 용량 파악
  - 연산: Pi5 CPU, 이벤트 구동(뚜껑/무게 트리거), 상시 추론 금지
- 재활용통: IMX500 센서내 YOLO 검출 + Pi5 2차 분류기 + 후처리 규칙 + 디스플레이 트리거
  - 1차: 재질 10종 검출 (paper, carton, cup, can, glass, pet, plastic, vinyl, foam, battery) + general 1종 = 11종
  - IMX500 제약: 센서내 추론, 외부 crop 재입력 불가, 각자 탐지 후 Pi5에서 비교/결합만 가능
  - 2차: Pi5 EfficientNet-Lite0 (2026-10-30 변경, 구 MobileNetV3-Large는 대체재로 유지).
    변경 사유: Top-1 동급(75.1 vs 75.2)·Params 소폭↓이나 FLOPs는 큼(407M vs 219M).
    실전 조건(INT8 필수)에서 EffLite가 역전 — ReLU6·SE제거로 양자화 드롭 최소 vs MNV3 h-swish·SE 드롭 큼(QAT 필요).
    공유 백본+8헤드 1회 추론·1개 TFLite, Grad-CAM 즉시 동작. FP32 속도는 투입당 수 장 추론이라 가중치 0.
    비교 대상 탈락: YOLO11n-cls(멀티헤드 불가), MobileOne-S0(검증 부족), MNV4/RepViT/StarNet(변환 리스크>1~2%p 이득), ViT계(Pi5·INT8 불가).
    crop 입력, clean/dirty + 색상(유리 갈/녹/백, 페트 유색/무색) + 확장 속성(비닐 내용물유무 등)
  - 후처리: 지역별 재활용 기준표로 최종 판정, 세부 29종 원본은 매핑표로 보존
- 디스플레이: 판정 결과에 따라 지정 영상 재생 (예: pet 감지 → 룰렛 회전 후 pet 정지)
  - Pi5가 최종 라벨 확정 후 영상 ID 전송, 플레이어는 매핑표로 재생

## 3. 라벨 체계 (2026-10-28 확정: 재질우선)
- 원본: 개방데이터 29종 보존 (아래 전체 목록)
- 1차 단순화 11종: paper, carton, cup, can, glass, pet, plastic, vinyl, foam, battery, general
  - 매핑(재질우선): 오염/다중포장재 suffix는 재질로 환원
    `c_1/c_1_01→paper, c_2_01→carton, c_2_02/c_2_02_01→cup, c_3/c_3_01→can,`
    `c_4_*(8종 전부)→glass, c_5_*(4종 전부)→pet, c_6/c_6_01→plastic,`
    `c_7/c_7_01→vinyl, c_8_*(3종 전부)→foam, c_9→battery`
  - general(10번): 비재질 쓰레기 전용(담배꽁초·낙엽·휴지·나무젓가락 등, 별도 수집 후 추가).
    개방데이터에는 비재질이 없으므로 초기 학습에서 general은 0건 예약석이다.
  - 상태 판정(깨끗/오염·색상·내용물)은 1차가 하지 않고 2차 분류기가 crop 기준으로 판정한다.
  - 2차 판정 이후 지역구/상황별 분류 유연 대응은 후처리 규칙 코드가 담당한다
    (세부라벨 유지+규칙표 교체, 재학습 없음). 이 원칙은 불변이다.

## 4. 데이터 플로우
1. 트리거(뚜껑/무게/IR) → before/after 2장 확보
2. 차분으로 변경영역 추출 → 영역 안 YOLO 박스만 신규로 인정
3. 일반통: 경량 YOLO → general 혼입 여부 + 적재율 → 누적 카운터
4. 재활용통: IMX500 YOLO → bbox → Pi5 crop(224) → EfficientNet-Lite0 2차 → 재질×상태 확정
5. 후처리 규칙표(지역별) 적용 → 재활용/일반 최종 판정 → 누적 비율 집계(개수/면적, 무게는 센서 확장 시)
6. 디스플레이 매핑표(라벨→영상ID) → 영상 재생

## 5. 개방데이터 주의점
- 위치: /media/hg/Crucial X6/Ubuntu/307.생활폐기물 데이터 활용ㆍ환류/01-1.정식개방데이터
- 규모: Training 원천 515G + Validation 63G, 라벨 496k건(Train 441k/Val 55k), Test 미제공
- 도메인: A 선별장(컨베이어 다중객체), B 실내분류기(단일), C 앱(고해상 4032x3024, 423G 지배적)
- 편향: A2 181장, A3 296장, B2 317장 극소, C가 지배적, 비율 조정 필요
- 포맷: JSON bbox(x,y,width,height) + class_name, properties 비어있음, 오염은 이름에 내장
- PET 4분할은 색이 아니라 다중포장재×이물질 (c_5_02/c_5_02_01/c_5_01/c_5_01_01)

## 6. 에러 처리
- 겹침/가림: 신규 분리 불가 시 미검출로 기록, 무게/깊이 센서 확장으로 보완
- 마커 오염/야간: 고대비 패턴 + 2~3개 분산 배치 + 5초 연속 조건
- IMX500 실패: Pi5 폴백 경량 모델로 degraded 모드 동작
- 정책 변경: 매핑표/규칙표 버전관리, 재학습 없이 통계 재계산

## 7. 테스트
- 케이스: 빈통→1개 투입→뒤섞기→겹치기 순서, 케이스별 정분류/오분류/미검출률만 기록
- 지표: Detection mAP(YOLO), Classification Accuracy(2차), contaminated Recall, general 혼입률, 추론시간(RPi5), 모델 크기
- 최종 검증은 실제 YOLO 예측 crop으로 end-to-end (정답 bbox crop 평가 금지)

## 9. 데이터 이슈 기록 (2026-10-30)
- general 클래스 x_center=0 변환 오류: 외부 general zip의 3,902 bbox(class 10 전부, 전체 general의 17.6%)가
  x_min을 YOLO x_center에 그대로 기입한 형태(x=0, w≈0.94~0.99). 서버 학습에서 general AP50-95 0.51의 주원인으로 확정.
- 수정: cls==10 and x==0인 박스만 x=w/2로 보정, 2,840 파일. 수정 후 bbox 초과 0 (<=0.001 반올림만 잔존).
  서버(`/root/jupyter-workspace/recycle11`)와 로컬(`.../Ubuntu/recycle11/labels`) 동일 적용.
- 교훈: 외부 제공 라벨은 클래스별 bbox 범위 검사를 먼저 돌릴 것 (오버플로우>0.01 집계).

## 10. 다음 단계
- writing-plans 스킬로 구현 계획 수립
- 1순위: 29→11 매핑 스크립트 + YOLO 변환 + general 신규 수집 정의
