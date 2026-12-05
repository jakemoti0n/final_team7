# 작업기록 (2026-11-20 기준)

## 1. 2차 분류기 (EfficientNet-Lite0, 224)
- 총 139,700장 = train 127,000 + val 12,700. tar 규격: POSIX 무압축, prefix `classifier2/`, 224 RGB 날것 저장.
- 전수검사 139,695장 ok / bad 0. 부족 5슬롯 보충 후 `recycle11_upload/classifier2.tar` 1700M 재생성.
- C_20220902 1,410장 JSON 매칭 완료. crop 오류 can 319장 배치 제외.
- runs2 분석: PET 73.22% 등 8헤드 실측. Paper +15.56%p·Can +10.78%p 과적합 기록.
- 고확신 리뷰 115장 추출. 애매 12·학습불가 9 분류.
- 산출물: `onnx224/model/` 8종 ONNX (가중치당 약 230KB, 2026-11-19).
- 상태: 224가 기본. 유지.

## 2. 384 재크롭 (중단)
- 103,400장 재크롭 (네이티브 94,571 + C-site 폴백 8,829). `classifier2_384.tar` 4.1GB.
- probe val 77.20%. pet ep4 73.94% 후 중단.
- 상태: 효용 없음 판정, 미사용 확정.

## 3. YOLO 파인튜닝 (1차 검출)
- `recycle_bundle` 2,536장 (train 2,286 / val 250, `data.yaml` 포함). `recycle_bundle_train.tar` 1.6GB.
- `synth_bin` v1 780장 + `synth_bin_v2` 원근 v2 780장 (40px/cm, s(y)=0.7+0.3비율, ±35도).
- 통-only mAP 0.80 vs 혼합 신 0.825·구 0.813 (구 -0.077 하락). epoch30 최적 (신 0.815·구 0.820).
- 배포 가중치: `best_ep30.pt` (5,488,203B, 11-16) → `best_f1.pt` (3에이전트 판정 2:1).
- 일반쓰레기 임계값 실험 (val 10,069장): F1 최대 0.25 권장. 교차오분류 0~5건.
- 서버 V100 CUDA13 커널 오류 → `.venv_cuda12` (CUDA12.4) 전환.
- 상태: 파인튜닝 완료, 배포됨.

## 4. 유리 9클래스 (2차)
- 라벨: reuse/brown/green/white/other + 각 multi 4종. quota train 6000·val 800.
- 61,200장 (54,000/7,200) 224 추출, 전부 quota 충족. `glass_color_9class.tar` 1.1GB.
- 5class 백업 `glass_color_5class_backup.tar` 169MB 후 삭제.
- retrain val 92.96% (6693/7200).
- 산출물: `onnx224_retrain/model/` glass_color_9class.pth (13.8MB) + ONNX (230KB).
- 상태: 학습 완료. Pi `verdict.py` 9class 매핑 반영됨.

## 5. CVAT·라벨
- CVAT 재구축 (localhost:8080). Task 62 86박스 → 65 135장 231박스.
- oneshot labels 덮어쓰기 완료. `/home/hg/Desktop/oneshot` 360파일 83.7MB.
- battery 68박스·can 110장 보충. carton 기준 300 내외 균형.
- 상태: 완료.

## 6. IMX500 변환·배포
- 입력 512 (640은 칩 메모리 8.0 vs 8.30MB 초과).
- `best_f1_imx_model/model_imx.onnx` (10.7MB) → `packerOut.zip` (2.3MB) → Pi `pack/network.rpk` 3,201,144B (11-16).
- `orig_model/` 7파일 백업. `fin_model/` 12파일.
- Pi 실행 시 packerOut에서 rpk 재생성됨 (신규 packerOut 반영 확인).
- 상태: 배포 완료, 동작 확인.

## 7. Pi 파이프라인
- `run_pipe.py` → IMX500 검출 → `rpicam-still` → `verdict.py` → `5_verdict/sorted/` + outbox.
- 수정: outbox 조회 경로 불일치 (CONTRACT_ERROR) 해결. outbox 우선·/tmp 폴백.
- 수정: `--out-root pipe/5_verdict` 반영. `--outbox-dir` 도입.
- 실측: paper 0.95 → paper_clean 0.99 COMMITTED. 빈통 EMPTY_NOVEL TRUE_EMPTY 정상.
- `report.enabled=false`, endpoint 비어 있음 (Jetson IP 미확정).
- outbox 4건 적재. `fill_state.json` = half.
- 미결: Jetson IP 확보 후 endpoint 입력·enabled true·report_post.service 시작.

## 8. FILL 보정 (느낌값)
- 빈통 74.9·절반 83.9 실측. HALF 79·FULL 88·해제 77.
- 진짜 통 오면 처음부터 재보정. 통 색 변경 시 차영상·임계값 전면 재측정.
- `counts_per_g: null` (미보정). MEMO에 기록됨.

## 9. 원격 접속
- VNC 활성화. 노트북 TigerVNC + 한글 글꼴 (fonts-nanum·noto-cjk) + 영어 런처.
- Tailscale: Pi 100.126.226.12 고정. 노드 삭제하지 않는 한 유지.
- SSH 고정 호스트: `recycle-pi` (Tailscale) 무암호 확인. `recycle-pi-lan` (192.168.21.73) 예비.
- VNC 주소: 랜 192.168.21.73 / 외부 100.126.226.12.
- 일반캠 미리보기: Pi 바탕화면 "일반캠 보기" (카메라 1 = imx708 확인).
- 카메라 등록: imx500·imx708 둘 다 등록. 스틸 촬영 카메라 미확인.

## 10. 전원 버튼 (미적용)
- 설계 완료, Pi에 미적용. 방식: logind 무력화 + triggerhappy + 30초 지연 종료 (재누름 취소).
- 경고: 5초 이상 길게 누름은 하드컷. 기존 2회 누름 종료는 정상 종료.
- 적용 절차는 세션 기록 참조.

## 11. 헤드리스 운영 (미결)
- P0: weight-trigger.service 신설·전 유닛 enable·재부팅 테스트, 워치독+헬스체크.
- P1: journal 영속화, 사진·로그 롤링, SSH config 별칭 (완료), 카메라 원격확인 절차.
- P2: rsync 배포 정착, Pi→노트북 백업, 예비 SD.

## 12. 문서
- `docs/` 6개 (11-19 기준). model-report, handoff, MEMO 포함.
- 한자 금지 (전부 한글 표기).
- 외장 디스크 (`/media/hg/Crucial X6/Ubuntu`) 현재 미마운트. 구 runs/runs2 best는 Drive 확인 필요.

## 13. YOLO 2차 파인튠 (2026-11-27, Colab)
- 번들: 3650장 3976박스 검수 PASS (Y11 11클래스). v4 1680장 + v5 1300장 + real_old_mix 600장 + topdown 70장.
- 조건: finetun_v1 best 기점, lr0.0003, freeze10, 25ep, 신80:구20.
- confusion matrix 회수됨 (17:14). ft2_best.pt·onnx 미회수.
- 미결: Drive ft2_out에서 ft2_best.pt 회수 → Pi 배포.

## 14. 직접촬영 2차 재료 (2026-11-27)
- 직접촬영 52장 1차 검출 → CVAT Task 76 (76장, 48박스 이관).
- 224크롭 148장 → 8헤드 분류 → 검증 후 확정 73장·제외 10장·보류 24장.
- 위치: 2차파인튠_자료/2차분류기/clf224_head/ (라벨·리포트 포함).

## 15. Pi 상태 (2026-11-27 18:00 기준)
- Tailscale·랜 둘 다 무응답. 마운트 끊김. 전원·망 확인 필요.
