"""Strict wire models: 텔레메트리 v1·v2, 관제 명령. Contract: relay_prog/docs/PRD.md §3, docs/CONTROL_API_DRAFT.md."""
from datetime import datetime, timedelta
import math
from typing import Annotated, Literal
from uuid import UUID
import re

from pydantic import BaseModel, ConfigDict, Field, AfterValidator, model_validator


def utc_string(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)", value):
        raise ValueError("expected UTC ISO 8601")
    if datetime.fromisoformat(value).utcoffset() != timedelta(0):
        raise ValueError("expected UTC")
    return value


def uuid_string(value: str) -> str:
    return str(UUID(value))


UTC = Annotated[str, AfterValidator(utc_string)]
Nonnegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Finite = Annotated[float, Field(allow_inf_nan=False)]
Count = Annotated[int, Field(ge=0)]
# 로봇 이름. URL 쿼리·화면 표시에 그대로 쓰므로 글자를 좁힌다 (relay_prog bridge.yaml의 robot_id)
RobotId = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._-]+$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Stamp(StrictModel):
    sec: int
    nanosec: Annotated[int, Field(ge=0, lt=1_000_000_000)]


class Topic(StrictModel):
    header_stamp: Stamp | None
    last_received_at: UTC | None
    age_ms: Nonnegative | None
    received_count: Count
    receive_hz: Nonnegative | None

    @model_validator(mode="after")
    def coherent(self):
        metadata = (self.header_stamp, self.last_received_at, self.age_ms)
        if self.received_count == 0:
            if any(x is not None for x in (*metadata, self.receive_hz)):
                raise ValueError("unreceived topic must have null metadata")
        elif any(x is None for x in metadata):
            raise ValueError("received topic requires stamp, UTC and age")
        return self


class Topics(StrictModel):
    odom: Topic
    lidar_raw: Topic
    lidar_filtered: Topic
    camera_raw: Topic


class Motion(StrictModel):
    linear_speed_mps: Nonnegative | None
    angular_velocity_radps: Finite | None
    last_received_at: UTC | None
    age_ms: Nonnegative | None

    @model_validator(mode="after")
    def coherent(self):
        fields = tuple(self.model_dump().values())
        if any(x is None for x in fields) and not all(x is None for x in fields):
            raise ValueError("motion must be entirely populated or entirely null")
        return self


PatrolStateName = Literal["waiting_localization", "patrolling", "pausing", "paused", "completed", "failed"]
ShortText = Annotated[str, Field(max_length=200)]


class Patrol(StrictModel):
    """v2: 순찰 노드 상태(/patrol/state). update_count는 Bridge 세션에서 받은 횟수"""
    state: PatrolStateName | None
    waypoint_index: Count | None
    waypoint_count: Count | None
    waypoint_name: ShortText | None
    has_resumable_task: bool | None
    reason: ShortText | None
    update_count: Count
    last_received_at: UTC | None
    age_ms: Nonnegative | None

    @model_validator(mode="after")
    def coherent(self):
        content = (self.state, self.waypoint_index, self.waypoint_count, self.waypoint_name,
                   self.has_resumable_task, self.reason)
        if self.update_count == 0:
            if any(x is not None for x in (*content, self.last_received_at, self.age_ms)):
                raise ValueError("unreceived patrol must be null")
        else:
            if self.last_received_at is None or self.age_ms is None:
                raise ValueError("received patrol requires UTC and age")
            if any(x is None for x in content) and not all(x is None for x in content):
                raise ValueError("patrol state must be entirely populated or entirely null")
        return self


class Pose(StrictModel):
    """v2: 로봇 위치(/amcl_pose, 지도 좌표)"""
    frame_id: Annotated[str, Field(min_length=1)] | None
    x: Finite | None
    y: Finite | None
    yaw: Annotated[float, Field(ge=-math.pi - 1e-9, le=math.pi + 1e-9, allow_inf_nan=False)] | None
    position_std_m: Nonnegative | None
    last_received_at: UTC | None
    age_ms: Nonnegative | None

    @model_validator(mode="after")
    def coherent(self):
        fields = tuple(self.model_dump().values())
        if any(x is None for x in fields) and not all(x is None for x in fields):
            raise ValueError("pose must be entirely populated or entirely null")
        return self


LauncherStateName = Literal["idle", "running", "exited"]
Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Launcher(StrictModel):
    """v3: Bridge가 로봇 컴퓨터에서 띄운 순찰 노드(start·stop 명령). 로그 경로는 로봇 컴퓨터 기준"""
    commands: Annotated[list[Literal["pause", "resume", "start", "stop"]], Field(max_length=4)]
    state: LauncherStateName
    pid: Annotated[int, Field(gt=0)] | None
    exit_code: int | None
    waypoints_revision: Revision | None
    log: Annotated[str, Field(max_length=500)] | None
    other_patrol_running: bool

    @model_validator(mode="after")
    def coherent(self):
        if len(set(self.commands)) != len(self.commands):
            raise ValueError("commands must be unique")
        if (self.state == "idle") != (self.pid is None):
            raise ValueError("pid only after a launch")
        if self.exit_code is not None and self.state != "exited":
            raise ValueError("exit_code only after exit")
        return self


class Telemetry(StrictModel):
    schema_version: Annotated[int, Field(ge=1, le=3)]
    robot_id: RobotId
    bridge_session_id: Annotated[str, AfterValidator(uuid_string)]
    sequence: Annotated[int, Field(gt=0)]
    sent_at: UTC
    source_clock: Literal["ros_sim", "ros_system"]
    topics: Topics
    motion: Motion
    patrol: Patrol | None = None   # v2에만 있음
    pose: Pose | None = None       # v2부터
    launcher: Launcher | None = None   # v3에만 있음

    @model_validator(mode="after")
    def coherent(self):
        v2 = {"patrol", "pose"} & self.model_fields_set
        if self.schema_version >= 2 and (len(v2) != 2 or self.patrol is None or self.pose is None):
            raise ValueError("v2 requires patrol and pose")
        if self.schema_version == 1 and v2:
            raise ValueError("v1 must not include patrol or pose")
        if self.schema_version == 3 and ("launcher" not in self.model_fields_set or self.launcher is None):
            raise ValueError("v3 requires launcher")
        if self.schema_version < 3 and "launcher" in self.model_fields_set:
            raise ValueError("launcher is v3 only")
        if self.motion.age_ms is not None:
            odom = self.topics.odom
            if odom.received_count == 0:
                raise ValueError("motion requires odom reception")
            if (self.motion.last_received_at != odom.last_received_at
                    or self.motion.age_ms != odom.age_ms):
                raise ValueError("motion must refer to latest odom")
        return self


CommandName = Literal["pause", "resume", "start", "stop"]


class CommandRequest(StrictModel):
    """화면 → 서버 POST /api/v1/commands"""
    command: CommandName
    robot_id: RobotId | None = None   # 없으면 기본 로봇 (Settings.robot_id)


class CommandClaim(StrictModel):
    """Bridge → 서버 POST /api/v1/commands/{request_id}/claim: 서비스를 부르기 직전 "아직 유효한가" """
    robot_id: RobotId
    bridge_session_id: Annotated[str, AfterValidator(uuid_string)]


class CommandResult(StrictModel):
    """Bridge → 서버 POST /api/v1/commands/{request_id}/result"""
    robot_id: RobotId
    bridge_session_id: Annotated[str, AfterValidator(uuid_string)]
    request_id: Annotated[str, AfterValidator(uuid_string)]
    outcome: Literal["accepted", "rejected", "no_response", "service_unavailable", "expired"]
    message: ShortText
    service_latency_ms: Nonnegative | None
    patrol_update_count_at_call: Count

    @model_validator(mode="after")
    def coherent(self):
        answered = self.outcome in ("accepted", "rejected")
        if answered != (self.service_latency_ms is not None):
            raise ValueError("latency only for answered calls")
        return self


class Thresholds(StrictModel):
    odom: Annotated[float, Field(gt=0)] = 3.0
    lidar_raw: Annotated[float, Field(gt=0)] = 3.0
    lidar_filtered: Annotated[float, Field(gt=0)] = 3.0
    camera_raw: Annotated[float, Field(gt=0)] = 3.0


class RobotOverride(StrictModel):
    """로봇별 지도·waypoint 파일. 생략한 항목은 Settings의 공통값"""
    map_yaml: str | None = None
    waypoints_yaml: str | None = None


class Settings(StrictModel):
    robot_id: RobotId = "LIMBO-01"   # 기본 로봇: 항상 목록에 있고 화면이 처음 여는 로봇
    # 미리 등록할 로봇과 그 로봇의 지도·waypoint 파일. 여기 없는 로봇도 텔레메트리를 보내면 자동 등록된다
    robots: dict[RobotId, RobotOverride] = Field(default_factory=dict)
    max_robots: Annotated[int, Field(gt=0, le=256)] = 16   # 자동 등록 상한 (bridge.yaml 오타로 끝없이 늘지 않게)
    bridge_delay_s: Annotated[float, Field(gt=0)] = 3.0
    bridge_disconnect_s: Annotated[float, Field(gt=0)] = 10.0
    topic_delay_s: Thresholds = Field(default_factory=Thresholds)
    browser_delay_s: Annotated[float, Field(gt=1)] = 3.0
    linear_threshold_mps: Annotated[float, Field(gt=0)] = 0.05
    angular_threshold_radps: Annotated[float, Field(gt=0)] = 0.05
    alert_limit: Annotated[int, Field(gt=0, le=100)] = 100
    # 관제 명령 (Dashboard PRD §5.3 데모 기본값과 같음)
    command_ttl_s: Annotated[float, Field(gt=0)] = 5.0
    command_response_timeout_s: Annotated[float, Field(gt=0)] = 5.0
    command_confirm_timeout_s: Annotated[float, Field(gt=0)] = 5.0
    # 순찰 시작·종료: Bridge가 로봇 컴퓨터에서 노드를 띄우고 끄므로 더 길다
    # (시작은 Nav2·위치 확인을 기다리고, 종료는 진행 중인 Nav2 목표 취소를 기다림)
    command_start_response_timeout_s: Annotated[float, Field(gt=0)] = 10.0
    command_start_confirm_timeout_s: Annotated[float, Field(gt=0)] = 60.0
    command_stop_response_timeout_s: Annotated[float, Field(gt=0)] = 10.0
    command_stop_confirm_timeout_s: Annotated[float, Field(gt=0)] = 30.0
    # 지도·waypoint 파일 (저장소 루트 기준 상대경로 또는 절대경로). 없으면 지도 API가 404
    map_yaml: str | None = None
    waypoints_yaml: str | None = None
    # 로봇용 경로(telemetry, commands/next·claim·result)의 공유 토큰 (Authorization: Bearer).
    # 환경 변수 ROBOT_TOKEN이 우선, 없으면 이 파일(저장소 루트 기준 상대경로 또는 절대경로, git에 올리지 않음)
    robot_token_file: str | None = None
    # 토큰 없이 로봇용 경로를 열어 둔다. 127.0.0.1에서만 쓰는 로컬 개발용. 인터넷에 열 때는 false
    allow_no_robot_token: bool = False
    # 화면 로그인용 사용자 DB(SQLite) 파일 (저장소 루트 기준 상대경로 또는 절대경로, git에 올리지 않음).
    # 운영은 /data/users.db (볼륨). 비우면 로그인 없이 연다: allow_no_login일 때만 (127.0.0.1 로컬 개발용)
    users_db: str | None = None
    allow_no_login: bool = False
    session_idle_s: Annotated[float, Field(gt=0)] = 12 * 3600     # 마지막 활동 후 이 시간이 지나면 다시 로그인
    session_max_s: Annotated[float, Field(gt=0)] = 7 * 24 * 3600  # 로그인 후 이 시간이 지나면 다시 로그인
    # 방문자 안내 약도 파일 (저장소 루트 기준 상대경로 또는 절대경로). 기본 로봇의 지도 좌표로 그린다.
    # 관제 화면 '약도 편집'이 읽고 쓰므로 쓸 수 있는 곳(로컬: dashboard/guides/, Docker: /data/guide.yaml).
    # 파일이 없으면 빈 약도로 시작해 처음 저장할 때 만든다. 비우면 약도 API가 404
    guide_yaml: str | None = None
    # 로봇 하단 디스플레이(/display) 내용 폴더 (저장소 루트 기준 상대경로 또는 절대경로): display.json + 팜플렛 그림.
    # 로컬: dashboard/guides/display, Docker: /data/display (처음 시작 때 기본 폴더를 복사). 비우면 디스플레이 API가 404.
    # 방문자 화면과 같이 로그인 없이 읽으므로 visitor_enabled일 때만 열린다
    display_dir: str | None = None
    # 방문자 안내 화면(/visitor)과 그 API. 로그인 없이 누구나 읽으므로 기본은 꺼짐.
    # 켜면 로봇 이름·쉬운 상태·대략 위치(0.5 m 단위)만 내보내고 명령은 받지 않는다
    visitor_enabled: bool = False
    # 분리수거 성공률(POST /api/v1/eco, 하단 디스플레이 장면 ⑤ 나무). 보내는 쪽은 Raspberry Pi(로봇 ROS 네트워크 밖)라서
    # 로봇 토큰과 다른 토큰을 쓴다: 환경 변수 ECO_TOKEN이 우선, 없으면 이 파일. 둘 다 없으면 성공률을 받지 않는다
    # (allow_no_robot_token이면 토큰 없이 받음, 로컬 개발용)
    eco_token_file: str | None = None
    # 수거함 비움 기준점 파일 (저장소 루트 기준 상대경로 또는 절대경로, 서버가 쓴다. Docker: /data/eco_state.json).
    # 관제 화면 「수거함 비움」이 그 순간 Pi의 누적을 기준점으로 저장하고 판정은 「누적 − 기준점」. 비우면 메모리에만(재시작하면 잊음)
    eco_state_file: str | None = None
    # 나무 그림 단계(판정이 났을 때): eco_tree_low_percent 미만 1단계(Tree - 25P), 그 이상 2단계(50P),
    # eco_positive_percent 이상 3단계(75P)·긍정 문구, eco_tree_high_percent 이상 4단계(100P). 낮은 것 < 긍정 < 높은 것
    eco_tree_low_percent: Annotated[float, Field(gt=0, le=100)] = 60
    eco_positive_percent: Annotated[float, Field(gt=0, le=100)] = 80   # 이 % 이상이면 긍정 문구 (그림 3단계부터)
    eco_tree_high_percent: Annotated[float, Field(gt=0, le=100)] = 90
    eco_min_samples: Annotated[int, Field(gt=0)] = 20                  # 확인한 건수가 이보다 적으면 초기 나무
    eco_max_age_s: Annotated[float, Field(gt=0)] = 600                 # 서버가 마지막으로 받은 뒤 이만큼 지나면 초기 나무
    eco_clock_skew_warn_s: Annotated[float, Field(gt=0)] = 600         # Pi 시계가 이만큼 어긋나면 로그 경고 (판정은 그대로)

    @model_validator(mode="after")
    def ordered(self):
        if self.bridge_disconnect_s <= self.bridge_delay_s:
            raise ValueError("disconnect threshold must exceed delay threshold")
        if not self.eco_tree_low_percent < self.eco_positive_percent < self.eco_tree_high_percent:
            raise ValueError("eco percents must be in order: eco_tree_low_percent < eco_positive_percent < eco_tree_high_percent")
        return self
