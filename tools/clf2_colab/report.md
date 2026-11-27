# A안 확정·교정 구현 보고

**상태: 구현 및 요청된 로컬 검증 완료. A안을 채택한다. 실데이터 학습·배포 승인은 별도다.**

## 산출물

모든 신규·수정·검증 출력은 `/home/hg/Documents/Recycle-New/tools/clf2_colab/` 안에 있다.

| 파일 | 내용 |
|---|---|
| `train_colab.py` | 원본 A 학습 코드를 기반으로 glass 별칭·JSON 별칭·no-regress·완료 재사용 교정 |
| `classifier2_colab_A.ipynb` | A 노트북 기반, helper 업로드·별칭 안내·regressed 분리 집계 |
| `README.md` | Colab 실행, CSV/JSON 형식, 교정 CLI·정의·재검증 방법 |
| `colab_utils.py` | torch/NumPy 없는 경로 해결·배포 아티팩트·완료 정책 |
| `calibrate.py` | NumPy와 stdlib만 사용하는 온도 fit·threshold 선택·선택적 독립 audit |
| `test_clf2.py` | 경로·무라벨 glass 격리·no-regress·JSON 해시·수학 경계 테스트 |
| `verify_local.py` | 원본 해시·기준 클래스·노트북·결정적 합성 CLI 데모 재현 |
| `source_sha256.json` | A 원본 4개·verdict 보고서·스펙·exporter·파이프라인 2개·기준 JSON 8개의 SHA256 |
| `verification_results.json` | 기계 판독 가능한 로컬 검증 결과·8개 T |
| `demo/` | classes.json, fit/selection/audit.csv, temperature.json, threshold_sweep.csv, calibration_report.json |
| `__pycache__/` | 실제 py_compile·단위테스트에서 생성된 bytecode |

`/tmp/opencode/clf2/`와 기준 모델·스펙·파이프라인은 수정하지 않았다. 서브에이전트·커밋 없이 직접 구현·자체 검토했다.

## 학습 코드 교정

1. base와 supplement 각각에서 `glass_color_9class` 디렉터리를 우선한다. 없으면 같은 root의 `glass_color`를 사용한다. canonical 디렉터리가 있으면 내용 오류를 별칭으로 숨기지 않는다. 폴더명 변경·링크 생성·사전 스테이징 없이 현재 하위 구조를 해석한다.
2. 307 glass는 계속 라벨 `-1`의 추론 holdout이다. 학습 mixed pool은 비어 있고, glass base는 비복원 1회 순회 정책을 유지한다. SHA256 중복 제거·기존 val 보존·비glass 약 7.5% 혼합·학습 설정은 A를 따른다.
3. 성공 export 시 `efficientnet_lite0_{head}.json`과 `{head}.json`을 같은 직렬화 내용으로 저장한다. `completed.json.artifacts`에 두 파일의 동일한 SHA256을 기록한다.
4. 시작 pth를 같은 val에서 실제 평가한 baseline보다 best가 엄격히 높을 때만 exporter를 호출한다. **동률 또는 하락이면 `completed.json.status="regressed"`, `verify_report.ok=false`, `exported=false`**다. 새 raw best pth·history·confusion·holdout·config는 보존하고 ONNX·두 배포 JSON은 남기지 않는다. 이전 미완료 결과의 ONNX/JSON도 재학습 시작 시 정리하여 stale 배포 파일의 혼동을 막는다.
5. 완료 재사용은 상태별 필수 파일·서명·해시를 검증한다. 서명에는 helper 구현 해시도 포함한다. regressed 재사용은 regressed로 집계하며 ONNX 성공으로 표시하지 않는다. 집계는 completed/skipped/regressed/failed를 구분한다. 노트북도 regressed를 8/8 ONNX 성공으로 표시하지 않는다.

## 교정 구현 및 명세 해석

→ 각 head의 가중치 없는 NLL을 최소화한다. `T=exp(s)`, golden-section, `s∈[-10,10]`, 구간 폭 `1e-8`, 최대 160회다. T=1과 양끝도 후보로 비교하여 fit NLL이 T=1보다 나빠지지 않게 했다. 탐색 경계 도달 여부를 기록한다. 모델 weight·prior를 바꾸지 않는다.

→ T=1/fit T 각각 NLL, multiclass Brier, **15 equal-width confidence bin**의 ECE·표본 수·정확도·평균 confidence를 기록한다. 클래스 수·원본 ID 수·domain별 전후 지표도 기록한다. 첫 14 bin은 `[lo,hi)`, 마지막 bin은 1.0을 포함한다.

→ threshold는 사용자 명시 범위인 **0.00~1.00, 0.01 간격 101개**를 구현했다. verdict §6.4의 추가 관측 confidence 경계값은 이번의 명시적 101점 요구에 따라 추가하지 않았다. 수락은 `q>=threshold`. coverage, selective accuracy/risk, wrong-accept rate, HOLD율, 클래스별 수락률·수락 정답 recall·HOLD율을 CSV에 기록한다.

→ 단측 95% Clopper–Pearson 상한은 Binomial CDF를 log-space에서 계산하고 이분법으로 역산한다(SciPy 불필요). 오류 0개는 `1-0.05**(1/N)`, 전부 오류면 1.0, 수락 0개는 상한·selective risk/accuracy가 null이다. 비어 있지 않은 수락 집합에서 상한≤0.05인 후보 중 coverage 최대 → 상한 최소 → threshold 최대 순으로 선택한다. 후보가 없으면 threshold=null이다.

→ `--logits`는 fit, `--threshold-logits`는 selection, `--audit-logits`는 고정 T/threshold의 final audit다. 후자 두 개는 선택 사항이다. selection 생략 시 fit 재사용 사실과 탐색용 경고를 기록한다. 원본 ID가 제공되면 head 내 반복 및 명시 split 간 겹침을 거부한다. ID가 없으면 독립성 미검증으로 표시한다. 무라벨·범위 밖 라벨·nonfinite logits·잘못된 logit 수는 거부한다.

→ 입력·클래스 JSON fingerprint, 클래스 순서, 전처리 설명, 선택적으로 raw ONNX SHA256을 기록한다. 모델 디렉터리 생략 시 모델 해시는 null이다. 작은 클래스·경계 fit을 경고로 기록한다. 최종 audit는 선택값을 고정하며 자동 재조정하지 않는다. `deployment_approved=false`를 명시한다.

## 실제 실행한 검증

### 명령

```bash
python3 -m py_compile tools/clf2_colab/train_colab.py tools/clf2_colab/colab_utils.py tools/clf2_colab/calibrate.py tools/clf2_colab/test_clf2.py tools/clf2_colab/verify_local.py
python3 -m unittest discover -s tools/clf2_colab -p 'test_*.py'
python3 tools/clf2_colab/verify_local.py
```

### 결과

| 검증 | 결과 |
|---|---|
| py_compile | **5/5 PASS**, exit 0 |
| 단위·회귀 테스트 | **9/9 PASS**, exit 0 |
| 클래스 JSON 스크립트 대조 | **8/8**, 총 **26개 클래스 항목**의 목록·순서·class_to_idx 일치 |
| 노트북 | nbformat 4, cell ID 중복 없음, 코드 셀 **5/5** 구조 확인: Python 4개 compile, pip magic 1개 명령 확인 |
| torch 없는 helper/교정 import | PASS, verifier의 torch import 차단기 적용, torch 미로딩 |
| glass 별칭 fake 디렉터리 | base/supplement 별칭 해결·canonical 우선·누락 오류 PASS |
| 실제 prepare_data 함수의 fake glass 입력 | train 2, val 2, mixed 0, unlabeled holdout 1 PASS (이미지 디코딩/torch 없이 실행) |
| no-regress | 0.79/0.80과 baseline 0.80의 하락/동률 모두 export 미호출·raw pth 보존·stale ONNX/JSON 제거·regressed 기록 PASS |
| 개선 아티팩트 | 0.81>0.80에서 exporter 호출·JSON 별칭 byte 동일·완료 해시 동일 PASS (exporter는 파일 fixture 사용; 실제 ONNX 실행 아님) |
| 수학 경계 | 0/58은 gate 불통과, 0/59는 통과, 1/2 exact 상한 `sqrt(0.95)`, 2/2 상한 1 PASS |
| T 최적화 검산 | margin 4·정답률 80%에서 `T≈4/log(4)` 일치 PASS |
| 임계값 경계 | q=0.50에서 threshold=0.50 수락·0.51 기각·수락 0의 risk null PASS |
| 입력 오류 | unsorted 라벨·NaN·초과 logits·중복 원본 ID 거부 PASS |
| 합성 CLI | 8헤드×각 split 600개, **fit/selection/audit 각 4,800행**, 출력 3개 생성, sweep **808행** PASS |
| T·argmax·NLL | 8/8 finite T>0·argmax 동일·fit NLL 비증가·ECE bin 수 합=600 PASS |
| 읽기 전용 소스 | 17개 SHA256 기록·실행 전후 일치; 재실행 시 저장 manifest와 대조 |

처음 6개 선행 테스트는 구현 파일 부재로 실패했고, 구현 후 통과했다. 추가 검증 3개를 포함한 최종 suite는 9개다. 원본 A와 교정 학습 코드의 별도 diff 자체 검토에서 요청된 경로·artifact·gate 변경 지점을 확인했다.

### 합성 데모 T (seed 20261127)

난수 latent logits에 클래스별 bias `[-0.4,0.4]`를 더하고, latent softmax로 정답을 샘플링한 뒤 logits를 3배 하여 과신을 만들었다. 세 split은 별도 원본 ID를 사용한다. **아래 값은 합성 검증값이며 실제 배포 교정값이 아니다.**

| head | T | fit NLL 전→후 | 선택 threshold |
|---|---:|---:|---:|
| glass_color_9class | 3.1103322135 | 2.250670→1.404881 | 없음 |
| pet_state | 2.8018786992 | 1.157300→0.779400 | 0.93 |
| plastic_state | 2.8491174310 | 0.572881→0.388775 | 0.95 |
| vinyl_state | 2.7503945984 | 0.549419→0.376015 | 0.96 |
| paper_state | 3.0610365138 | 0.609790→0.387697 | 0.94 |
| cup_state | 3.0995566840 | 0.632908→0.406166 | 0.93 |
| foam_sort | 3.0083858816 | 0.982871→0.637531 | 없음 |
| can_state | 2.7101384711 | 0.517749→0.358873 | 없음 |

독립 합성 final-audit의 지표·고정 임계값 결과는 `demo/calibration_report.json`의 `heads.*.final_audit`에 보존했다. 선택 집합의 threshold는 운영 승인값이 아니다.

## 잔여위험·후속 범위

→ 실제 pth 로드·Colab GPU 학습·ONNX export/parity·Pi 지연/E2E는 미실행이다. 이번 로컬 검증으로 실제 학습 성능·실기 호환성을 주장하지 않는다.

→ A의 exact SHA256 중복 제거는 재인코딩·crop·증강 파생본의 동일 원본을 증명하지 않는다. 원본 ID 기반 사전 감사와 독립 라벨 fit/selection/audit가 필요하다. plain state_dict의 의미적 클래스 순서·기존 jitter 진폭도 기존 미검증 위험이다.

→ 합성 logits는 도구 동작만 검증한다. 실제 head별 T/threshold는 실배포 전처리의 라벨 logits로 다시 추정해야 한다. 무라벨 glass는 온도 fit 대상이 아니다. 작은 표본·희귀 클래스·경계 fit은 추가 라벨이 필요하며, 95% bound는 독립 원본·헤드별 기준이다. selection 탐색과 8헤드 동시 보증은 별도 최종 audit/다중 비교 검토가 필요하다.

→ `calibrate.py`는 ONNX를 수정하거나 verdict를 연결하지 않는다. 현재 verdict는 JSON의 T/헤드별 threshold를 읽지 않으므로 JSON 생성만으로 운영에 반영되지 않는다. calibrated ONNX의 z/T 반영·새 parity·운영 gate 연결·성능 감사·Pi 검증은 후속 구현/배포 범위다. raw pth·기존 승인 모델은 보존한다.
