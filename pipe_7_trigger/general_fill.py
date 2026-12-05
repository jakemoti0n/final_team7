#!/usr/bin/env python3
"""Periodic general-bin stills; --once runs one cycle for a scheduler.

Times are Unix seconds, fill_raw is the unrounded percentage, and trend is
percentage points/hour over the latest twelve valid captures (including holds).
Invalid cycles and lighting holds freeze both state and debounce hits.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import numpy as np
from PIL import Image


LOCK_FILE = Path('/tmp/general_fill.lock')
STATE_FILE = Path('/tmp/general-fill-state.json')
HISTORY_FILE = Path('/tmp/general-fill-history.json')
OUTBOX_DIR = Path('/tmp')


def atomic_json(path, value):
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp',
                                dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(value, stream, allow_nan=False)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def read_state():
    try:
        value = json.loads(STATE_FILE.read_text())
    except FileNotFoundError:
        return {'state': 'NORMAL', 'hits': 0}
    if (not isinstance(value, dict) or value.get('state') not in ('NORMAL', 'HALF', 'FULL')
            or type(value.get('hits')) is not int or value['hits'] not in (0, 1)):
        raise ValueError('invalid state file')
    return {'state': value['state'], 'hits': value['hits']}


def read_history():
    try:
        samples = json.loads(HISTORY_FILE.read_text())
    except FileNotFoundError:
        return []
    if not isinstance(samples, list) or len(samples) > 12:
        raise ValueError('invalid history file')
    for sample in samples:
        if not isinstance(sample, dict):
            raise ValueError('invalid history sample')
        for key in ('capture_ts', 'fill_raw', 'ref'):
            value = sample.get(key)
            if (type(value) not in (int, float) or not math.isfinite(value)):
                raise ValueError('invalid history sample')
        if (sample['capture_ts'] <= 0 or not 0 <= sample['fill_raw'] <= 100
                or not 0 <= sample['ref'] <= 255):
            raise ValueError('invalid history sample')
    return samples


def trend_per_hour(samples):
    if len(samples) < 2:
        return None
    x = np.array([s['capture_ts'] for s in samples], dtype=float)
    x = (x - x[0]) / 3600
    x -= x.mean()
    denominator = float(np.dot(x, x))
    if denominator == 0:
        return None
    y = np.array([s['fill_raw'] for s in samples], dtype=float)
    return float(np.dot(x, y - y.mean()) / denominator)


def write_outbox(outbox_dir, sensor, fill_pct, alert, thresholds,
                 **extra):
    """Write one JSON observation event; returns the file path."""
    stamp = "%d-%06d" % (int(time.time()),
                         int(time.time_ns() % 1_000_000))
    event = {"id": f"{sensor}-{stamp}", "sensor": sensor,
             "type": "general_fill", "ts": time.time(),
             "fill_pct": float(fill_pct), "alert": alert,
             "thresholds": dict(thresholds)}
    event.update(extra)
    path = Path(outbox_dir) / f"outbox.{event['id']}.json"
    atomic_json(path, event)
    return str(path)


def compute_fill(small):
    """FILL metrics for a 256x192 grayscale frame (Pi verdict formula).

    Returns dict(fill_pct, low_cover, high_occ, ref). Verified identical
    to pi_reference/5_verdict (high window columns 10%-90%, same md5).
    """
    import numpy as np
    small = np.asarray(small)
    sh, sw = small.shape[:2]
    ref = float(np.percentile(small[:19, :], 90))
    # Round the scaled thresholds: ref*0.55 / ref*0.92 are exact decimals
    # in intent (110.0, 184.0) but binary floats (110.00000000000001),
    # which would flip boundary pixels vs the spec.
    thr_low = round(ref * 0.55, 6)
    thr_high = round(ref * 0.92, 6)
    low = small[int(sh * 0.3):, :]
    low_cover = float((low >= thr_low).mean())
    high = small[:int(sh * 0.3), int(sw * 0.1):int(sw * 0.9)]
    high_occ = float((high < thr_high).mean())
    fill_pct = round(100 * (0.7 * low_cover + 0.3 * high_occ), 1)
    return {"fill_pct": fill_pct, "low_cover": low_cover,
            "high_occ": high_occ, "ref": ref}


def classify_state(state, hits, fill_pct, valid, full_on=85.0,
                   full_off=70.0, half_on=None, half_off=None):
    """Hysteresis with 2-consecutive-hit debounce. Invalid breaks streak.

    half_on/half_off None (default) = legacy NORMAL/FULL only.
    With half thresholds: NORMAL-HALF-FULL ladder
    (up: half_on/full_on, down: full_off->HALF, half_off->NORMAL).
    """
    if not valid:
        return state, 0
    if half_on is None:
        if state == "NORMAL":
            armed = fill_pct >= full_on
            nxt, hits = ("FULL", 0) if (armed and hits + 1 >= 2) else (
                state, hits + 1 if armed else 0)
            return nxt, hits
        armed = fill_pct <= full_off
        nxt, hits = ("NORMAL", 0) if (armed and hits + 1 >= 2) else (
            state, hits + 1 if armed else 0)
        return nxt, hits
    if state == "NORMAL":
        target = ("FULL" if fill_pct >= full_on
                  else "HALF" if fill_pct >= half_on else None)
    elif state == "HALF":
        target = ("FULL" if fill_pct >= full_on
                  else "NORMAL" if fill_pct <= half_off else None)
    else:
        target = "HALF" if fill_pct <= full_off else None
    if target is None:
        return state, 0
    if hits + 1 >= 2:
        return target, 0
    return state, hits + 1


def should_alert(previous, current, valid=True):
    """Alert on valid entry into HALF or FULL from a lower state."""
    if not valid:
        return False
    order = {"NORMAL": 0, "HALF": 1, "FULL": 2}
    return order.get(current, -1) > order.get(previous, -1)


def decode_frame(data: bytes):
    """Decode still bytes to a grayscale numpy frame; None on failure."""
    import io
    import numpy as np
    from PIL import Image, UnidentifiedImageError
    if not isinstance(data, (bytes, bytearray)) or not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            return np.asarray(im.convert("L"))
    except (UnidentifiedImageError, OSError, ValueError):
        return None


def validate_frame(frame):
    """Validity gate: NONE (missing) < DARK (p95<20) < MONO (std<3)."""
    import numpy as np
    if frame is None:
        return {"valid": False, "reason": "NONE"}
    arr = np.asarray(frame)
    if float(np.percentile(arr, 95)) < 20:
        return {"valid": False, "reason": "DARK"}
    if float(arr.astype(float).std()) < 3:
        return {"valid": False, "reason": "MONO"}
    return {"valid": True, "reason": "OK"}


def advance_state(state, fill_pct, full, clear):
    """Advance the persisted {'state', 'hits'} dict (2-hit hysteresis)."""
    nxt, hits = classify_state(state["state"], state["hits"], fill_pct,
                               True, full_on=full, full_off=clear)
    return {"state": nxt, "hits": hits}


def capture(camera, timeout, path):
    fd, name = tempfile.mkstemp(prefix=path.stem + '.', suffix='.tmp.jpg',
                                dir=path.parent)
    os.close(fd)
    try:
        subprocess.run(
            ['rpicam-still', '-n', '--camera', str(camera),
             '--width', '2028', '--height', '1520', '-o', name],
            check=True, timeout=timeout, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE)
        capture_ts = Path(name).stat().st_mtime
        os.replace(name, path)
        return capture_ts
    finally:
        Path(name).unlink(missing_ok=True)


def run_cycle(args):
    state = read_state()
    history = read_history()
    token = str(time.time_ns())
    identity = 'general-fill-' + token
    image_path = Path('/tmp') / (identity + '.jpg')
    result = {
        'id': identity, 'sensor': 'general_bin', 'type': 'general_fill',
        'ts': None, 'capture_ts': None, 'fill_pct': None, 'fill_raw': None,
        'low_cover': None, 'high_occ': None, 'ref': None, 'light_jump': False,
        'trend_per_h': trend_per_hour(history), 'alert': 'INVALID',
        'thresholds': {'full': args.full, 'clear': args.clear},
        'state_file': str(STATE_FILE),
    }
    valid = False
    small = None
    try:
        result['capture_ts'] = capture(args.camera, args.timeout, image_path)
        raw = Path(image_path).read_bytes()
        frame = decode_frame(raw)
        check = validate_frame(frame)
        if not check["valid"]:
            # Wire values: INVALID (missing/unreadable), DARK, MONO.
            result['alert'] = ("INVALID" if check["reason"] == "NONE"
                               else check["reason"])
        else:
            import numpy as np
            from PIL import Image as _Image
            with _Image.open(image_path) as im:
                im.load()
                small = np.asarray(im.convert('L').resize((256, 192)))
            m = compute_fill(small)
            print(f'FILL_PCT={m["fill_pct"]} '
                  f'(low={m["low_cover"]:.2f} high={m["high_occ"]:.2f})')
            result.update(fill_pct=m["fill_pct"],
                          fill_raw=100 * (0.7 * m["low_cover"]
                                          + 0.3 * m["high_occ"]),
                          low_cover=m["low_cover"],
                          high_occ=m["high_occ"], ref=m["ref"])
            valid = True
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'{identity}: INVALID: {exc}', file=sys.stderr, flush=True)

    # Recheck age immediately before accepting a sample for state/history.
    if valid and time.time() - result['capture_ts'] > 2 * args.interval:
        valid = False
        result['alert'] = 'STALE'
    if valid:
        previous_ref = history[-1]['ref'] if history else None
        if previous_ref is not None:
            result['light_jump'] = (
                abs(result['ref'] - previous_ref) >= 0.2 * previous_ref
                if previous_ref > 0 else result['ref'] != previous_ref)
        entered_full = False
        if not result['light_jump']:
            prev_state = state['state']
            state = advance_state(state, result['fill_pct'], args.full,
                                  args.clear)
            entered_full = (prev_state == 'NORMAL'
                            and state['state'] == 'FULL')
        else:
            entered_full = False
        history.append({key: result[key]
                        for key in ('capture_ts', 'fill_raw', 'ref')})
        history = history[-12:]
        trend = trend_per_hour(history)
        result['trend_per_h'] = (trend if trend is not None
                                 and math.isfinite(trend) else None)
        # Edge-triggered alert: FULL only on the entering cycle; the state
        # field carries the level for consumers that need "still full".
        result['state'] = state['state']
        result['alert'] = 'FULL' if entered_full else 'NONE'
        atomic_json(HISTORY_FILE, history)
    else:
        # Invalid cycles break the consecutive-hit streak (no silent carry).
        state = {"state": state.get("state", "NORMAL"), "hits": 0}
        result['state'] = state['state']
    try:
        Path(image_path).unlink(missing_ok=True)
    except OSError:
        pass
    atomic_json(STATE_FILE, state)
    result['ts'] = time.time()
    atomic_json(OUTBOX_DIR / ('outbox.' + identity + '.json'), result)
    print(json.dumps(result, allow_nan=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--camera', type=int, default=1)
    parser.add_argument('--interval', '--period', type=float, default=300,
                        help='capture period in seconds (default: 300)')
    parser.add_argument('--timeout', type=float, default=30,
                        help='rpicam-still timeout in seconds (default: 30)')
    parser.add_argument('--full', type=float, default=85)
    parser.add_argument('--clear', type=float, default=70)
    parser.add_argument('--once', action='store_true')
    args = parser.parse_args()
    if (args.camera < 0 or not math.isfinite(args.interval) or args.interval <= 0
            or not math.isfinite(args.timeout) or args.timeout <= 0
            or not 0 <= args.clear < args.full <= 100):
        parser.error('require camera >= 0, positive finite interval/timeout, '
                     'and 0 <= clear < full <= 100')
    try:
        with LOCK_FILE.open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 5
            while True:
                started = time.monotonic()
                run_cycle(args)
                if args.once:
                    return 0
                # Skip missed slots rather than burst-capturing old deadlines.
                elapsed = time.monotonic() - started
                delay = args.interval - elapsed % args.interval
                time.sleep(delay)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, TypeError) as exc:
        print(f'general_fill: contract error: {exc}', file=sys.stderr, flush=True)
        return 2


if __name__ == '__main__':
    sys.exit(main())
