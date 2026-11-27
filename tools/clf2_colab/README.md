1. Colab에서 `classifier2_colab_A.ipynb`를 열고 GPU 런타임을 선택한다.
2. Drive에 `train_colab.py`·`colab_utils.py`, `classifier2/{head}/train|val/{class}`, `307_sample_2차/{head}/{class}`, 기존 8개 pth를 준비한다. glass는 canonical 폴더가 없으면 `glass_color`를 자동 인식한다. 307 glass는 무라벨 holdout만 유지한다.
3. 설치·Drive 마운트 셀을 실행하고 경로 셀의 PROJECT/DATA_ROOT/SUPPLEMENT_ROOT/WEIGHTS_DIR/OUT을 수정한다. 새 OUT을 사용한다.
4. 이후 셀을 모두 실행한다: 무결성 검사 → 8헤드 순차 전체 파인튠 → baseline 엄격 개선 헤드만 opset 18 ONNX 익스포트·검증.
5. OUT의 pth/history/confusion/verify_report/holdout_metrics/completed를 확인한다. `best <= baseline`은 `regressed`로 보존하며 ONNX·배포 JSON·별칭 JSON을 생성하지 않는다. 성공 헤드는 두 JSON이 동일하며 completed의 SHA256에 모두 기록된다. 동일 서명·해시의 regressed도 재학습하지 않는다.

## 로컬 교정 (NumPy만 필요)

```bash
python3 tools/clf2_colab/calibrate.py \
  --logits calibration.csv --threshold-logits selection.csv --audit-logits audit.csv \
  --classes onnx224_retrain/model \
  --preprocessing '실제 배포 crop/RGB/resize/normalize 구현·버전' \
  --model-dir path/to/raw_onnx --out tools/clf2_colab/calibrated
```

`--classes`는 배포 JSON 한 개, JSON 디렉터리 또는 `{"head": ["클래스0", "클래스1"]}` 형식이다. CSV는 UTF-8, `head,true_label,logit_0,...,logit_{C-1}`이다(마지막 index는 클래스 수-1). `true_label`은 클래스 이름 또는 0-based 정수다. 여러 헤드를 한 CSV에 넣을 때 최대 클래스 수까지 컬럼을 만들고 해당 head의 남는 컬럼은 비운다. 라벨이 없는 glass/unsorted는 거부한다.

선택 컬럼 `origin_id,domain`을 권장한다. 원본당 한 행을 사용하며 반복 origin_id와 명시된 split 간 원본 겹침은 거부한다. domain은 base/307 등 출처별 전후 지표에 사용한다. ID가 없으면 독립성은 검증할 수 없다고 보고한다. CSV 간 head 집합은 같아야 한다. 학습·checkpoint 선택에 사용하지 않은 독립 원본으로 fit/selection/audit를 준비한다.

출력은 `temperature.json`, `threshold_sweep.csv`, `calibration_report.json`이다. 헤드별 `T=exp(s)`를 s∈[-10,10] golden-section NLL 최소화로 구한다. T=1을 후보에 포함하며 경계 도달을 보고한다. NLL·multiclass Brier(클래스별 제곱오차 합의 평균)·15개 equal-width confidence ECE와 bin 수량을 기록한다.

threshold는 사용자 지정 **0.00~1.00, 0.01 간격 101개**다. `q>=threshold` 수락, 비어 있지 않은 수락 집합의 단측 95% Clopper–Pearson 상한 ≤5% 중 coverage 최대 → 상한 최소 → threshold 최대 순으로 선택한다. 수락 0개의 risk/상한은 null/CSV 빈 값이다. 통과 후보가 없으면 threshold=null이다. 오류 0개여도 독립 수락 원본 최소 59개가 필요하며, 이는 클래스별 보증이 아니다.

`--threshold-logits`를 생략하면 fit 입력으로 탐색용 sweep을 수행하고 재사용 사실을 표시한다. `--audit-logits`는 고정 T/threshold를 한 번 평가한다. 선택 집합의 상한은 최종 보증이 아니며 8헤드 동시 보증에는 다중 비교 보정이 필요하다. `deployment_approved`는 항상 false: 이 도구는 교정 산출물을 만들며 배포 승인이나 파이프라인 적용을 수행하지 않는다. 현재 verdict는 JSON의 T/헤드별 threshold를 읽지 않는다. ONNX 온도 반영·parity와 실제 운영 gate 연결은 후속 작업이다.

## 검증 재실행

```bash
python3 -m unittest discover -s tools/clf2_colab -p 'test_*.py'
python3 tools/clf2_colab/verify_local.py
```

`verify_local.py`는 원본 SHA256, 8개 배포 클래스 계약, 노트북 코드 구문, torch 없는 경로 함수 import를 검사하고 합성 logits CLI 데모 및 T/argmax/출력을 검증한다. 데모·검증 산출물은 이 디렉터리 아래에만 저장한다.
