#!/usr/bin/env python3
"""Outbox relay: POST verdict RESULTs + reviews to the report server.

Separation rule (architecture review 2026-11-11): the reporter NEVER calls
verdict, NEVER touches the pipeline locks, NEVER blocks accounting. It only
tails files verdict already published:
  - /tmp/outbox.<id>.json   (every verdict outcome)
  - review-*.json next to state.json (NEEDS_REVIEW / CARRYOVER audits)

Flow per file: read -> POST JSON -> 2xx ? move to sent/ : retry with
backoff (max attempts) -> park in failed/ for the operator. Partial files
(.tmp suffix) are ignored; a file that changes size between scan and read
is skipped for the next round.

Disabled by default: set report.enabled=true AND report.endpoint to run.
"""
from __future__ import annotations

import argparse
import json
import shutil
import time
import urllib.request
from pathlib import Path


def post_json(endpoint: str, payload: dict, timeout_s: float = 10.0) -> int:
    """POST payload, return HTTP status. Raises on network failure."""
    req = urllib.request.Request(
        endpoint, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        return int(resp.status)


def candidate_files(outbox_dir: Path, state_dir: Path):
    """Yield (path, kind) for unsent results. Partial .tmp files skipped.

    Immediate alerts (overweight transitions, NEEDS_REVIEW) and periodic
    summaries share this poll loop; the batch summary is just another kind.
    """
    for path in sorted(outbox_dir.glob("outbox.*.json")):
        if path.suffixes[-2:] == [".json", ".tmp"]:
            continue
        yield path, "result"
    for path in sorted(outbox_dir.glob("summary-*.json")):
        if path.suffix == ".tmp":
            continue
        yield path, "summary"
    for path in sorted(state_dir.glob("overweight-*.json")):
        if path.suffix == ".tmp":
            continue
        yield path, "overweight"
    for path in sorted(state_dir.glob("review-*.json")):
        if path.suffix == ".tmp" or path.name.endswith(".sent"):
            continue
        yield path, "review"


def build_summary(sent_dir: Path, since_ts: float, empty_info: dict,
                  overweight_dir: Path | None = None,
                  review_dir: Path | None = None,
                  counted_ids: frozenset | None = None,
                  failed_dir: Path | None = None) -> tuple:
    """Aggregate POST-confirmed outboxes into one summary payload.

    Only sent/ (2xx-confirmed) results count. Two guards prevent skew:
    - counted_ids: ids already covered by a previous summary are skipped,
      even if their mtime predates this window (mtime is preserved on move).
    - upper bound: files newer than empty_info["ts"] belong to the NEXT
      window, never this one.
    failed/ is reported separately (failed_refs + failed_total) and never
    merged into totals. Returns (summary_dict, included_filenames).
    """
    sent_dir, since_ts = Path(sent_dir), float(since_ts)
    end_ts = float(empty_info["ts"])
    counted = set(counted_ids or ())
    overweight_dir = Path(overweight_dir) if overweight_dir else sent_dir
    review_dir = Path(review_dir) if review_dir else sent_dir
    by_cls: dict = {}
    by_reason: dict = {}
    committed = empty_novel = hold = 0
    included: list = []
    fill_max = None
    for path in sorted(sent_dir.glob("outbox.*.json")):
        try:
            st = path.stat()
            if not (since_ts < st.st_mtime <= end_ts):
                continue
            payload = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        # counted holds filenames (ledger_refs); also accept bare payload
        # ids for markers written by older versions.
        if path.name in counted or payload.get("id") in counted:
            continue
        included.append(path.name)
        decision = payload.get("decision")
        try:
            f = payload.get("fill_pct")
            f = float(f) if f is not None else None
        except (TypeError, ValueError):
            f = None
        if f is not None and (fill_max is None or f > fill_max):
            fill_max = f
        if decision == "COMMITTED":
            committed += 1
            for cls, n in (payload.get("classes") or {}).items():
                by_cls[str(cls)] = by_cls.get(str(cls), 0) + int(n)
        elif decision == "EMPTY_NOVEL":
            empty_novel += 1
        else:
            hold += 1
        reason = payload.get("empty_reason") or payload.get("reason")
        if reason:
            by_reason[str(reason)] = by_reason.get(str(reason), 0) + 1
    enters = clears = 0
    for path in sorted(overweight_dir.glob("overweight-*.json")):
        try:
            event = json.loads(path.read_bytes())
        except (OSError, ValueError):
            continue
        ts = event.get("ts", 0)
        if not (since_ts < float(ts) <= end_ts):
            continue
        if event.get("event") == "OVERWEIGHT_ENTER":
            enters += 1
        elif event.get("event") == "OVERWEIGHT_CLEAR":
            clears += 1
    unposted = sorted(p.name for p in review_dir.glob("review-*.json")
                      if not p.name.endswith(".sent"))
    failed_refs: list = []
    if failed_dir is not None:
        for path in sorted(Path(failed_dir).glob("outbox.*.json")):
            failed_refs.append(path.name)
    total = committed + empty_novel + hold
    summary = {
        "summary_id": empty_info["summary_id"],
        "period": {"start_ts": since_ts, "end_ts": end_ts},
        "empty_zero_counts": empty_info.get("empty_zero_counts"),
        "total_results": total, "committed": committed,
        "empty_novel": empty_novel, "hold": hold,
        "committed_rate": round(committed / total, 3) if total else 0.0,
        "by_cls": by_cls, "by_cls_source": "payload:cls/final",
        "empty_reasons": by_reason,
        "overweight": {"enters": enters, "clears": clears},
        "fill_pct_max": fill_max,
        "unposted_reviews": unposted,
        "failed_refs": failed_refs,
        "ledger_refs": included,
    }
    return summary, included


def deliver(path: Path, kind: str, config, http_post=post_json) -> str:
    """POST one file; return 'sent' | 'retry' | 'failed' | 'skip'.

    Retry budget is tracked in a sidecar <name>.attempt (atomic write).
    """
    report = config["report"]
    try:
        first = path.stat()
        payload = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return "skip"
    if path.stat().st_size != first.st_size or path.stat().st_mtime_ns != first.st_mtime_ns:
        return "skip"  # still being written; try next round
    envelope = {"kind": kind, "id": path.name, "ts": time.time(),
                "payload": payload}
    attempt_file = path.with_name(path.name + ".attempt")
    try:
        attempt = int(attempt_file.read_text().strip() or "0")
    except (OSError, ValueError):
        attempt = 0
    try:
        status = http_post(report["endpoint"], envelope,
                           float(report.get("timeout_s", 10.0)))
    except Exception:
        status = 0
    if 200 <= status < 300:
        sent_dir = Path(report.get("sent_dir", str(path.parent / "sent")))
        sent_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(sent_dir / path.name))
        try:
            attempt_file.unlink()
        except OSError:
            pass
        return "sent"
    attempt += 1
    try:
        attempt_file.write_text(str(attempt))
    except OSError:
        pass
    if attempt >= int(report.get("max_attempts", 5)):
        failed_dir = Path(report.get("failed_dir",
                                     str(path.parent / "failed")))
        failed_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(failed_dir / path.name))
        try:
            attempt_file.unlink()
        except OSError:
            pass
        return "failed"
    return "retry"


def run_once(config, http_post=post_json) -> dict:
    """One scan round. Returns counts by outcome."""
    report = config["report"]
    if not report.get("enabled") or not report.get("endpoint"):
        return {"disabled": 1}
    counts: dict = {}
    outbox_dir = Path(report.get("outbox_dir", "/tmp"))
    state_dir = Path(report.get("state_dir", "/tmp"))
    for path, kind in candidate_files(outbox_dir, state_dir):
        outcome = deliver(path, kind, config, http_post)
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, required=True)
    ap.add_argument("--once", action="store_true",
                    help="단일 스캔 후 종료 (기본: 무한 폴링)")
    ap.add_argument("--interval-s", type=float, default=5.0)
    a = ap.parse_args()
    import logging
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    LOG = logging.getLogger("report_post")
    config = json.loads(a.config.read_text())
    if a.once:
        print(run_once(config))
        return 0
    interval = max(1.0, float(a.interval_s))
    while True:
        try:
            counts = run_once(config)
            if any(k != "disabled" for k in counts):
                LOG.info("REPORT %s", counts)
        except Exception:
            LOG.exception("REPORT_LOOP")
        time.sleep(interval)


if __name__ == "__main__":
    raise SystemExit(main())
