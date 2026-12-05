"""신각도 합성 v4. v3 + 실측스케일(클래스별 너비범위) + y구배(아래 클수록) + 밑면AO 접지.
BG=빈통 실측샷. 그림자 ellipse 없음, 밑면 AO만."""
import os, glob, random, argparse
import cv2
import numpy as np
from rembg import remove, new_session
SESS = new_session("u2net")
BG_PATH = "/home/hg/Documents/Recycle-New/assets_bg/empty_topdown.jpg"
FLOOR = [(0.315,0.0),(0.680,0.0),(0.622,0.69),(0.353,0.68)]
Y11 = ["paper","carton","cup","can","glass","pet","plastic","vinyl","foam","battery","general"]
W2 = {"C": 0.50, "B": 0.35, "A": 0.15, "G": 0.35}
RARE2 = {"battery", "carton"}
CLS_W = {9: (0.07,0.12), 3: (0.08,0.14), 5: (0.12,0.20), 2: (0.16,0.24),
         0: (0.15,0.28)}
DEF_W = (0.15,0.30)

def inside(pt, poly):
    x, y = pt; c = False; n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]; x2, y2 = poly[(i+1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2-x1)*(y-y1)/(y2-y1+1e-9)+x1):
            c = not c
    return c

def src_tag(path):
    b = os.path.basename(path)
    if b.startswith("C_"): return "C"
    if b.startswith("B"): return "B"
    if b.startswith("A"): return "A"
    return "G"

def warp(obj):
    h, w = obj.shape[:2]
    j = 0.08
    p1 = np.float32([[0,0],[w,0],[w,h],[0,h]])
    p2 = (p1 + np.random.uniform(-j, j, (4,2)) * np.array([w,h])).astype(np.float32)
    M = cv2.getPerspectiveTransform(p1, p2)
    return cv2.warpPerspective(obj, M, (w,h), borderValue=(0,0,0,0))

def lab_match(obj_bgra, bg_lab_mean, bg_lab_std, l_k=0.5, ab_k=0.3):
    bgr = obj_bgra[:,:,:3]
    m = obj_bgra[:,:,3] > 127
    if m.sum() < 50:
        return bgr
    lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
    out = lab.copy()
    for i, k in enumerate((l_k, ab_k, ab_k)):
        pix = lab[:,:,i][m]
        pm, ps = pix.mean(), pix.std() + 1e-6
        adapted = (lab[:,:,i]-pm)/ps*bg_lab_std[i] + bg_lab_mean[i]
        out[:,:,i] = lab[:,:,i]*(1-k) + adapted*k
    return cv2.cvtColor(np.clip(out,0,255).astype(np.uint8), cv2.COLOR_LAB2BGR)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=120)
    ap.add_argument("--out", default="/home/hg/Desktop/synth_new_angle_v4")
    ap.add_argument("--seed", type=int, default=23)
    ap.add_argument("--shadow", action="store_true",
                    help="contact shadow on (default off)")
    ap.add_argument("--topup", default="",
                    help="extra per class, e.g. can:120,pet:60")
    ap.add_argument("--only", default="",
                    help="single class only, e.g. glass")
    ap.add_argument("--src307", action="store_true",
                    help="use 307_sample_1차 pool only (skip general_holdout)")
    a = ap.parse_args()
    random.seed(a.seed); np.random.seed(a.seed)
    bg = cv2.imread(BG_PATH)
    BH, BW = bg.shape[:2]
    FP = [(x*BW, y*BH) for x, y in FLOOR]
    fx = [int(0.44*BW), int(0.668*BW)]; fy = [int(0.48*BH), int(0.60*BH)]
    patch = cv2.cvtColor(bg[fy[0]:fy[1], fx[0]:fx[1]], cv2.COLOR_BGR2LAB).astype(np.float32)
    bm = [patch[:,:,i].mean() for i in range(3)]
    bs = [patch[:,:,i].std() for i in range(3)]
    pool = []
    for p in glob.glob("/home/hg/Desktop/2차파인튠_자료/307_sample_1차/labels/*.txt"):
        img = p.replace("/labels/","/images/").replace(".txt",".jpg")
        for line in open(p):
            s = line.split()
            if s: pool.append((img,int(s[0]),float(s[1]),float(s[2]),float(s[3]),float(s[4])))
    for p in (glob.glob("/media/hg/Crucial X6/Ubuntu/general_holdout_test/labels/*.txt")
                if not a.src307 else []):
        img = p.replace("/labels/","/images/").replace(".txt",".jpg")
        for line in open(p):
            s = line.split()
            if s: pool.append((img,int(s[0]),float(s[1]),float(s[2]),float(s[3]),float(s[4])))
    by = {}
    for it in pool: by.setdefault(it[1], []).append(it)
    os.makedirs(a.out+"/images", exist_ok=True); os.makedirs(a.out+"/labels", exist_ok=True)
    made = fail = 0
    _top = {}
    for _kv in (a.topup or '').split(','):
        if ':' in _kv:
            _k, _v = _kv.split(':')
            _top[_k.strip()] = int(_v)
    total = sum((a.per*2 if Y11[c] in RARE2 else a.per) + _top.get(Y11[c], 0) for c in by)
    if a.only:
        _oi = Y11.index(a.only)
        by = {c: s for c, s in by.items() if c == _oi}
        total = sum((a.per*2 if Y11[c] in RARE2 else a.per) + _top.get(Y11[c], 0) for c in by)
    for cls, srcs in sorted(by.items()):
        tgt = (a.per*2 if Y11[cls] in RARE2 else a.per) + _top.get(Y11[cls], 0)
        ws = [W2[src_tag(s[0])] for s in srcs]
        lo, hi = CLS_W.get(cls, DEF_W)
        n = 0; guard = 0
        while n < tgt and guard < tgt*8:
            guard += 1
            img = random.choices(srcs, weights=ws, k=1)[0]
            _, _, cx, cy, w, h = img
            im = cv2.imread(img[0])
            if im is None: fail += 1; continue
            H, W = im.shape[:2]
            x1 = max(0,int((cx-w/2)*W)); y1 = max(0,int((cy-h/2)*H))
            x2 = min(W,int((cx+w/2)*W)); y2 = min(H,int((cy+h/2)*H))
            if x2-x1 < 16 or y2-y1 < 16: fail += 1; continue
            try: cut = np.array(remove(im[y1:y2, x1:x2], session=SESS))
            except Exception: fail += 1; continue
            if cut.shape[0] < 10 or cut.shape[1] < 10: fail += 1; continue
            if cut.shape[2] == 3: fail += 1; continue
            al = cut[:,:,3]
            area = (al > 127).mean()
            edge = np.concatenate([al[0,:],al[-1,:],al[:,0],al[:,-1]]) > 127
            if area < 0.05 or area > 0.98 or edge.mean() > 0.30: fail += 1; continue
            al = cv2.erode(al, np.ones((3,3),np.uint8), iterations=1)
            al = cv2.GaussianBlur(al, (3,3), 0)
            cut[:,:,3] = al
            cut = warp(cut)
            bgr = lab_match(cut, bm, bs)
            cut[:,:,:3] = bgr
            px = py = None
            for _ in range(30):
                X = random.uniform(0.33,0.66)*BW; Y = random.uniform(0.05,0.65)*BH
                if inside((X,Y),FP): px,py = X,Y; break
            if px is None: fail += 1; continue
            t = (py/BH-0.05)/0.60  # 0=위(멂), 1=아래(가까움)
            tw = int(BW*random.uniform(lo,hi)*(0.85+0.30*t))
            s = tw/cut.shape[1]
            obj = cv2.resize(cut,(tw,max(8,int(cut.shape[0]*s))))
            if random.random() < 0.5: obj = cv2.flip(obj,1)
            oh, ow = obj.shape[:2]
            if ow >= BW*0.7 or oh >= BH*0.55: fail += 1; continue
            ox, oy = int(px-ow/2), int(py-oh/2)
            if ox < 0 or oy < 0 or ox+ow >= BW or oy+oh >= BH: fail += 1; continue
            canvas = bg.copy()
            roi = canvas[oy:oy+oh,ox:ox+ow].astype(np.float32)
            if a.shadow:
                sh = np.zeros((oh,ow), np.float32)
                cv2.ellipse(sh,(ow//2,int(oh*0.85)),(int(ow*0.42),max(2,int(oh*0.10))),0,0,360,0.25,-1)
                sh = cv2.GaussianBlur(sh,(15,15),0)
                roi *= (1-sh[:,:,None])
            al2 = (obj[:,:,3:4].astype(np.float32))/255
            canvas[oy:oy+oh,ox:ox+ow] = (obj[:,:,:3]*al2 + roi*(1-al2)).astype(np.uint8)
            # 밑면 AO: 물체 하단 접지선 아래 얇은 그라데이션 감광
            ah = max(2, int(oh*0.10))
            if oy+oh+ah < BH:
                g = np.linspace(0.16, 0.0, ah, dtype=np.float32)[:,None,None]
                strip = canvas[oy+oh:oy+oh+ah,ox:ox+ow].astype(np.float32)
                strip *= (1-g)
                canvas[oy+oh:oy+oh+ah,ox:ox+ow] = strip.astype(np.uint8)
            name = f"v3_{Y11[cls]}_{n:04d}"
            if os.path.exists(f"{a.out}/images/{name}.jpg"): n += 1; continue
            cv2.imwrite(f"{a.out}/images/{name}.jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY,95])
            open(f"{a.out}/labels/{name}.txt","w").write(
                f"{cls} {px/BW:.6f} {py/BH:.6f} {ow/BW:.6f} {oh/BH:.6f}\n")
            n += 1; made += 1
            print(f"made {made}/{total} ({round(100*made/total,1)}%) cls={Y11[cls]} fail={fail}", flush=True)
    print(f"DONE made={made} fail={fail}", flush=True)

if __name__ == "__main__":
    main()
