"""Contract tests: outbox/run/boxes/pair schemas + atomicity + exit codes.

Pi-portable: stdlib + pytest only. Run: pytest tests/test_contract.py
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import verdict
import pair_capture


def test_outbox_schema(tmp_path):
    payload = {"id": "r1", "decision": "COMMITTED", "accountable": True,
               "saved": ["a.jpg"], "reason": "ok", "empty_reason": "COMMITTED",
               "evidence": {}}
    p = verdict.write_outbox(str(tmp_path), "r1", payload)
    got = json.loads(open(p, encoding="utf-8").read())
    assert got["id"] == "r1" and got["accountable"] is True
    assert isinstance(got["saved"], list)


def test_outbox_atomic_no_partial(tmp_path, monkeypatch):
    import verdict as v
    real_replace = os.replace

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        v.write_outbox(str(tmp_path), "r2", {"id": "r2"})
    assert not (tmp_path / "outbox.r2.json").exists()


def test_emit_decision_outbox_first(tmp_path, capsys):
    payload = {"id": "r3", "decision": "COMMITTED", "accountable": True,
               "saved": [], "reason": "ok", "empty_reason": "C",
               "evidence": {}}
    assert verdict.emit_decision(str(tmp_path), payload) is True
    assert (tmp_path / "outbox.r3.json").exists()
    out = capsys.readouterr().out
    assert out.startswith("RESULT ")


def test_fail_keeps_prior_committed(tmp_path, capsys):
    prior = {"id": "r4", "decision": "COMMITTED", "accountable": True,
             "saved": ["x.jpg"], "reason": "ok", "empty_reason": "C",
             "evidence": {}}
    verdict.write_outbox(str(tmp_path), "r4", prior)
    rc = verdict.fail(2, "late crash", "r4", str(tmp_path))
    assert rc == 2
    got = json.loads((tmp_path / "outbox.r4.json").read_text())
    assert got["decision"] == "COMMITTED" and got["saved"] == ["x.jpg"]


def test_fail_hold_shape(tmp_path):
    rc = verdict.fail(4, "no save", "r5", str(tmp_path))
    assert rc == 4
    got = json.loads((tmp_path / "outbox.r5.json").read_text())
    assert got["decision"] == "HOLD" and got["accountable"] is False
    assert set(got) >= {"id", "decision", "accountable", "saved",
                        "reason", "empty_reason", "evidence"}


def test_pair_manifest_keys(tmp_path):
    m = pair_capture.build_pair_manifest(
        pair_id="P1",
        before={"run_id": "P1.b", "still": "a.jpg", "t_capture": 1.0},
        after={"run_id": "P1.a", "still": "b.jpg", "boxes": [],
               "t_capture": 2.0},
        delta_g=500.0)
    assert set(m) >= {"pair_id", "before", "after", "delta_g"}
    assert m["pair_id"] == "P1"


def _bx(cls, x1, y1, x2, y2):
    return {"cls": cls, "cx": (x1 + x2) / 2 / 1000, "cy": (y1 + y2) / 2 / 1000,
            "w": (x2 - x1) / 1000, "h": (y2 - y1) / 1000}


def test_dedup_by_before():
    import novel_filter as nf
    before = [_bx(2, 100, 100, 300, 400)]
    same = [_bx(5, 110, 110, 290, 390)]  # class changed, same object
    new = [_bx(5, 600, 600, 800, 800)]
    out = nf.dedup_by_before(same + new, before)
    assert len(out) == 1 and out[0]["cls"] == 5
    assert nf.dedup_by_before(same, []) == same  # no-op without before


def test_report_fill_max(tmp_path):
    import report_post as rp
    (tmp_path / "outbox.a.json").write_text(
        '{"id":"a","decision":"COMMITTED","accountable":true,"fill_pct":48.2}')
    (tmp_path / "outbox.b.json").write_text(
        '{"id":"b","decision":"COMMITTED","accountable":true,"fill_pct":100.0}')
    import os as _os
    for p in tmp_path.glob("outbox.*.json"):
        _os.utime(p, (1000, 1000))
    s, _ = rp.build_summary(tmp_path, 0.0, {"summary_id": "s",
                                            "ts": 2000.0})
    assert s["fill_pct_max"] == 100.0


def test_verdict_fill_helper():
    import verdict as v
    assert v._fill_pct("/nonexistent.jpg") is None
