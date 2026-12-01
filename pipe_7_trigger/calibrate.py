#!/usr/bin/env python3
"""Explicit empty-bin and known-mass calibration; see weight_trigger README.

Run with the daemon stopped: calibrate.py --mass-g 1000
The reference mass must be accurately known, and removed after calibration.
RATE/SPS and polarity are configuration/hardware settings, not autodetected.
"""

import argparse
import math
from pathlib import Path
import statistics
import time

from weight_trigger import (DEFAULT_CONFIG, HX711, atomic_json, exclusive_lock,
                            load_config)


def collect(sensor, count, poll_hz, label):
    """Collect a finite sample set with real completed/total progress."""
    values = []
    deadline = time.monotonic()
    for index in range(count):
        values.append(sensor.read_raw())
        completed = index + 1
        if completed % 5 == 0 or completed == count:
            print(f"{label}: {completed}/{count} "
                  f"({100 * completed / count:.0f}%)", flush=True)
        deadline += 1.0 / poll_hz
        time.sleep(max(0.0, deadline - time.monotonic()))
    return values


def filtered_sigma(samples, counts_per_g):
    """Estimate sigma_f from overlapping five-reading averages in grams."""
    means = [statistics.mean(samples[index:index + 5]) / counts_per_g
             for index in range(len(samples) - 4)]
    return statistics.stdev(means)


def main():
    """Prompt for empty/loaded states and atomically save calibration."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--mass-g", type=float, required=True)
    args = parser.parse_args()
    config = load_config(args.config)
    if not math.isfinite(args.mass_g) or args.mass_g <= 0:
        parser.error("--mass-g must be a positive finite mass in grams")
    count = config["calibration"]["samples"]
    if not isinstance(count, int) or count < 10:
        parser.error("calibration.samples must be an integer >=10")
    with exclusive_lock(config["paths"]["lock"]):
        input("통을 완전히 비우고 손을 뗀 뒤 Enter: ")
        sensor = HX711(config)
        try:
            poll_hz = config["trigger"]["poll_hz"]
            empty = collect(sensor, count, poll_hz, "empty")
            input(f"기준 추 {args.mass_g:g}g을 올리고 안정된 뒤 Enter: ")
            loaded = collect(sensor, count, poll_hz, "loaded")
        finally:
            sensor.close()
        zero = statistics.mean(empty)
        delta = (statistics.mean(loaded) - zero) * config["gpio"]["polarity"]
        if delta <= 0:
            parser.error("Nonpositive response: check polarity/wiring; "
                         "nothing saved")
        scale = delta / args.mass_g
        sigma = filtered_sigma(empty, scale)
        for label, samples in (("empty", empty), ("loaded", loaded)):
            spread = (max(samples) - min(samples)) / scale
            half = len(samples) // 2
            drift = abs(statistics.mean(samples[:half])
                        - statistics.mean(samples[half:])) / scale
            if spread > max(10.0, args.mass_g * 0.01) or drift > 2.0:
                parser.error(f"Unstable {label} samples; nothing saved; retry")
        config["calibration"].update(counts_per_g=scale, sigma_f_g=sigma)
        # Save scale first: a crash before state replacement requires explicit
        # recalibration. The state fingerprint detects that mismatch.
        state = {"empty_zero": zero, "accounted_weight": 0.0,
                 "pending": 0.0, "captured_weight": None,
                 "calibration_signature": {
                       "counts_per_g": scale,
                       **{key: config["gpio"][key] for key in
                          ("polarity", "gain", "dout", "sck", "chip", "sps")
                          + tuple(k for k in ("dout2", "sck2")
                                  if k in config["gpio"])}},
                 "inflight": False,
                 "overweight": False, "last_overweight_log": 0.0}
        atomic_json(args.config, config)
        atomic_json(config["paths"]["state"], state)
        print(f"Saved: zero={zero:.3f} counts_per_g={scale:.6f} "
              f"sigma_f_g={sigma:.3f}. 기준 추를 제거한 뒤 데몬을 실행하세요.")


if __name__ == "__main__":
    main()
