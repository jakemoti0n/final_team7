#!/usr/bin/env python3
"""Single-HX711 summed-weight trigger; all weight values are grams.

README -- copy/setup/run order (on the host, then on the Pi):
  1. scp -r pipe_7_trigger automaton@PI:/home/automaton/pipe/7_trigger
     (Create /home/automaton/pipe first; destination must not already contain
     an extra nested pipe_7_trigger directory.)
  2. On Pi: sudo apt install python3-lgpio
     Use a venv with --system-site-packages, or install lgpio into venv_onnx.
     lgpio is the sole external dependency; no RPi.GPIO is used.
  3. Edit config.json: BCM pins, gpiochip (Pi5 commonly 4, some kernels 0),
     gain, SPS (must match the physical RATE pin), polarity and paths.
     A single HX711 A input reads the electrically summed load cells.
  4. cd /home/automaton/pipe/7_trigger
     /home/automaton/venv_onnx/bin/python calibrate.py --mass-g 1000
     Follow empty-bin / known-mass prompts, then remove the reference mass.
  5. /home/automaton/venv_onnx/bin/python weight_trigger.py

No startup tare: missing state/calibration is an error. Automatic tare is
allowed ONLY near the calibrated empty zero after five stable seconds.
Tare is armed only after a nonempty reading in this boot, never at startup.
Calibration is an explicit operator assertion that the bin is empty.

SCK uses direct lgpio bit banging, with NO sleep while HIGH. Signals are
blocked during each pulse, and the pipeline runs in a separate process,
so another Python thread cannot hold the GIL with SCK left HIGH. A pulse
whose entire write-HIGH/write-LOW interval reaches 50us invalidates the
conversion and stops the daemon; power-cycle HX711 before restarting after
this fault. No such sample can trigger/account/tare. Linux is not hard
real-time: this detects an overrun, it cannot undo a physical long pulse.
Verify HIGH <50us with a logic analyser under load on the target Pi. A
strict physical upper bound needs a real-time/hardware clock source;
ordinary Python/Linux GPIO cannot guarantee that bound.

Pipeline contract: detect atomically publishes /tmp/run.json containing a
new run_id and t_capture, plus boxes.<run_id>.json and still.<run_id>.jpg.
verdict consumes that manifest. Both commands must succeed; manifest and
artifact identities are checked before/after verdict. All OTHER launchers
must also hold paths.pipeline_lock across the pair to prevent a competing
manifest writer. This is an orchestration lock, NOT the scripts' own flock
(holding their internal flock here would deadlock the children).
PIPE_RUN_ID is supplied to verdict for consumers supporting an explicit ID.
With unmodified external scripts, manifest locking is the binding contract.
Crash during verdict may retry a capture (at-least-once, not exactly-once).
The captured weight is sampled immediately before detect is launched;
additions during either subprocess remain pending for another capture.
"""

import argparse
from collections import deque
from contextlib import contextmanager
import fcntl
import json
import logging
import math
import multiprocessing
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import tempfile
import time

if __package__:
    from .pair_capture import (build_pair_manifest, check_pair_id,
                               new_pair_id, pair_paths)
    from .report_post import build_summary
else:
    from pair_capture import (build_pair_manifest, check_pair_id,
                              new_pair_id, pair_paths)
    from report_post import build_summary
_PAIR_HELPERS = True


LOG = logging.getLogger("weight_trigger")
DEFAULT_CONFIG = Path(__file__).with_name("config.json")


def atomic_json(path, data):
    """Durably replace JSON without exposing a partially written state."""
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def load_config(path):
    """Read and validate the supported BCM/A-channel operating contract."""
    with open(path) as stream:
        config = json.load(stream)
    gpio = config["gpio"]
    trigger = config["trigger"]
    if (gpio["numbering"] != "BCM" or gpio["channel"] != "A"
            or gpio["gain"] not in (64, 128)
            or gpio["sps"] not in (10, 80)
            or gpio["polarity"] not in (-1, 1)):
        raise ValueError("Require BCM, channel A, gain 64/128, SPS 10/80")
    if (gpio["dout"] == gpio["sck"]
            or not all(isinstance(gpio[key], int) and 0 <= gpio[key] <= 27
                       for key in ("dout", "sck"))):
        raise ValueError("Distinct BCM GPIO 0..27 pins required")
    dual = ("dout2" in gpio) or ("sck2" in gpio)
    if dual:
        if (not all(isinstance(gpio[key], int) and 0 <= gpio[key] <= 27
                    for key in ("dout2", "sck2"))
                or len({gpio["dout"], gpio["sck"],
                        gpio["dout2"], gpio["sck2"]}) != 4):
            raise ValueError("Dual HX711 needs dout2/sck2: 4 distinct pins")
    if not (1 <= gpio["clock_high_us"] < 50
            and gpio["clock_low_us"] >= 1):
        raise ValueError("SCK HIGH must be in [1, 50) microseconds")
    positive = [v for v in list(trigger.values())
                + list(config["timeouts"].values())
                if not isinstance(v, bool)]
    positive += [config["calibration"]["samples"]]
    if any(not math.isfinite(x) or x <= 0 for x in positive):
        raise ValueError("Timing, thresholds and samples must be positive")
    if (trigger["T_off_g"] >= trigger["T_on_g"]
            or trigger["overweight_off_g"] >= trigger["overweight_on_g"]
            or trigger["poll_hz"] > gpio["sps"]
            or trigger["average_samples"] != 5):
        raise ValueError("Invalid hysteresis, poll rate or five-sample mean")
    if not isinstance(trigger.get("pair_enabled", False), bool):
        raise ValueError("pair_enabled must be true/false")
    for key, value in config["paths"].items():
        if key == "model_dirs":
            if (not isinstance(value, list) or not value
                    or not all(isinstance(v, str) and Path(v).is_absolute()
                                for v in value)):
                raise ValueError("model_dirs must be a non-empty list of "
                                 "absolute paths")
            continue
        if not Path(value).is_absolute():
            raise ValueError("Absolute path required: " + key)
    scale = config["calibration"]["counts_per_g"]
    sigma = config["calibration"]["sigma_f_g"]
    if (scale is not None and (not math.isfinite(scale) or scale <= 0)
            or not math.isfinite(sigma) or sigma < 0):
        raise ValueError("Invalid counts_per_g or sigma_f_g")
    return config


def load_state(path):
    """Require an explicitly calibrated zero; never invent one on startup."""
    with open(path) as stream:
        state = json.load(stream)
    for key in ("empty_zero", "accounted_weight", "pending"):
        if not math.isfinite(state[key]):
            raise ValueError("Invalid state field: " + key)
    captured = state["captured_weight"]
    if captured is not None and not math.isfinite(captured):
        raise ValueError("Invalid captured_weight")
    return state


@contextmanager
def exclusive_lock(path, timeout=0):
    """Hold an advisory flock without unlinking the lock inode on release."""
    with open(path, "a+") as stream:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Lock busy: " + str(path))
                time.sleep(0.01)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


class ClockTimingError(ValueError):
    """A GPIO pulse exceeded the conservative HX711 timing budget."""


class HX711:
    """Read signed 24-bit A-channel values using Pi5-compatible lgpio."""

    def __init__(self, config):
        """Claim the configured GPIO chip and establish the selected A gain."""
        import lgpio

        self.io = lgpio
        self.gpio = config["gpio"]
        self.timeouts = config["timeouts"]
        self.blocked_signals = signal.valid_signals() - {
            signal.SIGKILL, signal.SIGSTOP}
        if "dout2" in self.gpio:
            self.pairs = [(self.gpio["sck"], self.gpio["dout"]),
                          (self.gpio["sck2"], self.gpio["dout2"])]
        else:
            self.pairs = [(self.gpio["sck"], self.gpio["dout"])]
        self.handle = lgpio.gpiochip_open(self.gpio["chip"])
        try:
            for sck, dout in self.pairs:
                lgpio.gpio_claim_output(self.handle, sck, 0)
                lgpio.gpio_claim_input(self.handle, dout)
            self.read_conversion()  # Discard startup; select A/gain.
        except BaseException:
            self.close()
            raise

    def close(self):
        """Leave SCK LOW and release the GPIO chip."""
        try:
            for sck, _ in self.pairs:
                self.io.gpio_write(self.handle, sck, 0)
        finally:
            self.io.gpiochip_close(self.handle)

    def clock(self, sck=None, dout=None):
        """Bit-bang one short pulse and reject any measured timing overrun."""
        if sck is None:
            sck, dout = self.pairs[0]
        pin = sck
        old_mask = signal.pthread_sigmask(
            signal.SIG_BLOCK, self.blocked_signals)
        started = time.perf_counter_ns()
        try:
            try:
                self.io.gpio_write(self.handle, pin, 1)
                until = (time.perf_counter_ns()
                         + self.gpio["clock_high_us"] * 1000)
                while time.perf_counter_ns() < until:
                    pass
            finally:
                self.io.gpio_write(self.handle, pin, 0)
                elapsed = time.perf_counter_ns() - started
        finally:
            signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
        if elapsed >= 50000:
            raise ClockTimingError(f"SCK pulse budget exceeded: {elapsed}ns")
        # Sleeping is safe ONLY with SCK LOW; use a short spin for throughput.
        until = time.perf_counter_ns() + self.gpio["clock_low_us"] * 1000
        while time.perf_counter_ns() < until:
            pass
        return self.io.gpio_read(self.handle, dout)

    def read_raw(self):
        """Return one conversion after startup has selected channel A/gain.

        Dual-HX711 wiring sums both modules; single wiring reads one.
        """
        total = 0
        for sck, dout in self.pairs:
            total += self.read_conversion(sck, dout)
        return total

    def read_conversion(self, sck=None, dout=None):
        """Wait for DRDY, shift 24 bits, and clock A128 (25) or A64 (27)."""
        if sck is None or dout is None:
            sck, dout = self.pairs[0]
        deadline = time.monotonic() + self.timeouts["hx711_ready_s"]
        while self.io.gpio_read(self.handle, dout):
            if time.monotonic() >= deadline:
                raise TimeoutError("HX711 not ready; check wiring/RATE")
            time.sleep(0.0005)
        value = 0
        for _ in range(24):
            value = (value << 1) | self.clock(sck, dout)
        for _ in range(1 if self.gpio["gain"] == 128 else 3):
            self.clock(sck, dout)
        if value in (0x7fffff, 0x800000):
            raise ValueError("HX711 saturated")
        return value - (1 << 24) if value & (1 << 23) else value


def stability(history, now, config):
    """Return window range/trend stability and its noise-scaled tolerance."""
    trigger = config["trigger"]
    tolerance = max(trigger["stable_range_g"],
                    trigger["sigma_multiplier"]
                    * config["calibration"]["sigma_f_g"])
    if len(history) < 2:
        return False, tolerance
    # Keep the sample just BEFORE the boundary: a full one-second window.
    while len(history) > 2 and history[1][0] <= now - trigger["window_s"]:
        history.popleft()
    if history[-1][0] - history[0][0] < trigger["window_s"]:
        return False, tolerance
    times = [stamp - history[0][0] for stamp, _ in history]
    values = [weight for _, weight in history]
    mean_t = statistics.mean(times)
    mean_w = statistics.mean(values)
    denominator = sum((stamp - mean_t) ** 2 for stamp in times)
    slope = sum((stamp - mean_t) * (weight - mean_w)
                for stamp, weight in zip(times, values)) / denominator
    stable = (max(values) - min(values) <= tolerance
              and abs(slope) <= trigger["max_trend_g_s"])
    return stable, tolerance


def manifest_snapshot(config):
    """Validate the published run and return an immutable identity snapshot."""
    paths = config["paths"]
    manifest = Path(paths["run_manifest"])
    content = manifest.read_bytes()
    record = json.loads(content)
    run_id = record["run_id"]
    if not isinstance(run_id, str) or not re.fullmatch(r"[\w.-]+", run_id):
        raise ValueError("Unsafe or missing run_id")
    if not math.isfinite(float(record["t_capture"])):
        raise ValueError("Missing capture timestamp")
    artifacts = []
    for key in ("boxes_template", "still_template"):
        path = Path(paths[key].format(run_id=run_id))
        stat = path.stat()
        if not path.is_file() or stat.st_size == 0:
            raise ValueError("Missing capture artifact: " + str(path))
        artifacts.append((str(path), stat.st_ino,
                          stat.st_size, stat.st_mtime_ns))
        if key == "boxes_template":
            json.loads(path.read_bytes())
    return record, (content, manifest.stat().st_mtime_ns, tuple(artifacts))


def run_command(command, config, stop, run_id=None, extra_env=None):
    """Run a process group with inherited logs; kill its tree on timeout.

    extra_env (e.g. {"PAIR_ID": ...}) is merged over os.environ for
    phase-aware detect scripts.
    """
    env = os.environ.copy()
    if run_id is not None:
        env["PIPE_RUN_ID"] = run_id
    if extra_env:
        env.update(extra_env)
    process = subprocess.Popen(
        command, cwd=config["paths"]["cwd"], env=env,
        start_new_session=True)
    deadline = time.monotonic() + config["timeouts"]["subprocess_s"]
    try:
        while process.poll() is None:
            if stop.wait(0.05):
                raise InterruptedError("Trigger stopping")
            if time.monotonic() >= deadline:
                raise TimeoutError("Subprocess timeout: " + command[-1])
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command)
    finally:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def read_outbox(config, run_id):
    """Read the verdict RESULT outbox for this exact run.

    Missing/stale outbox is a contract error (pending retained), never an
    implicit commit. Binds on run_id: a previous run's file must not satisfy
    the current attempt (mtime/content check via embedded id).
    """
    path = Path(config["paths"]["run_manifest"]).parent / f"outbox.{run_id}.json"
    try:
        payload = json.loads(path.read_bytes())
    except (OSError, ValueError) as e:
        raise ValueError(f"RESULT outbox missing/unreadable: {path}: {e}")
    if payload.get("id") != run_id:
        raise ValueError(f"RESULT outbox id mismatch: {payload.get('id')}")
    if not isinstance(payload.get("accountable"), bool):
        raise ValueError("RESULT outbox missing accountable flag")
    return payload


def run_pipeline(config, stop):
    """Run detect then verdict; return (run_id, accountable, decision)."""
    paths = config["paths"]
    with exclusive_lock(paths["pipeline_lock"],
                        config["timeouts"]["pipeline_lock_s"]):
        manifest = Path(paths["run_manifest"])
        previous = manifest.read_bytes() if manifest.exists() else None
        try:
            previous_id = (json.loads(previous).get("run_id")
                           if previous else None)
        except (ValueError, AttributeError):
            previous_id = None
        started = time.time()
        run_command([paths["python"], paths["detect"]], config, stop)
        record, snapshot = manifest_snapshot(config)
        if (record["run_id"] == previous_id
                or float(record["t_capture"]) < started - 1.0
                or float(record["t_capture"]) > time.time() + 1.0):
            raise ValueError("Detect did not publish a fresh run_id")
        if stop.is_set():
            raise InterruptedError("Trigger stopping before verdict")
        # Legacy single-run has no pair manifest: verdict must accept the
        # plain run.json contract explicitly.
        result = run_verdict_bounded(
            config, stop, record["run_id"],
            ["--tmpdir", str(tmpdir_of(config)),
             "--allow-legacy"] + verdict_model_args(config))
        after, after_snapshot = manifest_snapshot(config)
        if after["run_id"] != record["run_id"] or snapshot != after_snapshot:
            raise ValueError("run_id/artifacts changed during verdict")
        return {"run_id": record["run_id"],
                "accountable": result["accountable"],
                "decision": result.get("decision", "UNKNOWN")}


def run_verdict_bounded(config, stop, run_id: str, extra_args: list) -> dict:
    """Run verdict and return its RESULT dict, tolerating decided failures.

    verdict writes the outbox BEFORE exiting (even HOLD/exit 4), so a
    non-zero exit with a valid outbox is a *decided* non-commit — it joins
    the EMPTY/retry policy instead of the blind-failure path. Only a
    missing/corrupt outbox (or a crash before writing) is a true failure:
    the CalledProcessError propagates, pending is retained, and the EMPTY
    streak is untouched.
    """
    try:
        run_command([config["paths"]["python"], config["paths"]["verdict"]]
                    + extra_args, config, stop, run_id)
    except subprocess.CalledProcessError:
        pass  # outbox decides below; absent outbox re-raises there
    result = read_outbox(config, run_id)
    if result.get("id") != run_id or \
            not isinstance(result.get("accountable"), bool):
        raise ValueError(f"RESULT outbox invalid for {run_id}")
    return result


def detect_supports_phase(config) -> bool:
    """Probe detect --help for '--phase' (BEFORE/AFTER stills + PAIR_ID).

    Pi contract for phase-aware detect:
      --phase before + PAIR_ID env -> still.<PAIR>.before.jpg in TMPDIR
      --phase after  + PAIR_ID env -> still.<PAIR>.after.jpg + boxes.<PAIR>.after.json
    TMPDIR = dirname(paths.run_manifest). Legacy scripts ignore this;
    False here selects the legacy single-run pipeline.
    """
    try:
        probe = subprocess.run(
            [config["paths"]["python"], config["paths"]["detect"], "--help"],
            cwd=config["paths"]["cwd"], timeout=10,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return "--phase" in (probe.stdout or "")
    except (OSError, subprocess.SubprocessError):
        return False


def tmpdir_of(config) -> Path:
    return Path(config["paths"]["run_manifest"]).parent


def run_before_stage(config, stop, pair_id: str) -> dict:
    """Capture BEFORE still under the orchestration lock. No YOLO, no verdict."""
    check_pair_id(pair_id)
    paths = config["paths"]
    with exclusive_lock(paths["pipeline_lock"],
                        config["timeouts"]["pipeline_lock_s"]):
        if stop.is_set():
            raise InterruptedError("Stopping before BEFORE capture")
        env = os.environ.copy()
        env["PAIR_ID"] = pair_id
        process = subprocess.Popen(
            [paths["python"], paths["detect"], "--phase", "before"],
            cwd=paths["cwd"], env=env,
            start_new_session=True)
        deadline = time.monotonic() + config["timeouts"]["subprocess_s"]
        try:
            while process.poll() is None:
                if stop.wait(0.05):
                    raise InterruptedError("Trigger stopping")
                if time.monotonic() >= deadline:
                    raise TimeoutError("Subprocess timeout: detect --phase before")
            if process.returncode:
                raise subprocess.CalledProcessError(process.returncode,
                                                     [paths["detect"]])
        finally:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        still = pair_paths(str(tmpdir_of(config)), pair_id)["before_still"]
        st = Path(still).stat()
        if not Path(still).is_file() or st.st_size == 0:
            raise ValueError(f"BEFORE still missing: {still}")
        return {"stage": "before", "pair_id": pair_id,
                "still": str(still), "t_capture": time.time()}


def verdict_model_args(config) -> list:
    """--model-dir flags for verdict (retrain dir first when configured)."""
    default = [str(Path(config["paths"]["cwd"]) / "model")]
    return [flag for d in config["paths"].get("model_dirs", default)
            for flag in ("--model-dir", str(d))]


def run_after_stage(config, stop, pair: dict, weight_after: float,
                    forced: bool) -> dict:
    """Capture AFTER still+YOLO, publish pair manifest, run verdict.

    BEFORE slot is reused verbatim (never re-shot). Returns the verdict
    RESULT dict plus stage/pair_id for the settlement gate.
    """
    check_pair_id(pair["pair_id"])
    paths = config["paths"]
    tmpdir = str(tmpdir_of(config))
    with exclusive_lock(paths["pipeline_lock"],
                        config["timeouts"]["pipeline_lock_s"]):
        if stop.is_set():
            raise InterruptedError("Stopping before AFTER capture")
        run_command([paths["python"], paths["detect"], "--phase", "after"],
                    config, stop, pair["pair_id"] + ".a",
                    extra_env={"PAIR_ID": pair["pair_id"]})
        pp = pair_paths(tmpdir, pair["pair_id"])
        for key in ("before_still", "after_still", "after_boxes"):
            p = Path(pp[key])
            if not p.is_file() or p.stat().st_size == 0:
                raise ValueError(f"Missing pair artifact: {p}")
        manifest = build_pair_manifest(
            pair["pair_id"], pair["before"],
            {"run_id": pp["after_id"], "t_capture": time.time(),
             "still": str(pp["after_still"]),
             "boxes": str(pp["after_boxes"]),
             "weight_g": weight_after},
            float(weight_after) - float(pair["before"]["weight_g"]),
            forced_after=forced,
            degraded=list(pair.get("video_degraded", [])))
        atomic_json(Path(pp["pair_manifest"]), manifest)
        if stop.is_set():
            raise InterruptedError("Trigger stopping before verdict")
        result = run_verdict_bounded(
            config, stop, pp["after_id"],
            ["--tmpdir", str(tmpdir_of(config))]
            + verdict_model_args(config))
        # AFTER-compatible /tmp/run.json alias for external watchers.
        # NOTE: the alias run_id (<pair>.a) uses pair artifact names
        # (still.<pair>.after.jpg), NOT boxes.<run_id>.json — legacy-only
        # readers will fail cleanly on the missing files, not misread.
        alias = {"run_id": pp["after_id"],
                 "t_capture": manifest["after"]["t_capture"],
                 "pair_id": pair["pair_id"]}
        apath = Path(config["paths"]["run_manifest"])
        fd, tmp = tempfile.mkstemp(prefix="run.json.",
                                   dir=str(apath.parent))
        try:
            with os.fdopen(fd, "w") as stream:
                json.dump(alias, stream, indent=2, allow_nan=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, apath)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return {"stage": "after", "pair_id": pair["pair_id"],
                "run_id": pp["after_id"],
                "accountable": result["accountable"],
                "decision": result.get("decision", "UNKNOWN")}


def pipeline_worker(config, stop, connection, stage="single", payload=None):
    """Send a pipeline result to the polling process without using threads.

    stage 'single'   -> legacy run_pipeline(payload ignored).
    stage 'before'   -> run_before_stage(payload = pair_id).
    stage 'after'    -> run_after_stage(payload = dict(pair, weight_after, forced)).
    """
    try:
        if stage == "before":
            connection.send((True, run_before_stage(config, stop, payload)))
        elif stage == "after":
            connection.send((True, run_after_stage(
                config, stop, payload["pair"],
                payload["weight_after"], payload.get("forced", False))))
        else:
            connection.send((True, run_pipeline(config, stop)))
    except Exception as error:
        LOG.exception("CAPTURE_FAILED pending retained")
        connection.send((False, str(error)))
    finally:
        connection.close()


class WeightTrigger:
    """Maintain separate zero, accounted, pending and captured weight state."""

    def __init__(self, config, state):
        """Restore durable accounting without resetting the calibrated zero."""
        self.config = config
        self.state = state
        self.trigger = config["trigger"]
        self.raw = deque(maxlen=self.trigger["average_samples"])
        self.history = deque()
        self.on_since = None
        self.wait_since = None
        self.stable_since = None
        self.stable_anchor = None
        self.empty_since = None
        self.tare_armed = False
        self.over_since = None
        self.under_since = None
        self._suppress_logged = False
        self.overweight = state.get("overweight", False)
        self.last_over_log = state.get("last_overweight_log", 0.0)
        self.next_capture = (time.monotonic()
                             + self.trigger["minimum_interval_s"])
        # Spawn avoids inheriting the lgpio chip handle/native-library state.
        self.context = multiprocessing.get_context("spawn")
        # Optional video side-channel (N3): a zero-arg callable returning a
        # BGR frame or None. When absent, behavior is exactly weight-only.
        # When present, a ChangeDetector tracks visual change against the
        # last stable background and its flags ride into the pair manifest
        # (video_changed, video_degraded) — the weight gate stays authoritative.
        self.frame_provider = None
        self.change_detector = None
        self.video_changed = False
        self.video_degraded: list = []
        self.worker = None
        self.connection = None
        self.stop = self.context.Event()
        if state.get("inflight"):
            LOG.warning("INTERRUPTED_CAPTURE pending retained; will retry")
            state["inflight"] = False
            self.save()

    def save(self):
        """Atomically persist all accounting fields together."""
        atomic_json(self.config["paths"]["state"], self.state)

    def _new_event_blocked(self) -> str | None:
        """Return a block reason if no NEW event may start, else None.

        OVERWEIGHT never blocks an already-open pair (it settles normally);
        it only stops fresh triggers. Callers log the reason at most once
        per arming episode via on_since gating.
        """
        if self.overweight and self.state.get("active_pair") is None:
            return "OVERWEIGHT"
        return None

    def reset_stability(self):
        """Require a new complete stable period after a gap/change/capture."""
        self.stable_since = None
        self.stable_anchor = None
        self.empty_since = None

    def set_frame_provider(self, get_frame):
        """Attach/detach the optional video side-channel (None to detach).

        Camera integration point: the daemon never requires frames, so Pi
        bring-up stays weight-only until a tested provider is plugged in.
        """
        if get_frame is None:
            self.frame_provider = None
            self.change_detector = None
            self.video_changed = False
            self.video_degraded = []
            return
        if __package__:
            from .change_capture import ChangeDetector
        else:
            from change_capture import ChangeDetector
        self.frame_provider = get_frame
        self.change_detector = ChangeDetector()
        self.video_changed = False
        self.video_degraded = []

    def poll_video(self, weight_now, now):
        """Advance the side-channel detector; never triggers alone."""
        if self.frame_provider is None or self.change_detector is None:
            return
        try:
            frame = self.frame_provider()
        except Exception:
            LOG.exception("VIDEO_PROVIDER failed; weight-only continues")
            self.frame_provider = None
            self.change_detector = None
            return
        if frame is None:
            return
        try:
            if self.change_detector.reference is None:
                self.change_detector.lock_reference(frame)
                return
            state = self.change_detector.update(frame)
        except Exception:
            # A bad frame must never take down weight sampling: drop the
            # side-channel (operator re-attaches a fixed provider).
            LOG.exception("VIDEO_PROCESSING failed; detaching side-channel")
            self.frame_provider = None
            self.change_detector = None
            return
        if state == "fire":
            self.video_changed = True
        elif state == "light" and "light_jump" not in self.video_degraded:
            self.video_degraded.append("light_jump")

    def reset_video_baseline(self, frame=None):
        """Re-lock the video background (tare/removal/new pair)."""
        if self.change_detector is None:
            return
        if frame is None:
            if self.frame_provider is None:
                return
            try:
                frame = self.frame_provider()
            except Exception:
                return
        if frame is not None:
            self.change_detector.lock_reference(frame)
            self.video_changed = False
            self.video_degraded = []

    def check_overweight(self, weight, now):
        """Apply 8kg/7.5kg two-second hysteresis and 60s log suppression."""
        trigger = self.trigger
        if weight > trigger["overweight_on_g"]:
            if self.over_since is None:
                self.over_since = now
        else:
            self.over_since = None
        if weight < trigger["overweight_off_g"]:
            if self.under_since is None:
                self.under_since = now
        else:
            self.under_since = None
        before = self.overweight
        if (self.over_since is not None
                and now - self.over_since >= trigger["overweight_hold_s"]):
            self.overweight = True
        if (self.under_since is not None
                and now - self.under_since >= trigger["overweight_hold_s"]):
            self.overweight = False
        wall = time.time()
        log_due = (wall - self.last_over_log
                   >= trigger["overweight_log_interval_s"])
        if self.overweight and log_due:
            LOG.warning("OVERWEIGHT total_g=%.2f", weight)
            self.last_over_log = wall
            self.state["last_overweight_log"] = wall
            self.save()
        if before != self.overweight:
            self.state["overweight"] = self.overweight
            self.save()
            event = "OVERWEIGHT_ENTER" if self.overweight else "OVERWEIGHT_CLEAR"
            stamp = "%d-%06d-%d" % (int(wall),
                                    int(time.time_ns() % 1_000_000),
                                    os.getpid())
            alert = {"event": event, "weight_g": weight,
                     "threshold_on_g": trigger["overweight_on_g"],
                     "threshold_off_g": trigger["overweight_off_g"],
                     "hold_s": trigger["overweight_hold_s"],
                     "ts": wall, "overweight": self.overweight}
            apath = Path(self.config["paths"]["state"]).parent / (
                f"overweight-{stamp}.json")
            atomic_json(apath, alert)
            LOG.warning("%s total_g=%.2f file=%s", event, weight, apath)
            if not self.overweight:
                LOG.info("OVERWEIGHT_CLEAR total_g=%.2f", weight)

    MAX_EMPTY_ATTEMPTS = 3  # first EMPTY + 2 retries; then review, no absorb

    def publish_empty_summary(self, mean_raw):
        """Aggregate POST-confirmed outboxes since the last summary.

        Runs at EMPTY_TARE (bin emptied): summary covers sent/ only —
        pending/failed outboxes join a later summary once delivered.
        Marker last_summary.json gates the next window (no filename parsing).
        """
        paths = self.config["paths"]
        state_dir = Path(paths["state"]).parent
        outbox_dir = Path(paths["run_manifest"]).parent
        sent_dir = Path(self.config["report"].get("sent_dir",
                                                  str(outbox_dir / "sent")))
        marker_p = state_dir / "last_summary.json"
        try:
            marker = json.loads(marker_p.read_bytes())
            since_ts = float(marker.get("end_ts", 0.0))
            counted = frozenset(marker.get("last_ids", []))
        except (OSError, ValueError, TypeError):
            since_ts, counted = 0.0, frozenset()
            LOG.info("SUMMARY_NO_MARKER including all sent")
        stamp = "%d-%06d" % (int(time.time()),
                             int(time.time_ns() % 1_000_000))
        empty_info = {"summary_id": f"summary-{stamp}",
                      "ts": time.time(),
                      "empty_zero_counts": mean_raw}
        failed_dir = Path(self.config["report"].get("failed_dir",
                                                     str(outbox_dir / "failed")))
        try:
            summary, included = build_summary(sent_dir, since_ts, empty_info,
                                              state_dir, state_dir,
                                              counted_ids=counted,
                                              failed_dir=failed_dir)
        except Exception:
            LOG.exception("SUMMARY_BUILD_FAILED skipped")
            return
        spath = outbox_dir / f"{empty_info['summary_id']}.json"
        try:
            atomic_json(spath, summary)
        except OSError:
            LOG.exception("SUMMARY_WRITE_FAILED skipped")
            return
        try:
            atomic_json(marker_p, {"summary_id": empty_info["summary_id"],
                                  "end_ts": empty_info["ts"],
                                  "last_ids": included})
        except OSError:
            LOG.exception("SUMMARY_MARKER_FAILED ids=%d", len(included))
            return
        LOG.info("SUMMARY_OK id=%s results=%d committed=%d",
                 empty_info["summary_id"], summary["total_results"],
                 summary["committed"])

    def write_review(self, weight, decision, attempt, blocking=True):
        """Persist NEEDS_REVIEW next to the state file (audit, not log-only).

        blocking=True (EMPTY cap) also sets the needs_review hold state.
        blocking=False (CARRYOVER) files the audit record only — the new
        event must not inherit the old event's hold.
        """
        review = {"decision": decision, "attempt": f"{attempt}/3",
                  "weight_g": weight,
                  "accounted_g": self.state.get("accounted_weight"),
                  "captured_g": self.state.get("captured_weight"),
                  "ts": time.time()}
        stamp = "%d-%06d-%d" % (int(time.time()),
                                int(time.time_ns() % 1_000_000),
                                os.getpid())
        path = Path(self.config["paths"]["state"]).parent / (
            f"review-{stamp}.json")
        atomic_json(path, review)
        if blocking:
            self.state["needs_review"] = str(path)
            self.state["review_weight_g"] = weight
        LOG.warning("NEEDS_REVIEW %s", path)

    def finish_before(self, result, weight, now):
        """Store the BEFORE half of a pair; settle-then-AFTER follows.

        No accounting here — the event is only settled by the AFTER verdict.
        """
        pair_id = result["pair_id"]
        self.state["active_pair"] = {
            "pair_id": pair_id,
            "before": {"run_id": pair_id + ".b",
                       "still": result["still"],
                       "weight_g": self.state.get("captured_weight", weight),
                       "t_capture": result["t_capture"]},
            "attempt": 0,
            "settle_since": now,
            # Video side-channel snapshot: independent observation that the
            # visual scene changed (or degraded) around the trigger.
            "video_changed": bool(getattr(self, "video_changed", False)),
            "video_degraded": list(getattr(self, "video_degraded", [])),
        }
        self.state["empty_ref_weight"] = weight
        self.save()
        LOG.info("PAIR_BEFORE_OK pair=%s still=%s", pair_id,
                 result["still"])

    def finish_capture(self, weight, now):
        """Commit captured weight only for accountable RESULTS.

        Stage 'before' stores the pair and re-arms for post-BEFORE settling
        (no accounting). Stage 'after'/legacy applies the settlement gate:
        EMPTY/HOLD (accountable=false) never advances accounted_weight.
        Exit 2/3/4/5 failures do not touch the EMPTY streak.
        """
        if self.worker is None or self.worker.is_alive():
            return
        self.worker.join()
        try:
            success, result = self.connection.recv()
        except EOFError:
            success, result = False, "Pipeline worker exited without a result"
        self.connection.close()
        if success and isinstance(result, dict) \
                and result.get("stage") == "before":
            self.finish_before(result, weight, now)
        elif success and isinstance(result, dict) \
                and result.get("accountable"):
            if result.get("stage") == "after":
                # Settle the AFTER-fire weight, not the completion sample:
                # anything added during capture/detect/verdict stays pending.
                self.state["captured_weight"] = self.state.get(
                    "after_fire_weight_g", weight)
            if int(self.state.get("empty_streak", 0)) > 0:
                LOG.warning("COMMIT_ABSORBS_UNRESOLVED streak=%s "
                            "captured_g=%.2f — prior EMPTY weight is settled "
                            "together (per-event ledger is a known gap)",
                            self.state.get("empty_streak"),
                            self.state["captured_weight"])
            self.state["accounted_weight"] = self.state["captured_weight"]
            self.state["last_run_id"] = result.get("run_id")
            self.state["empty_streak"] = 0
            self.state["refire_floor_g"] = None
            self.state["active_pair"] = None
            LOG.info("ACCOUNTED run_id=%s captured_g=%.2f",
                     result.get("run_id"), self.state["captured_weight"])
        elif success and isinstance(result, dict):
            streak = int(self.state.get("empty_streak", 0)) + 1
            self.state["empty_streak"] = streak
            self.state["empty_ref_weight"] = weight
            if self.state.get("active_pair") is not None:
                self.state["active_pair"]["attempt"] = streak
            if streak >= self.MAX_EMPTY_ATTEMPTS:
                self.write_review(weight, result.get("decision"),
                                  streak)
                # Suppress further auto-fire until a removal re-baselines.
                # (inf is not JSON-serializable; use the review flag.)
                self.state["refire_floor_g"] = None
                self.state["active_pair"] = None
            else:
                self.state["refire_floor_g"] = (
                    weight + self.trigger["T_on_g"])
                # Restart the settle window so the retry re-stabilizes
                # (settle_since is not frozen at BEFORE time) and mark the
                # pair attempt for the forced/evidence trail.
                if self.state.get("active_pair") is not None:
                    self.state["active_pair"]["settle_since"] = now
                # Pair retry re-shoots AFTER (same BEFORE) on re-stabilization
                # without requiring new increase; the floor above gates only
                # NEW pairs. Total attempts still capped at 3 by the streak.
            LOG.warning("EMPTY_RETAINED decision=%s attempt=%d/3 "
                        "pending kept", result.get("decision"), streak)
        else:
            self.state["active_pair"] = None
            LOG.error("CAPTURE_FAILED pending retained: %s", result)
        self.state["inflight"] = False
        self.state["pending"] = max(
            0.0, weight - self.state["accounted_weight"])
        self.save()
        self.worker = None
        self.connection = None
        self.on_since = None
        self.wait_since = None
        self.reset_stability()
        self.history.clear()
        self.next_capture = now + max(self.trigger["minimum_interval_s"],
                                      self.config["timeouts"]["retry_s"])

    def sample(self, raw, now):
        """Filter a sample and advance stability, tare and capture."""
        self.raw.append(raw)
        if len(self.raw) < self.raw.maxlen:
            return
        mean_raw = statistics.mean(self.raw)
        calibration = self.config["calibration"]
        weight = ((mean_raw - self.state["empty_zero"])
                  * self.config["gpio"]["polarity"]
                  / calibration["counts_per_g"])
        self.finish_capture(weight, now)
        self.check_overweight(weight, now)
        self.poll_video(weight, now)
        self.history.append((now, weight))
        stable, tolerance = stability(self.history, now, self.config)
        if (not stable or (self.stable_anchor is not None
                           and abs(weight - self.stable_anchor) > tolerance)):
            self.reset_stability()
        elif self.stable_since is None:
            self.stable_since = now
            self.stable_anchor = weight

        # Reconcile removals only while idle and stable, never while capturing.
        # A removal ends any open pair: the BEFORE background no longer
        # matches the bin, so AFTER would compare against a stale reference.
        removed = (weight < self.state["accounted_weight"]
                   - self.trigger["T_off_g"])
        if self.worker is None and stable and removed:
            if self.state.get("active_pair") is not None:
                LOG.warning("PAIR_ABANDONED_ON_REMOVAL pair=%s",
                            self.state["active_pair"].get("pair_id"))
                self.state["active_pair"] = None
            self.reset_video_baseline()
            self.state["accounted_weight"] = max(0.0, weight)
            self.state["empty_streak"] = 0
            self.state["refire_floor_g"] = None
            self.state["needs_review"] = None
            self.state["review_weight_g"] = None
        self.state["pending"] = max(
            0.0, weight - self.state["accounted_weight"])
        self.save()
        if self.worker is not None:
            return

        if abs(weight) > self.trigger["T_off_g"]:
            self.tare_armed = True
        if (self.tare_armed and abs(weight) <= self.trigger["T_off_g"]
                and stable):
            if self.empty_since is None:
                self.empty_since = now
            if now - self.empty_since >= self.trigger["empty_stable_s"]:
                self.state.update(empty_zero=mean_raw, accounted_weight=0.0,
                                  pending=0.0, captured_weight=None,
                                  empty_streak=0, refire_floor_g=None,
                                  needs_review=None, review_weight_g=None)
                self.save()
                LOG.info("EMPTY_TARE zero_counts=%.3f", mean_raw)
                self.publish_empty_summary(mean_raw)
                self.reset_video_baseline()
                self.raw.clear()
                self.history.clear()
                self.reset_stability()
                self.tare_armed = False
                self.on_since = None
                self.wait_since = None
                return
        else:
            self.empty_since = None

        pending = self.state["pending"]
        floor = self.state.get("refire_floor_g")
        if self.state.get("needs_review"):
            reopen_at = float(self.state.get("review_weight_g", 0.0)
                              + self.trigger["T_on_g"])
            if weight >= reopen_at:
                # Fresh cumulative increase after review: treat as a new
                # event (old review file retained for audit). Without this,
                # post-review additions would never fire until a removal.
                LOG.warning("REVIEW_REOPEN weight_g=%.2f", weight)
                self.state["needs_review"] = None
                self.state["review_weight_g"] = None
                self.state["empty_streak"] = 0
                self.state["refire_floor_g"] = None
            else:
                # Post-cap hold: no auto-fire until removal or new event.
                self.on_since = None
                self.wait_since = None
        if self.state.get("needs_review") is None and floor is not None \
                and weight < float(floor):
            # EMPTY hold: refire only on fresh cumulative increase.
            self.on_since = None
            self.wait_since = None
        elif pending <= self.trigger["T_off_g"]:
            self.on_since = None
            self.wait_since = None
        elif self.wait_since is None:
            blocked = self._new_event_blocked()
            if blocked is not None:
                # Fresh triggers held (e.g. OVERWEIGHT); open pairs still
                # settle via maybe_launch_pair_after below.
                if not self._suppress_logged:
                    LOG.warning("TRIGGER_SUPPRESSED reason=%s pending_g=%.2f",
                                blocked, pending)
                    self._suppress_logged = True
                self.on_since = None
                self.wait_since = None
            elif pending >= self.trigger["T_on_g"]:
                self._suppress_logged = False
                if self.on_since is None:
                    self.on_since = now
                if now - self.on_since >= self.trigger["on_hold_s"]:
                    self.wait_since = now
                    self.reset_stability()
                    if self.config.get("_supports_phase") \
                            and self.state.get("active_pair") is None \
                            and self.worker is None:
                        # Pair flow: BEFORE fires immediately on trigger;
                        # AFTER waits for post-BEFORE stability below.
                        self.launch_pair_before(weight, now, pending)
                        return
            else:
                self.on_since = None
        if self.wait_since is None:
            pair = self.state.get("active_pair")
            if pair is not None and self.worker is None \
                    and self.config.get("_supports_phase"):
                self.maybe_launch_pair_after(weight, now)
            return
        if now - self.wait_since >= self.trigger["stability_timeout_s"] \
                and not (self.state.get("active_pair") is not None
                         and self.config.get("_supports_phase")):
            # Pair flow owns its settle timeout (settle_since); the legacy
            # trigger timeout must not reset post-BEFORE stability.
            LOG.warning("STABILITY_TIMEOUT pending_g=%.2f retained", pending)
            self.on_since = None
            self.wait_since = None
            self.reset_stability()
            self.next_capture = now + self.config["timeouts"]["retry_s"]
            return
        if (self.stable_since is not None
                and now - self.stable_since >= self.trigger["stable_hold_s"]
                and now >= self.next_capture):
            if self._new_event_blocked() is not None:
                # Matches the arming gate: no fresh launches while blocked.
                pass
            elif self.config.get("_supports_phase") and \
                    self.state.get("active_pair") is None \
                    and self.worker is None:
                self.launch_pair_before(weight, now, pending)
                return
            elif not self.config.get("_supports_phase"):
                self.launch_legacy(weight, now, pending)
                return
            # Pair settling: fall through to maybe_launch below.
        pair = self.state.get("active_pair")
        if pair is not None and self.worker is None \
                and self.config.get("_supports_phase"):
            self.maybe_launch_pair_after(weight, now)

    def launch_legacy(self, weight, now, pending):
        """Legacy single detect->verdict pipeline (pre---phase detect)."""
        self.state["captured_weight"] = weight
        self.state["inflight"] = True
        self.video_changed = False
        self.video_degraded = []
        self.save()
        LOG.info("CAPTURE_START captured_g=%.2f pending_g=%.2f",
                 weight, pending)
        self.connection, child = self.context.Pipe(duplex=False)
        self.worker = self.context.Process(
            target=pipeline_worker,
            args=(self.config, self.stop, child, "single", None))
        self.worker.start()
        child.close()

    def launch_pair_before(self, weight, now, pending):
        """Fire BEFORE immediately on trigger (never wait for stability)."""
        pair_id = new_pair_id()
        self.state["captured_weight"] = weight
        self.state["inflight"] = True
        self.state["pair_fire_weight_g"] = weight
        # Fresh event, fresh video observation: flags from a previous pair
        # must not leak into the new pair's evidence.
        self.video_changed = False
        self.video_degraded = []
        # New pair = new event: previous EMPTY streak must not leak into the
        # new event's 3-attempt cap (failure path keeps its own streak).
        # A carried-over unresolved event is audited, not silently absorbed.
        if int(self.state.get("empty_streak", 0)) > 0:
            LOG.warning("CARRYOVER_UNRESOLVED streak=%s — filing review, "
                        "new pair starts fresh",
                        self.state.get("empty_streak"))
            self.write_review(weight, "CARRYOVER_UNRESOLVED",
                              self.state.get("empty_streak"),
                              blocking=False)
        self.state["empty_streak"] = 0
        self.save()
        LOG.info("PAIR_BEFORE_START pair=%s captured_g=%.2f pending_g=%.2f",
                 pair_id, weight, pending)
        self.connection, child = self.context.Pipe(duplex=False)
        self.worker = self.context.Process(
            target=pipeline_worker,
            args=(self.config, self.stop, child, "before", pair_id))
        self.worker.start()
        child.close()

    def maybe_launch_pair_after(self, weight, now):
        """Launch AFTER once the post-BEFORE window is stable (or times out)."""
        pair = self.state["active_pair"]
        settle_start = pair.get("settle_since", now)
        timed_out = (now - settle_start
                     >= self.trigger["stability_timeout_s"])
        if not timed_out and self.stable_since is None:
            return
        if not timed_out and \
                now - self.stable_since < self.trigger["stable_hold_s"]:
            return
        if self.worker is not None:
            return
        # forced ONLY on settle timeout: attempt>0 retries re-stabilize and
        # may still COMMIT. (Forcing every retry to DISTURBANCE would burn
        # the 3-attempt cap with no chance of recovery.)
        forced = timed_out
        if timed_out:
            LOG.warning("PAIR_SETTLE_TIMEOUT pair=%s attempt=%s",
                        pair["pair_id"], pair.get("attempt", 0))
        self.state["inflight"] = True
        # AFTER-fire weight: the commit settles THIS weight, not the weight
        # at worker completion (additions during capture stay pending).
        self.state["after_fire_weight_g"] = weight
        self.save()
        LOG.info("PAIR_AFTER_START pair=%s attempt=%s forced=%s weight_g=%.2f",
                 pair["pair_id"], pair.get("attempt", 0), forced, weight)
        self.connection, child = self.context.Pipe(duplex=False)
        self.worker = self.context.Process(
            target=pipeline_worker,
            args=(self.config, self.stop, child, "after",
                  {"pair": pair, "weight_after": weight,
                   "forced": forced}))
        self.worker.start()
        child.close()

    def run(self, sensor):
        """Poll at 10Hz while subprocesses run in a separate worker process."""
        period = 1.0 / self.trigger["poll_hz"]
        deadline = time.monotonic()
        try:
            while not self.stop.is_set():
                try:
                    raw = sensor.read_raw()
                except ClockTimingError:
                    LOG.critical("SCK_TIMING_FAULT: power-cycle HX711 "
                                 "before restart")
                    raise
                except (TimeoutError, ValueError):
                    LOG.exception("SENSOR_ERROR stability reset; "
                                  "pending retained")
                    self.raw.clear()
                    self.history.clear()
                    self.reset_stability()
                    self.on_since = None
                    self.wait_since = None
                    self.over_since = None
                    self.under_since = None
                else:
                    self.sample(raw, time.monotonic())
                deadline += period
                now = time.monotonic()
                if deadline < now:
                    # A sampling gap must not count as continuously stable.
                    self.history.clear()
                    self.reset_stability()
                    self.on_since = None
                    self.over_since = None
                    self.under_since = None
                    deadline = now + period
                self.stop.wait(max(0.0, deadline - now))
        finally:
            self.stop.set()
            if self.worker is not None:
                self.worker.join()
                self.connection.close()
            self.save()


def main():
    """Load durable calibration/state, lock the daemon and handle shutdown."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    config = load_config(args.config)
    if config["calibration"]["counts_per_g"] is None:
        parser.error("Run calibrate.py --mass-g KNOWN_GRAMS first")
    with exclusive_lock(config["paths"]["lock"]):
        state = load_state(config["paths"]["state"])
        # Pair flow is EXPLICIT, never auto-probed: running the stock Pi
        # detect with --help would START A REAL CAPTURE (it parses no args),
        # clobbering /tmp/run.json. Enable only after --phase lands on Pi.
        if config["trigger"].get("pair_enabled", False):
            if not detect_supports_phase(config):
                parser.error("pair_enabled=true but detect lacks --phase; "
                             "refusing legacy fallback")
            config["_supports_phase"] = True
            LOG.info("PAIR_FLOW enabled (detect --phase confirmed)")
        else:
            config["_supports_phase"] = False
            LOG.info("PAIR_FLOW disabled; legacy single-run "
                     "(set trigger.pair_enabled=true after Pi --phase lands)")
        if state.get("active_pair") is not None:
            # Never resume a half pair across reboot: the before/after
            # continuity cannot be proven after an observation gap.
            LOG.warning("DISCARD_STALE_PAIR pair=%s",
                        state["active_pair"].get("pair_id"))
            state["active_pair"] = None
        # A reboot starts a new epoch: prior EMPTY streak must not cap the
        # first post-boot event.
        state["empty_streak"] = 0
        signature = {"counts_per_g": config["calibration"]["counts_per_g"],
                     **{key: config["gpio"][key] for key in
                        ("polarity", "gain", "dout", "sck", "chip", "sps")}}
        if state.get("calibration_signature") != signature:
            parser.error("Calibration/config mismatch: rerun calibrate.py")
        sensor = HX711(config)
        daemon = WeightTrigger(config, state)

        def request_stop(signum, frame):
            """Translate SIGTERM/SIGINT into a cooperative stop request."""
            daemon.stop.set()

        signal.signal(signal.SIGTERM, request_stop)
        signal.signal(signal.SIGINT, request_stop)
        try:
            daemon.run(sensor)
        finally:
            sensor.close()


if __name__ == "__main__":
    main()
