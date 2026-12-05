#!/usr/bin/env python3
import argparse, json, os, shutil, subprocess, sys, time
MASK_T, IOU_T, COOL_IOU, TICK, WORK_LIM = 0.005, 0.30, 0.80, 10.0, 8.0
IMG_DIFF_T = 3.0  # camera-trigger 장면변화 문턱 (정적 0.7~0.9, 투입시 수십)
def fill_of(still_path):
    """채움률 0~100. 실패 시 None (로그만, 판정 불간섭)."""
    try:
        import json
        from fill_estimator_C import estimate_fill
        ref = None
        rp = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "fill_empty_ref_picam.json")
        if os.path.isfile(rp):
            with open(rp, encoding="utf-8") as f:
                ref = json.load(f)
        if ref:
            return round(float(estimate_fill(str(still_path),
                                             empty_ref=ref)), 1)
        return round(float(estimate_fill(str(still_path))), 1)
    except Exception:
        return None


def frac(a, b):
    try:
        d1 = open(a, "rb").read(); d2 = open(b, "rb").read()
    except OSError:
        return 1.0
    n = max(len(d1), len(d2))
    if n == 0:
        return 1.0
    m = min(len(d1), len(d2))
    diff = sum(1 for i in range(m) if d1[i] != d2[i]) + abs(len(d1) - len(d2))
    return diff / n


def scene_diff(a, b):
    """축소 그레이스케일 평균절대차. 정적 장면 Pi캠 실측 0.7~0.9, 물체 투입시 수십.
    cv2 없으면 바이트 frac로 대체."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return frac(a, b) * 100.0
    try:
        ga = cv2.imread(a, cv2.IMREAD_GRAYSCALE)
        gb = cv2.imread(b, cv2.IMREAD_GRAYSCALE)
        if ga is None or gb is None or ga.shape != gb.shape:
            return 999.0
        sa = cv2.resize(ga, (64, 64)).astype("float32")
        sb = cv2.resize(gb, (64, 64)).astype("float32")
        return float(abs(sa - sb).mean())
    except Exception:
        return 999.0
def iou(a, b):
    ax1, ay1, ax2, ay2 = a[:4]; bx1, by1, bx2, by2 = b[:4]
    w = max(0, min(ax2, bx2) - max(ax1, bx1)); h = max(0, min(ay2, by2) - max(ay1, by1))
    i = w * h; u = (ax2 - ax1) * (ay2 - ay1) + (bx2 - bx1) * (by2 - by1) - i
    return i / u if i > 0 and u > 0 else 0.0
def load_boxes_for(still_dir, pid):
    # detect가 발행한 run_id 기준 boxes를 찾는다 (run.json → 폴백: pid명 → 최신)
    cands = [os.path.join(still_dir, "boxes.%s.json" % pid)]
    try:
        run = json.load(open(os.path.join(still_dir, "run.json")))
        rid = run.get("run_id")
        if rid:
            cands.insert(0, os.path.join(still_dir, "boxes.%s.json" % rid))
    except (OSError, ValueError):
        pass
    for p in cands:
        b = load_boxes(p)
        if b:
            return b
    return load_boxes(cands[0])


def load_boxes(p):
    try:
        d = json.load(open(p))
        b = d.get("boxes", d) if isinstance(d, dict) else d
        return [x.get("bbox", x) if isinstance(x, dict) else x for x in b]
    except (OSError, ValueError):
        return []
def acquire(pid, a):
    dst = os.path.join(a.still_dir, "still.%s.jpg" % pid)
    try:
        if a.file:
            shutil.copyfile(a.file, dst)
        elif a.cam_server:
            # camera_server(AI캠 sole holder) 프로토콜: req -> done의 still 복사
            req = "/tmp/cam_req.%s.json" % pid
            done = "/tmp/cam_done.%s.json" % pid
            try:
                with open(req, "w") as f:
                    json.dump({"id": pid}, f)
                t0 = time.time()
                still = None
                while time.time() - t0 < 15:
                    if os.path.isfile(done):
                        try:
                            still = json.load(open(done)).get("still")
                        except ValueError:
                            still = None
                        break
                    time.sleep(0.2)
                if still and os.path.isfile(still):
                    shutil.copyfile(still, dst)
            finally:
                for p in (req, done):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        elif a.queue_dir:
            q = os.path.join(a.queue_dir, pid + ".req")
            open(q, "w").write(pid)
            t0 = time.time()
            while time.time() - t0 < 10:
                if os.path.isfile(dst) and os.path.getsize(dst) > 0:
                    break
                time.sleep(0.2)
        else:
            # AI카메라(imx500, camera 0) 고정. 일반캠(imx708=1) 사용 금지.
            subprocess.run(["rpicam-still", "-n", "-t", "1", "--camera", "0",
                            "-o", dst], timeout=10, check=True)
        if not os.path.isfile(dst) or os.path.getsize(dst) == 0:
            return None
        return dst
    except (OSError, subprocess.SubprocessError):
        return None
def judge(a, pid):
    try:
        p = subprocess.run(a.pipe_cmd, capture_output=True,
                           text=True, timeout=a.sub_s)
        for ln in (p.stdout or "").splitlines():
            if ln.startswith("RESULT"):
                return p.returncode, ln.strip()
        if p.returncode == 4:
            # verdict HOLD(미저장): EMPTY로 위장하지 말고 HOLD로 전달 (재시도 정책용).
            return p.returncode, "RESULT decision=HOLD accountable=false"
        return p.returncode, "RESULT decision=EMPTY_NOVEL accountable=false"
    except subprocess.TimeoutExpired:
        return 2, "RESULT decision=HOLD accountable=false reason=timeout"
    except OSError as e:
        return 2, "RESULT decision=HOLD accountable=false reason=%s" % e
def nx(dev, msg, last_try):
    # Nextion 표시는 run_pipe(nextion_flow)가 전담. 여기서 시리얼에
    # 텍스트를 직접 쓰면(종결자 없는 평문) 화면 명령 파서가 깨진다.
    # dev 인자는 호환용으로만 유지, 실제 전송 없음.
    print("[NEXTION] %s" % msg, flush=True)
    return last_try


def display(dev, fn_name, *args):
    """Nextion 페이지 전환 (CHANGE 즉시 고민 표시용). 실패 무시.
    dev가 None(--no-nextion)이면 호출 안 함."""
    if dev is None:
        return
    try:
        import sys as _sys
        _here = os.path.dirname(os.path.abspath(__file__))
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        import nextion_flow as _NF
        # --nextion 포트를 nextion_flow에 반영 (기본 /dev/ttyUSB0).
        try:
            _NF.PORT = dev
        except Exception:
            pass
        _fn = getattr(_NF, fn_name, None)
        if _fn is not None:
            _fn(*args)
    except Exception:
        pass
def main():
    # 단일 인스턴스 보장: 중복 루프는 락/매니페스트를 밟는다 (2026-12-04 교훈).
    import fcntl
    _lockf = open("/tmp/fb_loop.lock", "w")
    try:
        fcntl.flock(_lockf, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("ALREADY_RUNNING exit", flush=True)
        return
    ap = argparse.ArgumentParser()
    ap.add_argument("--still-dir", default="/tmp/fb")
    ap.add_argument("--outbox-dir", default="/tmp/fb_outbox")
    ap.add_argument("--file", default=None, help="local file input (no camera)")
    ap.add_argument("--queue-dir", default=None, help="Pi camera_server ID queue")
    ap.add_argument("--cam-server", action="store_true",
                    help="camera_server 프로토콜 사용 (/tmp/cam_req.<id>.json -> "
                         "cam_done.<id>.json, AI캠 sole holder와 충돌 없음)")
    ap.add_argument("--pipe-cmd", nargs="+",
                      default=[sys.executable,
                               os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "run_pipe.py")])
    ap.add_argument("--nextion", default="/dev/ttyUSB0")
    ap.add_argument("--no-nextion", action="store_true")
    ap.add_argument("--interval", type=float, default=TICK)
    ap.add_argument("--fill-only", action="store_true",
                    help="fill 체크만 (verdict 생략, 일반통용)")
    ap.add_argument("--camera-trigger", action="store_true",
                    help="로드셀 없이 10초 촬영+이전사진 비교로 파이프라인 기동. "
                         "boxes 사전게이트 생략, run_pipe가 detect부터 수행.")
    ap.add_argument("--ticks", type=int, default=0)
    ap.add_argument("--low-batt", action="store_true")
    ap.add_argument("--night", action="store_true")
    ap.add_argument("--sub-s", type=float, default=20,
                    help="run_pipe subprocess 제한 (정상 ~7초, 초과시 HOLD후 다음틱)")
    a = ap.parse_args()
    os.makedirs(a.still_dir, exist_ok=True); os.makedirs(a.outbox_dir, exist_ok=True)
    itv = 20.0 if a.low_batt else (30.0 if a.night else a.interval)
    if itv != a.interval:
        print("BATTERY_DUTY interval=%.0f (log 명시)" % itv, flush=True)
    dev = None if a.no_nextion else a.nextion; n = 0
    prev, pcls, pbox, fails, nxl = None, None, None, 0, 0.0
    while True:
        t0 = time.time(); pid = "fb-%d" % int(t0)
        cur = acquire(pid, a)
        if cur is None:
            fails += 1
            print("TICK %s NO_STILL(6) prev 유지" % pid, flush=True)
            if fails >= 3:
                open(os.path.join(a.outbox_dir, "NEEDS_REVIEW"), "a").write(pid + " no-still x3\n")
        else:
            fails = 0
            fill = fill_of(cur)
            if a.fill_only:
                if fill is not None and fill >= 50:
                    lvl = "FULL" if fill >= 80 else "HALF"
                    print("FILL_%s %s pct=%.1f" % (lvl, pid, fill), flush=True)
                else:
                    print("TICK %s fill=%.1f" % (pid, fill if fill is not None else -1), flush=True)
                prev = cur
            elif prev is None:
                prev = cur
                print("TICK %s prev 초기화" % pid, flush=True)
            else:
                # camera-trigger: 화소 기반 장면차로 게이트 (바이트 비교는 JPEG 노이즈에 항상 발화)
                if a.camera_trigger:
                    f = scene_diff(prev, cur)
                    if f < IMG_DIFF_T:
                        print("TICK %s STATIC diff=%.2f skip" % (pid, f), flush=True)
                        nxl = nx(dev, "변화 없음(대기)", nxl)
                        prev = cur
                        skip_judge = True
                    else:
                        print("TICK %s CHANGE diff=%.2f" % (pid, f), flush=True)
                        display(dev, "show_processing")
                        skip_judge = False
                    boxes = []
                else:
                    f = frac(prev, cur)
                    boxes = load_boxes_for(a.still_dir, pid)
                    skip_judge = False
                    if f > 0.90 and not boxes:
                        print("TICK %s DISTURBANCE frac=%.3f prev 동결" % (pid, f), flush=True)
                        skip_judge = True
                    elif f < MASK_T:
                        print("TICK %s TRUE_EMPTY frac=%.4f skip" % (pid, f), flush=True)
                        nxl = nx(dev, "변화 없음(대기)", nxl)
                        skip_judge = True
                    elif not boxes:
                        print("TICK %s IoU 스킵 boxes=0" % pid, flush=True)
                        nxl = nx(dev, "변화 없음(대기)", nxl)
                        skip_judge = True
                if not skip_judge:
                    ec, res = judge(a, pid)
                    if ec == 5:
                        print("TICK %s LOCK_BUSY(5) 다음tick 재시도" % pid, flush=True)
                    elif "COMMITTED" in res and ("true" in res or "True" in res):
                        cls = res
                        boxes = load_boxes_for(a.still_dir, pid)
                        if pcls == cls and pbox and boxes and iou(pbox, boxes[0]) > COOL_IOU:
                            print("DUPLICATE_SUPPRESSED %s" % pid, flush=True)
                            nxl = nx(dev, res, nxl)
                        else:
                            print("%s %s" % (pid, res), flush=True)
                            fill = fill_of(cur)
                            ob = {"id": pid, "result": res, "fill_pct": fill}
                            try:
                                _obt = os.path.join(a.outbox_dir, "outbox.%s.json.tmp" % pid)
                                with open(_obt, "w") as _of:
                                    _of.write(json.dumps(ob) + "\n")
                                os.replace(_obt, os.path.join(a.outbox_dir, "outbox.%s.json" % pid))
                            except OSError as _oe:
                                print("OUTBOX_SKIP %s: %s" % (pid, _oe), flush=True)
                            if fill is not None and fill >= 50:
                                lvl = "FULL" if fill >= 80 else "HALF"
                                print("FILL_%s %s pct=%.1f" % (lvl, pid, fill), flush=True)
                            nxl = nx(dev, res, nxl)
                            prev, pcls, pbox = cur, cls, (boxes[0] if boxes else None)
                    else:
                        print("TICK %s %s 저장없음" % (pid, res), flush=True)
                        nxl = nx(dev, "변화 없음(대기)", nxl)
                        if a.camera_trigger:
                            prev = cur
        dt = time.time() - t0
        if dt > WORK_LIM:
            print("TICK %s overtime %.1fs discard" % (pid, dt), flush=True)
        try:
            files = sorted(os.listdir(a.still_dir))
            if len(files) > 200:
                for fn in files[: len(files) - 200]:
                    if fn.startswith("still."):
                        os.remove(os.path.join(a.still_dir, fn))
        except OSError:
            pass
        n += 1
        if a.ticks and n >= a.ticks: break
        time.sleep(max(2.0, itv - (time.time() - t0)))
if __name__ == "__main__":
    main()
