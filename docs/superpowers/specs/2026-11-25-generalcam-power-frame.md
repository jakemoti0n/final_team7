# 일반캠 저전력 틀 (초안, 2026-11-25)

> Pi 미접속이라 적용은 접속 후. 명령·수치는 확정.

## 현재
- 일반캠: `--camera 1`, 최저해상도 적용済み (general_fill 1536x864)
- 프리뷰: `/home/automaton/Desktop/일반캠.sh` → `rpicam-hello --camera 1 -t 0`

## 변경 (확정안)
1. 프리뷰 프레임 제한:
   `rpicam-hello --camera 1 -t 0 --framerate 5`
   (미지원 시 `--framerate 5:5` 또는 `--mode <저해상도모드>` 병기, 현장 `--help` 확인)
2. 정지촬영(general_fill.py rpicam-still 호출부):
   `--immediate --framerate 5 --width 1536 --height 864 --denoise off` 추가
   (denoise off는 주간 한정, 야간이면 제외)
3. 검증: 적용 후 `vcgencmd get_throttled` + 발열(`vcgencmd measure_temp`) 전후 비교 1회

## 주의
- 프레임 5fps는 프리뷰 끊김 감수, 판정용 still 품질 무영향(단발 캡처)
- 야간 조도 낮으면 노출부족 → framerate 5 유지 + analog gain 상한만 완화
