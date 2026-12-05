"""307 1차/2차 샘플 빌드. bench winner: zip-direct + cv2.
Usage: python3 scripts/build_307_1차2차.py [--n 200] [--out1 DIR] [--out2 DIR]
Resumable: manifest cache + skip-if-exists. Progress: 완료/전체 %.
"""
import os, sys, json, glob, zipfile, random, argparse
from collections import defaultdict
import cv2
import numpy as np

BASE = "/media/hg/Crucial X6/Ubuntu/307.생활폐기물 데이터 활용ㆍ환류/01-1.정식개방데이터/Training"
TL_DIR = os.path.join(BASE, "02.라벨링데이터")
TS_DIR = os.path.join(BASE, "01.원천데이터")
CACHE = "/tmp/build307_manifest.json"

MAP29 = {
 "c_1":"paper","c_1_01":"paper","c_2_01":"carton","c_2_02":"cup","c_2_02_01":"cup",
 "c_3":"can","c_3_01":"can",
 "c_4_01_01":"glass","c_4_01_02":"glass","c_4_02_01_01":"glass","c_4_02_01_02":"glass",
 "c_4_02_02_01":"glass","c_4_02_02_02":"glass","c_4_02_03_01":"glass","c_4_02_03_02":"glass",
 "c_4_03":"glass","c_4_03_01":"glass",
 "c_5_01":"pet","c_5_01_01":"pet","c_5_02":"pet","c_5_02_01":"pet",
 "c_6":"plastic","c_6_01":"plastic","c_7":"vinyl","c_7_01":"vinyl",
 "c_8_01":"foam","c_8_01_01":"foam","c_8_02":"foam","c_9":"battery",
}
Y11 = ["paper","carton","cup","can","glass","pet","plastic","vinyl","foam","battery","general"]
YID = {n:i for i,n in enumerate(Y11)}

def head_sub(c29):
    if c29 in ("c_1",): return ("paper_state","clean")
    if c29 in ("c_1_01",): return ("paper_state","dirty")
    if c29 in ("c_3",): return ("can_state","clean")
    if c29 in ("c_3_01",): return ("can_state","dirty")
    if c29 in ("c_2_02",): return ("cup_state","clean")
    if c29 in ("c_2_02_01",): return ("cup_state","dirty")
    if c29 in ("c_6",): return ("plastic_state","clean")
    if c29 in ("c_6_01",): return ("plastic_state","dirty")
    if c29 in ("c_7",): return ("vinyl_state","clean")
    if c29 in ("c_7_01",): return ("vinyl_state","dirty")
    if c29 == "c_5_01": return ("pet_state","clean")
    if c29 == "c_5_01_01": return ("pet_state","dirty")
    if c29 == "c_5_02": return ("pet_state","labeled")
    if c29 == "c_5_02_01": return ("pet_state","labeled_dirty")
    if c29 == "c_8_01": return ("foam_sort","white_clean")
    if c29 == "c_8_01_01": return ("foam_sort","white_dirty")
    if c29 == "c_8_02": return ("foam_sort","colored")
    if c29.startswith("c_4"): return ("glass_color","unsorted")
    return (None,None)

def tl_zips():
    return sorted(glob.glob(os.path.join(TL_DIR, "TL_*.zip")))

def ts_index():
    idx = {}
    for p in glob.glob(os.path.join(TS_DIR, "TS_*.zip")):
        if p.endswith(".irx991") or ".irx" in p: continue
        with zipfile.ZipFile(p) as f:
            for n in f.namelist():
                if n.lower().endswith(".jpg"):
                    b = os.path.splitext(os.path.basename(n))[0]
                    idx.setdefault(b, []).append((p, n))
    return idx

def build_manifest(n, seed=42):
    random.seed(seed)
    if os.path.exists(CACHE):
        m = json.load(open(CACHE))
        print(f"cache hit: {len(m['items'])} items", flush=True)
    else:
        m = {"items": {}}
    want = [c for c in Y11 if c != "general"]
    cap = max(1, int(n * 0.6))
    perzip = defaultdict(int)
    have = defaultdict(set)
    for k, v in m["items"].items():
        for c in v["y11"]: have[c].add(k)
    need = {c: max(0, n - len(have[c])) for c in want}
    if all(v == 0 for v in need.values()):
        return m
    for tz in tl_zips():
        if all(v == 0 for v in need.values()): break
        with zipfile.ZipFile(tz) as f:
            names = [x for x in f.namelist() if x.endswith(".json")]
            random.shuffle(names)
            done = 0
            for jn in names:
                if all(v == 0 for v in need.values()): break
                base = os.path.splitext(os.path.basename(jn))[0]
                if base in m["items"]:
                    for c in m["items"][base]["y11"]:
                        if need.get(c, 0) > 0:
                            need[c] -= 1 if base not in have[c] else 0
                            have[c].add(base)
                    continue
                try: d = json.loads(f.read(jn))
                except Exception: continue
                boxes = []
                ys = set()
                for o in d.get("objects", []):
                    cn = o.get("class_name")
                    if cn not in MAP29: continue
                    y = MAP29[cn]
                    a = o.get("annotation", {}).get("coord", {})
                    boxes.append({"c29": cn, "y": y, "x": a.get("x",0), "yy": a.get("y",0),
                                  "w": a.get("width",0), "h": a.get("height",0),
                                  "iw": d.get("width") or o.get("width"), "ih": d.get("height") or o.get("height")})
                    ys.add(y)
                if not ys: continue
                claimed = False
                for c in list(ys):
                    if need.get(c, 0) > 0 and perzip[(c, tz)] < cap:
                        have[c].add(base); need[c] -= 1; claimed = True
                        perzip[(c, tz)] += 1
                if claimed:
                    m["items"][base] = {"tl": tz, "json": jn, "y11": sorted(ys), "boxes": boxes}
                done += 1
                if done % 2000 == 0:
                    print(f"  scan {os.path.basename(tz)} {done}/{len(names)} need={dict(need)}", flush=True)
        json.dump(m, open(CACHE, "w"))
        print(f"zip done {os.path.basename(tz)} need={dict(need)} total={len(m['items'])}", flush=True)
    json.dump(m, open(CACHE, "w"))
    return m

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=5)
    ap.add_argument("--out1", default="/home/hg/Desktop/307_sample_1차")
    ap.add_argument("--out2", default="/home/hg/Desktop/307_sample_2차")
    a = ap.parse_args()
    m = build_manifest(a.n)
    print(f"manifest items={len(m['items'])}", flush=True)
    tsidx = ts_index()
    os.makedirs(a.out1 + "/images", exist_ok=True); os.makedirs(a.out1 + "/labels", exist_ok=True)
    ok = skip = fail = 0
    items = list(m["items"].items())
    for i, (base, v) in enumerate(items):
        print(f"extract {i+1}/{len(items)} ({round(100*(i+1)/len(items),1)}%) ok={ok} skip={skip} fail={fail}", flush=True)
        dst_j = f"{a.out1}/images/{base}.jpg"
        dst_t = f"{a.out1}/labels/{base}.txt"
        if os.path.exists(dst_j) and os.path.exists(dst_t):
            skip += 1
        else:
            cands = tsidx.get(base, [])
            if not cands:
                fail += 1; continue
            zp, zn = cands[0]
            try:
                with zipfile.ZipFile(zp) as f:
                    raw = f.read(zn)
                arr = np.frombuffer(raw, np.uint8)
                im = cv2.imdecode(arr, cv2.IMREAD_COLOR)
                if im is None: fail += 1; continue
                H, W = im.shape[:2]
                cv2.imwrite(dst_j, im, [cv2.IMWRITE_JPEG_QUALITY, 95])
                lines = []
                for b in v["boxes"]:
                    cx = (b["x"] + b["w"]/2) / W; cy = (b["yy"] + b["h"]/2) / H
                    w = b["w"]/W; h = b["h"]/H
                    cx = min(max(cx,0),1); cy = min(max(cy,0),1)
                    w = min(max(w,0),1); h = min(max(h,0),1)
                    lines.append(f"{YID[b['y']]} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}")
                open(dst_t, "w").write("\n".join(lines))
                # 2차 crops
                for bi, b in enumerate(v["boxes"]):
                    hs = head_sub(b["c29"])
                    if hs[0] is None: continue
                    d = f"{a.out2}/{hs[0]}/{hs[1]}"
                    os.makedirs(d, exist_ok=True)
                    cp = f"{d}/{base}_{bi}.jpg"
                    if os.path.exists(cp): continue
                    x1 = max(0, int(b["x"])); y1 = max(0, int(b["yy"]))
                    x2 = min(W, int(b["x"]+b["w"])); y2 = min(H, int(b["yy"]+b["h"]))
                    if x2-x1 < 8 or y2-y1 < 8: continue
                    cv2.imwrite(cp, im[y1:y2, x1:x2], [cv2.IMWRITE_JPEG_QUALITY, 90])
                ok += 1
            except Exception as e:
                print("FAIL", base, e, flush=True); fail += 1
    print(f"DONE ok={ok} skip={skip} fail={fail}", flush=True)

if __name__ == "__main__":
    main()
