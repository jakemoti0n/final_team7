import glob
import json
import os
import shutil
import signal
import time

import cv2
import numpy as np

DST = '/home/automaton/테스트테스트'
DONE = os.path.join(DST, '.done.json')
PREV = os.path.join(DST, '.prev.npy')
stopping = False


def request_stop(*_):
    global stopping
    stopping = True


for _sig in (signal.SIGINT, signal.SIGTERM):
    signal.signal(_sig, request_stop)

try:
    os.makedirs(DST, exist_ok=True)
    try:
        with open(DONE, encoding='utf-8') as stream:
            raw_done = json.load(stream)
        have_done = True
    except FileNotFoundError:
        raw_done, have_done = [], False
    if not isinstance(raw_done, list) or not all(isinstance(b, str) for b in raw_done):
        raise ValueError('done은 문자열 목록이어야 함')
    done = set(raw_done)
    try:
        prev = np.load(PREV, allow_pickle=False)
        have_prev = True
    except FileNotFoundError:
        prev, have_prev = None, False
    if have_done != have_prev:
        raise ValueError('done과 prev 중 하나만 있어 중단')
    if prev is not None and (
        not isinstance(prev, np.ndarray)
        or prev.shape != (192, 256)
        or prev.dtype.kind not in 'buif'
        or not np.isfinite(prev).all()
    ):
        raise ValueError('prev의 배열 크기·자료형·유한값이 올바르지 않음')
except (ValueError, TypeError, OSError, EOFError) as e:
    raise SystemExit('상태 로드 실패: %s' % e)

print('watch start, dst=%d done=%d prev=%s'
      % (len(glob.glob(DST + '/*.jpg')), len(done), prev is not None), flush=True)
sizes = {}


def save_decision(b, small=None):
    candidate = done | {b}
    # Write both temporary files before publishing either state file.
    if small is not None:
        np.save(PREV + '.tmp.npy', small)
    with open(DONE + '.tmp', 'w', encoding='utf-8') as stream:
        json.dump(sorted(candidate), stream)
    if small is not None:
        os.replace(PREV + '.tmp.npy', PREV)
    os.replace(DONE + '.tmp', DONE)
    # A failed write must leave the in-memory decision retryable.
    done.add(b)


while not stopping:
    for f in sorted(glob.glob('/tmp/still.*.jpg')):
        if stopping:
            break
        b = os.path.basename(f)
        if b in done:
            continue
        try:
            sz = os.path.getsize(f)
            if sizes.get(f) != sz:
                sizes[f] = sz
                continue
            if time.time() - os.path.getmtime(f) < 3:
                continue
            g = cv2.imread(f, cv2.IMREAD_GRAYSCALE)
            if g is None:
                continue
            small = cv2.resize(g, (256, 192)).astype(float)
            mad = None if prev is None else float(abs(small - prev).mean())
            if mad is not None and mad < 3.0:
                save_decision(b)
                print('skip %s mad=%.2f' % (b, mad), flush=True)
                continue
            shutil.copyfile(f, os.path.join(DST, b))
            save_decision(b, small)
            prev = small
            if mad is None:
                print('copy-first %s (prev empty)' % b, flush=True)
            else:
                print('copy %s mad=%.2f' % (b, mad), flush=True)
        except (OSError, cv2.error) as e:
            sizes.pop(f, None)
            print('retry %s: %s' % (b, e), flush=True)
    if not stopping:
        time.sleep(2)
