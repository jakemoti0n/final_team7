#!/usr/bin/env python3
"""Fallback always-camera loop (weight dead) — impl A. stdlib only, Pi-portable."""
import argparse, json, logging, os, shutil, subprocess, sys, time
from pathlib import Path
LOG = logging.getLogger("fallback_A")
PERIOD, MASK_THR, IOU_MATCH, IOU_DUP, OVERRUN = 10.0, 0.005, 0.30, 0.80, 8.0
def iou(a, b):
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0: return 0.0
    aa = max(0.0, a[2]-a[0]) * max(0.0, a[3]-a[1]); bb = max(0.0, b[2]-b[0]) * max(0.0, b[3]-b[1])
    u = aa + bb - inter
    return inter / u if u > 0 else 0.0
def mask_frac(p, c, n=4096):
    try:
        pb, cb = Path(p).read_bytes(), Path(c).read_bytes()
    except OSError: return 1.0
    if not pb or not cb: return 1.0
    m = min(len(pb), len(cb), n); s = max(1, len(pb) // m)
    dif = sum(1 for i in range(0, len(pb), s) for b in (pb[i],) if i < len(cb) and cb[i] != b)
    tot = sum(1 for _ in range(0, len(pb), s))
    return (dif / tot) * (abs(len(pb)-len(cb)) / max(len(pb), 1) + 1) / 2 if tot else 1.0
def load_boxes(d, tid):
    for n in (f"boxes.{tid}.json", "boxes.json"):
        p = Path(d) / n
        try:
            r = json.loads(p.read_bytes())
            return [tuple(b[:4]) + tuple(b[4:]) for b in (r if isinstance(r, list) else r.get("boxes", []))]
        except (OSError, ValueError): pass
    return []
class LocalStill:  # file input or rpicam-still
    def __init__(self, src, outd): self.src, self.outd = Path(src), Path(outd)
    def get(self, tid):
        dst = self.outd / f"still.{tid}.jpg"
        try:
            if self.src.is_file(): shutil.copyfile(self.src, dst)
            elif self.src.is_dir():
                f = sorted(self.src.glob("*.jpg"))
                if not f: return None
                shutil.copyfile(f[0], dst)
            else:  # treat src as rpicam-still cmd
                subprocess.run([str(self.src), "-n", "-o", str(dst)], timeout=10, check=True)
            return dst if dst.stat().st_size > 0 else None
        except (OSError, subprocess.SubprocessError): return None
class PiQueueStill:  # camera_server ID queue: <qdir>/req.<id> -> <wdir>/still.<id>.jpg
    def __init__(self, qdir, wdir, timeout=10.0): self.q, self.w, self.t = Path(qdir), Path(wdir), timeout
    def get(self, tid):
        try: (self.q / f"req.{tid}").write_text(tid + "\n")
        except OSError: return None
        dst, t0 = self.w / f"still.{tid}.jpg", time.time()
        while time.time() - t0 < self.t:
            try:
                if dst.is_file() and dst.stat().st_size > 0: return dst
            except OSError: pass
            time.sleep(0.2)
        return None
def judge(run_pipe, tid):
    try:
        r = subprocess.run([sys.executable, str(run_pipe), "--allow-legacy"],
                           capture_output=True, text=True, timeout=60)
        for ln in (r.stdout or "").splitlines():
            if ln.startswith("RESULT"): return r.returncode, ln.strip()
        return r.returncode, (r.stdout or r.stderr or "").strip().splitlines()[-1:] and (r.stdout or r.stderr).strip().splitlines()[-1]
    except (OSError, subprocess.SubprocessError) as e: return 2, f"NO_RUN {e}"
def nextion(msg, dev="/dev/ttyUSB0"):
    try:
        with open(dev, "wb") as f: f.write((msg[:80] + "\xff\xff\xff").encode("utf-8", "ignore"))
    except OSError: LOG.info("NEXTION_SERIAL_FAIL jejun=%s", msg)
    LOG.info("NEXTION jejun=%s", msg)
def tick(src, boxdir, prev, last, run_pipe):
    tid = f"fb-{int(time.time())}"; t0 = time.time()
    cur = src.get(tid)
    if cur is None: LOG.warning("tick %s NO_STILL prev-kept", tid); return prev, last, max(2.0, PERIOD - (time.time()-t0))
    if prev is None: LOG.info("tick %s init-prev", tid); return str(cur), last, max(2.0, PERIOD - (time.time()-t0))
    if time.time() - t0 > OVERRUN: LOG.warning("tick %s overrun-drop", tid); return prev, last, 2.0
    fr = mask_frac(prev, str(cur))
    if fr < MASK_THR: nextion("변화 없음(대기)"); LOG.info("tick %s TRUE_EMPTY frac=%.4f", tid, fr); return prev, last, max(2.0, PERIOD-(time.time()-t0))
    boxes = load_boxes(boxdir, tid) or load_boxes(Path(str(cur)).parent, tid)
    if not boxes: nextion("변화 없음(대기)"); LOG.info("tick %s skip-nobox frac=%.4f", tid, fr); return prev, last, max(2.0, PERIOD-(time.time()-t0))
    code, res = judge(run_pipe, tid); LOG.info("tick %s judge=%s %s", tid, code, res)
    if code == 5: LOG.warning("LOCK_BUSY next-tick"); nextion("변화 없음(대기)")
    elif "COMMITTED" in res and "accountable=true" in res.lower().replace(" ", "") or ("COMMITTED" in res and "true" in res):
        cls = res; dup = last and last[0] in cls and any(iou(tuple(b[:4]), tuple(l[:4])) > IOU_DUP for b in boxes for l in last[1])
        if dup: LOG.info("DUPLICATE_SUPPRESSED %s", tid)
        else: LOG.info("COMMIT %s boxes=%d", tid, len(boxes)); last = (cls, [tuple(b[:4]) for b in boxes])
        try: (Path(boxdir) / f"outbox.{tid}.json").write_text(json.dumps({"id": tid, "result": res}) + "\n")
        except OSError: pass
        nextion(f"분류:{cls[:60]}"); return str(cur), last, max(2.0, PERIOD-(time.time()-t0))
    else: nextion("변화 없음(대기)")
    return prev, last, max(2.0, PERIOD - (time.time()-t0))
def main():
    global PERIOD
    a = argparse.ArgumentParser(); a.add_argument("--src", required=True, help="file/dir/rpicam-cmd or queue dir")
    a.add_argument("--mode", choices=("local", "pi"), default="local"); a.add_argument("--boxdir", default=".")
    a.add_argument("--run-pipe", default=str(Path(__file__).with_name("run_pipe.py")))
    a.add_argument("--ticks", type=int, default=0); a.add_argument("--period", type=float, default=10.0)
    o = a.parse_args(); logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    PERIOD = float(o.period)
    src = PiQueueStill(o.src, o.boxdir) if o.mode == "pi" else LocalStill(o.src, o.boxdir)
    prev, last, n = None, None, 0
    while True:
        n += 1; prev, last, sl = tick(src, o.boxdir, prev, last, o.run_pipe)
        if o.ticks and n >= o.ticks: break
        time.sleep(sl)
if __name__ == "__main__": raise SystemExit(main())
