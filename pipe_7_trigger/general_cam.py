#!/usr/bin/env python3
"""일반통 카메라 1장 촬영. Pi용. stdlib만.

사용: python3 general_cam.py /tmp/gen_still.jpg [가로] [세로]
rpicam-still 우선, 없으면 실패(exit 6, run_pipe와 같은 코드).
"""
import subprocess
import sys
from pathlib import Path


def main() -> int:
    default_dir = Path.home() / "Desktop" / "normal"
    default_dir.mkdir(parents=True, exist_ok=True)
    from datetime import datetime
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = sys.argv[1] if len(sys.argv) > 1 else str(
        default_dir / f"gen_{stamp}.jpg")
    w = sys.argv[2] if len(sys.argv) > 2 else "2028"
    h = sys.argv[3] if len(sys.argv) > 3 else "1520"
    try:
        subprocess.run(
            ["rpicam-still", "-n", "-t", "2000", "--camera", "1",
             "--width", w, "--height", h, "-o", out],
            timeout=30, check=True)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"NO_STILL: {e}", flush=True)
        return 6
    if not Path(out).exists() or Path(out).stat().st_size == 0:
        print("NO_STILL: empty file", flush=True)
        return 6
    print(out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
