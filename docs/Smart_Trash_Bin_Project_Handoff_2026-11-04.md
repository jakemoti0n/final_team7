# 스마트 분리수거 쓰레기통 프로젝트 — 기술 인수인계 문서

**작성 기준일:** 2026-11-04 (KST)  
**목적:** 다른 컴퓨터·새 작업 환경에서 2대 카메라 기반 쓰레기통 프로젝트의 개발·학습·배포 작업을 즉시 이어가기 위한 기준 문서  
**상태:** 2차 분류 모델 224px/384px 비교 완료. Raspberry Pi 5 현장 배포 및 2대 카메라 통합 검증은 미완료.

> **기록 구분:** [확인] 실제 대화 로그·학습 출력 또는 제공된 소스코드에서 확인 / [계획] 설계상 목표 / [미확정] 아직 직접 확인하지 못한 사항. 서버와 카메라에 직접 접속해 재검증한 문서는 아님.

## 0. 다음 컴퓨터에서 먼저 읽을 요약

1. **하드웨어 구성:** Raspberry Pi 5 1대 + 재활용 쓰레기통용 AI Camera(IMX500) 1대 + 일반 쓰레기통용 일반 카메라 1대. [계획]
2. **재활용 경로:** AI Camera 내부 YOLO11n으로 1차 객체 탐지 → Pi 5에서 전후 사진 비교·객체 Crop → 소재별 EfficientNet-Lite0 ONNX로 2차 상태 분류 → 최종 배출 판정. [계획]
3. **일반 쓰레기 경로:** 일반 카메라가 전후 사진 촬영 → Pi 5가 차영상과 신규 객체 인식을 수행. YOLO를 Pi 5 CPU에서 실행할지, 차영상/경량 분석만 사용할지는 **미확정**. [계획]
4. **학습 결과:** 224px 대비 384px의 전체 정확도 개선은 6개 헤드 합산 **+0.28%p**. Dirty Recall·고확신 오답 개선도 뚜렷하지 않음. [확인]
5. **배포 후보:** 당장은 224px EfficientNet-Lite0 우선. 서버 모델을 ONNX로 변환한 뒤 Pi 5에서 속도·출력 동등성 측정. [계획]
6. **현 서버 작업 루트:** `/data/type2/` (컨테이너 `automaton-container-5899d6f549-v9qs2`). 옛 `/root/type2/`는 현재 컨테이너에 존재하지 않았음. [확인]
7. **주의:** 위 컨테이너 이름은 **내부 호스트명**. 다른 컴퓨터에서 접속할 수 있는 공인 IP, 포트, SSH 게이트웨이 주소를 뜻하지 않음. 실제 SSH 접속 정보 별도 확보 필요.

## 1. 목표와 시스템 범위

### 1.1 프로젝트 목표

- 일반 쓰레기통과 재활용 쓰레기통을 **물리적으로 분리**해 운영.
- 카메라 기반으로 쓰레기 투입 시점을 파악하고, 투입 전후 프레임 비교로 **새로 투입된 물체**를 식별.
- 재활용 쓰레기통에서 소재·상태(오염, 라벨 부착, 색상 등)를 단계적으로 판별.
- 분류 결과를 Pi 5가 통합해 안내·분류 제어에 활용.
- CPU 연산 부담을 줄이기 위해 **연속 프레임 전체 추론보다 이벤트 기반 촬영 및 필요할 때만 추론**하는 방향.

### 1.2 범위에서 우선순위가 낮은 항목

로봇 주행, 라이다 등은 프로젝트에서 논의되었으나 **현재 핵심 범위 아님**. 우선순위는 쓰레기통의 두 카메라 처리, 신규 객체 판정, 재활용 분류 모듈 및 Pi 5 배포.

### 1.3 확정된 것과 아닌 것

| 항목 | 상태 | 비고 |
|---|---|---|
| Pi 5 한 대 + 카메라 두 대 | [계획] | 재활용 AI Camera, 일반 카메라 |
| 재활용 1차 모델 YOLO11n | [계획] | IMX500 전용 배포 형식으로 변환 필요 |
| 재활용 2차 모델 EfficientNet-Lite0 | [확인] | 서버 학습 결과 존재 |
| 2차 모델 ONNX 배포 | [계획] | 변환 도구 있음; 실제 Pi 5 구동 미검증 |
| 투입 전후 사진 2장 비교 | [계획] | 촬영 타이밍·안정화 조건 미확정 |
| 일반 쓰레기통의 객체 검출 방식 | [미확정] | Pi CPU YOLO / 차영상 기반 대안 비교 필요 |
| 카메라 해상도·FPS | [미확정] | 1280×960 등은 제안값, 확정 아님 |
| 모터·센서·처리시간 SLA | [미확정] | 실제 하드웨어 구성 및 요구시간 측정 필요 |

## 2. 전체 하드웨어·소프트웨어 아키텍처

### 2.1 연결 구조

```text
                         [Raspberry Pi 5]
                        카메라 제어 / 판단 통합
                         /             \
                        /               \
        [재활용 쓰레기통]                 [일반 쓰레기통]
        AI Camera (IMX500)              일반 카메라
        ├ 센서 촬영                      └ 센서 촬영
        ├ 모델 입력 생성                   ↓
        ├ YOLO11n 추론                   Pi 5: 전후 이미지 비교
        └ (가능하면 내부 NMS)             ↓
             ↓                         신규 객체 탐지/분석 [방식 미확정]
        Pi 5: YOLO 결과 + 이미지 수신      ↓
             ↓                         결과 통합
        Pi 5: 전후 이미지 비교 / Crop
             ↓
        Pi 5: EfficientNet-Lite0 ONNX
             ↓
        재질·상태·배출 판단
                         \             /
                          [최종 안내/제어]
```

### 2.2 재활용 쪽 단계별 데이터 이동

| 단계 | 실행 위치 | 입력 | 출력 | CPU 영향 |
|---|---|---|---|---|
| 촬영·이미지 스트림 | AI Camera + Pi 5 카메라 스택 | 장면 | 프레임 | 수신·메모리 비용 |
| 1차 YOLO11n 추론 | IMX500 | 내부 입력 텐서 | 원시 검출 결과 또는 후처리 결과 | Pi 5에서 대형 YOLO 신경망 계산 회피 |
| NMS 및 후처리 | IMX500 또는 Pi 5 | 검출 후보 | 중복 제거 박스 | 모델 배포 형식 의존 |
| 좌표 변환 | Pi 5 | 모델 좌표 + 이미지 크기 | 실제 프레임 좌표 | 비교적 경량 |
| 전후 사진 비교 | Pi 5 | 이전·이후 프레임 | 변화 영역 마스크 | 이미지 처리 비용 |
| 객체 Crop 및 Resize | Pi 5 | 검출 박스 + 프레임 | 상태 분류 입력 | 메모리·CPU 비용 |
| 2차 EfficientNet | Pi 5 CPU, ONNX Runtime | 객체 이미지 | 세부 라벨·확률 | 주요 Pi 5 AI 추론 비용 |
| 배출 판정 | Pi 5 | 1·2차 결과 | 쓰레기통 동작 | 경량 규칙 계산 |

**주의:** AI Camera에 일반 `.onnx`를 직접 올리는 방식이 아님. YOLO 모델은 IMX500용으로 별도 변환·패키징한 파일(`.rpk` 등)이 필요. 반면 EfficientNet의 ONNX는 **Pi 5 CPU**에서 실행. NMS 카메라 내 실행은 변환 옵션·실제 패키지 지원 여부를 확인해야 함.

### 2.3 일반 쓰레기통 경로에서 남은 설계 선택

일반 카메라에는 AI 가속기가 없음. 신규 객체를 단순히 **찾는 것**과 종류를 **분류하는 것**은 다른 작업.

- **안 A — 차영상 중심:** 전후 두 장의 변화 영역만 추출. CPU 경량화에 유리하나 소재·품목 인식은 별도 로직 필요.
- **안 B — Pi 5 CPU에서 YOLO/다른 검출 모델 실행:** 물체 종류·박스 확보 가능. 재활용 경로보다 Pi CPU 비용 증가.
- **안 C — 하이브리드:** 차영상으로 먼저 변화 확인 후 필요한 순간에만 CPU 객체 모델 실행.

현재 결정된 구체 모델·평가 결과 없음. **일반 카메라 경로의 CPU 추정치를 재활용 경로 추정치와 혼동 금지.**

## 3. 투입 이벤트 및 전후 사진 비교 설계

### 3.1 제안 처리 순서

1. 카메라별 유휴 상태/기준 프레임 확보.
2. 투입 이벤트 또는 변화 감지 시 직전 프레임 A 저장.
3. 정해진 안정화 지연 후 새 프레임 B 획득. 대화상 **2~3초는 예시**이며 고정값 아님.
4. A와 B를 같은 시야·해상도로 정렬해 차영상 계산.
5. 변화 영역의 면적·위치·지속성으로 신규 객체 후보 추출.
6. 재활용 카메라에서는 **해당 프레임의 YOLO 박스**와 변화 영역 매칭.
7. 원본 출력 프레임에서 후보 객체를 Crop하고 2차 모델 실행.
8. 검출 불일치, 가림, 심한 흔들림이면 재촬영/보류 규칙 적용.

### 3.2 정확성 위험

- 투입 전 프레임에 물체가 이미 보이면 사라진 영역이 신규 투입으로 잘못 잡힐 수 있음.
- 쓰레기가 떨어지며 기존 물체를 밀거나 가릴 경우 변화 영역이 실제 신규 물체보다 커짐.
- 자동 노출·화이트밸런스·조명 변동이 차영상에 영향을 줌.
- 다중 물체 투입 시 변화 영역 하나가 여러 개의 YOLO 박스와 겹칠 수 있음.
- IMX500의 **프레임과 검출 메타데이터 타이밍 일치**를 확인해야 함.

처음부터 분류 정확도만 측정하지 말고 **신규 객체 탐지 성공률**, **이중 검출률**, **투입 후 안정화 시간**을 별도 평가.

## 4. 1차 YOLO11n과 2차 분류기 역할

### 4.1 1차 YOLO11n

- **목적:** 객체 위치(Bounding Box)와 재질·품목 계열 탐지.
- **재활용 카메라 목표 위치:** IMX500 내부 AI 가속기.
- **참고:** `carton`, `battery`, `general`은 기존 구상에서 1차 단계만으로 처리하는 범주. 정확한 최종 클래스 이름은 실제 YOLO `data.yaml`로 대조 필요.
- **후처리:** 박스 좌표 변환·신뢰도 기준·NMS. `pp` 형태의 내부 후처리 가능하지만 실제 자체 학습 모델로 내보내기·실기 테스트 필요.

### 4.2 2차 EfficientNet-Lite0: 독립 헤드 구조

1차 분류 결과에 따라 해당 소재의 헤드 **하나만 선택적으로 실행(gated inference)**. 모든 헤드를 순서대로 실행하는 구조가 아님.

| 헤드 | 클래스 | 처리 목적 | 현황 |
|---|---|---|---|
| `glass_color_4class` | `brown`, `green`, `other`, `white` | 유리 색·기타 분류 | 224px 96.08%; 384px 데이터 없음 |
| `pet_state` | `clean`, `dirty`, `labeled`, `labeled_dirty` | PET 오염 + 라벨 부착 | 224/384 학습 완료 |
| `plastic_state` | `clean`, `dirty` | 플라스틱 오염 | 완료 |
| `vinyl_state` | `clean`, `dirty` | 비닐 오염 | 완료 |
| `paper_state` | `clean`, `dirty` | 종이 오염 | 완료 |
| `cup_state` | `clean`, `dirty` | 컵 오염 | 완료 |
| `foam_sort` | `colored`, `white_clean`, `white_dirty` | 스티로폼 색·오염 | 224px만 학습 기록 |
| `can_state` | `clean`, `dirty` | 캔 오염 | 완료 |

**Glass 주의:** 최초에는 5클래스(`brown`, `green`, `white`, `reuse`, `other`)였음. `reuse`는 반환용 병 정책 분류로 색상 클래스와 시각적 중복이 있어 4클래스 실험에서 제외. **4클래스 모델만으로 반환용 병을 식별할 수 없음.** 별도 반환용 병 인식/정책 로직 미해결.

## 5. 학습 데이터 및 검증 조건

### 5.1 디렉터리 규칙

```text
classifier2_384/
  pet_state/
    train/clean/ ...
    train/dirty/ ...
    train/labeled/ ...
    train/labeled_dirty/ ...
    val/<동일 클래스>/ ...
  plastic_state/train/{clean,dirty}/ ...
  plastic_state/val/{clean,dirty}/ ...
  vinyl_state/ ...
  paper_state/ ...
  cup_state/ ...
  can_state/ ...
```

`torchvision.datasets.ImageFolder` 규칙 사용. 폴더명과 클래스 색인은 체크포인트·ONNX 메타데이터와 일치해야 함.

### 5.2 384px 데이터 수량

| 헤드 | Train | Val | 손상 파일 격리 후 Train |
|---|---:|---:|---:|
| PET | 32,000 | 3,200 | 31,999 |
| Plastic | 16,000 | 1,600 | 16,000 |
| Vinyl | 16,000 | 1,600 | 15,999 |
| Paper | 10,000 | 1,000 | 10,000 |
| Cup | 10,000 | 1,000 | 10,000 |
| Can | 10,000 | 1,000 | 10,000 |
| **합계** | **94,000** | **9,400** | **93,998** |

압축 해제 직후 전체 103,400장 중 Train 손상 2장 확인. Val 손상 없음. 두 파일은 삭제 대신 `/data/type2/quarantine_384/`에 격리한 것으로 대화상 보고됨.

```text
pet_state/train/labeled/C_20220913_000848_850_1253.jpg
vinyl_state/train/clean/C_20220829_001233_1326_1177.jpg
```

### 5.3 224px / 384px 검증셋 비교 주의

- `runs2`의 224px Val과 384px Val은 **파일명 기준 동일 구성**이라는 사용자 확인이 있음. 해당 두 버전 간 직접 비교 유효.
- 별도의 **크롭 오류 제거** 실험에서는 Val 수량이 변함. 이 버전과 `runs2`/384의 퍼센트만 단순 대조하는 것은 엄밀한 동일 셋 비교가 아님.
- **각주 — `네이티브 91.5%` 조건:** 사용자 제공 조건에 따르면 C-site 사진 **6,744장**은 224px에서 업스케일된 이미지이며, 384px의 실질 해상도 향상 효과를 희석시킬 수 있음. `네이티브 91.5%`는 사용자 지정 표기. 이 비율의 정확한 분모·검증셋 분포는 원본 집계표로 별도 확인 필요.
- 가능하면 네이티브 원본과 업스케일 이미지를 **동일 Val 파일명 기반으로 그룹화**해 각각 정확도·Dirty Recall 산출.

## 6. 모델 구조 및 학습 하이퍼파라미터

| 항목 | 현재 기준 |
|---|---|
| 모델 ID | `efficientnet_lite0.ra_in1k` (`timm`) |
| 초기 가중치 | ImageNet 사전학습 |
| 방식 | 전체 Backbone + Classifier Fine-tuning |
| 기본 입력 | 224×224 (기존), 384×384 (해상도 실험) |
| 옵티마이저 | AdamW, weight decay 0.01 |
| 기본 LR | `3e-4` |
| 스케줄러 | CosineAnnealingLR |
| 최대 Epoch | 30 |
| Early stopping | Val 정확도 5 Epoch 연속 개선 없으면 중단 |
| Batch | 64 |
| 이미지 보간 | Bicubic |
| 정규화 | mean `(0.485, 0.456, 0.406)`, std `(0.229, 0.224, 0.225)` |
| 증강 | HorizontalFlip, Rotation ±15°, ColorJitter (foam 약하게) |
| 손실함수 | 클래스 빈도 가중 CrossEntropy |
| GPU 학습 | CUDA AMP 사용 |
| 진행·복구 | tqdm, Epoch별 원자적 체크포인트, 마지막 완료 Epoch부터 재개 |
| 추가 산출물 | Confusion Matrix, history/metrics, 오답 샘플, Grad-CAM |

**변경 실험:** 백본 LR `3e-5`, 분류 Head LR `3e-4`를 PET/Plastic/Can에 적용했으나 모두 정확도 하락.

## 7. 첫 학습부터 현재까지 실험 연혁

정확한 시·분·초가 아닌 **실험 수행 순서**. 날짜별 서버 로그 타임스탬프가 문서에 포함되지 않았으므로 시간축으로 단정하지 않음.

| 순서 | 버전/실험 | 개선 가설 | 결론 |
|---|---|---|---|
| 01 | 최초 224px (`runs/`) | 작은 모델로 소재별 분류 가능성 확보 | 초기 기준선 확보 |
| 02 | Glass 5→4클래스 | 반환용 병과 색상 클래스 충돌 분리 | 92.80→96.08% (문제 정의 변경) |
| 03 | 데이터 확대 (`runs2/`) | 샘플 수 증가로 일반화 | 일부 개선, 전체적으로 제한적 |
| 04 | 백본 LR 감소 (`runs3_lr/`) | 사전학습 특징 보존 | PET/Plastic/Can 모두 하락 |
| 05 | 크롭 이상 이미지 격리·재학습 | 잘못 Crop된 데이터가 정확도를 저해 | ±1.2%p 내 변화, 효과 제한 |
| 06 | 원본에서 384px 재생성 (`runs_384/`) | 작은 오염의 해상도 손실 해결 | 전체 +0.28%p, Dirty Recall·고확신 오답 개선 미미 |

### 7.1 버전별 전체 Validation Accuracy (%)

| 헤드 | 최초 224 | 데이터 확대 `runs2` | LR 감소 | 크롭 정제 | 384px |
|---|---:|---:|---:|---:|---:|
| Glass (4클래스) | 96.08 | — | — | — | — |
| PET | 70.75 | 73.22 | 71.50 | 73.43 | 73.75 |
| Plastic | 79.00 | 78.88 | 76.12 | 77.86 | 77.62 |
| Vinyl | 81.67 | 83.06 | — | 84.18 | 84.81 |
| Paper | 79.50 | 80.10 | — | 80.25 | 80.70 |
| Cup | 87.65 | 91.30 | — | 90.71 | 90.00 |
| Foam | 91.00 | 92.61 | — | 92.60 | — |
| Can | 79.50 | 79.70 | 76.30 | 80.63 | 80.50 |

**표 해석:** `runs2`와 384는 같은 Val 파일명 구성을 전제로 비교. 크롭 정제는 Val 수량 변경. Glass 5→4는 서로 다른 분류 문제. 학습 seed·시스템 및 데이터 변동에 따른 변동 가능성은 별도로 고려.

### 7.2 384px 최종 결과 상세

| 헤드 | 정답 / 전체 | 정확도 | 최고 Epoch | 224px `runs2` 대비 |
|---|---:|---:|---:|---:|
| PET | 2,360 / 3,200 | 73.75% | 6 | +0.53%p |
| Plastic | 1,242 / 1,600 | 77.62% | 7 | −1.26%p |
| Vinyl | 1,357 / 1,600 | 84.81% | 8 | +1.75%p |
| Paper | 807 / 1,000 | 80.70% | 8 | +0.60%p |
| Cup | 900 / 1,000 | 90.00% | 7 | −1.30%p |
| Can | 805 / 1,000 | 80.50% | 7 | +0.80%p |
| **6개 합계** | **7,471 / 9,400** | **79.48%** | — | **+0.28%p** |

224px `runs2` 해당 6개 합계 7,445/9,400 = 79.20%; 384px 7,471/9,400 = 79.48%, 정답 **26장 증가**. 입력 픽셀 수는 약 **2.94배** 증가. 따라서 Pi 5 적용에는 정확도 대비 추론비용 검토 필요.

### 7.3 오분류 원인 분석

- PET 4상태 정확도는 약 73%이나 **라벨 부착 여부**를 2상태로 합쳐 보면 약 95.44% 판별. 반대로 오염 유무 속성은 약 76.69%. (`runs2` Confusion Matrix 기준)
- `runs2` Plastic의 Dirty→Clean은 **204/800 (25.5%)**, Can은 **106/500 (21.2%)**.
- 일부 오답은 모델이 **95~99% 이상으로 높은 확신**을 나타냄. 단, 이전 분석의 Top 20은 고확신 오답을 고른 표본이므로 전체 오답의 고확신 비율을 뜻하지 않음.
- 사용자 전제: 데이터 라벨은 정확하고, 오염 흔적도 이미지에서 보임. 따라서 라벨 오류를 주원인으로 확정하거나 반복해서 전제하지 않을 것.
- 384px 재학습 결과 Dirty Recall, 고확신 오답의 유의미한 개선 없음.
- 현재 가설은 **국소 오염 특징을 전역 분류가 충분히 활용하지 못하는 문제**. Grad-CAM/중간 특징/패치 학습으로 검증해야 하며 아직 입증된 원인은 아님.

## 8. 서버 환경과 작업 경로

### 8.1 컨테이너 교체 이력

| 항목 | 이전 학습 환경 | 현재 학습 환경 |
|---|---|---|
| 컨테이너 | `automaton-container-5899d6f549-qbzf9` | `automaton-container-5899d6f549-v9qs2` |
| 작업 루트 | `/root/type2/` | `/data/type2/` |
| PyTorch | 2.13.0+cu126 (과거 기록) | CUDA 12 호환 가상환경 사용 |
| GPU | Tesla V100-SXM2-32GB | Tesla V100-SXM2-32GB |
| 데이터 보존성 | 컨테이너 내부 `/root` 유실 경험 | `/data` 별도 ext4 마운트 확인 |

현재 `nvidia-smi`에서 드라이버 **580.126.20**, 보고 CUDA **13.0**, GPU **Tesla V100-SXM2-32GB** 확인. 이 CUDA 표시는 드라이버가 보고하는 상한 버전이며, 설치된 PyTorch CUDA 빌드 버전과 동일하다는 뜻은 아님.

**중요한 장애:** 초기 `.venv`의 PyTorch `2.15.0+cu132`는 V100에서 실제 Conv 연산 시 `no kernel image is available for execution on the device` 오류. 호환용 `.venv_cuda12`에서 384px 학습 완료. **실제 현재 환경 버전은 아래 명령으로 재확인**.

```bash
cd /data/type2
source .venv_cuda12/bin/activate
python -c 'import torch,timm; print(torch.__version__, torch.version.cuda, timm.__version__); print(torch.cuda.is_available()); print(torch.cuda.get_device_name(0))'
```

### 8.2 현재 알려진 디렉터리

```text
/data/type2/
  .venv_cuda12/                         # CUDA 12 계열 호환 Python 환경
  datasets_384/classifier2_384/         # 384px 학습 데이터
  downloads/classifier2_384.tar         # 압축 원본이 있던 경로
  quarantine_384/                       # 손상 이미지 2장 격리
  runs_384/                             # 384px 모델 체크포인트·결과
  train_remaining_7_384.py              # 384px 7-헤드 코드(존재 헤드만 학습)
  train_glass_4class_384.py              # 별도 Glass 코드 (데이터 없음)
  train_384.log                         # 학습 로그(존재 여부 확인)
```

**경로 주의:** 현재 대화에서 `run_classifier2_384.sh`는 나중에 **파일 없음**으로 확인됨. 따라서 아래의 **Python 직접 실행 명령**을 우선 사용. 기존 224px `runs/`, `runs2/`, `runs3_lr/`은 **이전 `/root/type2`에 있었고 현재 복구 여부 미확정**. 현재 `/data/type2`에 있다고 가정 금지.

### 8.3 디렉터리·모델 파일 확인 명령

```bash
cd /data/type2
pwd
ls -lah
find /data/type2/runs_384 -maxdepth 2 -type f \
  \( -name 'efficientnet_lite0_*.pth' -o -name 'last_epoch.pth' \) -print
cat /data/type2/runs_384/classifier2_accuracy_summary.csv
```

### 8.4 데이터 검사 및 학습 재실행 예시

```bash
cd /data/type2
source .venv_cuda12/bin/activate

# 파일 구성 확인 (학습은 실행하지 않음)
python -u train_remaining_7_384.py \
  --all --check-only \
  --data-root /data/type2/datasets_384/classifier2_384 \
  --out /data/type2/runs_384

# 기존 체크포인트 보존·자동 재개, 현재 데이터에 존재하는 6개 헤드
python -u train_remaining_7_384.py \
  --all \
  --data-root /data/type2/datasets_384/classifier2_384 \
  --out /data/type2/runs_384 \
  --batch 64 --workers 4 \
  2>&1 | tee -a /data/type2/train_384.log
```

이미 학습 완료된 헤드는 체크포인트 상태에 따라 건너뛰도록 설계. 재학습을 **처음부터** 하려면 결과 덮어쓰기 전에 원본 백업하고 새 `--out` 경로 사용.

## 9. 학습 장애·해결 기록

| 현상 | 실제 원인/판단 | 대응 |
|---|---|---|
| `/root/type2/` 없음 | 컨테이너가 `qbzf9`→`v9qs2`로 변경 | `/data/type2` 사용, Google Drive 백업 확인 |
| `rclone: command not found` | 새 컨테이너에 rclone 부재 | 설치 및 원격 설정 복구 |
| `.venv` CUDA 커널 오류 | CUDA 13계열 빌드와 V100 호환 문제 | `.venv_cuda12` 사용 |
| 매우 느린 Epoch | DataLoader/전처리 병목 의심 | GPU 사용률·Workers 실측; 원인 단정 금지 |
| DataLoader worker OSError | 실제로 이미지 파일이 잘림 | 데이터 전수 검사, 2장 격리 |
| `run_classifier2_384.sh` 없음 | 래퍼 스크립트 부재 | Python 코드 직접 실행 |

**실제 손상 로그:** `image file is truncated (130 bytes not processed)` 및 `cannot identify image file`. 103,400장 중 2장(약 **0.0019%**)이라 전체 성능 영향은 사실상 매우 작을 것으로 판단. Val은 그대로 유지됨. `/dev/shm`은 현재 **8GB**, 64MB라는 초기 추정은 틀렸음.

## 10. Google Drive 이관·백업

### 10.1 알려진 원격 경로

| 항목 | 경로 | 확인 수준 |
|---|---|---|
| 384px TAR | `gdrive:YOLO_models/trash/type2/classifier2_384.tar` | 사용자 업로드 확인·서버 압축 해제 성공 |
| 과거 224px 결과 백업 후보 | `gdrive:YOLO_models/type2/runs2` | 과거 사용 명령 기록; 실제 보관 상태 재확인 필요 |
| 384px 결과 백업 권장 | `gdrive:YOLO_models/trash/type2/runs_384` | 목적지 제안, 업로드 완료 사실 아님 |

### 10.2 양방향 전송과 자동 양방향 동기화 구분

- `rclone copy/copyto`: 다운로드·업로드 둘 다 가능. 원본/대상에만 존재하는 파일을 자동으로 삭제하지 않음.
- `rclone bisync`: 자동 양방향 동기화. 삭제도 전파될 위험이 있어 원본 복구 중에는 사용 비권장.
- `rclone.conf`의 Client Secret·Refresh Token은 **비밀정보**. 문서 또는 채팅에 첨부 금지.

```bash
# rclone 설정 파일을 /data에 보존하는 예
export RCLONE_CONFIG=/data/.rclone/rclone.conf
rclone listremotes
rclone lsf 'gdrive:YOLO_models/trash/type2/'

# 서버 → GDrive 384px 실험 결과 백업
rclone copy '/data/type2/runs_384' \
  'gdrive:YOLO_models/trash/type2/runs_384' -P

# 원격과 로컬 비교
rclone check '/data/type2/runs_384' \
  'gdrive:YOLO_models/trash/type2/runs_384' --one-way
```

## 11. PyTorch → ONNX → Raspberry Pi 5 배포

### 11.1 배포 파일의 종류 구분

| 모델 | 학습 파일 | 배포 파일 | 추론 위치 |
|---|---|---|---|
| YOLO11n | `.pt` | IMX500용 전용 변환 파일(`.rpk` 등) | 재활용 AI Camera |
| EfficientNet-Lite0 | `.pth` | `.onnx` + 메타데이터 `.json` | Raspberry Pi 5 CPU |

ONNX는 **사진을 변환하는 단계가 아님**. 개발 과정에서 **학습된 모델을 한 번 변환**하는 작업. 운영 중에는 촬영 이미지가 이미 변환된 모델에 입력됨.

### 11.2 제공된 ONNX 도구 (첨부 자료 기준)

- `export_type2_onnx.py`: `runs_dir/*/efficientnet_lite0_*.pth` 검색, 모델 복원, ONNX opset 17로 export, ONNX 구조 검사, PyTorch/ONNX 출력 비교, 전처리·클래스 순서 JSON 생성.
- `infer_type2_onnx.py`: Pi 5 CPU용 ONNX Runtime 예제. 이미지 RGB·Bicubic Resize·정규화 후 클래스별 확률 출력. 측정 지연시간은 **전처리 제외**.
- 제공 스크립트는 현재 런타임에서 실행 성공 여부를 **직접 검증하지 않았음**. 실제 체크포인트 경로 확인 및 변환 테스트 필요.

```bash
# 학습 서버: 필요 패키지 설치
cd /data/type2
source .venv_cuda12/bin/activate
python -m pip install onnx onnxruntime

# PET 384px 체크포인트 변환 예시
python export_type2_onnx.py \
  --runs-dir /data/type2/runs_384 \
  --head pet_state

# 성공 시 예상 결과
# /data/type2/runs_384/onnx/efficientnet_lite0_pet_state.onnx
# /data/type2/runs_384/onnx/efficientnet_lite0_pet_state.json
```

```bash
# Raspberry Pi 5 64-bit OS 예시
python3 -m venv ~/venv_onnx
source ~/venv_onnx/bin/activate
pip install onnxruntime pillow numpy

python infer_type2_onnx.py \
  --model efficientnet_lite0_pet_state.onnx \
  --image sample_pet.jpg \
  --threads 4 --repeat 20
```

### 11.3 절대 누락하면 안 되는 설정

- 모델 입력: 224px 모델은 `[1,3,224,224]`, 384px 모델은 `[1,3,384,384]`.
- RGB 순서, Bicubic, ImageNet mean/std 유지.
- `class_to_idx`와 클래스 이름 순서를 JSON과 함께 보관.
- `efficientnet_lite0_<head>.pth`는 **최고 검증 성능 모델**, `last_epoch.pth`는 재개 상태 파일. 목적 구분.
- 배포 전 같은 이미지로 PyTorch vs ONNX `logits`·Top-1 일치 검증.
- ONNX 변환만으로 정확도가 증가하지 않으며, Pi 5의 실제 속도는 **반드시 실측**.

## 12. Raspberry Pi 5 CPU 부담 추산 기준

### 12.1 CPU 사용 구조

재활용 카메라는 YOLO11n의 무거운 신경망 계산을 IMX500이 수행. Pi 5는 전후 차영상, 좌표·Crop, 선택된 EfficientNet **1개 헤드**의 추론 수행.

일반 카메라는 자체 NPU가 없으므로 CPU YOLO 실행을 선택하면 이 비용이 추가됨. 카메라 두 대의 스트림 처리 비용도 별도.

### 12.2 기존 대화의 추정치와 한계

| 항목 | 이전 대화 참고값 | 주의 |
|---|---|---|
| Lite0 224px CPU 4스레드 | 약 29.15ms/회 | 외부 벤치마크 인용값. 현재 ONNX 모델의 Pi 5 실측값 아님 |
| 384px 상대 입력 픽셀 | 224px의 약 2.94배 | 실제 추론 지연시간은 비례하지 않을 수 있음 |
| 이벤트 기반 투입 | 수초 이상 간격 예상 | 실제 사용자 행동량 조사 필요 |
| 전체 + Patch 4개 | 5회 모델 실행 | 현재 **미구현**. 기존 CPU 추산에 포함하면 안 됨 |

**CPU 점유율과 지연시간은 구분.** 여러 객체가 한 번에 들어오면 동시 부하는 구현에 따라 달라지고, 순차 처리라면 우선 대기시간 증가. 일반 쓰레기통 쪽의 모델이 정해지기 전에는 전체 CPU 점유율 수치를 확정할 수 없음.

### 12.3 실측 권장 항목

- AI Camera 프레임 획득시간, 1차 YOLO 결과 지연시간.
- 차영상 실행시간(640×480 등 비교 입력), 좌표 변환 및 Crop 시간.
- ONNX 각 헤드 224px/384px 지연시간: p50, p95, 첫 호출, 평균, 코어 수 1·2·4.
- 일반 카메라와 재활용 카메라 **동시 촬영** 상태에서 CPU·메모리·온도.
- 하루 투입 이벤트 수, 피크 시간대, 평균/최대 처리 완료시간.
- 전원 공급·발열에 따른 스로틀링 여부.

## 13. 향후 모델 개선·검증 방향

### 13.1 이미 시도한 방법을 무작정 반복하지 말 것

- 데이터 추가만으로 큰 상승 없었음.
- Backbone LR 감소는 PET/Plastic/Can에서 하락.
- 크롭 오류 제거는 변화 제한.
- 384px 증가는 전반적 정확도, Dirty Recall, 고확신 오답에 실질적 개선 없음.
- **라벨이 잘못되었다는 가정은 사용자 데이터 전제와 충돌**. 라벨 자체는 정확한 것으로 취급.

### 13.2 다음 연구 후보

1. Grad-CAM으로 실제 오염 부분에 모델의 근거가 집중되는지 확인.
2. 중간 특징맵/국소 특징의 활용을 강화한 구조 검토.
3. 고해상도 원본을 부분 Patch로 나누는 학습. `dirty` 객체라 하여 모든 Patch가 dirty는 아님. Patch 라벨 또는 MIL 방식 필요.
4. 경량 224px 기준 모델과 상위 모델의 **동일 Val** 비교. 체급 증가만으로 정확도 상승 보장 없음.
5. 판정 보류는 선택지. 단순 Softmax 임계값으로 95~99% 고확신 오답을 자동 검출할 수 없음. 다중 각도, 모델 불일치, 재촬영 등 추가 증거 필요.

### 13.3 최종 지표

- 전체 Accuracy 외 **Dirty Recall, Dirty→Clean 오류율**을 별도 추적.
- `clean/dirty` 정책의 오분류 비용이 같지 않을 수 있음. 실제 운영 시 안전한 경로 규칙 필요.
- 고확신 오답 비율, 보류율, 자동 처리율, 실제 쓰레기통 투입 기준 End-to-End 성공률 평가.
- 이미지 데이터 평가와 실환경 카메라 데이터 평가를 별도 보고.

## 14. 작업 재개 체크리스트

### 14.1 다른 컴퓨터에서 서버 접근

- [ ] 서버 제공자/인프라 관리자로부터 **실제 외부 SSH 주소, 포트, 키·계정** 확보.
- [ ] `automaton-container-5899d6f549-v9qs2`는 내부 호스트명. 이를 외부 SSH 주소로 오인하지 않을 것.
- [ ] 서버 접속 후 `hostname; pwd; ls -lah /data/type2` 실행.
- [ ] `nvidia-smi`, `df -hT`, `source /data/type2/.venv_cuda12/bin/activate` 확인.
- [ ] `/data/type2/runs_384/`의 최고 가중치와 JSON/CSV 산출물 확인.
- [ ] 224px 최고 체크포인트가 **어느 저장소에 존재하는지** 확인. 없다면 GDrive 백업/옛 환경 복구부터 진행.

### 14.2 모델 배포

- [ ] 서버 또는 로컬 컴퓨터에 `export_type2_onnx.py`, `infer_type2_onnx.py` 배치.
- [ ] 최고 성능 `.pth`를 사용해 헤드별 ONNX + `.json` 생성.
- [ ] 최소 PET 1개로 원본 PyTorch ↔ ONNX 출력 비교.
- [ ] Pi 5 OS(64비트)에서 ONNX Runtime 설치 및 224px 1회/반복 벤치마크.
- [ ] 재활용 YOLO11n을 IMX500 전용 형식으로 내보내기, NMS 실행 위치 확인.
- [ ] 카메라 프레임과 탐지 메타데이터 동기화 및 좌표 정확도 확인.
- [ ] 2카메라 동시 사용 상태에서 이벤트 기반 통합 동작 검증.

### 14.3 기록·백업

- [ ] `runs_384` 및 필요 체크포인트를 Google Drive에 백업.
- [ ] 학습 config/클래스 순서/해상도/체크포인트 해시까지 함께 저장.
- [ ] 원본/업스케일 그룹별 Val 결과, `네이티브 91.5%` 조건의 정확한 분모 확인.
- [ ] Pi 5 실제 지연시간과 CPU 사용량을 별도 로그로 기록.
- [ ] `/data`의 영구 보존 정책 및 컨테이너 재배포 후 마운트 정책 확인.

## 15. 관련 파일과 자료 위치

### 15.1 이관 문서와 함께 포함한 소스

- `train_classifier2.py`: 최초 분류 모델 학습 코드.
- `train_glass_4class.py`: 4클래스 유리 분류 코드.
- `train_remaining_7.py`: 기존 224px 7-헤드 학습.
- `train_selected_heads_lr.py` 및 `_fixed.py`: 백본 LR 조정 시험용 코드(수정본 우선 확인).
- `classifier2_384_training_scripts.zip`: 384px 학습 Python 2개 및 `.sh` 실행 래퍼.
- `type2_onnx_tools.zip`: ONNX 변환·테스트 코드 2개.
- `evaluate_classifier2.py`: 분류 모델 평가 코드.

이 파일들은 현재 작업 대화에 첨부된 **로컬 복사본**. 실제 서버가 사용한 최종 파일과 동일한지는 해시 비교 필요.

### 15.2 외부 참고 문서

- Raspberry Pi AI Camera / IMX500 공식 문서: https://www.raspberrypi.com/documentation/accessories/ai-camera.html
- Picamera2 관련 자료: https://github.com/raspberrypi/picamera2
- Ultralytics IMX500 배포 안내: https://docs.ultralytics.com/integrations/sony-imx500/
- ONNX Runtime 문서: https://onnxruntime.ai/docs/
- timm 모델 저장소: https://github.com/huggingface/pytorch-image-models
- rclone Google Drive 설정: https://rclone.org/drive/

**참고:** 위 외부 링크는 후속 개발을 위한 참조. 현재 시점의 배포 API·하드웨어 호환 여부를 이 문서가 별도로 검증한 것은 아님.

## 16. 이어받는 작업자를 위한 최종 판단

**현재 기술적 상태:** EfficientNet-Lite0의 작은 오염 분류 성능(특히 PET·Plastic·Can)이 병목. 384px 증가는 의미 있는 개선을 만들지 못함. 따라서 현재는 224px 기준 모델을 우선 후보로 유지하면서 **국소 특징 학습**과 **Pi 5 실제 배포 측정**을 병렬로 진행할 단계.

**가장 중요한 통합 문제:** 재활용 쪽 AI Camera의 YOLO11n 추론 부담은 카메라 내부로 이동시킬 수 있으나, **일반 쓰레기통 일반 카메라의 신규 객체 분석 부담은 여전히 Pi 5에 남음**. 두 카메라를 함께 처리할 때의 실제 CPU·지연시간은 아직 측정하지 않았음.

**작업 시작 우선순위:** (1) 기존 최고 가중치·백업 복구 확인 → (2) ONNX 변환·Pi 5 벤치마크 → (3) YOLO11n IMX500 탑재 및 박스 Crop 연계 → (4) 일반 카메라의 신규 객체 탐지 방식 확정 → (5) 두 카메라 동시 통합 시험.

## 추기 2026-11-10 Glass 9-class 전환

- 2차 유리 헤드를 4/5클래스에서 9클래스로 교체 (retrain val 92.96%).
- Pi `verdict.py`·onnx 모델 교체 완료. 구 가중치는 백업 보관.
