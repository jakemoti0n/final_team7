"""합성 라벨 클래스별 너비 중앙값 검증 (v4 실측스케일). 위반 시 exit 1."""
import glob, os, statistics, sys

EXPECT = {  # cls: (lo, hi) w median 허용범위
    9: (0.06, 0.14),   # battery 실측 0.086
    3: (0.07, 0.16),   # can (소형 원통)
    5: (0.10, 0.22),   # pet 실측 w 0.160
    2: (0.14, 0.26),   # cup 실측 w 0.21
    0: (0.13, 0.30),   # paper
    1: (0.13, 0.32), 4: (0.13, 0.32), 6: (0.13, 0.32),
    7: (0.13, 0.32), 8: (0.13, 0.32), 10: (0.13, 0.32),
}
NAMES = ["paper","carton","cup","can","glass","pet","plastic","vinyl","foam","battery","general"]

def main(d):
    by = {}
    for p in glob.glob(os.path.join(d, "*.txt")):
        for line in open(p):
            s = line.split()
            if s: by.setdefault(int(s[0]), []).append(float(s[3]))
    bad = []
    for cls, ws in sorted(by.items()):
        med = statistics.median(ws)
        lo, hi = EXPECT[cls]
        ok = lo <= med <= hi
        print(f"cls={cls:2d} {NAMES[cls]:8s} n={len(ws):4d} w_med={med:.3f} range=({lo},{hi}) {'OK' if ok else 'FAIL'}")
        if not ok: bad.append(cls)
    if bad:
        print(f"RESULT FAIL classes={bad}")
        return 1
    print("RESULT PASS")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
