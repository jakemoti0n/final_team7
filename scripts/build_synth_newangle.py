"""신각도 합성 본실행. BG=152007, B안(0.20-0.38), 바닥폴리곤 배치, cv2+rembg/u2net.
Usage: python3 scripts/build_synth_newangle.py [--per 120]"""
import os, sys, glob, random, argparse
import cv2
import numpy as np
from PIL import Image
from rembg import remove, new_session
SESS = new_session("u2net")
BG_PATH = "/home/hg/pi_mount2/calib/oneshot/shot_20261123-152007.jpg"
FLOOR = [(0.440,0.480),(0.668,0.492),(0.680,1.0),(0.380,1.0)]
Y11 = ["paper","carton","cup","can","glass","pet","plastic","vinyl","foam","battery","general"]

def inside(pt, poly):
    x, y = pt; c = False; n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i+1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2-x1)*(y-y1)/(y2-y1+1e-9)+x1):
            c = not c
    return c

def pool():
    items = []
    for p in glob.glob("/home/hg/Desktop/307_sample_1차/labels/*.txt"):
        img = p.replace("/labels/", "/images/").replace(".txt", ".jpg")
        for line in open(p):
            s = line.split()
            if s: items.append((img, int(s[0]), float(s[1]), float(s[2]), float(s[3]), float(s[4])))
    for p in glob.glob("/media/hg/Crucial X6/Ubuntu/general_holdout_test/labels/*.txt"):
        img = p.replace("/labels/", "/images/").replace(".txt", ".jpg")
        for line in open(p):
            s = line.split()
            if s: items.append((img, int(s[0]), float(s[1]), float(s[2]), float(s[3]), float(s[4])))
    return items

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=120)
    ap.add_argument("--out", default="/home/hg/Desktop/synth_new_angle")
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()
    random.seed(a.seed)
    bg = cv2.imread(BG_PATH)
    BH, BW = bg.shape[:2]
    FP = [(x*BW, y*BH) for x, y in FLOOR]
    items = pool()
    by = {}
    for it in items: by.setdefault(it[1], []).append(it)
    for k in by: random.shuffle(by[k])
    os.makedirs(a.out+"/images", exist_ok=True); os.makedirs(a.out+"/labels", exist_ok=True)
    made = fail = 0
    total = a.per*len(Y11)
    for cls in range(len(Y11)):
        srcs = by.get(cls, [])
        if not srcs:
            print(f"WARN no source cls={Y11[cls]}", flush=True); continue
        n = 0; si = 0
        while n < a.per:
            img, _, cx, cy, w, h = srcs[si % len(srcs)]; si += 1
            im = cv2.imread(img)
            if im is None: fail += 1; continue
            H, W = im.shape[:2]
            x1 = max(0,int((cx-w/2)*W)); y1 = max(0,int((cy-h/2)*H))
            x2 = min(W,int((cx+w/2)*W)); y2 = min(H,int((cy+h/2)*H))
            if x2-x1 < 16 or y2-y1 < 16: fail += 1; continue
            try:
                cut = remove(im[y1:y2, x1:x2], session=SESS)
            except Exception: fail += 1; continue
            if cut.shape[1] < 10 or cut.shape[0] < 10: fail += 1; continue
            tw = int(BW*random.uniform(0.20,0.38))
            s = tw/cut.shape[1]
            obj = cv2.resize(cut,(tw,max(8,int(cut.shape[0]*s))))
            if random.random() < 0.5: obj = cv2.flip(obj,1)
            oh, ow = obj.shape[:2]
            if ow >= BW*0.7 or oh >= BH*0.55: fail += 1; continue
            px = py = None
            for _ in range(30):
                X = random.uniform(0.38,0.68)*BW; Y = random.uniform(0.52,0.95)*BH
                if inside((X,Y),FP): px,py = X,Y; break
            if px is None: fail += 1; continue
            ox, oy = int(px-ow/2), int(py-oh/2)
            if ox < 0 or oy < 0 or ox+ow >= BW or oy+oh >= BH: fail += 1; continue
            canvas = bg.copy()
            if obj.shape[2] == 4:
                al = obj[:,:,3:4].astype(float)/255
                canvas[oy:oy+oh,ox:ox+ow] = (obj[:,:,:3]*al + canvas[oy:oy+oh,ox:ox+ow]*(1-al)).astype(np.uint8)
            else:
                canvas[oy:oy+oh,ox:ox+ow] = obj[:,:,:3]
            name = f"syn_{Y11[cls]}_{n:04d}"
            cv2.imwrite(f"{a.out}/images/{name}.jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY,95])
            open(f"{a.out}/labels/{name}.txt","w").write(
                f"{cls} {px/BW:.6f} {py/BH:.6f} {ow/BW:.6f} {oh/BH:.6f}\n")
            n += 1; made += 1
            print(f"made {made}/{total} ({round(100*made/total,1)}%) cls={Y11[cls]} fail={fail}", flush=True)
    print(f"DONE made={made} fail={fail}", flush=True)

if __name__ == "__main__":
    main()
