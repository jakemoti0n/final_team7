# detect_one.py — 단발 촬영+검출 (Pi용, venv_onnx)
# flock 단일실행, rpk 재사용(무응답), 5프레임 후 종료
import fcntl
import json
import os
import shutil
import subprocess
import time

import numpy as np
from modlib.devices import AiCamera
from modlib.models import COLOR_FORMAT, MODEL_TYPE, Model
from modlib.models.post_processors import pp_od_yolo_ultralytics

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
subprocess.run(['rpicam-still', '-o', f'{still_path}.tmp',
                '--width', '2028', '--height', '1520', '-n'],
               check=True)
os.replace(f'{still_path}.tmp', still_path)
shutil.copyfile(still_path, '/tmp/still.jpg.tmp')
os.replace('/tmp/still.jpg.tmp', '/tmp/still.jpg')
print(f'still saved {still_path}', flush=True)
# 박스와 스틸이 모두 완성된 실행만 공개
with open('/tmp/run.json.tmp', 'w') as output:
    json.dump({'run_id': run_id, 't_capture': time.time()}, output)
os.replace('/tmp/run.json.tmp', '/tmp/run.json')
print('done', flush=True)
