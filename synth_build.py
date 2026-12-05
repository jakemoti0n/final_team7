"""Synth 500: classifier crops -> rembg -> white-bin floor composite + YOLO labels."""
import os, random, csv, sys
import numpy as np, cv2
from PIL import Image
from tqdm import tqdm
from rembg import remove, new_session
SESS = new_session('u2net')

BASE = '/media/hg/Crucial X6/Ubuntu/classifier2'
BG = cv2.imread('/tmp/bg2.jpg'); BH, BW = BG.shape[:2]
OUT = '/tmp/synthset/full'; os.makedirs(OUT + '/images', exist_ok=True); os.makedirs(OUT + '/labels', exist_ok=True)

# (yolo_id, head, dirty_subs, clean_subs, n_dirty, n_clean)
PLAN = [
    (3, 'can_state', ['dirty'], ['clean'], 28, 19),
    (6, 'plastic_state', ['dirty'], ['clean'], 22, 15),
    (2, 'cup_state', ['dirty'], ['clean'], 19, 13),
    (0, 'paper_state', ['dirty'], ['clean'], 14, 9),
    (5, 'pet_state', ['dirty', 'labeled_dirty'], ['clean', 'labeled'], 12, 8),
    (7, 'vinyl_state', ['dirty'], ['clean'], 12, 8),
    (8, 'foam_sort', ['white_dirty'], ['white_clean', 'colored'], 7, 5),
    (4, 'glass_color', ['brown', 'green', 'white', 'other'], ['brown', 'green', 'white', 'other'], 6, 3),
]
SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 5
random.seed(SEED)

def pool(head, subs):
    fs = []
    for s in subs:
        d = os.path.join(BASE, head, 'train', s)
        if os.path.isdir(d):
            fs += [os.path.join(d, f) for f in os.listdir(d) if f.lower().endswith('.jpg')]
    return fs

def cutout(path):
    img = Image.open(path).convert('RGB')
    cut = remove(img, session=SESS).convert('RGBA')
    arr = np.array(cut)
    a = arr[..., 3]
    a = cv2.erode(a, np.ones((3, 3), np.uint8), iterations=1)
    a = cv2.GaussianBlur(a, (5, 5), 0)
    arr[..., 3] = a
    return Image.fromarray(arr)

manifest = []
idx = 0
jobs = []
for yid, head, dsubs, csubs in [(p[0], p[1], p[2], p[3]) for p in PLAN]:
    pass
for yid, head, dsubs, csubs, nd, nc in PLAN:
    for p in random.sample(pool(head, dsubs), min(nd, len(pool(head, dsubs)))):
        jobs.append((yid, p, 'dirty'))
    for p in random.sample(pool(head, csubs), min(nc, len(pool(head, csubs)))):
        jobs.append((yid, p, 'clean'))
random.shuffle(jobs)
print(f'total jobs: {len(jobs)}', flush=True)

ok = skip = 0
for yid, path, tag in tqdm(jobs, desc='synth'):
    try:
        cut = cutout(path)
    except Exception as e:
        skip += 1
        continue
    tw = int(BW * random.uniform(0.12, 0.26))
    s = tw / cut.size[0]
    obj = cut.resize((tw, max(8, int(cut.size[1] * s))), Image.LANCZOS)
    if random.random() < 0.5:
        obj = obj.transpose(Image.FLIP_LEFT_RIGHT)
    obj = obj.rotate(random.uniform(-80, 80), expand=True, resample=Image.BICUBIC)
    ow, oh = obj.size
    if ow >= BW * 0.6 or oh >= BH * 0.38 or ow < 20 or oh < 20:
        skip += 1
        continue
    cx = random.uniform(0.35, 0.68) * BW
    cy = random.uniform(0.48, 0.70) * BH
    ox, oy = int(cx - ow / 2), int(cy - oh / 2)
    if ox < 0 or oy < 0 or ox + ow >= BW or oy + oh >= BH:
        skip += 1
        continue
    canvas = Image.fromarray(cv2.cvtColor(BG, cv2.COLOR_BGR2RGB))
    canvas.paste(obj, (ox, oy), obj)
    nm = f'syn_{idx:04d}.jpg'
    canvas.save(os.path.join(OUT, 'images', nm), quality=92)
    with open(os.path.join(OUT, 'labels', nm[:-4] + '.txt'), 'w') as f:
        f.write(f"{yid} {(ox+ow/2)/BW:.6f} {(oy+oh/2)/BH:.6f} {ow/BW:.6f} {oh/BH:.6f}\n")
    manifest.append((nm, yid, tag, os.path.basename(path)))
    idx += 1
    ok += 1

with open(os.path.join(OUT, 'manifest.csv'), 'w', newline='') as f:
    w = csv.writer(f)
    w.writerow(['file', 'yolo_id', 'tag', 'source'])
    w.writerows(manifest)
print(f'done ok={ok} skip={skip}', flush=True)
