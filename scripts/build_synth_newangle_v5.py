"""신각도 합성 v5. v4 파이프라인 + 전경=옛비스듬 실사 컷아웃(257→217QC).
부족 클래스(carton/glass)만 307/general 풀에서 보충. BG=빈통 실측샷."""
import os, glob, random, argparse, re
import cv2
import numpy as np
from build_synth_newangle_v4 import (
    SESS, BG_PATH, FLOOR, Y11, W2, RARE2, CLS_W, DEF_W,
    inside, src_tag, warp, lab_match,
)
import importlib.util
_spec = importlib.util.spec_from_file_location(
    "v4mod", "/home/hg/Documents/Recycle-New/scripts/build_synth_newangle_v4.py")

A_DIR = "/tmp/stage_v5/cutouts_ok"

def load_poolA():
    pool = []
    for p in sorted(glob.glob(A_DIR + "/*.png")):
        m = re.search(r"_c(\d+)\.png$", p)
        if m:
            pool.append((p, int(m.group(1))))
    return pool

def load_poolB():
    from build_synth_newangle_v4 import Y11 as _Y
    pool = []
    for p in glob.glob("/home/hg/Desktop/2차파인튠_자료/307_sample_1차/labels/*.txt"):
        img = p.replace("/labels/", "/images/").replace(".txt", ".jpg")
        for line in open(p):
            s = line.split()
            if s and int(s[0]) in (1, 4):
                pool.append((img, int(s[0]), float(s[1]), float(s[2]), float(s[3]), float(s[4])))
    for p in glob.glob("/media/hg/Crucial X6/Ubuntu/general_holdout_test/labels/*.txt"):
        img = p.replace("/labels/", "/images/").replace(".txt", ".jpg")
        for line in open(p):
            s = line.split()
            if s and int(s[0]) in (1, 4):
                pool.append((img, int(s[0]), float(s[1]), float(s[2]), float(s[3]), float(s[4])))
    return pool

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=100)
    ap.add_argument("--out", default="/home/hg/Desktop/synth_new_angle_v5")
    ap.add_argument("--seed", type=int, default=27)
    ap.add_argument("--shadow", action="store_true")
    ap.add_argument("--only", default="",
                    help="single class only, e.g. carton")
    ap.add_argument("--start", type=int, default=0,
                    help="start index for output names")
    ap.add_argument("--src307", action="store_true",
                    help="poolB: 307_sample_1차 only (skip general_holdout)")
    a = ap.parse_args()
    random.seed(a.seed); np.random.seed(a.seed)
    bg = cv2.imread(BG_PATH)
    BH, BW = bg.shape[:2]
    FP = [(x * BW, y * BH) for x, y in FLOOR]
    fx = [int(0.44 * BW), int(0.668 * BW)]; fy = [int(0.48 * BH), int(0.60 * BH)]
    patch = cv2.cvtColor(bg[fy[0]:fy[1], fx[0]:fx[1]], cv2.COLOR_BGR2LAB).astype(np.float32)
    bm = [patch[:, :, i].mean() for i in range(3)]
    bs = [patch[:, :, i].std() for i in range(3)]
    poolA = load_poolA()
    byA = {}
    for p, c in poolA:
        byA.setdefault(c, []).append(p)
    poolB = load_poolB()
    if a.src307:
        poolB = [it for it in poolB if "307_sample_1" in it[0]]
    byB = {}
    for it in poolB:
        byB.setdefault(it[1], []).append(it)
    from rembg import remove
    os.makedirs(a.out + "/images", exist_ok=True)
    os.makedirs(a.out + "/labels", exist_ok=True)
    made = fail = 0
    classes = sorted(set(byA) | set(byB))
    if a.only:
        only_idx = Y11.index(a.only)
        classes = [c for c in classes if c == only_idx]
    total = sum((a.per * 2 if Y11[c] in RARE2 else a.per) for c in classes)
    for cls in classes:
        srcsA = byA.get(cls, [])
        srcsB = byB.get(cls, [])
        tgt = (a.per * 2 if Y11[cls] in RARE2 else a.per)
        useB = len(srcsA) == 0
        srcs = srcsB if useB else srcsA
        if not srcs:
            continue
        ws = [W2[src_tag(s[0])] for s in srcs] if useB else None
        lo, hi = CLS_W.get(cls, DEF_W)
        n = a.start; guard = 0
        end = a.start + tgt
        while n < end and guard < tgt * 10:
            guard += 1
            if useB:
                img = random.choices(srcs, weights=ws, k=1)[0]
                _, _, cx, cy, w, h = img
                im = cv2.imread(img[0])
                if im is None:
                    fail += 1; continue
                H, W = im.shape[:2]
                x1 = max(0, int((cx - w / 2) * W)); y1 = max(0, int((cy - h / 2) * H))
                x2 = min(W, int((cx + w / 2) * W)); y2 = min(H, int((cy + h / 2) * H))
                if x2 - x1 < 16 or y2 - y1 < 16:
                    fail += 1; continue
                try:
                    cut = np.array(remove(im[y1:y2, x1:x2], session=SESS))
                except Exception:
                    fail += 1; continue
                if cut.shape[0] < 10 or cut.shape[1] < 10 or cut.shape[2] == 3:
                    fail += 1; continue
            else:
                cut = cv2.imread(random.choice(srcs), cv2.IMREAD_UNCHANGED)
                if cut is None or cut.shape[2] != 4:
                    fail += 1; continue
            al = cut[:, :, 3]
            area = (al > 127).mean()
            edge = np.concatenate([al[0, :], al[-1, :], al[:, 0], al[:, -1]]) > 127
            if area < 0.05 or area > 0.98 or edge.mean() > 0.30:
                fail += 1; continue
            al = cv2.erode(al, np.ones((3, 3), np.uint8), iterations=1)
            al = cv2.GaussianBlur(al, (3, 3), 0)
            cut[:, :, 3] = al
            cut = warp(cut)
            bgr = lab_match(cut, bm, bs)
            cut[:, :, :3] = bgr
            px = py = None
            for _ in range(30):
                X = random.uniform(0.33, 0.66) * BW; Y = random.uniform(0.05, 0.65) * BH
                if inside((X, Y), FP):
                    px, py = X, Y; break
            if px is None:
                fail += 1; continue
            t = (py / BH - 0.05) / 0.60
            tw = int(BW * random.uniform(lo, hi) * (0.85 + 0.30 * t))
            s = tw / cut.shape[1]
            obj = cv2.resize(cut, (tw, max(8, int(cut.shape[0] * s))))
            if random.random() < 0.5:
                obj = cv2.flip(obj, 1)
            oh, ow = obj.shape[:2]
            if ow >= BW * 0.7 or oh >= BH * 0.55:
                fail += 1; continue
            ox, oy = int(px - ow / 2), int(py - oh / 2)
            if ox < 0 or oy < 0 or ox + ow >= BW or oy + oh >= BH:
                fail += 1; continue
            canvas = bg.copy()
            roi = canvas[oy:oy + oh, ox:ox + ow].astype(np.float32)
            if a.shadow:
                sh = np.zeros((oh, ow), np.float32)
                cv2.ellipse(sh, (ow // 2, int(oh * 0.85)),
                            (int(ow * 0.42), max(2, int(oh * 0.10))), 0, 0, 360, 0.25, -1)
                sh = cv2.GaussianBlur(sh, (15, 15), 0)
                roi *= (1 - sh[:, :, None])
            al2 = (obj[:, :, 3:4].astype(np.float32)) / 255
            canvas[oy:oy + oh, ox:ox + ow] = (obj[:, :, :3] * al2 + roi * (1 - al2)).astype(np.uint8)
            ah = max(2, int(oh * 0.10))
            if oy + oh + ah < BH:
                g = np.linspace(0.16, 0.0, ah, dtype=np.float32)[:, None, None]
                strip = canvas[oy + oh:oy + oh + ah, ox:ox + ow].astype(np.float32)
                strip *= (1 - g)
                canvas[oy + oh:oy + oh + ah, ox:ox + ow] = strip.astype(np.uint8)
            name = f"v5_{Y11[cls]}_{n:04d}"
            if os.path.exists(f"{a.out}/images/{name}.jpg"):
                n += 1; continue
            cv2.imwrite(f"{a.out}/images/{name}.jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 95])
            open(f"{a.out}/labels/{name}.txt", "w").write(
                f"{cls} {px/BW:.6f} {py/BH:.6f} {ow/BW:.6f} {oh/BH:.6f}\n")
            n += 1; made += 1
            print(f"made {made}/{total} ({round(100*made/total,1)}%) cls={Y11[cls]} fail={fail}", flush=True)
    print(f"DONE made={made} fail={fail}", flush=True)

if __name__ == "__main__":
    main()
