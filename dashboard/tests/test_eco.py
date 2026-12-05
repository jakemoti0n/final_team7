"""분리수거 성공률 (POST /api/v1/eco → visitor/state의 eco, 하단 디스플레이 장면 ⑤ 나무: 문구 3상태, 그림 5단계)
과 수거함 비움(POST /api/v1/eco/reset, 기준점). 근거: signage/docs/PRD_로봇_하단_디스플레이_v0.3.md 「분리수거 성공률 계약」"""
import json
import logging

import pytest
from fastapi.testclient import TestClient

from server.app import create_app, load_eco_token
from server.display import DisplayError, validate as validate_display
from server.eco import EcoError, judge, validate
from server.models import Settings
from server.state import Store
from server.users import UserStore
from tests.test_robots import Clock, write_map

TOKEN = "eco-token-0123456789"
GOOD = {
    "schema_version": 1,
    "observed_at": "2026-10-13T09:00:00+09:00",   # = 서버 시각 2026-10-13T00:00:00Z
    "window_start": "2026-10-13T06:00:00+09:00",
    "window_end": "2026-10-13T09:00:00+09:00",
    "source": "rpi-sorter",
    "evaluation_method": "ai_bin_inspection",
    "verified_correct_count": 18,
    "verified_total_count": 20,
    "quality": "ok",
}


def make(tmp_path, eco_token=TOKEN, users=None, **settings):
    clock = Clock()
    s = Settings(map_yaml=write_map(tmp_path), visitor_enabled=True, **settings)
    client = TestClient(create_app(s, Store(s, clock, lambda: "2026-10-13T00:00:00Z"), eco_token=eco_token, users=users))
    return client, clock


def fresh(n, **counts):
    """카운터를 새로 시작한 묶음 (window_start가 다름). 앞의 값과 상관없는 건수를 보낼 때. n = 0~8"""
    return {**GOOD, "window_start": f"2026-10-13T0{n}:00:00+09:00",
            **{f"verified_{k}_count": v for k, v in counts.items()}}


def send(client, body, token=TOKEN):
    return client.post("/api/v1/eco", json=body, headers={"Authorization": f"Bearer {token}"} if token else {})


def eco(client):
    return client.get("/api/v1/visitor/state").json()["eco"]


def test_positive_negative_and_numbers(tmp_path):
    client, _ = make(tmp_path)
    with client:
        response = send(client, GOOD)
        assert response.status_code == 200
        shown = dict(state="positive", level=4, rate_percent=90, correct=18, total=20, method="ai_bin_inspection")
        assert response.json() == {"accepted": True, "eco": shown}
        assert eco(client) == shown
        # 80 % 바로 아래는 부정. 보이는 숫자는 내림이라 기준 아래로 보인다 (79.9 → 79)
        send(client, fresh(1, correct=799, total=1000))
        assert eco(client)["state"] == "negative" and eco(client)["rate_percent"] == 79
        send(client, fresh(2, correct=16, total=20))
        assert eco(client)["state"] == "positive" and eco(client)["rate_percent"] == 80


@pytest.mark.parametrize("change", [
    {"quality": "degraded"},                                         # Pi가 스스로 믿을 수 없다고 함
    {"evaluation_method": "model_prediction"},                       # 넣기 전 예측만으로 센 건수
    {"verified_correct_count": 19, "verified_total_count": 19},     # 표본 부족 (20건 미만)
    {"verified_correct_count": None, "verified_total_count": None},  # 셀 수 없음
])
def test_initial_without_numbers(tmp_path, change):
    client, _ = make(tmp_path)
    with client:
        assert send(client, {**GOOD, **change}).status_code == 200
        assert eco(client) == {"state": "initial"}


def test_stale_by_server_receive_time_not_sender_clock(tmp_path):
    client, clock = make(tmp_path)
    with client:
        # Pi 시계가 하루 늦어도 서버가 방금 받았으면 판정한다
        send(client, {**GOOD, "observed_at": "2026-10-12T09:00:00+09:00",
                      "window_start": "2026-10-12T06:00:00+09:00", "window_end": "2026-10-12T09:00:00+09:00"})
        assert eco(client)["state"] == "positive"
        clock.now = 600
        assert eco(client)["state"] == "positive"
        clock.now = 600.5   # 마지막으로 받은 뒤 600 s가 지나면 초기 나무 (Pi가 꺼짐·네트워크 끊김)
        assert eco(client) == {"state": "initial"}
        send(client, GOOD)   # 다시 보내면 돌아온다
        assert eco(client)["state"] == "positive"


def test_clock_skew_warns_once(tmp_path, caplog):
    client, _ = make(tmp_path)
    late = {**GOOD, "observed_at": "2026-10-13T08:00:00+09:00",
            "window_start": "2026-10-13T06:00:00+09:00", "window_end": "2026-10-13T08:00:00+09:00"}
    with client, caplog.at_level(logging.WARNING):
        send(client, late)
        send(client, late)
        assert sum("clock differs" in r.message for r in caplog.records) == 1
        send(client, GOOD)        # 맞춰지면 다시 어긋날 때 또 알린다
        send(client, late)
        assert sum("clock differs" in r.message for r in caplog.records) == 2
        assert eco(client)["state"] == "positive"   # 판정은 그대로


@pytest.mark.parametrize("change, message", [
    ({"schema_version": 4}, "schema_version"),
    ({"schema_version": 2}, "missing: robot_id"),
    ({"schema_version": 2, "robot_id": "LIMBO 01"}, "robot_id must be"),
    ({"schema_version": True}, "schema_version"),
    ({"extra": 1}, "unknown: extra"),
    ({"observed_at": "2026-10-13 09:00"}, "ISO 8601"),
    ({"observed_at": "2026-10-13T09:00:00"}, "time zone"),
    ({"observed_at": "2026-02-30T09:00:00+09:00"}, "not a real"),
    ({"window_start": "2026-10-13T10:00:00+09:00"}, "in order"),
    ({"window_end": "2026-10-13T10:00:00+09:00"}, "in order"),
    ({"verified_correct_count": 21}, "cannot exceed"),
    ({"verified_correct_count": -1}, "whole number"),
    ({"verified_total_count": 20.5}, "whole number"),
    ({"verified_total_count": True}, "whole number"),
    ({"verified_correct_count": None}, "both"),
    ({"source": ""}, "source"),
    ({"quality": 1}, "quality"),
])
def test_validate_rejects(change, message):
    with pytest.raises(EcoError, match=message):
        validate({**GOOD, **change})


def test_missing_field_rejected():
    body = dict(GOOD)
    del body["quality"]
    with pytest.raises(EcoError, match="missing: quality"):
        validate(body)


def test_bad_request_keeps_last_good(tmp_path):
    client, _ = make(tmp_path)
    with client:
        send(client, GOOD)
        response = send(client, {**GOOD, "verified_correct_count": 99})
        assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_payload"
        assert eco(client)["state"] == "positive"
        assert client.post("/api/v1/eco", content=b"{", headers={"Authorization": f"Bearer {TOKEN}",
                                                                   "Content-Type": "application/json"}).status_code == 400
        assert eco(client)["state"] == "positive"


def test_token(tmp_path):
    client, _ = make(tmp_path)
    with client:
        for token in (None, "wrong-token-0123456789"):
            response = send(client, GOOD, token=token)
            assert response.status_code == 401 and response.headers["www-authenticate"] == "Bearer"
        assert eco(client) == {"state": "initial"}


def test_robot_token_does_not_open_eco(tmp_path):
    clock = Clock()
    s = Settings(map_yaml=write_map(tmp_path), visitor_enabled=True)
    app = create_app(s, Store(s, clock, lambda: "2026-10-13T00:00:00Z"), robot_token="robot-token-0123456789", eco_token=TOKEN)
    with TestClient(app) as client:
        assert send(client, GOOD, token="robot-token-0123456789").status_code == 401
        assert send(client, GOOD).status_code == 200


def test_thresholds_from_settings(tmp_path):
    client, _ = make(tmp_path, eco_tree_low_percent=50, eco_positive_percent=95, eco_tree_high_percent=100,
                     eco_min_samples=5, eco_max_age_s=60)
    with client:
        send(client, {**GOOD, "verified_correct_count": 4, "verified_total_count": 5})
        assert eco(client)["state"] == "negative" and eco(client)["level"] == 2 and eco(client)["total"] == 5
        send(client, {**GOOD, "verified_correct_count": 5, "verified_total_count": 6})   # 같은 카운터에서 1건 더, 맞음
        assert eco(client)["level"] == 2
        send(client, fresh(1, correct=5, total=5))
        assert eco(client)["level"] == 4   # 100 % 이상만 4단계


@pytest.mark.parametrize("correct, level, state", [
    (0, 1, "negative"), (599, 1, "negative"),       # 60 % 미만 → Tree - 25P
    (600, 2, "negative"), (799, 2, "negative"),     # 60 ~ 79.9 % → 50P
    (800, 3, "positive"), (899, 3, "positive"),     # 80 ~ 89.9 % → 75P (긍정 문구는 여기부터)
    (900, 4, "positive"), (1000, 4, "positive"),    # 90 % 이상 → 100P
])
def test_tree_levels(correct, level, state):
    record = dict(quality="ok", method="ai_bin_inspection", correct=correct, total=1000)
    shown = judge(record, 80, 20)
    assert (shown["level"], shown["state"], shown["rate_percent"]) == (level, state, correct // 10)


@pytest.mark.parametrize("percents", [
    dict(eco_tree_low_percent=80),                        # 낮은 것 = 긍정
    dict(eco_positive_percent=95),                        # 긍정 > 높은 것
    dict(eco_tree_low_percent=70, eco_tree_high_percent=65),
])
def test_tree_percents_must_be_in_order(tmp_path, percents):
    with pytest.raises(ValueError, match="eco percents must be in order"):
        Settings(map_yaml=write_map(tmp_path), **percents)


def test_judge_none_is_initial():
    assert judge(None, 80, 20) == {"state": "initial"}


def test_load_eco_token(tmp_path):
    base = Settings()
    assert load_eco_token(base, {"ECO_TOKEN": TOKEN}) == (True, TOKEN)
    # 토큰이 없으면 끈다 (선택 기능이라 서버는 뜬다). 로컬 개발(allow_no_robot_token)이면 토큰 없이 받는다
    assert load_eco_token(base, {}) == (False, None)
    assert load_eco_token(Settings(allow_no_robot_token=True), {}) == (True, None)
    path = tmp_path / "eco_token"
    path.write_text(TOKEN + "\n")
    assert load_eco_token(Settings(eco_token_file=str(path)), {}) == (True, TOKEN)
    with pytest.raises(RuntimeError, match="at least"):
        load_eco_token(base, {"ECO_TOKEN": "short"})
    with pytest.raises(RuntimeError, match="differ"):
        load_eco_token(base, {"ECO_TOKEN": TOKEN, "ROBOT_TOKEN": TOKEN})


def test_eco_off_without_token(tmp_path, monkeypatch):
    # 운영 경로(설정 파일)에서 ECO_TOKEN이 없으면 404
    config = tmp_path / "config.json"
    config.write_text(Settings(map_yaml=write_map(tmp_path), visitor_enabled=True, allow_no_login=True).model_dump_json())
    monkeypatch.setenv("DASHBOARD_CONFIG", str(config))
    monkeypatch.setenv("ROBOT_TOKEN", "robot-token-0123456789")
    monkeypatch.delenv("ECO_TOKEN", raising=False)
    with TestClient(create_app()) as client:
        response = send(client, GOOD)
        assert response.status_code == 404 and response.json()["error"]["code"] == "eco_not_configured"
        assert eco(client) == {"state": "initial"}
        for response in (client.get("/api/v1/eco"), client.post("/api/v1/eco/reset")):
            assert response.status_code == 404 and response.json()["error"]["code"] == "eco_not_configured"


def test_display_eco_switch():
    base = {"version": 1, "schedule": []}
    assert validate_display(base)["eco"] == {"enabled": True, "text": {}}
    assert validate_display({**base, "eco": {"enabled": False}})["eco"] == {"enabled": False, "text": {}}
    assert validate_display({**base, "timing": {"eco_s": 20}})["timing"]["eco_s"] == 20
    for bad in ({"enabled": "yes"}, {"on": True}, []):
        with pytest.raises(DisplayError, match="eco must"):
            validate_display({**base, "eco": bad})


# ---- 로봇별 수거함 (PRD v0.3.10~11): Pi는 평생 누적, 서버가 로봇별 기준점을 빼고 전체 합계로 판정 ----

def status(client):
    return client.get("/api/v1/eco").json()


def row(client, robot="LIMBO-01"):
    return next(r for r in status(client)["robots"] if r["robot_id"] == robot)


def reset(client, robot="LIMBO-01", **kwargs):
    return client.post(f"/api/v1/eco/reset?robot_id={robot}", **kwargs)


def counts(correct, total, robot=None, start="2026-10-13T06:00:00+09:00"):
    body = {**GOOD, "window_start": start, "verified_correct_count": correct, "verified_total_count": total}
    return {**body, "schema_version": 2, "robot_id": robot} if robot else body


def test_v2_robot_and_v1_default_robot_are_the_same_bin(tmp_path):
    client, _ = make(tmp_path)
    with client:
        send(client, counts(18, 20))                       # v1 = 기본 로봇 LIMBO-01
        send(client, counts(19, 21, robot="LIMBO-01"))     # 같은 수거함의 누적
        assert row(client)["since_reset"] == {"correct": 19, "total": 21}
        assert [r["robot_id"] for r in status(client)["robots"]] == ["LIMBO-01"]


def test_total_of_all_robots_is_the_tree(tmp_path):
    client, _ = make(tmp_path)
    with client:
        send(client, counts(9, 12, robot="LIMBO-01"))
        assert eco(client) == {"state": "initial"}         # 합계 12건 < 20건
        response = send(client, counts(7, 10, robot="LIMBO-02"))
        shown = dict(state="negative", level=2, rate_percent=72, correct=16, total=22, method="ai_bin_inspection")
        assert response.json()["eco"] == shown and eco(client) == shown
        rows = status(client)["robots"]
        assert [(r["robot_id"], r["since_reset"], r["included"]) for r in rows] == [
            ("LIMBO-01", {"correct": 9, "total": 12}, True), ("LIMBO-02", {"correct": 7, "total": 10}, True)]


def test_total_leaves_out_stale_bad_and_unverified_robots(tmp_path):
    client, clock = make(tmp_path)
    with client:
        send(client, counts(18, 20, robot="LIMBO-01"))
        clock.now = 300
        send(client, counts(5, 10, robot="LIMBO-02"))
        assert eco(client)["total"] == 30
        clock.now = 700            # LIMBO-01은 600 s 넘게 안 옴 → 합계에서 빠짐 (꺼진 Pi의 오래된 값이 나무를 붙잡지 않게)
        assert not row(client)["receiving"] and not row(client)["included"]
        assert row(client)["since_reset"] == {"correct": 18, "total": 20}   # 관제 화면에는 마지막 값이 남는다
        assert eco(client) == {"state": "initial"}         # 남은 10건 < 20건
        send(client, counts(18, 20, robot="LIMBO-01"))
        send(client, {**counts(25, 30, robot="LIMBO-02"), "quality": "camera_error"})
        assert eco(client)["total"] == 20 and not row(client, "LIMBO-02")["included"]
        send(client, {**counts(25, 30, robot="LIMBO-02"), "evaluation_method": "model_prediction"})
        assert eco(client)["total"] == 20


def test_mixed_methods_hide_the_method(tmp_path):
    client, _ = make(tmp_path)
    with client:
        send(client, counts(10, 10, robot="LIMBO-01"))
        send(client, {**counts(10, 10, robot="LIMBO-02"), "evaluation_method": "human_audit"})
        assert eco(client) == dict(state="positive", level=4, rate_percent=100, correct=20, total=20)


def test_reset_one_robot_keeps_the_others(tmp_path):
    client, _ = make(tmp_path)
    with client:
        send(client, counts(18, 20, robot="LIMBO-01"))
        send(client, counts(8, 10, robot="LIMBO-02"))
        assert eco(client)["total"] == 30
        after = reset(client, "LIMBO-01").json()
        rows = {r["robot_id"]: r for r in after["robots"]}
        assert rows["LIMBO-01"]["since_reset"] == {"correct": 0, "total": 0} and rows["LIMBO-01"]["reset_at"] == "2026-10-13T00:00:00Z"
        assert rows["LIMBO-02"]["since_reset"] == {"correct": 8, "total": 10} and rows["LIMBO-02"]["reset_at"] is None
        assert after["eco"] == {"state": "initial"}        # 합계 10건
        send(client, counts(40, 50, robot="LIMBO-01"))      # LIMBO-01은 비운 뒤 22/30
        assert eco(client)["correct"] == 30 and eco(client)["total"] == 40


def test_reset_while_sender_is_off(tmp_path):
    # Pi가 꺼진 동안 비워도 마지막으로 받은 누적이 기준점이 된다. 다시 켜면 그 누적에서 이어 센다
    client, clock = make(tmp_path)
    with client:
        send(client, counts(18, 20))
        clock.now = 3600
        assert not row(client)["receiving"] and eco(client) == {"state": "initial"}
        assert reset(client).status_code == 200 and row(client)["since_reset"] == {"correct": 0, "total": 0}
        send(client, counts(38, 40))
        assert eco(client)["correct"] == 20 and eco(client)["total"] == 20


def test_reset_before_any_counts_waits_for_the_next(tmp_path):
    client, _ = make(tmp_path)
    with client:
        reset(client, "LIMBO-02")                             # 아직 값을 보낸 적 없는 로봇도 비울 수 있다
        first = row(client, "LIMBO-02")
        assert first["reset_pending"] and first["since_reset"] is None
        send(client, counts(18, 20, robot="LIMBO-02"))       # 이 누적이 기준점
        assert row(client, "LIMBO-02")["since_reset"] == {"correct": 0, "total": 0}
        assert not row(client, "LIMBO-02")["reset_pending"]
        send(client, counts(40, 42, robot="LIMBO-02"))
        assert eco(client)["correct"] == 22 and eco(client)["total"] == 22
        # 셀 수 없는 묶음(null)만 받은 뒤 비워도 다음 숫자를 기다린다
        send(client, {**counts(None, None, robot="LIMBO-02"), "quality": "camera_error"})
        reset(client, "LIMBO-02")
        assert row(client, "LIMBO-02")["reset_pending"]
        send(client, counts(41, 43, robot="LIMBO-02"))
        assert row(client, "LIMBO-02")["since_reset"] == {"correct": 0, "total": 0}


def test_reset_survives_server_restart(tmp_path):
    path = tmp_path / "data" / "eco_state.json"
    client, _ = make(tmp_path, eco_state_file=str(path))
    with client:
        send(client, counts(18, 20, robot="LIMBO-01"))
        send(client, counts(5, 6, robot="LIMBO-02"))
        assert reset(client, "LIMBO-01").json()["saved"]
    saved = json.loads(path.read_text())["robots"]
    assert saved["LIMBO-01"]["correct"] == 18 and saved["LIMBO-01"]["reset_at"] == "2026-10-13T00:00:00Z"
    assert saved["LIMBO-02"]["correct"] == 0 and saved["LIMBO-02"]["reset_at"] is None
    client, _ = make(tmp_path, eco_state_file=str(path))
    with client:
        assert row(client)["reset_at"] == "2026-10-13T00:00:00Z" and row(client)["since_reset"] is None
        assert row(client, "LIMBO-02")["since_reset"] is None   # 파일에서 읽은 로봇도 줄이 있다
        send(client, counts(40, 50, robot="LIMBO-01"))
        assert eco(client)["correct"] == 22 and eco(client)["total"] == 30
        # 재시작으로 직전 값을 잊어도 기준점보다 줄면 거부
        assert send(client, counts(10, 15, robot="LIMBO-01")).status_code == 422


def test_single_robot_state_file_is_read_as_the_default_robot(tmp_path):
    # v0.3.10 서버가 남긴 파일 (로봇 하나, 맨 위에 epoch)
    path = tmp_path / "eco_state.json"
    path.write_text(json.dumps(dict(epoch="2026-10-12T21:00:00+00:00", correct=18, total=20,
                                    reset_at="2026-10-12T23:00:00Z", pending=False)))
    client, _ = make(tmp_path, eco_state_file=str(path))
    with client:
        assert row(client)["reset_at"] == "2026-10-12T23:00:00Z"
        send(client, counts(40, 50))              # window_start 06:00+09:00 = 같은 카운터
        assert eco(client)["correct"] == 22 and eco(client)["total"] == 30


def test_counter_restart_drops_the_baseline(tmp_path, caplog):
    # window_start가 바뀌면 Pi 카운터가 처음부터 다시 셈 (재설치 등). 스스로 0으로 되돌리던 예전 방식도 이렇게 맞는다
    client, _ = make(tmp_path)
    with client, caplog.at_level(logging.INFO):
        send(client, counts(18, 20))
        reset(client)
        send(client, counts(19, 20, start="2026-10-13T07:00:00+09:00"))
        assert eco(client)["correct"] == 19 and eco(client)["total"] == 20
        assert row(client)["reset_at"] == "2026-10-13T00:00:00Z"   # 마지막 비움 시각은 남는다
        assert any("LIMBO-01 sender counter restarted" in r.message for r in caplog.records)


@pytest.mark.parametrize("correct, total", [
    (17, 21),   # 맞은 건수가 줄어듦
    (18, 19),   # 확인한 건수가 줄어듦
    (21, 22),   # 맞은 건수가 확인한 건수보다 많이 늘어남 (+3 / +2)
])
def test_counts_going_backwards_rejected(tmp_path, correct, total):
    client, _ = make(tmp_path)
    with client:
        send(client, counts(18, 20))
        send(client, counts(1, 1, robot="LIMBO-02"))          # 다른 로봇과는 따로 센다
        response = send(client, counts(correct, total))
        assert response.status_code == 422 and "backwards" in response.json()["error"]["message"]
        assert row(client)["since_reset"] == {"correct": 18, "total": 20}   # 마지막 정상 값 그대로
        assert send(client, counts(19, 21)).status_code == 200


def test_robot_count_is_limited(tmp_path):
    client, _ = make(tmp_path, max_robots=2)
    with client:
        assert send(client, counts(1, 1, robot="LIMBO-01")).status_code == 200
        assert send(client, counts(1, 1, robot="LIMBO-02")).status_code == 200
        response = send(client, counts(1, 1, robot="LIMBO-03"))
        assert response.status_code == 422 and "max_robots" in response.json()["error"]["message"]


def test_status_lists_known_robots_without_counts(tmp_path):
    # 텔레메트리로 알려진 로봇은 Pi가 아직 안 보냈어도 줄이 있다 (비움 버튼을 누를 수 있게)
    from tests.test_robots import telemetry
    client, _ = make(tmp_path)
    with client:
        assert client.post("/api/v1/telemetry", json=telemetry("LIMBO-07", "7a7a7a7a-0000-4000-8000-000000000007")).status_code == 200
        rows = status(client)["robots"]
        assert [r["robot_id"] for r in rows] == ["LIMBO-01", "LIMBO-07"]
        assert rows[1]["since_reset"] is None and rows[1]["last_received_at"] is None


def test_bad_state_file_starts_without_baseline(tmp_path, caplog):
    path = tmp_path / "eco_state.json"
    path.write_text("{broken")
    with caplog.at_level(logging.ERROR):
        client, _ = make(tmp_path, eco_state_file=str(path))
    with client:
        assert any("cannot read" in r.message for r in caplog.records)
        send(client, counts(18, 20))
        assert eco(client)["total"] == 20


def test_reset_not_saved_keeps_baseline(tmp_path):
    blocker = tmp_path / "not-a-folder"
    blocker.write_text("")
    client, _ = make(tmp_path, eco_state_file=str(blocker / "eco_state.json"))
    with client:
        send(client, counts(18, 20))
        response = reset(client)
        assert response.status_code == 503 and response.json()["error"]["code"] == "eco_state_unavailable"
        assert row(client)["since_reset"] == {"correct": 18, "total": 20} and row(client)["reset_at"] is None


def test_reset_needs_a_valid_robot(tmp_path):
    client, _ = make(tmp_path)
    with client:
        for response in (client.post("/api/v1/eco/reset"), reset(client, "LIMBO%2001")):
            assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_robot_id"


def test_status_and_reset_need_login(tmp_path):
    users = UserStore(":memory:")
    users.create("admin", "first-pass", "Admin", must_change=False)
    client, _ = make(tmp_path, users=users)
    with client:
        send(client, counts(18, 20))
        assert client.get("/api/v1/eco").status_code == 401
        assert reset(client).status_code == 401
        assert eco(client)["total"] == 20   # 비우지 않았음
        # Pi 토큰으로는 비울 수 없다 (화면 로그인만)
        assert reset(client, headers={"Authorization": f"Bearer {TOKEN}"}).status_code == 401
        assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "first-pass"}).status_code == 200
        assert reset(client, headers={"Origin": "https://evil.example"}).status_code == 403
        assert reset(client).status_code == 200
        assert row(client)["since_reset"] == {"correct": 0, "total": 0}
    users.close()


# ---- 채움 단계 (PRD v0.3.13): schema_version 3의 bin_fill. 성공률·기준점과 따로, 지금 상태 ----

FILL = {"level": "near_full", "smooth": 71.24, "measured_at": "2026-10-13T08:58:00+09:00"}


def with_fill(fill=FILL, robot="LIMBO-01", **change):
    return {**counts(18, 20, robot=robot), "schema_version": 3, "bin_fill": fill, **change}


def bin_fill(client):
    return client.get("/api/v1/visitor/state").json()["bin_fill"]


def test_fill_goes_to_dashboard_and_display(tmp_path):
    client, _ = make(tmp_path)
    with client:
        response = send(client, with_fill())
        assert response.status_code == 200
        assert response.json()["eco"]["state"] == "positive"          # 성공률 판정은 그대로
        assert row(client)["bin_fill"] == {"level": "near_full", "smooth": 71.2, "measured_at": "2026-10-12T23:58:00Z"}
        assert bin_fill(client) == {"LIMBO-01": "near_full"}           # 하단 화면에는 단계만
        send(client, with_fill({**FILL, "level": "empty", "smooth": None, "measured_at": None}))
        assert row(client)["bin_fill"] == {"level": "empty", "smooth": None, "measured_at": None}
        assert bin_fill(client) == {"LIMBO-01": "empty"}


def test_fill_unknown_without_v3_or_null(tmp_path):
    client, _ = make(tmp_path)
    with client:
        assert bin_fill(client) == {}
        send(client, counts(18, 20, robot="LIMBO-01"))                 # 예전 Pi (v2): 채움 모름
        assert row(client)["bin_fill"] is None and bin_fill(client) == {}
        send(client, with_fill(None, robot="LIMBO-02"))
        assert row(client, "LIMBO-02")["bin_fill"] is None and bin_fill(client) == {}


def test_fill_per_robot_and_hidden_when_stale_or_bad_quality(tmp_path):
    client, clock = make(tmp_path)
    with client:
        send(client, with_fill(robot="LIMBO-01"))
        send(client, with_fill({**FILL, "level": "filling"}, robot="LIMBO-02"))
        assert bin_fill(client) == {"LIMBO-01": "near_full", "LIMBO-02": "filling"}
        send(client, with_fill(robot="LIMBO-02", quality="camera_stale"))   # 카메라가 멈춤 → 하단 화면에서 뺌
        assert bin_fill(client) == {"LIMBO-01": "near_full"}
        clock.now = 700                                                # 600 s 넘게 안 옴 (Pi 꺼짐)
        assert bin_fill(client) == {}
        assert row(client)["bin_fill"]["level"] == "near_full"         # 관제 화면에는 마지막 값


def test_fill_not_touched_by_bin_reset(tmp_path):
    client, _ = make(tmp_path)
    with client:
        send(client, with_fill())
        assert reset(client).status_code == 200
        assert row(client)["since_reset"] == {"correct": 0, "total": 0}
        assert row(client)["bin_fill"]["level"] == "near_full" and bin_fill(client) == {"LIMBO-01": "near_full"}


@pytest.mark.parametrize("change, message", [
    ({"bin_fill": {**FILL, "level": "full"}}, "bin_fill.level"),
    ({"bin_fill": {**FILL, "smooth": 100.5}}, "bin_fill.smooth"),
    ({"bin_fill": {**FILL, "smooth": True}}, "bin_fill.smooth"),
    ({"bin_fill": {**FILL, "smooth": "71"}}, "bin_fill.smooth"),
    ({"bin_fill": {**FILL, "measured_at": "2026-10-13 08:58"}}, "bin_fill.measured_at"),
    ({"bin_fill": {"level": "empty"}}, "bin_fill must be"),
    ({"bin_fill": {**FILL, "extra": 1}}, "bin_fill must be"),
    ({"bin_fill": "near_full"}, "bin_fill must be"),
    ({"schema_version": 4}, "schema_version"),
])
def test_fill_validate_rejects(change, message):
    with pytest.raises(EcoError, match=message):
        validate(with_fill(**change))


def test_fill_field_needs_v3(tmp_path):
    client, _ = make(tmp_path)
    with client:
        no_fill = with_fill()
        del no_fill["bin_fill"]
        assert send(client, no_fill).status_code == 422                # v3인데 bin_fill 없음
        assert send(client, {**with_fill(), "schema_version": 2}).status_code == 422   # v2에는 bin_fill 없음
        assert row(client)["last_received_at"] is None
