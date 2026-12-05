"""분리수거 성공률을 서버에 한 번 보낸다 (Raspberry Pi 프로그램이 생기기 전 시험용, 표준 라이브러리만).

Pi가 보낼 것과 같은 묶음(POST /api/v1/eco)을 만들어 보내고, 서버가 판정한 결과를 찍는다.
계약: signage/docs/PRD_로봇_하단_디스플레이_v0.3.md 「분리수거 성공률 계약」, 서버 검사: dashboard/server/eco.py

  # 로컬 개발 서버 (config.json의 allow_no_robot_token이면 토큰 없이)
  python3 dashboard/tools/send_eco.py --correct 18 --total 20             # → positive (90 %)
  python3 dashboard/tools/send_eco.py --correct 13 --total 20             # → negative (65 %)
  python3 dashboard/tools/send_eco.py --correct 5 --total 5               # → initial (20건 미만)
  python3 dashboard/tools/send_eco.py --robot LIMBO-02 --correct 9 --total 12   # 다른 로봇의 수거함 (나무는 전체 합계)
  python3 dashboard/tools/send_eco.py --correct 18 --total 20 --fill near_full   # 재활용 통 채움까지 (schema_version 3)
  # 클라우드 (ECO_TOKEN은 서버 .env와 같은 값)
  ECO_TOKEN=... python3 dashboard/tools/send_eco.py --url https://<도메인> --correct 18 --total 20

서버는 마지막으로 받은 뒤 600초가 지나면 초기 나무로 돌아간다. 계속 보이게 하려면 --every 60으로 1분마다 보낸다.

건수는 Pi 카운터를 시작한(window_start) 뒤 평생 누적이다(PRD v0.3.10). 서버는 관제 화면 「수거함 비움」 때의 누적을
빼서 판정한다. 한 번씩 보내면 window_start가 매번 달라져 서버가 「카운터를 새로 시작」으로 보고 보낸 숫자를 그대로 쓴다.
수거함 비움을 시험하려면 같은 --start로 늘어나는 누적을 보낸다:
  python3 dashboard/tools/send_eco.py --start 2026-12-02T09:00:00+09:00 --correct 18 --total 20
  (관제 화면 → 플릿 현황 → 분리수거 수거함 → 「LIMBO-01 수거함 비움」)
  python3 dashboard/tools/send_eco.py --start 2026-12-02T09:00:00+09:00 --correct 40 --total 50   # → 비운 뒤 22/30
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import sys
import time
import urllib.error
import urllib.request


def body(args):
    now = datetime.now(timezone.utc).astimezone()
    return {
        "schema_version": 2,
        "robot_id": args.robot,      # 이 수거함을 싣고 있는 로봇
        "observed_at": now.isoformat(timespec="seconds"),
        "window_start": args.start,   # 카운터를 시작한 시각 (같으면 같은 누적)
        "window_end": now.isoformat(timespec="seconds"),
        "source": args.source,
        "evaluation_method": args.method,
        "verified_correct_count": args.correct,
        "verified_total_count": args.total,
        "quality": args.quality,
    } | ({} if args.fill is None else {
        "schema_version": 3,          # 3 = 2 + 재활용 통 채움 단계 (PRD v0.3.13)
        "bin_fill": None if args.fill == "unknown" else {"level": args.fill, "smooth": args.smooth,
                                                          "measured_at": now.isoformat(timespec="seconds")},
    })


def send(args):
    request = urllib.request.Request(args.url.rstrip("/") + "/api/v1/eco", data=json.dumps(body(args)).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    token = os.environ.get("ECO_TOKEN", "").strip()
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            print(json.loads(response.read())["eco"])
            return True
    except urllib.error.HTTPError as exc:
        print(f"{exc.code}: {exc.read().decode(errors='replace')}", file=sys.stderr)
    except OSError as exc:
        print(f"cannot reach {args.url}: {exc}", file=sys.stderr)
    return False


def main():
    parser = argparse.ArgumentParser(description="Send one recycling result to the dashboard (test sender)")
    parser.add_argument("--url", default="http://127.0.0.1:8000", help="dashboard server (default: local)")
    parser.add_argument("--correct", type=int, required=True, help="items found in the right bin")
    parser.add_argument("--total", type=int, required=True, help="items checked since the bin was emptied")
    parser.add_argument("--robot", default="LIMBO-01", help="robot carrying this bin (robot_id, default LIMBO-01)")
    parser.add_argument("--start", help="when the counter started (window_start, ISO 8601 with a time zone). "
                        "Default: --hours before the first send, kept the same with --every")
    parser.add_argument("--hours", type=float, default=1, help="hours since the counter started, when --start is not given")
    parser.add_argument("--method", default="ai_bin_inspection", help="evaluation_method (default: ai_bin_inspection)")
    parser.add_argument("--quality", default="ok")
    parser.add_argument("--fill", choices=("empty", "filling", "near_full", "unknown"),
                        help="also send the recycling bin fill level (schema_version 3; unknown = null)")
    parser.add_argument("--smooth", type=float, help="fill metric shown on the control screen (0-100)")
    parser.add_argument("--source", default="send_eco.py")
    parser.add_argument("--every", type=float, help="keep sending every N seconds (Ctrl+C to stop)")
    args = parser.parse_args()
    if args.start is None:
        args.start = (datetime.now(timezone.utc).astimezone() - timedelta(hours=args.hours)).isoformat(timespec="seconds")
    if args.every is None:
        sys.exit(0 if send(args) else 1)
    while True:
        send(args)
        time.sleep(args.every)


if __name__ == "__main__":
    main()
