import json as _json

_FLOOR = None

def _floor_poly():
    global _FLOOR
    if _FLOOR is None:
        _FLOOR = _json.load(open('/home/automaton/pipe/1_capture/calib/floor_roi.json'))['floor_poly']
    return _FLOOR


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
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
