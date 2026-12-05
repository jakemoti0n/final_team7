# 스마트 쓰레기통 로드셀 합산 트리거 설계

날짜: 2026-11-10
상태: 설계 확정 (구현 전)
위치: Pi `~/pipe/7_trigger/weight_trigger.py`
선행 문서: `docs/sessions/2026-11-06-recycle-pi-integration.md`, `docs/sessions/2026-11-09-pipe-rebuild.md`, `docs/superpowers/plans/2026-11-09-pipe-rebuild.md`

## 1. 목적

재활용통 투입을 무게 증가로 검출하고, 무게가 안정된 뒤 촬영→검출→판정 파이프라인(`2_detect/detect_one.py` → `5_verdict/verdict.py`)을 정확히 1회 순차 실행한다.

본 트리거가 해결하는 문제:

- 카메라 상시 추론 금지 (Pi 5 CPU 절약, 2026-11-06 통합 문서의 이벤트 구동 원칙 준수).
- 전후차분만으로는 LED·노출 흔들림에 오동작하므로, 무게를 1순위 투입 신호로 사용한다.
- 투입 중 흔들림·연속투입·파이프 실행 중 추가투입을 유실 없이 직렬화한다.

본 트리거가 하지 않는 것:

- 재질 판정 (verdict 소유).
- 차분마스크·박스 결합 (detect 소유).
- 서버 전송 (6_report 소유, 보류 중).

## 2. 하드웨어

### 2.1 구성품

- ADC: HX711 모듈 (EPY87BMN) 1개, A채널만 사용, B채널 미사용.
- 로드셀: 4선식 스트레인게이지 셀 2개, 전기적 병렬합산 후 HX711 A채널 1입력으로 수렴.
- MCU/호스트: Raspberry Pi 5, Python `RPi.GPIO` 또는 `lgpio` 경유 비트뱅잉 읽기.
- 전원 분기: HX711 아날로그 여자전원(E+/E-)은 셀 2개가 공유, 전류는 단일 셀 대비 2배 (셀당 약 4.3 mA at 5 V / 약 2.8 mA at 3.3 V 기준, 셀 저항 1 kΩ 가정).

### 2.2 병렬합산 결선 원리

2개 셀을 각각 별도 HX711에 물리지 않고, 동일 A채널 입력에 병렬로 묶어 기계적 합산 하중의 평균 신호를 얻는다. 동일 규격·동일 방향 설치가 전제이며, 출력은 두 셀 신호의 평균이므로 스케일 캘리브레이션에서 합산 이득을 한 번에 흡수한다.

색상 기준 (일반 4선식 셀: Red / Black / Green / White):

- 양 셀 Red끼리 묶음 → HX711 E+ 단일점 접속.
- 양 셀 Black끼리 묶음 → HX711 E- 단일점 접속.
- 양 셀 Green끼리 묶음 → HX711 A+ 단일점 접속.
- 양 셀 White끼리 묶음 → HX711 A- 단일점 접속.

분기는 Y형 납땜 + 열수축튜브 마감, 분기점에서 HX711 단자까지 단일 케이블로 인입한다.

### 2.3 전원·레벨 (검증 반영)

Pi GPIO는 3.3 V 로직이며 5 V 인가 시 파손된다. 아래 2안 중 1안을 선택하고 혼용하지 않는다.

- 안 A (권장, 배선 단순): HX711 VCC를 Pi 3.3 V (Pin 1)에 직결. DT·SCK 직접 접속. 여자전압이 낮아져 분해능이 약 34% 하락하나, 60 g 임계 검출에는 여유가 있다. 별도 레벨변환 불필요.
- 안 B (분해능 우선): HX711 VCC를 Pi 5 V (Pin 2 또는 4)에 접속하고, DT 라인에 단방향 레벨시프트 (TXS0108E 1채널 또는 10 kΩ / 20 kΩ 분압)를 삽입 후 Pi GPIO13 (Pin 33)으로 인입. GPIO5는 `uart2-pi5`/RXD2와 충돌 확인. SCK는 Pi→HX711 방향이므로 3.3 V 출력이 HX711 VIH (통상 0.7×VCC = 3.5 V 경계)를 못 넘길 수 있어 TXS0108E 양방향 2채널 사용을 권장한다. GND 공통 필수.

RATE 핀은 GND에 묶어 10 Hz 모드로 고정한다 (80 Hz 모드 금지 — 노이즈·발열 증가).

### 2.4 편하중·기구 스토퍼 (검증 반영)

- 셀 2개는 통 바닥 전·후 중앙선상에 대칭 배치, 간격은 통 바닥 길이의 60% 이상 확보.
- 셀 설치 방향 화살표가 동일 방향을 향하도록 고정 (역방향 설치 시 병렬합산 오차 발생).
- 통 상판과 외벽 사이에 기계식 스토퍼 4점 설치: 평소 간극 1.5 mm, 과하중 시 상판이 스토퍼에 닿아 셀 파손 방지.
- 셀 하부는 금속 베이스플레이트, 상부는 통 바닥 프레임에 볼트 고정, 수평계로 ±1° 이내 조정.
- 편하중 오차 목표: 동일 500 g 분동을 중앙·전·후·좌·우 5점에 올려 편차 15 g 이내일 것 (초과 시 기구 재조정 후 재캘리브레이션).

### 2.5 배선 제약

- HX711 모듈 → Pi 선장 30 cm 이내, DT/SCK 연선(Twisted) 처리.
- 셀 → HX711 셀선도 30 cm 이내 권장, 전원선(E+/E-)과 신호선(A+/A-)을 꼬임쌍으로 분리 포설.
- E+/E- 분기점은 HX711 단자 5 cm 이내 단일점으로 수렴 (분기 루프 면적 최소화).
- 모터·LED 전원선과 5 cm 이상 이격, 교차 시 직각 교차.

## 3. 배선

### 3.1 Pi GPIO 핀맵 (BCM 기준)

| 신호 | HX711 핀 | Pi 핀 (물리) | BCM | 방향 | 비고 |
|---|---|---|---|---|---|
| VCC | VCC | Pin 1 (3.3 V) 또는 Pin 2 (5 V) | — | 전원 | 안 A/B 중 택1, 2.2절 참조 |
| GND | GND | Pin 6 | — | 전원 | 최단접지 |
| DT | DT | Pin 33 | GPIO13 | HX711→Pi 입력 | GPIO5는 `uart2-pi5`의 RXD2와 충돌 확인으로 변경 |
| SCK | SCK | Pin 31 | GPIO6 | Pi→HX711 출력 | 안 B 사용 시 TXS0108E 경유 |
| RATE | RATE | 모듈 내 GND 점퍼 | — | 고정 | 10 Hz 고정 |

GPIO13·GPIO6 선정: GPIO5는 Pi 설정의 `uart2-pi5`가 RXD2로 사용 중임을 확인해 DT를 GPIO13(물리 33)으로 변경. SCK는 GPIO6(물리 31) 유지.

### 3.2 결선 절차

1. Pi 전원 OFF 상태에서 셀 2개의 동색선을 각각 병렬로 납땜한다.
2. 합산 4선을 HX711 E+/E-/A+/A-에 접속한다. B채널 단자는 공석으로 둔다.
3. RATE-GND 점퍼를 확인한다 (모듈에 따라 0 Ω 저항 위치로 구분 — 10 Hz 패드 측에 납땜).
4. VCC를 안 A (Pin 1) 또는 안 B (Pin 2 + 레벨시프트)로 접속한다.
5. DT→GPIO13(물리 33), SCK→GPIO6(물리 31) 접속 후 선장 30 cm 이내 확인.
6. 전원 ON 후 `weight_trigger.py --selftest`로 원시 카운트 변동 확인 (빈통 기준 표준편차 15 카운트 이내).

## 4. 소프트웨어 구조

### 4.1 파일 배치 (Pi 절대경로, pipe 내부는 상대경로)

```text
/home/automaton/pipe/7_trigger/
  weight_trigger.py   # 데몬 본체 (본 스펙의 구현 대상)
  config.json         # 임계·핀·경로 설정 (관리자 편집 가능)
  state.json          # 베이스 4종 + 마지막 안정값 (데몬이 원자적 갱신)
  trigger.log         # monotonic clock 기반 이벤트 로그 (JSON Lines)
```

`2_detect/detect_one.py`, `5_verdict/verdict.py`는 수정하지 않고 subprocess로 호출한다.
`detect_demo.py`는 이미 `detect_demo.py.bak`으로 폐기되어 호출 대상에서 제외한다.

### 4.2 실행 모델

- `weight_trigger.py`는 systemd 데몬 (`Restart=always`, `RestartSec=2`)으로 상시 실행.
- 샘플링 10 Hz 고정 (주기 100 ms), 매 샘플마다 5점 이동평균을 계산하고 트리거 판정은 이동평균값 기준으로 수행한다.
- 판정은 단일 스레드 이벤트 루프, 파이프 호출은 `subprocess.run(..., timeout=60)` 동기 실행.
- 파이프 실행 중에도 샘플링은 계속되나 상태머신은 `RUNNING`에 머물러 추가 호출을 직렬화한다.
- 로그 시각은 `time.monotonic()` 경과초 + 벽시계 `t_wall` 병기. 판정·지속시간 계산은 전부 monotonic 기준 (NTP 점프·DST 영향 차단).

### 4.3 config.json / state.json 분리

config.json (읽기 전용, 데몬 시작 시 로드, SIGHUP 시 재로드):

```json
{
  "gpio_dt": 5,
  "gpio_sck": 6,
  "sample_hz": 10,
  "avg_window": 5,
  "t_on_g": 60,
  "t_off_g": 30,
  "sustain_s": 0.3,
  "stable_window_s": 2.0,
  "stable_band_g": 10.0,
  "min_interval_s": 1.0,
  "empty_stable_s": 5.0,
  "overweight_g": 8000,
  "scale": 412.0,
  "offset": 183500.0,
  "pipe_lock": "/tmp/pipe.lock",
  "run_json": "/tmp/run.json",
  "detect_cmd": ["/home/automaton/venv_onnx/bin/python", "/home/automaton/pipe/2_detect/detect_one.py"],
  "verdict_cmd": ["/home/automaton/venv_onnx/bin/python", "/home/automaton/pipe/5_verdict/verdict.py"],
  "subprocess_timeout_s": 60
}
```

`scale`·`offset`은 8절 캘리브레이션으로 확정된 값을 기입한다. 예시값 412.0 / 183500.0은 형식 예시이며 실측 후 교체한다.

state.json (데몬 쓰기 전용, 매 안정 확정 시 tmp+rename 원자적 갱신):

```json
{
  "empty_zero_g": 0.0,
  "accounted_g": 1250.0,
  "pending_g": 0.0,
  "captured_g": 1310.0,
  "last_stable_g": 1310.0,
  "last_run_id": "20261110-143022-123456-812",
  "last_run_wall": "2026-11-10T14:30:22+09:00",
  "updated_monotonic_s": 91342.5
}
```

베이스 4종 정의 (검증 반영):

- `empty_zero_g`: 빈통 tare 기준점. 빈통 5초 안정 시에만 갱신 (7절 참조).
- `accounted_g`: verdict 정상 종료 후 커밋된 누적 확정량. 대시보드·적재율의 공식 분모 입력.
- `pending_g`: 검출되었으나 verdict 커밋 전인 미확정 증가분. 전원단절 시 0으로 초기화된다.
- `captured_g`: 최근 안정 확정 시점의 절대 중량 (empty_zero 포함). 델타 계산식: `delta = captured_g - (empty_zero_g + accounted_g)`.

불변식: `captured_g >= empty_zero_g + accounted_g - 5.0` (5 g 허용오차). 위반 시 센서드리프트로 보고 재tare 요구 로그를 남긴다.

### 4.4 파이프 호출 규약

1. 안정 2초 확정 시 `/tmp/pipe.lock`을 `LOCK_EX | LOCK_NB`로 획득 시도.
2. 잠금 실패 시 `RUNNING`으로 전이하지 않고 `PENDING` 유지, 1초 후 재시도 (최소간격 1초와 별개).
3. 잠금 성공 시 `detect_one.py` 실행 (timeout 60초) → 종료코드 0 확인 → `/tmp/run.json`에서 `run_id` 독출 → `verdict.py` 실행 (timeout 60초).
4. verdict 종료코드 0이면 `accounted_g += pending_g`, `pending_g = 0`, `last_run_id`에 run_id 기록.
5. 잠금 해제 후 `min_interval_s` (1.0초) 경과 전에는 다음 RUNNING 진입 금지. 대기 중 신규 증가분은 `pending_g`에 합산 보존하며 폐기하지 않는다 (쿨다운 폐기 금지, 검증 반영).

## 5. 상태머신

상태: `IDLE` → `CANDIDATE` → `PENDING` → `SETTLING` → `READY` → `RUNNING` → `IDLE` (`OVERWEIGHT`는 어느 상태에서든 오버라이드).

```text
IDLE: |w_avg - base| < T_off (base = empty_zero + accounted + pending).
  증가분이 T_on 초과 시 CANDIDATE로 전이.

CANDIDATE: T_on 초과가 sustain_s (0.3초 = 10 Hz 기준 연속 3평가) 유지되면 PENDING.
  중간에 T_on 이하로 떨어지면 IDLE로 복귀.

PENDING: pending_g = w_avg - (empty_zero + accounted) 확정.
  이후 w_avg가 stable_band (±10 g) 안에 stable_window (2.0초 = 연속 20평가) 머물면 SETTLING 경유 READY.
  밴드 이탈 시 SETTLING 타이머 리셋, pending_g는 최신값으로 갱신 (합산 보존).

SETTLING: 안정 타이머 동작 중. 밴드 이탈 시 타이머 리셋 후 PENDING으로 복귀.
  타이머 만료 시 READY.

READY: pipe.lock 획득 + min_interval 경과 확인 후 RUNNING.
  조건 미충족 시 READY 대기, pending_g 보존.

RUNNING: detect_one → verdict 순차 실행. 성공 시 COMMIT (accounted 갱신, pending 청산).
  실패 시 7절 오류처리로 분기.

OVERWEIGHT: w_avg >= 8000 g이면 즉시 파이프 호출 없이 경고 로그 + 외부 표시.
  8000 g 미만으로 5초 안정 시 자동 복귀 (별도 tare 없이).
```

monotonic 타이머 예시:

- CANDIDATE 진입 시 `t_cand = monotonic()`, 매 평가 `monotonic() - t_cand >= 0.3` 확인.
- SETTLING 진입 시 `t_settle = monotonic()`, 매 평가 밴드 내이면 `monotonic() - t_settle >= 2.0` 확인.
- READY 진입 시 `t_ready = monotonic()`, `t_ready - t_last_run >= 1.0` 확인.

히스테리시스: 상승 임계 `T_on = 60 g`, 하강 임계 `T_off = 30 g`. 30~60 g 구간에서는 상태 유지 (채터링 방지). 임계는 empty_zero·accounted 차감 후 상대 델타 기준이다.

## 6. 설정값

모든 수치는 본 스펙에서 고정하며, 변경 시 config.json과 본 문서의 수치를 함께 갱신한다.

| 항목 | 값 | 근거 |
|---|---|---|
| 샘플링 | 10 Hz (RATE=GND) | HX711 10 Hz 모드, CPU 부하 최소 |
| 이동평균 | 5점 (0.5초 창) | 고주파 진동 제거, 응답지연 0.25초 이내 |
| T_on (투입 인정) | 60 g (상대델타) | 검증 범위 50~75 g의 중앙값 |
| T_off (복귀) | 30 g | T_on의 50%, 히스테리시스 30 g |
| 지속 조건 | 0.3초 (연속 3평가) | 순간 충격·문닫힘 진동 제외 |
| 안정 밴드 | ±10 g | 빈통 노이즈 표준편차의 약 3배 |
| 안정 시간 | 2.0초 (연속 20평가) | 2026-11-06 문서의 안정화 2초 계승 |
| 최소 실행간격 | 1.0초 | 쿨다운 폐기 대신 pending 보존 + 게이트 |
| 빈통 tare 조건 | 5.0초 연속 안정 + 절대중량 300 g 미만 | 빈통 오tare 방지 |
| OVERWEIGHT | 8000 g 이상 | 기존 8 kg FULL 명칭을 OVERWEIGHT로 개명 |
| subprocess timeout | 각 60초 | ONNX CPU p50 22 ms × 다박스 + 촬영 여유 |
| 파이프 잠금 | `/tmp/pipe.lock` flock | detect·verdict와 공유하는 전체 직렬화 잠금 |
| run_id 결속 | `/tmp/run.json` 독출 | 무게 이벤트와 촬영·판정 쌍을 run_id로 연결 |
| 로그 클록 | monotonic + wall 병기 | NTP 점프 내성 |

적재율 표시 기준: `fill_ratio = accounted_g / 8000.0`, 소수 3자리. OVERWEIGHT 진입 시 적재율 대신 `OVERWEIGHT` 문자열을 표시한다.

## 7. 오류처리

| 상황 | 검출 | 동작 | 로그 |
|---|---|---|---|
| HX711 무응답 (DT HIGH 1초 이상) | 매 샘플 DT 폴링 | 3회 재시도 후 데몬 계속, 상태를 `IDLE`로 동결, 파이프 호출 금지 | `HX711_NODATA mono=...` |
| 음수 드리프트 (불변식 위반) | 안정 확정 시 | 재tare 요구, `pending_g` 동결, 파이프 호출 금지 | `DRIFT_NEG delta=...` |
| OVERWEIGHT (8000 g 이상) | 매 평가 | 파이프 호출 없이 경고, 외부 LED·표시 ON | `OVERWEIGHT w=...` |
| 파이프 잠금 경합 | READY 진입 시 | `PENDING` 유지 + 1초 후 재시도, pending 보존 | `LOCK_BUSY run_id=...` |
| detect_one 실패 (exit≠0/timeout) | subprocess 리턴 | verdict 스킵, pending 보존, 5초 후 READY 재시도 (최대 3회) | `DETECT_FAIL code=... run_id=...` |
| verdict STALE (exit 3)/NO_RUN (exit 2) | subprocess 리턴 | accounted 미갱신, pending 보존, 다음 안정 시 재실행 | `VERDICT_GATE code=...` |
| verdict flock 경합 (exit 5) | subprocess 리턴 | pending 보존, 1초 후 재시도 | `VERDICT_BUSY` |
| 정전·재부팅 | 부팅 시 | state.json 로드, `pending_g=0` 초기화, `empty_zero/accounted` 유지, 빈통 5초 안정 후 tare 재확인 | `BOOT_RECOVER pending_cleared=...` |
| 빈통 오tare 방지 | tare 직전 | 절대중량 300 g 이상이면 tare 금지, `TARE_REJECT` 기록 | `TARE_REJECT w=...` |

종료코드 규약 (verdict와 공유): 0 정상, 2 NO_RUN, 3 STALE, 4 ARG, 5 LOCK_BUSY. 트리거는 verdict의 종료코드를 그대로 로그에 남기고 자체 종료코드로 변환하지 않는다.

## 8. 캘리브레이션

### 8.1 스케일·오프셋

1. 빈통 상태에서 원시 카운트 50점 평균을 `offset`으로 기록.
2. 1 kg 표준분동 (또는 생수 1 L = 1000 g)을 중앙에 올리고 5초 안정 후 원시 카운트 50점 평균을 기록.
3. `scale = (loaded_count - offset) / 1000.0` (단위: 카운트/g).
4. 500 g·2 kg 분동으로 선형 확인, 오차 10 g 이내일 것.
5. 확정값을 config.json에 기입하고 데몬 재시작 (SIGHUP).

중량 환산식: `w_g = (count - offset) / scale`.

### 8.2 tare 규칙 (검증 반영)

- 자동 tare는 빈통 조건에서만 허용: 절대중량 300 g 미만 + ±10 g 밴드 내 5.0초 (50평가) 연속 안정.
- 투입물이 있는 상태 (300 g 이상)에서는 자동 tare 금지. 수동 tare도 빈통 확인 후 관리자 명령 (`--tare-now`)으로만 수행.
- tare 성공 시 `empty_zero_g = last_stable_g`, `accounted_g = 0`, `pending_g = 0`, `captured_g = last_stable_g`로 초기화하고 state.json 원자적 갱신.

### 8.3 편하중 검증

- 500 g 분동을 중앙·전·후·좌·우 5점에 순서대로 올리고 각 안정값 기록.
- 최대-최소 편차 15 g 초과 시 기구 수평·스토퍼 간극 (1.5 mm) 재조정 후 8.1부터 재수행.

## 9. 테스트

Pi 실기 필수 항목 (시뮬레이션 통과만으로 완료 인정 금지):

1. 빈통 노이즈: 60초 기록, 이동평균 표준편차 5 g 이내, 오트리거 0건.
2. 최소투입: 60 g 분동 투입 → CANDIDATE→PENDING→RUNNING 전이 확인, 로그에 run_id 결속 기록 존재.
3. 임계 하한: 40 g 분동 투입 → IDLE 유지 (T_on 60 g 미만이므로 미발동).
4. 충격 제외: 통蓋를 탁 치고 0.3초 내 복귀 → CANDIDATE에서 IDLE 복귀, 파이프 미실행.
5. 안정 대기: 500 mL 페트병 투입 후 흔들기 → SETTLING 타이머 리셋 확인, 2초 안정 후 1회만 실행.
6. 연속투입: 200 g 투입 안정 전 100 g 추가 → pending_g 합산 (약 300 g) 후 1회 실행, 2회 분할 실행 금지.
7. 실행 중 투입: RUNNING 중 150 g 추가 → LOCK_BUSY 경로로 pending 보존, 다음 사이클에 자동 실행 (최소간격 1초 준수).
8. 빈통 tare: 통 비운 뒤 5초 안정 → empty_zero 갱신, accounted 청산 확인.
9. OVERWEIGHT: 8 kg 더미 적재 → 파이프 미실행 + OVERWEIGHT 로그, 8 kg 미만 제거 후 5초 안정 시 자동 복귀.
10. 정전 복구: RUNNING 중 전원 차단 시뮬레이션 (데몬 kill -9) → 재시작 후 pending=0, accounted 유지, BOOT_RECOVER 로그.

합격 기준: 10항목 전수 통과, trigger.log에 전 항목의 monotonic 타임스탬프와 run_id가 연속 기록될 것.

## 10. 한계

- 30 g 미만 투입 (건전지 1개 약 23 g 등)은 T_off 이하로 검출하지 않는다. 소물 투입의 판정은 카메라 차분·리드스위치와 병행해야 한다.
- 8000 g 이상 적재 시 신규 투입 검출을 중단한다. 수거 후 빈통 tare가 선행되어야 정상 동작한다.
- 병렬합산은 두 셀 규격·설치방향이 동일함을 전제한다. 셀 1개 고장 시 전체 스케일이 1/2로 어긋나므로, 월 1회 500 g 기준분동 점검을 권장한다.
- HX711 10 Hz·5평균 구조상 0.25초 이내 연속 낙하물 (예: 한 줌 단위 다건 투입)은 1건으로 합산된다. 낱개 계수가 필요하면 투입구 게이트와 연동한다.
- Pi 전원단절 시 pending 미확정분은 복구되지 않는다. 과금·정산 용도의 공식 기록은 accounted (verdict 커밋분)만 사용한다.
- 본 스펙은 재활용통 1통 기준이다. 일반통 확장 시 HX711·셀 세트를 통별로 추가하고 `pipe_lock`을 통별 분리 (`/tmp/pipe-recycle.lock`, `/tmp/pipe-general.lock`)한다.
