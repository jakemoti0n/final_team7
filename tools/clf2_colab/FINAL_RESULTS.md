# 2차 분류기 최종 성능 (2026-11-30 실측 확정)

로컬 재평가(val 전수, train_env torch cu126) = 코랩 best_val_acc 일치.

| 헤드 | 최종 val acc | n | 버전 | 비고 |
|---|---|---|---|---|
| glass_color_9class | 92.96% | 7200 | 기존 승인 유지 | regressed(92.89), 교체 안 함 |
| cup_state | 91.00% | 1000 | 기존 승인 유지 | regressed(90.60) |
| foam_sort | 92.83% | 1800 | 신규 파인튠 | +0.27%p, best_ep 7 |
| vinyl_state | 84.69% | 1600 | 신규 파인튠 | +0.56%p, best_ep 13 |
| paper_state | 81.50% | 1000 | 신규 파인튠 | +0.90%p, best_ep 13 |
| can_state | 80.80% | 1000 | 신규 파인튠 | +1.70%p, best_ep 13 |
| plastic_state | 79.38% | 1600 | 기존 승인 유지 | regressed(78.38) |
| pet_state | 72.47% | 3200 | 기존 승인 유지 | regressed(71.88) |

- 신규 4종 ONNX parity max_abs_diff 1e-5 이하, opset 18, 클래스 순서 기존과 동일.
- 307 holdout: vinyl 92.06 (63장), paper 92.16 (51장), foam 100 (43장), can 87.27 (55장).
- 증거: final_acc.json (로컬 실측), runs_A_corrected/*/holdout_metrics.json + verify_report.json.
