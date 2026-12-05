# detect_phase.py — 단발 촬영+검출 + 쌍 촬영 단계 지원 (Pi용, venv_onnx)
# 정본 detect_one.py와 동일 동작에 --phase before|after 추가.
#   --phase 없음   : 정본과 완전히 동일 (run_id 발행, run.json 공개)
#   --phase before : 스틸 1장만 저장 (still.<PAIR>.before.jpg), YOLO 없음,
#                    run.json 미발행 (BEFORE는 배경 확보용)
#   --phase after  : 정본 전체 실행 + 산출물을 pair 이름으로 복사
#                    (still.<PAIR>.after.jpg, boxes.<PAIR>.after.json)
# PAIR_ID는 환경변수로 전달. --help는 촬영 없이 종료 (probe 안전).
import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import time

import numpy as np
from modlib.devices import AiCamera
from modlib.models import COLOR_FORMAT, MODEL_TYPE, Model
from modlib.models.post_processors import pp_od_yolo_ultralytics


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", choices=("before", "after"), default=None)
    return ap.parse_args()


ARGS = parse_args()

PAIR_ID = os.environ.get("PAIR_ID", "")
if ARGS.phase is not None:
    # Same contract as pipe_7_trigger.pair_capture PAIR_RE:
    # ASCII start, max 64 chars. Prevents traversal AND mismatches
    # where detect succeeds but the orchestrator later rejects the id.
    if not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,63}", PAIR_ID,
                         flags=re.ASCII):
        print(f"BAD_PAIR_ID: {PAIR_ID!r}")
        raise SystemExit(2)

run_id = time.strftime('%Y%m%d-%H%M%S') + f'-{time.time_ns() // 1000 % 1000000:06d}-{os.getpid()}'
LOCK = open('/tmp/detect_one.lock', 'w')
try:
    fcntl.flock(LOCK, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    print('BUSY=다른 촬영 진행중, 종료')
    raise SystemExit(1)

LABELS = '/home/automaton/imx500/labels.txt'
PACK = '/home/automaton/imx500/packerOut.zip'
CONF_MIN = 0.50
FRAMES = 5


def capture_still(path, width=2028, height=1520):
    subprocess.run(['rpicam-still', '-o', f'{path}.tmp',
                    '--width', str(width), '--height', str(height), '-n'],
                   check=True)
    os.replace(f'{path}.tmp', path)


def box_iou(a, b):
    intersection = (max(0.0, min(a[4], b[4]) - max(a[2], b[2])) *
                    max(0.0, min(a[5], b[5]) - max(a[3], b[3])))
    area_a = max(0.0, a[4] - a[2]) * max(0.0, a[5] - a[3])
    area_b = max(0.0, b[4] - b[2]) * max(0.0, b[5] - b[3])
    union = area_a + area_b - intersection
    return intersection / union if union > 0.0 else 0.0


class YOLO(Model):
    def __init__(self):
        super().__init__(
            model_file=PACK,
            model_type=MODEL_TYPE.CONVERTED,
            color_format=COLOR_FORMAT.RGB,
            preserve_aspect_ratio=False,
        )
        self.labels = np.genfromtxt(LABELS, dtype=str, delimiter='\n')

    def post_process(self, output_tensors):
        return pp_od_yolo_ultralytics(output_tensors)


if ARGS.phase == "before":
    # 배경 확보용 스틸 1장. YOLO·run.json 없음.
    still_path = f'/tmp/still.{PAIR_ID}.before.jpg'
    capture_still(still_path)
    print(f'before still saved {still_path}', flush=True)
    print('done', flush=True)
    raise SystemExit(0)

open('/tmp/pipe_t0', 'w').write(str(time.time()))  # 파이프라인 시작 시각
device = AiCamera(frame_rate=16)
model = YOLO()
device.deploy(model, overwrite=False)  # 기존 rpk 재사용, 프롬프트 없음
print('deployed, capturing...', flush=True)
all_boxes = []
with device as stream:
    for n, frame in enumerate(stream):
        det = frame.detections[frame.detections.confidence > CONF_MIN]
        names = [str(model.labels[int(c)]) for _, _, c, _ in det] if len(det) else []
        print(f'frame {n}: {len(det)} {[ (names[i], round(float(det.confidence[i]), 2)) for i in range(len(det)) ]}', flush=True)
        all_boxes.extend((names[i], float(det.confidence[i]),
                          float(det.bbox[i][0]), float(det.bbox[i][1]),
                          float(det.bbox[i][2]), float(det.bbox[i][3]))
                         for i in range(len(det)))
        if n + 1 >= FRAMES:
            break
kept = []
for box in sorted(all_boxes, key=lambda box: box[1], reverse=True):
    if not any(box[0] == other[0] and box_iou(box, other) >= 0.5
               for other in kept):
        kept.append(box)
boxes = [{'cls': cls, 'conf': round(conf, 3),
          'x1': round(x1, 4), 'y1': round(y1, 4),
          'x2': round(x2, 4), 'y2': round(y2, 4)}
         for cls, conf, x1, y1, x2, y2 in kept]
boxes_path = f'/tmp/boxes.{run_id}.json'
with open(f'{boxes_path}.tmp', 'w') as output:
    json.dump(boxes, output)  # 전 프레임 중복 제거 박스, 0건이면 []
os.replace(f'{boxes_path}.tmp', boxes_path)
# 하위호환 파일도 정본에서 복사한 뒤 원자적으로 확정
shutil.copyfile(boxes_path, '/tmp/boxes.json.tmp')
os.replace('/tmp/boxes.json.tmp', '/tmp/boxes.json')
print(f'boxes={len(boxes)} saved {boxes_path}', flush=True)
# 동일 장면 스틸 확보 (verdict 입력)
still_path = f'/tmp/still.{run_id}.jpg'
capture_still(still_path)
shutil.copyfile(still_path, '/tmp/still.jpg.tmp')
os.replace('/tmp/still.jpg.tmp', '/tmp/still.jpg')
print(f'still saved {still_path}', flush=True)
# 박스와 스틸이 모두 완성된 실행만 공개
with open('/tmp/run.json.tmp', 'w') as output:
    json.dump({'run_id': run_id, 't_capture': time.time()}, output)
os.replace('/tmp/run.json.tmp', '/tmp/run.json')

if ARGS.phase == "after":
    # 쌍 산출물 별칭: 기존 run.json 흐름은 그대로 두고 pair 이름 복사
    shutil.copyfile(still_path, f'/tmp/still.{PAIR_ID}.after.jpg.tmp')
    os.replace(f'/tmp/still.{PAIR_ID}.after.jpg.tmp',
               f'/tmp/still.{PAIR_ID}.after.jpg')
    shutil.copyfile(boxes_path, f'/tmp/boxes.{PAIR_ID}.after.json.tmp')
    os.replace(f'/tmp/boxes.{PAIR_ID}.after.json.tmp',
               f'/tmp/boxes.{PAIR_ID}.after.json')
    print(f'pair {PAIR_ID} after artifacts saved', flush=True)
print('done', flush=True)
