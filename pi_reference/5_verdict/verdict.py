# verdict.py — 최종 판정 + 종류별 저장 (Pi용, venv_onnx)
from pathlib import Path
import fcntl
import json
import sys
import time

LOCK = open('/tmp/detect_one.lock', 'a')
try:
    fcntl.flock(LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
except BlockingIOError:
    print('BUSY')
    sys.exit(5)

try:
    with open('/tmp/run.json') as f:
        run = json.load(f)
except FileNotFoundError:
    print('NO_RUN')
    sys.exit(2)

if time.time() - run['t_capture'] > 300:
    print('STALE')
    sys.exit(3)

run_id = run['run_id']
BOXES = Path(f'/tmp/boxes.{run_id}.json')
try:
    with BOXES.open() as f:
        raw_boxes = json.load(f)
except FileNotFoundError:
    print('NO_BOXES')
    sys.exit(4)

from PIL import Image
import numpy as np, onnxruntime as ort

PIPE = Path(__file__).resolve().parent.parent  # ~/pipe 기준
STILL = Path(f'/tmp/still.{run_id}.jpg')        # detect의 동일 실행 산출물
OUT = PIPE / '5_verdict' / 'sorted'            # 결과 저장 (상대)
M = Path('/home/automaton/onnx')               # 모델 폴더 (고정)
CONF_MIN = 0.50                                # 칩 확신 하한

# 클래스 → 2차 헤드 (없으면 1차 판정 그대로)
HEAD = {'cup': 'cup_state', 'plastic': 'plastic_state', 'glass': 'glass_color_9class',
        'can': 'can_state', 'pet': 'pet_state', 'paper': 'paper_state',
        'vinyl': 'vinyl_state', 'foam': 'foam_sort'}
# 1차만 처리하는 범주 (2차 헤드 없음)
DIRECT = {'carton', 'battery', 'general'}
_SESS = {}


def classify(head, crop):
    # 크롭 1장을 해당 헤드 ONNX로 판정, (라벨, 확률리스트) 반환
    meta = json.load(open(M / f'efficientnet_lite0_{head}.json'))
    a = np.asarray(crop.resize((224, 224), Image.BICUBIC)).astype(np.float32) / 255.0
    a = (a - np.array(meta['mean'], np.float32)) / np.array(meta['std'], np.float32)
    if head not in _SESS:
        _SESS[head] = ort.InferenceSession(str(M / f'efficientnet_lite0_{head}.onnx'),
                                           providers=['CPUExecutionProvider'])
    session = _SESS[head]
    input_name = session.get_inputs()[0].name
    out = session.run(None, {input_name: np.transpose(a, (2, 0, 1))[None, :]})[0][0]
    probs = np.exp(out - np.max(out))
    probs /= probs.sum()
    return meta['classes'][int(out.argmax())], [round(float(v), 2) for v in probs]


# 0) 촬영은 detect 소유. run.json이 지정한 스틸과 박스만 사용
# boxes: detect 단계 산출 [(cls, conf, cx, cy, w, h)] 0~1 좌표
# boxes.<run_id>.json = [{"cls":..,"conf":..,"x1":..,"y1":..,"x2":..,"y2":..}] (0~1 xyxy)
boxes = []
for b in raw_boxes:
    cx = (b['x1'] + b['x2']) / 2
    cy = (b['y1'] + b['y2']) / 2
    boxes.append((b['cls'], b['conf'], cx, cy, b['x2'] - b['x1'], b['y2'] - b['y1']))
try:
    im = Image.open(STILL).convert('RGB')
except FileNotFoundError:
    print('NO_STILL')
    sys.exit(6)
W, H = im.size
# 전후차분 신규분리: 빈통 배경과 비교해 변한 영역과 겹치는 박스만 유지
BG = PIPE / 'bg.jpg'  # 빈통 기준샷 (없으면 전수 판정)
new_mask = None
if BG.exists():
    bg = Image.open(BG).convert('L').resize((256, 256))
    cur = im.convert('L').resize((256, 256))
    diff = np.abs(np.asarray(bg, dtype=np.int16) - np.asarray(cur, dtype=np.int16))
    new_mask = diff > 30  # 변화 픽셀


def is_new(cx, cy, w, h):
    # 박스 영역 내 변화 픽셀 비율 0.3 이상이면 신규
    if new_mask is None:
        return True
    x0, y0 = int((cx - w / 2) * 256), int((cy - h / 2) * 256)
    x1, y1 = int((cx + w / 2) * 256), int((cy + h / 2) * 256)
    region = new_mask[max(0, y0):y1, max(0, x0):x1]
    return region.size > 0 and region.mean() >= 0.3


for idx, (cls, conf, cx, cy, w, h) in enumerate(boxes):
    if not is_new(cx, cy, w, h):
        print(cls, round(conf, 2), '→ OLD (기존, 스킵)')
        continue
    if cls not in HEAD and cls not in DIRECT:
        print(f'WARNING: unknown class {cls!r}; skipping', file=sys.stderr)
        continue
    if conf < CONF_MIN:
        continue  # 확신 미달 버림
    x0, y0 = int((cx - w / 2) * W), int((cy - h / 2) * H)
    x1, y1 = int((cx + w / 2) * W), int((cy + h / 2) * H)
    crop = im.crop((max(0, x0), max(0, y0), min(W, x1), min(H, y1)))
    if cls in DIRECT:
        final = cls  # 2차 없이 확정
        detail = []
    else:
        final, detail = classify(HEAD[cls], crop)  # 2차 판정
        final = f'{cls}_{final}'  # 1차_2차 표기 (예: cup_clean)
    d = OUT / cls  # 1차 종류별 저장
    d.mkdir(parents=True, exist_ok=True)
    crop.save(d / f'{run_id}_{idx:02d}_{cls}_{final}_{conf:.2f}.jpg')
    print(cls, round(conf, 2), f'xyxy=({x0},{y0},{x1},{y1})', '→', final, detail)
try:
    t0 = float(open('/tmp/pipe_t0').read())
    print(f'ELAPSED={time.time() - t0:.1f}s (촬영→판정)')
except FileNotFoundError:
    pass
# 채움률 (면적 우선, 256 축소 상대 임계)
small = np.asarray(im.convert('L').resize((256, 192)))
sh, sw = small.shape
ref = float(np.percentile(small[:19, :], 90))
low = small[int(sh * 0.3):, :]
low_cover = float(1 - (low < ref * 0.55).mean())
high = small[:int(sh * 0.3), int(sw * 0.1):int(sw * 0.9)]
high_occ = float((high < ref * 0.92).mean())
fill_pct = round(100 * (0.7 * low_cover + 0.3 * high_occ), 1)
print(f'FILL_PCT={fill_pct} (low={low_cover:.2f} high={high_occ:.2f})')
print('done')
