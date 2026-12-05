"""Camera server (sole IMX500 holder). ID request/response over /tmp.
Request:  /tmp/cam_req.<id>.json {id}
Done:     /tmp/cam_done.<id>.json {id, run_id, still, boxes, t_capture, shots}
Stop:     /tmp/cam_stop. Status: /tmp/cam_status.json.
Outputs identical to detect_one.py (still/boxes/run.json compat).
"""
import fcntl
import glob
import json
import os
import re
import shutil
import sys
import time
REQ_GLOB = '/tmp/cam_req.*.json'
STOP = '/tmp/cam_stop'
STATUS = '/tmp/cam_status.json'
CONF_MIN = 0.5
FRAMES = 2
ID_RE = re.compile('^[A-Za-z0-9][\\w.-]{0,63}$')

def status(**kw):
    kw['ts'] = time.time()
    tmp = STATUS + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(kw, f)
    os.replace(tmp, STATUS)

def box_iou(a, b):
    inter = max(0.0, min(a[4], b[4]) - max(a[2], b[2])) * max(0.0, min(a[5], b[5]) - max(a[3], b[3]))
    aa = max(0.0, a[4] - a[2]) * max(0.0, a[5] - a[3])
    ab = max(0.0, b[4] - b[2]) * max(0.0, b[5] - b[3])
    u = aa + ab - inter
    return inter / u if u > 0.0 else 0.0
import cv2
import numpy as np
import onnxruntime as ort
_ONNX = None
_ONNX_PATH = '/home/automaton/imx500/best_ftv1.onnx'
_LABELS = None

def onnx_boxes(bgr, conf_min, labels):
    global _ONNX
    if _ONNX is None:
        _opts = ort.SessionOptions()
        _opts.intra_op_num_threads = 2
        _opts.inter_op_num_threads = 1
        _ONNX = ort.InferenceSession(_ONNX_PATH, sess_options=_opts, providers=['CPUExecutionProvider'])
    h, w = bgr.shape[:2]
    r = min(640 / h, 640 / w)
    nw, nh = (round(w * r), round(h * r))
    dw, dh = ((640 - nw) / 2, (640 - nh) / 2)
    top, bottom = (round(dh - 0.1), round(dh + 0.1))
    left, right = (round(dw - 0.1), round(dw + 0.1))
    rgb = cv2.cvtColor(cv2.resize(bgr, (nw, nh)), cv2.COLOR_BGR2RGB)
    canvas = np.full((640, 640, 3), 114, np.uint8)
    canvas[top:top + nh, left:left + nw] = rgb
    inp = (canvas.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
    out = _ONNX.run(None, {'images': inp})[0][0].T
    boxes = []
    for o in out:
        cx, cy, bw, bh = (float(v) for v in o[:4])
        sc = o[4:].astype(np.float64)
        ci = int(sc.argmax())
        cf = float(sc[ci])
        if cf < conf_min:
            continue
        x1 = (cx - bw / 2 - left) / r / w
        y1 = (cy - bh / 2 - top) / r / h
        x2 = (cx + bw / 2 - left) / r / w
        y2 = (cy + bh / 2 - top) / r / h
        x1, y1 = (max(0.0, x1), max(0.0, y1))
        x2, y2 = (min(1.0, x2), min(1.0, y2))
        if x2 <= x1 or y2 <= y1:
            continue
        boxes.append((str(labels[ci]), cf, x1, y1, x2, y2))
    return boxes
import json as _json
_FLOOR = None

def _floor_poly():
    global _FLOOR
    if _FLOOR is None:
        _FLOOR = _json.load(open('/home/automaton/pipe/1_capture/calib/floor_roi.json'))['floor_poly']
    return _FLOOR

def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = (bx - ax, by - ay)
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy + 1e-12)
    t = max(0.0, min(1.0, t))
    return abs(px - (ax + t * dx)) + abs(py - (ay + t * dy))

def on_white_line(cls, cx, cy, tol=0.02):
    if cls != 'general':
        return False
    p = _floor_poly()
    dl = _seg_dist(cx, cy, p[0][0], p[0][1], p[3][0], p[3][1])
    dr = _seg_dist(cx, cy, p[1][0], p[1][1], p[2][0], p[2][1])
    return min(dl, dr) < tol

def main():
    import numpy as np
    from modlib.devices import AiCamera
    from modlib.models import COLOR_FORMAT, MODEL_TYPE, Model
    from modlib.models.post_processors import pp_od_yolo_ultralytics
    from PIL import Image as _PIL
    labels = np.genfromtxt('/home/automaton/imx500/labels.txt', dtype=str, delimiter='\n')

    class YOLO(Model):

        def __init__(self):
            super().__init__(model_file='/home/automaton/imx500/packerOut.zip', model_type=MODEL_TYPE.CONVERTED, color_format=COLOR_FORMAT.RGB, preserve_aspect_ratio=False)
            self.labels = labels

        def post_process(self, output_tensors):
            return pp_od_yolo_ultralytics(output_tensors)
    lk = open('/tmp/detect_one.lock', 'w')
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print('BUSY camera held elsewhere')
        return 1
    open('/tmp/pipe_t0', 'w').write(str(time.time()))
    model = YOLO()
    device = AiCamera(frame_rate=16)
    t0 = time.time()
    device.deploy(model, overwrite=False)
    print(f'deployed in {time.time() - t0:.1f}s', flush=True)
    status(state='ready', deploy_s=round(time.time() - t0, 1), shots=0)
    shots = 0
    _stream = device.__enter__()
    while not os.path.exists(STOP):
        reqs = sorted(glob.glob(REQ_GLOB))
        if not reqs:
            time.sleep(0.2)
            continue
        rq = reqs[0]
        try:
            rid = json.load(open(rq)).get('id', '')
        except (OSError, ValueError):
            os.unlink(rq)
            continue
        if not ID_RE.fullmatch(rid or ''):
            os.unlink(rq)
            continue
        try:
            os.unlink(rq)
        except OSError:
            pass
        run_id = time.strftime('%Y%m%d-%H%M%S') + f'-{time.time_ns() // 1000 % 1000000:06d}-{os.getpid()}'
        st = time.time()
        all_boxes = []
        grab = None
        try:
            for n, frame in enumerate(_stream):
                all_boxes.extend(onnx_boxes(frame.image, CONF_MIN, model.labels))
                grab = frame.image
                if n + 1 >= FRAMES:
                    break
        except Exception as e:
            print(f"stream error, reopening: {e}", flush=True)
            try:
                _err = {"id": rid, "error": str(e)}
                with open("/tmp/cam_done.%s.json.tmp" % rid, "w") as _ef:
                    json.dump(_err, _ef)
                os.replace("/tmp/cam_done.%s.json.tmp" % rid,
                           "/tmp/cam_done.%s.json" % rid)
            except Exception:
                pass
            try:
                device.__exit__(None, None, None)
            except Exception:
                pass
            device = AiCamera(frame_rate=16)
            device.deploy(model, overwrite=False)
            _stream = device.__enter__()
            continue
        kept = []
        for box in sorted(all_boxes, key=lambda b: b[1], reverse=True):
            bcx = (box[2] + box[4]) / 2
            bcy = (box[3] + box[5]) / 2
            if on_white_line(box[0], bcx, bcy):
                continue
            if not any((box[0] == o[0] and box_iou(box, o) >= 0.5 for o in kept)):
                kept.append(box)
        boxes = [{'cls': c, 'conf': round(cf, 3), 'x1': round(x1, 4), 'y1': round(y1, 4), 'x2': round(x2, 4), 'y2': round(y2, 4)} for c, cf, x1, y1, x2, y2 in kept]
        with open(f'/tmp/boxes.{run_id}.json.tmp', 'w') as f:
            json.dump(boxes, f)
        os.replace(f'/tmp/boxes.{run_id}.json.tmp', f'/tmp/boxes.{run_id}.json')
        shutil.copyfile(f'/tmp/boxes.{run_id}.json', '/tmp/boxes.json.tmp')
        os.replace('/tmp/boxes.json.tmp', '/tmp/boxes.json')
        _still = _PIL.fromarray(grab[:, :, ::-1]).resize((2028, 1520), _PIL.BILINEAR)
        _still.save(f'/tmp/still.{run_id}.jpg.tmp', format='JPEG')
        os.replace(f'/tmp/still.{run_id}.jpg.tmp', f'/tmp/still.{run_id}.jpg')
        shutil.copyfile(f'/tmp/still.{run_id}.jpg', '/tmp/still.jpg.tmp')
        os.replace('/tmp/still.jpg.tmp', '/tmp/still.jpg')
        with open('/tmp/run.json.tmp', 'w') as f:
            json.dump({'run_id': run_id, 't_capture': time.time()}, f)
        os.replace('/tmp/run.json.tmp', '/tmp/run.json')
        shots += 1
        el = time.time() - st
        done = {'id': rid, 'run_id': run_id, 'still': f'/tmp/still.{run_id}.jpg', 'boxes': f'/tmp/boxes.{run_id}.json', 't_capture': time.time(), 'shots': shots}
        with open(f'/tmp/cam_done.{rid}.json.tmp', 'w') as f:
            json.dump(done, f)
        os.replace(f'/tmp/cam_done.{rid}.json.tmp', f'/tmp/cam_done.{rid}.json')
        print(f'shot {shots} {rid}->{run_id} boxes={len(boxes)} {el:.1f}s', flush=True)
        status(state='ready', shots=shots, last_s=round(el, 1), last_run=run_id)
        # /tmp 누수 방지: 최신 5세대만 유지 (10초 주기 -> 하루 8640장)
        try:
            _stills = sorted(glob.glob("/tmp/still.*.jpg"),
                             key=os.path.getmtime)
            for _old in _stills[:-5]:
                try:
                    os.remove(_old)
                except OSError:
                    pass
            _boxes = sorted(glob.glob("/tmp/boxes.*.json"),
                            key=os.path.getmtime)
            for _old in _boxes[:-5]:
                try:
                    os.remove(_old)
                except OSError:
                    pass
        except Exception:
            pass
    print('stopped', flush=True)
    return 0
if __name__ == '__main__':
    sys.exit(main())
