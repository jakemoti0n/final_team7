#!/usr/bin/env python3
"""Refit white side rails and the bottom white band (never image y=1).

Dry run: python3 scripts/polygon_refit_v2.py /tmp/floornw.jpg
Apply:   python3 scripts/polygon_refit_v2.py frame1.jpg frame2.jpg frame3.jpg \
           --apply --config polygon.json
Across invocations add --state guard.json. Config is a JSON object containing
"polygon"; other keys are preserved. Drift is maximum Euclidean vertex distance
in normalized coordinates, always against BASELINE. Three stable, consecutive
drifted detections are required. Replaying one image is not temporal evidence.
"""

import argparse
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile

import cv2
import numpy as np


BASELINE = [[0.315, 0.0], [0.680, 0.0], [0.622, 0.69], [0.353, 0.68]]


def fit_line(segments, vertical):
    """Length-weighted least squares: x=a*y+b or y=a*x+b."""
    points = np.asarray(segments, dtype=float).reshape(-1, 2, 2)
    weights = np.repeat(np.linalg.norm(points[:, 1] - points[:, 0], axis=1), 2)
    points = points.reshape(-1, 2)
    independent, dependent = (1, 0) if vertical else (0, 1)
    design = np.column_stack((points[:, independent], np.ones(len(points))))
    root = np.sqrt(weights)
    return np.linalg.lstsq(design * root[:, None], points[:, dependent] * root,
                           rcond=None)[0]


def representative(segments, vertical, tolerance):
    """Choose one supported cluster, excluding unrelated rails/grid lines."""
    rows = np.asarray(segments, dtype=float).reshape(-1, 4)
    lengths = np.linalg.norm(rows[:, 2:] - rows[:, :2], axis=1)
    if vertical:
        slopes = (rows[:, 2] - rows[:, 0]) / (rows[:, 3] - rows[:, 1])
        positions = rows[:, 0] + slopes * (0.4 - rows[:, 1])
    else:
        slopes = (rows[:, 3] - rows[:, 1]) / (rows[:, 2] - rows[:, 0])
        positions = rows[:, 1] + slopes * (0.5 - rows[:, 0])
    scores = [lengths[np.abs(positions - value) <= tolerance].sum()
              for value in positions]
    selected = rows[np.abs(positions - positions[np.argmax(scores)]) <= tolerance]
    return fit_line(selected, vertical), len(selected)


def detect_polygon(image, saturation=70, value=210):
    if image is None or image.ndim != 3 or min(image.shape[:2]) < 32:
        raise ValueError('invalid or too small image')
    height, width = image.shape[:2]
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 0, value), (179, saturation, 255))
    # Directional opening removes the mesh while preserving white rails.
    vertical = cv2.morphologyEx(mask, cv2.MORPH_OPEN,
                               np.ones((max(7, height // 60), 1), np.uint8))
    horizontal = cv2.morphologyEx(mask, cv2.MORPH_OPEN,
                                 np.ones((1, max(7, width // 80)), np.uint8))
    groups = {'left': [], 'right': [], 'bottom': []}
    for name, filtered in [('side', vertical), ('bottom', horizontal)]:
        edges = cv2.Canny(filtered, 50, 150)
        lines = cv2.HoughLinesP(edges, 1, np.pi / 720, threshold=25,
                                minLineLength=max(25, int(min(height, width) * .045)),
                                maxLineGap=max(10, int(height * .035)))
        if lines is None:
            continue
        for line in lines.reshape(-1, 4):
            x1, y1, x2, y2 = line / np.array([width, height, width, height])
            dx, dy = x2 - x1, y2 - y1
            if name == 'side' and abs(dy) > .06 and abs(dx / dy) < .30:
                intercept = x1 - dx / dy * y1
                mid_y = (y1 + y2) / 2
                if mid_y < .75:
                    if .20 < intercept < .45:
                        groups['left'].append([x1, y1, x2, y2])
                    elif .55 < intercept < .80:
                        groups['right'].append([x1, y1, x2, y2])
            elif name == 'bottom' and abs(dx) > .04 and abs(dy / dx) < .20:
                # Only the central band in the requested y range can compete.
                if .6 <= min(y1, y2) <= max(y1, y2) <= .85 and .30 < (x1 + x2) / 2 < .70:
                    groups['bottom'].append([x1, y1, x2, y2])
    missing = [key for key, rows in groups.items() if not rows]
    if missing:
        raise ValueError('white line not detected: ' + ', '.join(missing))
    left, nl = representative(groups['left'], True, .012)
    right, nr = representative(groups['right'], True, .012)
    bottom, nb = representative(groups['bottom'], False, .008)
    slope, intercept = bottom

    def intersection(side):
        a, b = side
        denominator = 1 - slope * a
        if abs(denominator) < 1e-6:
            raise ValueError('parallel side and bottom lines')
        y = (slope * b + intercept) / denominator
        return [float(a * y + b), float(y)]

    polygon = np.array([[left[1], 0], [right[1], 0],
                        intersection(right), intersection(left)])
    if (not np.isfinite(polygon).all() or (polygon < 0).any() or (polygon > 1).any()
            or not np.all((polygon[2:, 1] >= .6) & (polygon[2:, 1] <= .85))
            or polygon[0, 0] >= polygon[1, 0] or polygon[3, 0] >= polygon[2, 0]
            or not cv2.isContourConvex(polygon.astype(np.float32))):
        raise ValueError('invalid fitted polygon geometry')
    return {'polygon': polygon.tolist(),
            'lines': {'left': left.tolist(), 'right': right.tolist(), 'bottom': bottom.tolist()},
            'support': {'left': nl, 'right': nr, 'bottom': nb}}


class DriftGuard:
    def __init__(self, threshold=.02, stability=.01):
        self.threshold = threshold
        self.stability = stability
        self.count = 0
        self.anchor = None

    def observe(self, polygon):
        if polygon is None:
            self.count, self.anchor = 0, None
            return {'ready': False, 'consecutive': 0, 'drift': None}
        candidate = np.asarray(polygon, dtype=float)
        distances = np.linalg.norm(candidate - np.asarray(BASELINE), axis=1)
        drift = float(distances.max())
        if drift <= self.threshold:
            self.count, self.anchor = 0, None
        elif self.anchor is None or np.linalg.norm(candidate - self.anchor, axis=1).max() > self.stability:
            self.anchor, self.count = candidate.copy(), 1
        else:
            self.count += 1
        return {'ready': self.count >= 3, 'consecutive': self.count,
                'drift': drift, 'vertex_drift': distances.tolist()}


def atomic_json(path, data):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, prefix=path.name + '.',
                                         suffix='.tmp', delete=False) as handle:
            temporary = handle.name
            json.dump(data, handle, indent=2, allow_nan=False)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            os.chmod(temporary, path.stat().st_mode & 0o777)
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)


def write_polygon(path, polygon):
    path = Path(path)
    data = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(data, dict):
        raise ValueError('config must be a JSON object with a polygon key')
    data['polygon'] = np.asarray(polygon).tolist()
    if path.exists():
        shutil.copy2(path, str(path) + '.bak')
    atomic_json(path, data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('images', nargs='*', type=Path)
    parser.add_argument('--self-test', action='store_true', help='detect preferred real test image; never apply')
    parser.add_argument('--drift-threshold', type=float, default=.02)
    parser.add_argument('--stability', type=float, default=.01)
    parser.add_argument('--saturation-max', type=int, default=70)
    parser.add_argument('--value-min', type=int, default=210)
    parser.add_argument('--state', type=Path, help='persist consecutive-frame guard between calls')
    parser.add_argument('--config', type=Path, help='JSON configuration to update')
    parser.add_argument('--apply', action='store_true', help='write only after three stable drifted detections')
    parser.add_argument('--require-empty-from', type=Path,
                        help='boxes JSON of the same run; refuse unless it has zero boxes (empty bin only)')
    args = parser.parse_args(argv)
    if not (0 < args.drift_threshold < 1 and 0 < args.stability < 1):
        parser.error('drift-threshold and stability must be between 0 and 1')
    if not (0 <= args.saturation_max <= 255 and 0 <= args.value_min <= 255):
        parser.error('HSV thresholds must be between 0 and 255')
    if args.apply and (args.config is None or args.self_test):
        parser.error('--apply requires --config and cannot be used with --self-test')
    if args.config and args.state and args.config.resolve() == args.state.resolve():
        parser.error('config and state must be different files')
    if args.self_test:
        candidates = [Path('/tmp/floornw.jpg'), Path('/home/hg/Desktop/floor_map_topdown.jpg')]
        args.images = [path for path in candidates if path.is_file()][:1]
        if not args.images:
            print('SELF-TEST SKIPPED: neither test image exists')
            return 0
        if args.images[0] == candidates[1]:
            print('WARNING: fallback image has a green overlay; it is not a clean original', file=sys.stderr)
    if args.require_empty_from is not None:
        try:
            boxes = json.loads(args.require_empty_from.read_text())
        except (OSError, ValueError) as error:
            print(f'ERROR: cannot read boxes file: {error}', file=sys.stderr)
            return 3
        if isinstance(boxes, dict):
            boxes = boxes.get('boxes', boxes.get('items', []))
        if len(boxes) > 0:
            print(f'REFUSED: bin not empty ({len(boxes)} boxes); refit runs on empty bin only',
                  file=sys.stderr)
            return 3
    if not args.images:
        parser.error('provide images or --self-test')
    guard = DriftGuard(args.drift_threshold, args.stability)
    settings = {'baseline': BASELINE, 'threshold': args.drift_threshold, 'stability': args.stability,
                'saturation': args.saturation_max, 'value': args.value_min}
    if args.state and args.state.exists() and not args.self_test:
        saved = json.loads(args.state.read_text())
        if saved.get('settings') == settings:
            count, anchor = saved.get('count', 0), saved.get('anchor')
            if isinstance(count, int) and 0 < count < 3 and np.shape(anchor) == (4, 2) and np.isfinite(anchor).all():
                guard.count, guard.anchor = count, np.array(anchor)
    failed = completed = skipped = 0
    total = len(args.images)
    for index, path in enumerate(args.images, 1):
        try:
            image = cv2.imread(str(path))
            detection = detect_polygon(image, args.saturation_max, args.value_min)
            result = {'image': str(path), **detection, **guard.observe(detection['polygon']), 'applied': False}
            if args.apply and result['ready']:
                write_polygon(args.config, detection['polygon'])
                result['applied'] = True
                guard.observe(None)
            if not result['applied']:
                skipped += 1
            completed += 1
        except (ValueError, OSError, cv2.error) as error:
            guard.observe(None)
            failed += 1
            result = {'image': str(path), 'error': str(error), 'applied': False, 'consecutive': 0}
        if args.state and not args.self_test:
            atomic_json(args.state, {'settings': settings, 'count': guard.count,
                                     'anchor': None if guard.anchor is None else guard.anchor.tolist()})
        print(json.dumps(result, ensure_ascii=False), flush=True)
        print(f'processed {index}/{total} ({index / total:.0%}); completed={completed} '
              f'failed={failed} skipped_writes={skipped}', file=sys.stderr, flush=True)
    return 1 if failed else 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(f'ERROR: {error}', file=sys.stderr)
        sys.exit(1)
