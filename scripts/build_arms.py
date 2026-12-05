"""양팔 데이터셋 구성. A=11종(general 포함), B=10종+OOD. symlink, seed 42."""
import os, glob, random
random.seed(42)
S1 = "/home/hg/Desktop/2차파인튠_자료/307_sample_1차"
SY = "/home/hg/Desktop/2차파인튠_자료/synth_new_angle_v2"
GH = "/media/hg/Crucial X6/Ubuntu/general_holdout_test"
OLD = "/media/hg/Crucial X6/Ubuntu/recycle11"
OUT = "/home/hg/Desktop/arms2"
NAMES11 = ["paper","carton","cup","can","glass","pet","plastic","vinyl","foam","battery","general"]

def link(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if not os.path.exists(dst): os.symlink(src, dst)

def grab(d, ext, n, pool):
    return random.sample(pool, min(n, len(pool)))

old_tr = sorted(glob.glob(f"{OLD}/images/train/*.jpg"))
old_va = sorted(glob.glob(f"{OLD}/images/val/*.jpg"))
old_tr_sel, old_va_sel = grab(None, None, 800, old_tr), grab(None, None, 200, old_va)
gh_imgs = sorted(glob.glob(f"{GH}/images/*.jpg"))
gh_tr, gh_va = gh_imgs[:200], gh_imgs[200:]
s1 = sorted(glob.glob(f"{S1}/images/*.jpg"))
syn_tr, syn_va = [], []
for c in NAMES11:
    fs = sorted(glob.glob(f"{SY}/images/v2_{c}_*.jpg"))
    for p in fs:
        n = int(p.rsplit("_",1)[1].split(".")[0])
        lim = 200 if c in ("battery", "carton") else 100
        (syn_tr if n < lim else syn_va).append(p)

def put(img, arm, split):
    base = os.path.basename(img)
    link(img, f"{OUT}/{arm}/{split}/images/{arm}_{split}_{base}")
    for cand in [img.replace("/images/","/labels/").rsplit(".",1)[0]+".txt",
                 f"{S1}/labels/{base.rsplit('.',1)[0]}.txt",
                 f"{SY}/labels/{base.rsplit('.',1)[0]}.txt",
                 f"{GH}/labels/{base.rsplit('.',1)[0]}.txt",
                 f"{OLD}/labels/train/{base.rsplit('.',1)[0]}.txt",
                 f"{OLD}/labels/val/{base.rsplit('.',1)[0]}.txt"]:
        if os.path.exists(cand):
            link(cand, f"{OUT}/{arm}/{split}/labels/{arm}_{split}_{base.rsplit('.',1)[0]}.txt")
            return
    open(f"{OUT}/{arm}/{split}/labels/{arm}_{split}_{base.rsplit('.',1)[0]}.txt","w").close()

for img in s1: put(img,"armA","train"); put(img,"armB","train")
for img in syn_tr: put(img,"armA","train"); put(img,"armB","train")
for img in old_tr_sel: put(img,"armA","train"); put(img,"armB","train")
for img in gh_tr: put(img,"armA","train")
for img in syn_va: put(img,"armA","val"); put(img,"armB","val")
for img in old_va_sel: put(img,"armA","val"); put(img,"armB","val")
for img in gh_va: put(img,"armA","val")
os.makedirs(f"{OUT}/ood_general/images", exist_ok=True); os.makedirs(f"{OUT}/ood_general/labels", exist_ok=True)
for img in gh_imgs:
    base = os.path.basename(img)
    link(img, f"{OUT}/ood_general/images/{base}")
    link(img.replace("/images/","/labels/").rsplit(".",1)[0]+".txt", f"{OUT}/ood_general/labels/{base.rsplit('.',1)[0]}.txt")

yaml11 = "path: %s\ntrain: armA/train/images\nval: armA/val/images\nnames:\n" % OUT
yaml10 = "path: %s\ntrain: armB/train/images\nval: armB/val/images\nnames:\n" % OUT
for i,n in enumerate(NAMES11): yaml11 += f"  {i}: {n}\n"
for i,n in enumerate(NAMES11[:10]): yaml10 += f"  {i}: {n}\n"
open(f"{OUT}/armA.yaml","w").write(yaml11); open(f"{OUT}/armB.yaml","w").write(yaml10)
import subprocess
for arm in ["armA","armB"]:
    for sp in ["train","val"]:
        ni = len(glob.glob(f"{OUT}/{arm}/{sp}/images/*"))
        print(f"{arm}/{sp}: {ni} images", flush=True)
print("ood:", len(glob.glob(f"{OUT}/ood_general/images/*")))
