"""분리수거 성공률 (로봇 하단 디스플레이 장면 ⑤ 나무: 문구 3상태, 그림 5단계). 근거: signage/docs/PRD_로봇_하단_디스플레이_v0.3.md 「분리수거 성공률 계약」

Raspberry Pi(로봇 ROS 2 네트워크 밖)가 POST /api/v1/eco로 묶음을 보내고, 서버가 판정해 visitor/state의 eco로 판정만 내보낸다.

{
  "schema_version": 1,
  "observed_at": "2026-11-25T14:00:00+09:00",   # 센 시각 (Pi 시계)
  "window_start": "2026-11-25T09:00:00+09:00",  # Pi가 카운터를 시작한 시각 (바뀌면 카운터를 처음부터 다시 셈)
  "window_end": "2026-11-25T14:00:00+09:00",    # 마지막으로 센 시각
  "source": "rpi-sorter",
  "evaluation_method": "ai_bin_inspection",      # 수거함에 들어간 뒤 AI가 확인 (넣기 전 예측만으로 센 건수는 안 됨)
  "verified_correct_count": 18,                  # 그중 맞는 칸에 있던 건수 (카운터 시작 뒤 누적)
  "verified_total_count": 20,                    # 확인한 건수 (카운터 시작 뒤 누적)
  "quality": "ok"
}

수거함 비움은 서버가 기억한다(PRD v0.3.10). 관제 화면의 「수거함 비움」이 그 순간 Pi의 누적을 기준점으로
저장하고(eco_state_file), 판정은 「받은 누적 − 기준점」으로 한다. window_start가 바뀌면 기준점은 0.
같은 window_start에서 누적이 거꾸로 가면 422.

형식이 틀리면 거부하고 마지막 정상 값을 그대로 둔다. 형식은 맞지만 조건을 못 넘으면(품질·방법·표본 부족) initial.
판정이 나면 state(문구: positive/negative)와 level(그림 1~4단계, 장식·선물이 늘어남)을 같이 낸다.
경계는 설정 eco_tree_low_percent(60) · eco_positive_percent(80) · eco_tree_high_percent(90):
  initial = 판정 전(그림 0단계, Tree - 0P), level 1 < 60 % ≤ level 2 < 80 % ≤ level 3 < 90 % ≤ level 4
  level 1·2는 negative 문구, 3·4는 positive 문구. 판정이 나면 성적이 낮아도 최소 1단계(빈 나무는 「아직 모름」에만)
오래됨은 Pi의 observed_at이 아니라 서버가 받은 시각으로 판단한다(Pi는 시간 동기화가 보장되지 않음).
"""
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re

SCHEMA_VERSION = 1
FIELDS = {"schema_version", "observed_at", "window_start", "window_end", "source", "evaluation_method",
          "verified_correct_count", "verified_total_count", "quality"}
# 맞고 틀림을 실제로 확인한 방법만 센다. ai_bin_inspection은 PRD v0.3.2에서 더함 (화면에 「AI 확인」)
METHODS = ("ai_bin_inspection", "verified_route_log", "human_audit", "sensor_verified")
MAX_TEXT = 64
MAX_COUNT = 10_000_000
# 시간대까지 적은 ISO 8601 (Pi 시계와 서버 시계를 비교할 수 있게)
ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})")


class EcoError(ValueError):
    pass


def _time(value, name):
    if not isinstance(value, str) or not ISO.fullmatch(value):
        raise EcoError(f"{name} must be ISO 8601 with a time zone, like 2026-11-25T14:00:00+09:00")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise EcoError(f"{name} is not a real date and time") from exc


def _text(value, name):
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_TEXT or not value.isprintable():
        raise EcoError(f"{name} must be 1–{MAX_TEXT} printable characters")
    return value


def _count(value, name):
    # 품질이 나빠 셀 수 없을 때는 null을 보낼 수 있다 (v0.2 계약). 그때는 판정하지 않는다
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_COUNT:
        raise EcoError(f"{name} must be a whole number 0–{MAX_COUNT} or null")
    return value


def validate(payload):
    """Pi가 보낸 묶음을 검사해 정리된 사본을 돌려준다. 형식이 틀리면 EcoError (→ 422)"""
    if not isinstance(payload, dict):
        raise EcoError("Body must be a JSON object")
    if set(payload) != FIELDS:
        missing, extra = sorted(FIELDS - set(payload)), sorted(set(payload) - FIELDS)
        raise EcoError("Fields do not match the contract" + (f"; missing: {', '.join(missing)}" if missing else "")
                       + (f"; unknown: {', '.join(extra)}" if extra else ""))
    if payload["schema_version"] != SCHEMA_VERSION or isinstance(payload["schema_version"], bool):
        raise EcoError(f"schema_version must be {SCHEMA_VERSION}")
    observed = _time(payload["observed_at"], "observed_at")
    start = _time(payload["window_start"], "window_start")
    end = _time(payload["window_end"], "window_end")
    if not start <= end <= observed:
        raise EcoError("Times must be in order: window_start ≤ window_end ≤ observed_at")
    correct = _count(payload["verified_correct_count"], "verified_correct_count")
    total = _count(payload["verified_total_count"], "verified_total_count")
    if (correct is None) != (total is None):
        raise EcoError("verified_correct_count and verified_total_count must both be numbers or both null")
    if correct is not None and correct > total:
        raise EcoError("verified_correct_count cannot exceed verified_total_count")
    return dict(observed_at=observed, epoch=start.astimezone(timezone.utc).isoformat(), source=_text(payload["source"], "source"),
                method=_text(payload["evaluation_method"], "evaluation_method"),
                quality=_text(payload["quality"], "quality"), correct=correct, total=total)


def judge(record, positive_percent, min_samples, low_percent=60, high_percent=90):
    """판정만 (화면에 보여도 되는 것). initial이면 숫자를 내지 않는다(모르는 값을 0 %로 보이지 않게).
    경계는 모두 「이상」이고 버림 전 값으로 비교한다(79.9 %는 80 % 미만 → level 2, 화면 숫자는 79)"""
    if (record is None or record["quality"] != "ok" or record["method"] not in METHODS
            or record["total"] is None or record["total"] < min_samples):
        return dict(state="initial")
    rate = 100 * record["correct"] / record["total"]
    level = 1 + sum(rate >= line for line in (low_percent, positive_percent, high_percent))
    return dict(state="positive" if rate >= positive_percent else "negative", level=level,
                rate_percent=int(rate), correct=record["correct"], total=record["total"], method=record["method"])


class EcoState:
    """마지막 정상 묶음, 서버가 그것을 받은 시각(monotonic), 수거함 비움 기준점.

    기준점 {epoch, correct, total, reset_at, pending}: epoch = 기준점이 속한 Pi 카운터(window_start, UTC ISO).
    pending이면 비움을 눌렀는데 그때 받은 건수가 없어서, 다음에 처음 받은 누적을 기준점으로 삼는다."""

    def __init__(self, settings, monotonic, utc, path=None):
        self.settings, self.monotonic, self.utc = settings, monotonic, utc
        self.path = Path(path) if path else None
        self._record = None
        self._received = None
        self._received_utc = None
        self._skewed = False    # Pi 시계가 어긋났다고 이미 알렸는가 (60초마다 보내도 로그가 쌓이지 않게)
        self._base = self._load()

    def accept(self, payload):
        """검사·저장하고 지금 판정을 돌려준다. 형식이 틀리거나 누적이 거꾸로 가면 EcoError, 마지막 정상 값은 그대로"""
        record = validate(payload)
        base = self._next_base(record)
        if base is not self._base:
            self._base = base
            self._save()
        self._record, self._received, self._received_utc = record, self.monotonic(), self.utc()
        self._check_clock(record["observed_at"])
        return self.view()

    def _next_base(self, record):
        """이 묶음을 받은 뒤의 기준점 (그대로면 같은 객체). 누적이 거꾸로 가면 EcoError"""
        base, correct, total = self._base, record["correct"], record["total"]
        if base["pending"]:
            if total is None:
                return base
            return {**base, "epoch": record["epoch"], "correct": correct, "total": total, "pending": False}
        if base["epoch"] != record["epoch"]:
            if base["epoch"] is not None:
                logging.info("eco: sender counter restarted (window_start changed); counting from its start")
            return {**base, "epoch": record["epoch"], "correct": 0, "total": 0}
        if total is None:
            return base
        last = self._record
        for name, ref in (("the last accepted counts", last if last and last["epoch"] == record["epoch"]
                           and last["total"] is not None else None), ("the bin-emptied baseline", base)):
            if ref is not None and (correct < ref["correct"] or total < ref["total"]
                                    or correct - ref["correct"] > total - ref["total"]):
                raise EcoError(f"Counts went backwards from {name} with the same window_start "
                               f"({ref['correct']}/{ref['total']} → {correct}/{total}); counts are cumulative "
                               "since window_start, so send a new window_start when the counter restarts")
        return base

    def reset(self):
        """수거함 비움: 지금 받은 누적을 기준점으로. 받은 건수가 없으면 다음에 처음 받은 누적으로 (pending).
        파일에 쓰지 못하면 OSError이고 기준점은 그대로"""
        record = self._record
        if record is not None and record["total"] is not None:
            base = dict(epoch=record["epoch"], correct=record["correct"], total=record["total"], pending=False)
        else:
            base = dict(epoch=None, correct=0, total=0, pending=True)
        previous, self._base = self._base, {**base, "reset_at": self.utc()}
        try:
            self._save(strict=True)
        except OSError:
            self._base = previous
            raise
        return self.status()

    def _counts(self):
        """기준점을 뺀 지금 건수 (record 사본). 받은 값이 없으면 None"""
        record, base = self._record, self._base
        if record is None or record["total"] is None:
            return record
        if base["pending"]:   # 비움을 눌렀는데 아직 기준점이 없음 (받은 건수가 있으면 accept가 바로 정하므로 드묾)
            return {**record, "correct": None, "total": None}
        # accept가 epoch를 맞춰 두므로 여기서는 늘 같은 카운터다
        return {**record, "correct": record["correct"] - base["correct"], "total": record["total"] - base["total"]}

    def view(self):
        s = self.settings
        if self._received is None or self.monotonic() - self._received > s.eco_max_age_s:
            return dict(state="initial")
        return judge(self._counts(), s.eco_positive_percent, s.eco_min_samples, s.eco_tree_low_percent, s.eco_tree_high_percent)

    def status(self):
        """관제 화면용: 판정, 받고 있는지, 비운 뒤 건수(오래돼도), 마지막 비움"""
        counts = self._counts()
        age = None if self._received is None else self.monotonic() - self._received
        since = None if counts is None or counts["total"] is None else dict(correct=counts["correct"], total=counts["total"])
        return dict(eco=self.view(), receiving=age is not None and age <= self.settings.eco_max_age_s,
                    last_received_at=self._received_utc, age_s=None if age is None else round(age, 1),
                    quality=None if counts is None else counts["quality"], since_reset=since,
                    reset_at=self._base["reset_at"], reset_pending=self._base["pending"],
                    min_samples=self.settings.eco_min_samples, saved=self.path is not None)

    def _load(self):
        empty = dict(epoch=None, correct=0, total=0, reset_at=None, pending=False)
        if self.path is None or not self.path.exists():
            return empty
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            base = {key: value[key] for key in empty}
            ok = ((base["epoch"] is None or isinstance(base["epoch"], str))
                  and all(type(base[k]) is int and base[k] >= 0 for k in ("correct", "total"))
                  and base["correct"] <= base["total"] and type(base["pending"]) is bool
                  and (base["reset_at"] is None or isinstance(base["reset_at"], str)))
            if not ok:
                raise ValueError("unexpected values")
            return base
        except (OSError, ValueError, KeyError, TypeError) as exc:
            logging.error("eco: cannot read %s (%s); starting without a bin-emptied baseline", self.path, exc)
            return empty

    def _save(self, strict=False):
        """기준점을 파일에 (임시 파일에 쓰고 바꿔 끼워 반쯤 쓴 파일이 남지 않게). 파일을 안 쓰면 메모리에만"""
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_name(self.path.name + ".tmp")
            temp.write_text(json.dumps(self._base, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as exc:
            logging.error("eco: cannot save %s (%s)", self.path, exc)
            if strict:
                raise

    def _check_clock(self, observed):
        try:
            server = datetime.fromisoformat(self.utc().replace("Z", "+00:00"))
        except ValueError:
            return
        skew = abs((observed - server).total_seconds())
        if skew > self.settings.eco_clock_skew_warn_s:
            if not self._skewed:
                logging.warning("eco: sender clock differs from the server by %d s (observed_at %s); "
                                "judging by the time the server received it. Fix the Raspberry Pi clock",
                                skew, observed.isoformat())
            self._skewed = True
        else:
            self._skewed = False
