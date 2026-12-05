# 수거함 채움 단계 (Raspberry Pi)

분리수거함 Raspberry Pi(`automaton-pi`)가 AI 카메라 사진으로 통이 얼마나 찼는지 판정하는 코드와, 그 경계를 정하는 도구입니다.

| 파일 | 하는 일 |
|---|---|
| `fill_level.py` | 채움 3단계 판정. **Pi의 `~/pipe/7_trigger/fill_level.py`와 같은 파일**입니다(Pi에는 git이 없어 원본을 여기 둡니다). |
| `fill_threshold.py` | 단계별 사진 폴더로 지표별 경계를 고르는 도구 |
| `test_fill_level.py` | `fill_level.py` 시험. 사진 없이 돕니다. |
| `eco_shipper.py` | 분리수거 성공률과 채움 단계를 1분마다 서버로 보냄. **Pi `~/pipe/7_trigger/eco_shipper.py`의 원본**(2026-12-05 채움 단계 판. Pi에는 아직 넣지 않음 → 아래 「Pi에 넣기」) |
| `test_eco_shipper.py` | `eco_shipper.py` 시험. 서버 검사 코드를 쓰므로 `dashboard/.venv/bin/python`으로 돌립니다. |

필요한 것: Python 3, `opencv-python`, `numpy`. `fill_threshold.py --pipe`는 `Pillow`도 씁니다.

## 판정 규칙

지표는 하나, **매끈한 픽셀 비율**(smooth, %)입니다. 그레이스케일 사진에서 Sobel 구배 크기가 8 미만인 픽셀의 비율입니다. 통에 물건이 쌓여 카메라에 가까워질수록 초점이 흐려지고 큰 면이 화면을 채워 값이 커집니다.

| smooth | 단계 | 올라갈 때 신호 | 내려가는 조건 |
|---|---|---|---|
| 38 이하 | `empty` (비어 있음) | | |
| 38 초과, 63 미만 | `filling` (차는 중) | `FILLING` | 37.5 이하면 `empty` |
| 63 이상 | `near_full` (거의 가득) | `NEAR_FULL` | 61 미만이면 `filling` |

- 신호는 단계가 올라가는 순간 한 번만 냅니다.
- 내려갈 때 여유 폭은 빈 쪽 0.5, 가득 쪽 2입니다. 빈 쪽이 작은 까닭은 설치된 통에서 빈 통이 37.0, 병 하나가 38.1–38.9로 차이가 2보다 작기 때문입니다. 2로 두면 비운 뒤에도 `empty`로 내려가지 못합니다.
- 직전 단계는 `outbox/fill_state.json`에 저장합니다.

### 근거 (2026-12-05)

Pi `~/Desktop/photo`의 0·25·50·75·100% 사진 69장(깨진 1장 제외)을 `fill_threshold.py`로 비교했습니다.

| 지표 | 단계 순서대로 커지나 | 정확히 맞음 | 한 단계 이내 |
|---|---|---|---|
| A: 예전 판정 서버 공식 | 아니오(0%가 가장 높음) | 28% | 58% |
| C: 예전 추정기 C | 예 | 58% | 84% |
| **smooth** | **예** | **74%** | **87%** |

smooth는 0%(28–37)와 25%(40–65)를 34장 모두 가르지만, 50%(52–77)와 75%(52–84)는 많이 겹칩니다. 그래서 5단계가 아니라 3단계로 씁니다. 경계를 고른 사진으로 정확도를 쟀으므로 실제는 이보다 낮을 수 있습니다.

## 경계 다시 정하기

1. AI 카메라로 단계마다 10장 이상 찍어 폴더 이름을 채움 비율로 둡니다. 일반 카메라(`gen_`) 사진은 섞지 않는 편이 좋습니다.
   ```
   photo/0/  photo/0.25/  photo/0.5/  photo/0.75/  photo/1/
   ```
2. 이 PC로 가져와 돌립니다.
   ```bash
   scp -r automaton@192.168.21.63:Desktop/photo /tmp/photo
   python3 fill_threshold.py /tmp/photo --only shot_
   ```
   예전 공식 A·C와도 비교하려면 Pi의 `~/pipe` 사본을 `--pipe <폴더>`로 줍니다.
3. 출력의 `0% | 25% 경계`와 `75% | 100% 경계`를 보고 `fill_level.py`의 `EMPTY_MAX`, `FULL_MIN`을 고칩니다. 빈 통과 작은 물건 하나의 차이가 여유 폭 `HYST_EMPTY`보다 커야 합니다.
4. `python3 test_fill_level.py /tmp/photo`로 시험하고 Pi에 넣습니다.

**빈 통 경계의 여유가 매우 작습니다.** 설치된 통에서 빈 통 37.0–37.1, 병 하나 38.1–38.9로 경계 38과 1 미만 차이입니다. 조명이 다르면(저녁, 행사장) 빈 통과 작은 물건 사진을 다시 찍어 확인하세요.

## Pi에서 쓰는 곳

모두 Pi의 `~/pipe/7_trigger/`에 있습니다.

| 파일 | 채움 단계를 쓰는 방식 |
|---|---|
| `verdict_server_client.py` | COMMITTED와 EMPTY_NOVEL 판정의 outbox에 `fill_level`, `fill_smooth`, `fill_signal`을 쓰고 `fill_state.json`을 갱신합니다. 통을 비우는 순간은 EMPTY_NOVEL이라 여기서도 갱신해야 다음 물건에서 `FILLING`이 납니다. HOLD(손·애매한 물체)는 갱신하지 않습니다. |
| `fallback_loop_B.py` | 로그(`FILL_FILLING`, `FILL_NEAR_FULL`)와 `fb-*.json`에 한 장짜리 단계를 남깁니다. 직전 단계를 쓰지 않아 경계 근처에서는 outbox와 다를 수 있습니다. **기준은 outbox 쪽**입니다. |

예전 `fill_pct`(공식 A)는 outbox에서 빠졌습니다. 이 값을 읽던 `report_post.py`는 꺼져 있고, 값이 없으면 건너뜁니다. 집계(`eco_shipper.py`)는 COMMITTED의 `classes`만 세므로 영향이 없습니다.

채움 단계는 `eco_shipper.py`가 1분마다 성공률과 함께 서버로 보냅니다(eco 계약 `schema_version` 3의 `bin_fill`, `fill_state.json`의 단계·지표와 파일 수정 시각). 관제 화면 「분리수거 수거함」 로봇 줄과 하단 화면 장면 ⑤의 칸 3개에 보입니다(PRD v0.3.13). 예전 서버가 3을 거부하면 2로 다시 보내고 10분 뒤 다시 시도합니다.

### Pi에 넣기

```bash
scp fill_level.py automaton@192.168.21.63:pipe/7_trigger/
```

채움 단계를 서버로 보내는 전송기(`eco_shipper.py`)는 따로 넣고 그것만 다시 띄웁니다. 토큰이 든 `eco_config.json`은 건드리지 않습니다.
```bash
ssh automaton@192.168.21.63 'cd ~/pipe/7_trigger && mkdir -p bak_20261205_eco/v1 && cp -p eco_shipper.py bak_20261205_eco/v1/'
scp eco_shipper.py automaton@192.168.21.63:pipe/7_trigger/
ssh automaton@192.168.21.63 'pkill -f "eco_shipper[.]py"; cd ~/pipe/7_trigger && nohup /home/automaton/venv_onnx/bin/python eco_shipper.py --config eco_config.json > /tmp/eco_shipper.log 2>&1 < /dev/null & sleep 5; cat /tmp/eco_shipper.log'
```
로그 줄에 `fill=filling` 같은 단계가 나오면 v3로 보내는 중입니다. `WARN server rejected v3`와 `fill=-`가 나오면 서버가 예전 판이라 v2로 보내는 중이고, 서버를 올리면 10분 안에 저절로 v3로 바뀝니다. 되돌리기: `cp -p bak_20261205_eco/v1/eco_shipper.py .` 뒤 같은 방법으로 다시 띄웁니다.

`verdict_server_client.py`는 판정할 때마다 새로 실행되므로 다시 띄울 필요가 없습니다. `fallback_loop_B.py`가 쓰는 부분(한 장짜리 단계)이 바뀌었다면 `bash ~/pipe/7_trigger/boot_all.sh`로 다시 띄웁니다.

### 되돌리기

2026-12-05에 넣기 전 파일을 Pi에 백업해 두었습니다.

| 백업 | 내용 |
|---|---|
| `~/pipe/7_trigger/bak_20261205_fill/` | 처음(공식 A·C를 쓰던) `verdict_server_client.py`, `fallback_loop_B.py`, `outbox/fill_state.json` |
| `~/pipe/7_trigger/bak_20261205_fill/v1/` | 첫 수정본(EMPTY_NOVEL 미갱신, 여유 폭 2)의 `fill_level.py`, `verdict_server_client.py` |

처음 상태로 되돌리기:
```bash
cd ~/pipe/7_trigger && cp -p bak_20261205_fill/verdict_server_client.py bak_20261205_fill/fallback_loop_B.py . && rm fill_level.py && bash boot_all.sh
```

### 2026-12-05 Pi에서 확인한 것

실제 판정으로 네 가지 전환을 모두 확인했습니다.

| 전환 | 결과 |
|---|---|
| 비어 있음 → 차는 중 | 빈 통 37.1(EMPTY_NOVEL, `empty`) 뒤 병 하나 38.1(COMMITTED, `filling`, `FILLING`) |
| 차는 중 → 거의 가득 | 71.2(`near_full`, `NEAR_FULL`) |
| 거의 가득 → 차는 중 | 57.8(`filling`, 신호 없음) |
| 차는 중 → 비어 있음 | 37.1(`empty`, 신호 없음) |
