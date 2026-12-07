# LIMBO Dashboard

FastAPI 수신·관제 서버와 React/TypeScript 관제 화면(LIMBO 관제). 처음 구현 기준은 [Dashboard PRD](docs/PRD.md)이고, 그 뒤 추가한 관제 기능(일시정지·순찰 재개, 지도, 순찰 상태, 상태 요약)의 설계는 [관제 화면 설계](../docs/CONTROL_SCREEN.md), 텔레메트리 v2와 명령 계약은 [관제 계약 초안](../docs/CONTROL_API_DRAFT.md)이 기준이다. 텔레메트리 v1 계약은 [Bridge PRD §3](../relay_prog/docs/PRD.md)을 따른다. PRD와 달라진 점은 [관제 화면 설계의 「PRD와 달라지는 것」](../docs/CONTROL_SCREEN.md#prd와-달라지는-것)에 정리되어 있고, 변경 이력은 [CHANGELOG](../docs/CHANGELOG.md) (24)~(29), (32)에 있다.


- `/`: 실제 수신 화면. 순찰 상태에 따라 주행 시작·정지·재개가 한 버튼에 나타나며 waypoint 편집을 지원한다.
- `/?page=guide`: **약도 편집**. 하단 디스플레이 위치 문구(「○○에 있어요」)에 쓸 구역(강의실·행사장·화장실·입구 등)과 이름을 기본 로봇의 지도 좌표 위에 그려 `guide_yaml`에 저장한다. 사각형·다각형·표시점, 구역 종류(색·이름·아이콘) 추가, 되돌리기, 약도만 보기. 방문자 화면(`/visitor`)에는 약도를 그리지 않는다. 메인 약도를 **그림 파일**(PNG·JPG·WebP)로 바꿀 수 있다: 틀을 내려받아 그 위에 그린 그림은 크기로, 이미 있는 안내도는 기준점 3쌍 이상으로 지도에 맞춘다. 순찰 중에도 편집할 수 있다(`docs/CONTROL_SCREEN.md` E)
- `/demo`: 독립 Mock 공급자. 실제 서버 API/WebSocket에 접속하지 않는다. 가상 데이터·알림·명령 결과는 이 페이지의 메모리에만 존재한다.
- `/display`: **로봇 하단 디스플레이**(1920×1080 키오스크, 로그인 없음·조작 없음, `visitor_enabled`일 때만). 로봇 위치(약도 구역 이름)·상태·순찰 진행·행사 일정·`/visitor` QR과 팜플렛을 회전 규칙대로 돌린다. `?robot=LIMBO-02`로 붙은 로봇을 고르고(없으면 기본 로봇), `?demo`는 서버 없이 가상 데이터. 일정·팜플렛은 `display_dir` 폴더(`guides/README.md`). 장면 ⑤ 나무는 `POST /api/v1/eco`로 받은 분리수거 성공률(아래 「분리수거 성공률」). 설계는 `ui/DESIGN.md` 6절, 근거는 `signage/docs/PRD_로봇_하단_디스플레이_v0.3.md`
- 서버 자체는 ROS2를 쓰지 않는다. 주행 시작·순찰 종료도 서버는 명령을 쌓기만 하고, **로봇 컴퓨터의 Bridge**가 그 컴퓨터에서 `patrol_node`를 띄우고 끈다. 그래서 서버를 ROS가 없는 다른 컴퓨터(예: AWS)에 두어도 된다. 로봇 쪽에는 ROS 2 Jazzy, 빌드된 `limbo_patrol`, Bridge가 필요하다. 한 로봇, 단일 프로세스, 메모리 최신 상태 및 최근 알림 100건을 지원한다. 서버 재시작 시 관제 상태가 초기화되며 브라우저 새로고침은 서버 이력을 지우지 않는다.

- `/`: 실제 관제 화면. 맨 위 상태 한 줄 요약(정상 / 확인 필요 / 연결 끊김), 순찰·이동 카드, 지도(로봇 위치·방향, 순찰 경로, 다음 목표, 로봇 따라가기), **일시정지·순찰 재개** 버튼, 접어 둔 「센서 수신 상세」(토픽 4개), 알림으로 구성된다. 두 버튼은 서버 명령 API를 거쳐 Bridge가 순찰 노드의 `/patrol/pause`·`/patrol/resume` 서비스를 부르는 **실제 제어**다. 프로그램 재시작 버튼은 없다.
- `/demo`: 독립 Mock 공급자. 실제 서버 API/WebSocket에 접속하지 않는다. 가상 데이터·순찰·위치·알림·명령 결과는 이 페이지의 메모리에만 존재한다.
- 서버는 ROS2 설치 없이 실행된다. 한 로봇, 단일 프로세스, 메모리 최신 상태, 마지막 명령 하나, 최근 알림 100건을 지원한다. 서버 재시작 시 초기화되며 브라우저 새로고침은 서버 이력을 지우지 않는다.
- 순찰 상태·위치·제어는 텔레메트리 **v2 이상**을 보내는 Bridge(`relay_prog`)와 순찰 노드(`limbo_patrol`)가 있어야 동작한다. 주행 시작·순찰 종료는 **v3**(`launcher` 추가)를 보내는 Bridge가 있어야 열린다. v2를 보내는 이전 Bridge가 연결되면 두 버튼은 「로봇의 Bridge를 업데이트해야 사용할 수 있습니다」로 잠긴다. v1 송신기만 연결하면 순찰 카드·지도 위 로봇은 비어 있고, 순찰 재개는 잠긴다. 일시정지는 눌러서 요청을 만들 수 있지만 v1 송신기는 명령을 가져가지 않으므로 실행되지 않는다(「버튼 잠금」 참고).


## 명령 실행 디렉터리

이 문서의 명령은 **현재 PC의 실제 저장소 위치**를 기준으로 작성했다.

| 용도 | 명령을 실행할 디렉터리 |
|---|---|
| 저장소 루트 · 기존 Bridge 실행 · 실제 ROS2 통합 검증 | `/home/itkwon/limbo_ros2_workspace/final_team7` |
| Dashboard 서버 설치·실행 · 가상 송신기 · Python 테스트 | `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard` |
| UI 설치·빌드·개발 서버 · UI 단위 테스트 · 브라우저 테스트 | `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui` |

**각 명령 블록의 첫 `cd`부터 실행한다.** 따라서 새 터미널을 어느 디렉터리에서 열었든 같은 순서로 실행할 수 있다. 터미널마다 현재 디렉터리는 독립적이므로, 다른 터미널에서 수행한 `cd`는 적용되지 않는다. 다른 PC에 복제했다면 아래 명령의 `/home/itkwon/limbo_ros2_workspace/final_team7` 부분을 해당 PC의 저장소 절대 경로로 바꾼다.

예를 들어 저장소가 `/home/david/limbo`에 있다면 위 경로를 모두 `/home/david/limbo`로 바꾼다. `node --version`이 22 또는 24인지 확인한 다음 UI 명령을 실행한다. 기존 Node 18에서는 이 UI의 설치·빌드를 진행하지 않는다.

## 설치

Python 3.12, Node.js 22 또는 24, pnpm 10.17.1을 준비한다. 검증 환경은 Python 3.12.3, Node.js 24.19.0이다. ROS/YOLO 환경과 분리한 가상환경을 사용한다.

서버 의존성 설치 — 실행 디렉터리: `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard`.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
```

UI 의존성 설치 및 빌드 — 실행 디렉터리: `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui`.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui
corepack pnpm install --frozen-lockfile
corepack pnpm build
```

`corepack`이 없다면 Node.js 설치 환경에서 `npm install --global pnpm@10.17.1`로 pnpm을 설치하고 아래 `corepack pnpm` 대신 `pnpm`을 사용한다. 이 전역 설치 명령은 실행 디렉터리와 무관하다. Python 직접 의존성은 `dashboard/requirements.txt`, 검증된 전체 버전은 `dashboard/requirements.lock`, UI 버전은 `dashboard/ui/package.json`과 `dashboard/ui/pnpm-lock.yaml`로 고정한다. 패키지 설치에는 네트워크가 필요하며 실행 시 외부 폰트나 CDN에 접속하지 않는다.

## Dashboard와 Bridge 한 번에 실행

UI 빌드와 `limbo_bringup`·`limbo_telemetry_bridge` 빌드가 끝난 뒤, 저장소 루트에서 다음처럼 실행한다. `start_dashboard.launch.py`가 FastAPI 서버(127.0.0.1:8000)와 telemetry Bridge를 함께 관리한다. 별도 UI 개발 서버는 필요 없다.

```bash
cd ~/limbo
source /opt/ros/jazzy/setup.bash
source limbo/install/setup.bash
ros2 launch limbo_bringup start_dashboard.launch.py
```

서버가 준비되면 기본 브라우저에서 `http://127.0.0.1:8000/`을 자동으로 연다. 자동 열기를 끄려면 `open_browser:=false`를 붙인다.

종료는 해당 터미널에서 `Ctrl+C`. 한 프로세스가 먼저 끝나도 launch가 다른 프로세스를 정리한다. 기존 Dashboard 서버나 Bridge가 실행 중이면 먼저 종료해야 한다. 기본 경로는 이 저장소의 `dashboard/`와 `relay_prog/`이며, 다른 배치에서는 `repo_root:=/absolute/path/to/repo`를 지정한다. `ros_domain_id` 기본값은 launch 파일에 지정된 `97`이다. 다른 도메인을 사용할 때는 `ros_domain_id:=번호`로 바꾼다. 주행 시작 때 Bridge가 띄우는 순찰 노드도 Bridge 프로세스의 `ROS_DOMAIN_ID`를 그대로 쓴다(Dashboard 서버에는 ROS 설정이 없다).

## 실행·종료

UI 빌드 완료 후, **서버는 `dashboard/ui`가 아닌 `dashboard` 디렉터리에서 실행한다.** 이 서버 하나가 빌드된 실제 화면과 데모 화면을 모두 제공하므로 일반 실행에는 별도 UI 터미널이 필요 없다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
.venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --workers 1
```

실제 수신: <http://127.0.0.1:8000/> · 가상 제어: <http://127.0.0.1:8000/demo>.
종료는 `Ctrl+C`. 서버는 빌드된 UI를 직접 제공한다. `--workers`는 반드시 1이며, 상태 공유 저장소와 명령 대기열이 프로세스 메모리에 있으므로 다중 worker를 사용하지 않는다. 기본 `config.json`은 로컬 개발용이라 로봇 토큰 없이 연다(`allow_no_robot_token: true`). 서버 자체에는 화면 로그인이 없으므로 `127.0.0.1` 밖으로 열 때는 아래 「로봇 토큰과 인터넷 공개」를 따른다.

개발 시에는 위 일반 실행 서버를 종료하고 다음 두 터미널을 사용한다.

첫 번째 터미널 — FastAPI 개발 서버, 실행 디렉터리: `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard`.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
.venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --reload
```

두 번째 터미널 — Vite 개발 UI, 실행 디렉터리: `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui`.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui
corepack pnpm dev
```

개발 UI는 <http://127.0.0.1:5173/>. Vite가 `/api` HTTP/WebSocket과 `/healthz`를 8000으로 프록시한다. 양쪽 터미널에서 `Ctrl+C`로 종료한다. 서버 포트를 바꾸면 개발 프록시의 대상도 `ui/vite.config.ts`에서 맞춘다.

## 로봇 토큰과 인터넷 공개

서버의 경로는 두 종류다.

| 종류 | 경로 | 보호 |
|---|---|---|
| 로봇용 (Bridge가 부름) | `POST /api/v1/telemetry`, `GET /api/v1/commands/next`, `POST /api/v1/commands/{id}/claim`, `POST /api/v1/commands/{id}/result` | 서버가 **공유 토큰**으로 검사: `Authorization: Bearer <토큰>`. 없거나 틀리면 401 `unauthorized` |
| 분리수거 성공률 (Raspberry Pi가 부름) | `POST /api/v1/eco` | 로봇 토큰과 **다른** 성공률 전용 토큰(`ECO_TOKEN` 또는 `eco_token_file`)으로 검사. 토큰을 정하지 않으면 404 `eco_not_configured`(로컬 `allow_no_robot_token`이면 토큰 없이 받음). 아래 「분리수거 성공률」 |
| 브라우저용 | 나머지 `/api/v1/*`(명령 요청·상태·WebSocket·지도·waypoint·회원 관리·분리수거 상태 `GET /api/v1/eco`·수거함 비움 `POST /api/v1/eco/reset`) | 서버가 **로그인 세션**(쿠키)으로 검사. 아래 「화면 로그인·회원 관리」 |
| 누구나 | 화면 파일(`/`, `/demo`, `/assets`), `/api/v1/auth/login`·`/auth/logout`, `/healthz` | 검사 없음. 화면은 열리지만 로그인 전에는 로그인 창만 보인다. 데모(`/demo`)는 서버 API를 쓰지 않는다 |

토큰은 서버와 Bridge가 **같은 값**을 쓴다. git에 올리지 않는다. 16자 이상, 공백 없이. 만들기:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

서버가 토큰을 읽는 순서: 환경 변수 `ROBOT_TOKEN` → `config.json`의 `robot_token_file`(파일 내용, 저장소 루트 기준 상대경로 또는 절대경로). 둘 다 없으면 `allow_no_robot_token: true`일 때만 토큰 없이 열고, 아니면 **서버가 시작하지 않는다**(`RuntimeError: Set ROBOT_TOKEN or robot_token_file`). 파일이 없거나 비었거나 짧아도 시작하지 않는다.

Bridge가 토큰을 읽는 순서: 환경 변수 `LIMBO_ROBOT_TOKEN` → `bridge.yaml`의 `token_file`. 둘 다 없으면 헤더를 보내지 않는다. 서버가 401을 돌려주면 Bridge는 10초 간격으로 다시 시도하며 `server rejected the robot token` 경고를 남긴다. 토큰을 `http://`로 다른 컴퓨터에 보내면(평문) 시작할 때 경고한다. 인터넷 너머는 `https://`를 쓴다.

**로컬 개발(127.0.0.1)**: 기본 설정 그대로면 토큰 없이 된다(서버 `allow_no_robot_token: true`, Bridge `token_file: null`). 로컬에서 토큰까지 시험하려면:

```bash
# 저장소 루트에서. relay_prog/state/는 git에서 제외됨
mkdir -p relay_prog/state
python3 -c "import secrets; print(secrets.token_urlsafe(32))" > relay_prog/state/robot_token
chmod 600 relay_prog/state/robot_token

# 서버 (dashboard에서): 토큰을 환경 변수로
cd dashboard
ROBOT_TOKEN=$(cat ../relay_prog/state/robot_token) .venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --workers 1

# Bridge (다른 터미널, 저장소 루트에서): 환경 변수로 주거나 bridge.yaml에 token_file: relay_prog/state/robot_token
LIMBO_ROBOT_TOKEN=$(cat relay_prog/state/robot_token) ros2 run limbo_telemetry_bridge bridge --config relay_prog/src/limbo_telemetry_bridge/config/bridge.yaml

# 확인: 토큰 없으면 401, 있으면 422(본문 검사까지 감)
curl -s -o /dev/null -w "%{http_code}\n" -X POST -H 'content-type: application/json' -d '{}' http://127.0.0.1:8000/api/v1/telemetry
curl -s -o /dev/null -w "%{http_code}\n" -X POST -H 'content-type: application/json' -H "Authorization: Bearer $(cat ../relay_prog/state/robot_token)" -d '{}' http://127.0.0.1:8000/api/v1/telemetry
```

환경 변수 `ROBOT_TOKEN`이 있으면 `allow_no_robot_token: true`여도 토큰을 검사한다. 가상 송신기도 `--token`(기본값은 환경 변수 `ROBOT_TOKEN`)으로 헤더를 붙인다.

## 화면 로그인·회원 관리

관제 화면은 서버 안의 사용자 DB(SQLite 파일 하나)로 로그인한다. 계정은 **모두 관리자** 한 등급이라, 로그인한 사람은 누구나 관제 조작(정지·재개·순찰 시작·종료, waypoint 편집)과 회원 관리를 할 수 있다. 자가 가입은 없고 계정은 다른 관리자가 만들어 준다.

| 항목 | 내용 |
|---|---|
| 사용자 DB | 설정의 `users_db`. 운영(컨테이너)은 `/data/users.db`(볼륨이라 컨테이너를 다시 만들어도 남음). 비밀번호는 scrypt 해시로만 저장 |
| 첫 관리자 | 계정이 하나도 없을 때 서버가 시작하면 환경 변수 `ADMIN_USERNAME`·`ADMIN_PASSWORD`로 만든다. 그 비밀번호는 임시라 첫 로그인 때 새 비밀번호로 바꾸기 전에는 관제 화면을 쓸 수 없다. 계정이 있으면 두 값은 무시된다. 계정도 없고 두 값도 없으면 **서버가 시작하지 않는다**(`RuntimeError: No dashboard users yet`) |
| 회원 관리 | 화면 헤더의 「회원 관리」: 계정 추가(아이디·이름·임시 비밀번호), 비밀번호 초기화, 사용 중지·다시 사용, 삭제. 새 계정과 초기화한 비밀번호는 임시라 본인이 첫 로그인 때 바꾼다 |
| 규칙 | 아이디는 영문·숫자·`_.-` 3~32자(대소문자 구분 없이 같은 아이디), 비밀번호 5자 이상. 자기 계정은 삭제·사용 중지할 수 없고(다른 관리자가 함), 사용 중인 마지막 계정은 지울 수 없다 |
| 세션 | 로그인하면 `limbo_session` 쿠키(HttpOnly, SameSite=Strict, https면 Secure). 마지막 활동 후 12시간(`session_idle_s`), 로그인 후 7일(`session_max_s`)이 지나면 다시 로그인. 실시간 화면을 보고 있는 것도 활동으로 친다 |
| 바로 끊김 | 로그아웃, 사용 중지, 삭제, 비밀번호 초기화를 하면 그 계정의 로그인이 모두 끊긴다. 열려 있던 실시간 화면도 30초 안에 로그인 창으로 돌아간다. 본인이 비밀번호를 바꾸면 지금 기기만 남고 다른 기기의 로그인이 끊긴다 |
| 공격 대비 | 같은 IP·같은 아이디로 5분에 10번 틀리면 잠시 429. 다른 사이트에서 보낸 변경 요청(`Origin`이 다름)은 403 `cross_site_request` |
| 기록 | 로그인·로그인 실패·회원 관리·명령·waypoint 변경을 누가 했는지 서버 로그에 `audit:`로 남긴다. 명령은 스냅샷 `command.issued_by`에도 아이디가 들어간다 |

**비밀번호를 잊었을 때·계정을 명령으로 다룰 때** (서버가 켜져 있어도 됨, 비밀번호는 화면에 보이지 않게 두 번 묻는다):

```bash
# 컨테이너(서버의 dashboard/에서)
docker compose exec dashboard python -m server.users list
docker compose exec dashboard python -m server.users passwd admin      # 다시 설정 + 그 계정 로그인 모두 끊기 + 사용 중지였으면 다시 사용
docker compose exec dashboard python -m server.users add park --name 박관제 --temporary   # --temporary: 첫 로그인 때 바꾸게 함
# 로컬: --db 로 파일을 준다
.venv/bin/python -m server.users --db /tmp/users.db add admin
```

**로컬 개발(127.0.0.1)**: 기본 `config.json`은 `users_db: null`, `allow_no_login: true`라 로그인 없이 열린다(헤더에 계정 메뉴가 없음). `users_db`가 없는데 `allow_no_login`도 아니면 서버가 시작하지 않는다. 로컬에서 로그인까지 시험하려면 `users_db`를 넣은 설정으로 띄운다:

```bash
# dashboard에서. users.db는 git에서 제외됨
cp config.json /tmp/login-config.json
python3 - <<'PY'
import json; c = json.load(open('/tmp/login-config.json')); c.update(users_db='dashboard/users.db', allow_no_login=False)
json.dump(c, open('/tmp/login-config.json', 'w'), indent=2)
PY
DASHBOARD_CONFIG=/tmp/login-config.json ADMIN_USERNAME=admin ADMIN_PASSWORD=temp1 \
  .venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --workers 1
```

## 인터넷(AWS) 배포

컨테이너 두 개(관제 서버 + Caddy)로 올린다. 처음부터 끝까지의 순서는 [docs/AWS_DEPLOY.md](../docs/AWS_DEPLOY.md)를 따른다.

| 파일 | 내용 |
|---|---|
| `Dockerfile` | UI 빌드(node 24, pnpm lockfile 그대로) → Python 3.12 서버. `uvicorn --workers 1` 고정, root 아닌 사용자. 빌드 context는 저장소 루트(지도·기본 waypoint가 `limbo/`에 있음), 넣는 파일은 `Dockerfile.dockerignore`가 고름 |
| `docker-compose.yml` | `dashboard`(8000, 밖으로 안 엶) + `caddy`(80·443). 볼륨: `waypoints`(`/data`: 편집한 waypoint와 사용자 DB `users.db`), `caddy_data`(인증서) |
| `Caddyfile` | HTTPS 자동 발급만. 로그인은 서버가 한다(화면은 로그인 세션, 로봇용 4경로는 토큰). 로봇용 경로는 압축하지 않음 |
| `.env.example` | `DOMAIN`, `ADMIN_USERNAME`/`ADMIN_PASSWORD`(첫 관리자, 처음 시작 때만), `ROBOT_TOKEN`, `MAP_YAML`, `INITIAL_WAYPOINTS`, `INITIAL_GUIDE`(선택). 복사해 `.env`로(git 제외) |
| `deploy/config.json`, `deploy/entrypoint.sh` | 컨테이너용 설정(waypoint는 `/data/waypoints.yaml`, 약도는 `/data/guide.yaml`, 사용자 DB는 `/data/users.db`, `allow_no_robot_token: false`, `allow_no_login: false`). 처음 시작 때 볼륨이 비었으면 `INITIAL_WAYPOINTS`를 복사하고, `MAP_YAML`을 설정에 끼운 뒤 서버 실행 |

## 주행 시작·정지·재개·종료

실제 화면의 제어 버튼은 Bridge가 보고한 순찰 상태에 따라 **주행 시작 → 주행 정지 → 주행 재개**로 바뀐다. 정지는 기존 `/patrol/pause` 서비스를 이용하는 **일시정지**이며 노드를 종료하지 않는다. 재개는 `/patrol/resume`으로 현재 순찰을 이어 간다. 주행 정지는 일시정지, **순찰 종료**는 노드 종료다.

네 동작 모두 같은 명령 통로를 쓴다: 화면 → `POST /api/v1/commands` → 서버 대기열 → Bridge가 `commands/next`로 가져가 `claim` → 실행 → `result` 보고 → 서버가 텔레메트리로 확인. 서버는 subprocess도 ROS도 쓰지 않는다. 로봇은 서버로 나가는 HTTP(S) 연결만 쓰므로 로봇 쪽에 들어오는 포트를 열 필요가 없다.

- **주행 시작**(`start`): 서버는 명령을 만드는 순간 `waypoints_yaml`을 읽어 검사하고, waypoint 목록·`revision`·지도 범위를 명령에 담는다(서버 YAML이 원본). Bridge는 받은 목록을 서버와 같은 규칙으로 다시 검사한 뒤, 로봇 컴퓨터의 `patrol_launch.waypoint_dir/dashboard_waypoints.yaml`에 원자적으로 저장하고(임시 파일 → `os.replace`) 그 **절대 경로**를 `waypoints` 파라미터로 넘겨 `patrol_node`를 띄운다. 순찰 노드가 `waiting_localization` 또는 `patrolling`을 보고하면 성공이다(기본 60초, `command_start_confirm_timeout_s`). 노드가 그 전에 끝나면 종료 코드와 로봇 쪽 로그 경로를 담아 실패로 끝낸다.
- **순찰 종료**(`stop`): Bridge가 **자기가 띄운** 노드에만 SIGTERM을 보낸다. 순찰 노드는 진행 중인 Nav2 목표를 취소하고 취소 결과를 받은 뒤 끝난다. Bridge가 노드 종료를 보고하거나 순찰 상태가 사라지면 성공이다(기본 30초, `command_stop_confirm_timeout_s`). 다른 터미널에서 띄운 노드는 끌 수 없다(버튼에 「다른 곳에서 띄운 순찰 노드는 여기서 끌 수 없습니다」).
- **중복 실행 거부**: 이미 순찰 노드가 돌고 있으면 시작 버튼이 잠기고, 서버도 409 `patrol_already_running`으로 거절한다. Bridge는 로봇 컴퓨터의 `/proc`를 2초마다 검사해 다른 터미널에서 띄운 `patrol_node`도 `other_patrol_running`으로 보고하고, 실행 직전에도 다시 검사해 있으면 `rejected`(사유 `patrol_already_running`)로 알린다.
- 노드가 끝났는데 Bridge에 오래된 순찰 상태가 남아 있어도(`launcher.state`가 `exited`) 주행 버튼은 **주행 시작**으로 돌아온다.
- **Bridge를 끄면 Bridge가 띄운 순찰 노드도 SIGTERM으로 같이 끈다**(Bridge 없이는 화면에서 일시정지도 할 수 없으므로). 15초 안에 안 끝나면 그때만 SIGKILL.
- Bridge 쪽 설정(ROS setup 경로, 워크스페이스, waypoint 저장 디렉터리, `use_sim_time`)은 [relay_prog README](../relay_prog/README.md) 「설정」의 `patrol_launch`를 본다.

일반 터미널에서 `ros2 run limbo_patrol patrol_node`를 파라미터 없이 실행하면 설치된 패키지의 `test_waypoints.yaml`을 읽는다. 화면에서 편집한 경로는 주행 시작 때 로봇으로 보내지므로 그 수동 실행에는 반영되지 않는다. 수동 실행에서도 편집한 경로를 쓰려면 한 번 화면에서 시작한 뒤 생긴 `-p waypoints:=<저장소>/relay_prog/state/waypoints/dashboard_waypoints.yaml`을 지정한다.

## Waypoint 지도 편집

실제 화면(`/`)에서 주행 제어 버튼과 순찰 종료 버튼 아래의 Waypoint 목록을 조회하고 `새 지점 만들기`, `이름 변경`, `위치 교체`, `삭제`를 사용할 수 있다. 목록의 ⋮⋮ 손잡이를 다른 행으로 끌어 놓으면 순서가 바뀐다. 마지막 지점은 `stop`이어야 하므로 이를 어기는 순서 변경은 저장하지 않는다. 추가하거나 위치를 바꿀 때 지도를 클릭하여 좌표를 고른다. 저장하면 서버 컴퓨터의 `config.json`의 `waypoints_yaml` 파일(원본)에 반영되고 목록과 지도도 갱신된다. 로봇에는 다음 **주행 시작** 때 명령에 실려 전달된다. 기본 설정은 `limbo/src/limbo_patrol/config/test_waypoints.yaml`이다. 다른 월드 또는 순찰 파일을 쓸 때는 `map_yaml`과 `waypoints_yaml`을 실제 실행 설정에 맞추고 Dashboard 서버를 다시 시작해야 한다.

순찰 노드는 시작할 때 waypoint 파일을 한 번 읽어 메모리에 보관한다. 주행 중과 일시정지 중에는 waypoint 추가·이름 변경·위치 교체·삭제·순서 변경을 사용할 수 없고, 버튼에 마우스를 올리면 "주행 완료 후 변경 가능합니다"가 표시된다. 저장 API도 409 `patrol_active`로 거절한다. 판단 근거는 Bridge가 보고한 상태다: Bridge가 띄운 노드가 실행 중이거나, 다른 곳에서 띄운 노드가 있거나, 순찰 상태가 활성(위치 확인 중·순찰 중·멈추는 중·일시정지)인데 Bridge가 띄운 노드가 끝났다고 하지 않은 경우. 주행 시작·순찰 종료 요청을 처리하는 동안에도 잠근다(보낸 경로와 파일이 어긋나지 않게). 순찰이 완료되거나 노드가 종료된 뒤 편집한 경로는 다음 순찰 시작 시 적용된다. 파일은 저장 중 문제가 생겨도 기존 내용을 지키도록 원자적으로 교체한다. 다른 편집자가 먼저 파일을 바꾸면 저장 요청이 거절되고 화면의 목록을 다시 불러온다. 마지막 지점은 `stop`이어야 하므로 마지막 정지 지점을 바로 삭제할 수 없다. 새 `pass` 지점은 마지막 정지 지점 앞에 삽입된다. 새 지점의 `yaw`와 `wait_sec`는 0으로 저장하고, 기존 지점을 이동할 때 기존 값은 유지한다.

API: `GET /api/v1/waypoints`로 목록과 `revision`을 읽고, `PUT /api/v1/waypoints`에 `revision` 및 변경 작업을 보낸다. 작업은 `add`(`waypoint`의 `name/type/x/y`), `move`(`name/x/y`), `delete`(`name`), `rename`(`name/new_name`), `reorder`(`order`에 현재 이름 전체를 원하는 순서로 지정)다. `GET /api/v1/map`도 저장된 목록을 다시 읽는다.

`/demo`에서는 같은 조작을 시연할 수 있다. 데모 변경은 브라우저 메모리에만 유지되며 새로고침하면 초기화된다. 실제 YAML은 수정하지 않는다.

## 설정과 상태 해석

기본 [config.json](config.json)을 수정하거나 `DASHBOARD_CONFIG`로 다른 JSON 경로를 지정한 후 서버를 다시 실행한다. 실행 디렉터리는 `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard`다. 아래 `/absolute/path/config.json`은 사용할 설정 파일의 실제 절대 경로로 바꾼다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
DASHBOARD_CONFIG=/absolute/path/config.json .venv/bin/python -m uvicorn server.app:app --host 127.0.0.1 --port 8000 --workers 1
```

| 설정 | 기본값 |
|---|---|
| `robot_id` | `LIMBO-01`. 기본 로봇: 항상 목록에 있고 화면이 처음 여는 로봇 (「여러 로봇」) |
| `robots` | `{}`. 미리 등록할 로봇과 그 로봇의 `map_yaml`·`waypoints_yaml`. 생략한 항목은 공통값 |
| `max_robots` | 16. 자동 등록 상한, 넘으면 텔레메트리가 429 `too_many_robots` |
| `bridge_delay_s` / `bridge_disconnect_s` | 3초 / 10초, 정확한 경계부터 적용 |
| `topic_delay_s` | odom, lidar_raw, lidar_filtered, camera_raw 각각 3초 |
| `browser_delay_s` | 3초. 1초 갱신 간격보다 커야 함 |
| `linear_threshold_mps` / `angular_threshold_radps` | 0.05 m/s / 절대값 0.05 rad/s |
| `alert_limit` | 100, 1~100 |
| `command_ttl_s` | 5초. 이 안에 Bridge가 가져가지 않으면 `expired`(실행 안 함) |
| `command_response_timeout_s` | 5초. 전달(또는 claim) 후 로봇 응답 제한, 넘으면 `no_response` |
| `command_confirm_timeout_s` | 5초. 응답 후 순찰 상태로 확인하는 제한, 넘으면 `unconfirmed` |
| `command_start_response_timeout_s` / `command_start_confirm_timeout_s` | 10초 / 60초. 주행 시작 전용 (노드 기동·위치 확인을 기다림) |
| `command_stop_response_timeout_s` / `command_stop_confirm_timeout_s` | 10초 / 30초. 순찰 종료 전용 (Nav2 목표 취소 후 노드 종료를 기다림) |
| `map_yaml` | `limbo/src/limbo_navigation/maps/human_test_map.yaml`. 생략하면 지도 API가 404 |
| `waypoints_yaml` | `limbo/src/limbo_patrol/config/test_waypoints.yaml`. 순찰 경로의 원본. 주행 시작 명령에 실려 로봇으로 간다 |
| `guide_yaml` | `dashboard/guides/human_test_map_guide.yaml`(컨테이너는 `/data/guide.yaml`). 안내 약도 파일(구역 이름을 하단 디스플레이가 씀). 기본 로봇의 지도 좌표(m)로 그리고, 관제 화면이 읽고 쓰므로 **쓸 수 있는 곳**에 둔다. 파일이 없으면 빈 약도로 시작해 처음 저장할 때 만든다. 약도 그림은 옆 폴더 `<이름>_files/`(컨테이너는 `/data/guide_files/`). 생략하면 약도 API가 404 `guide_not_configured` |
| `display_dir` | `dashboard/guides/display`(컨테이너는 `/data/display`, 처음 시작 때 이미지의 기본 폴더를 복사). 로봇 하단 디스플레이 내용 폴더: `display.json`(일정·문구·팜플렛 목록·장면 길이·겨울 꾸밈 `theme`) + 팜플렛 그림(PNG·JPEG·WebP). 파일을 바꾸면 다음 요청에 반영된다. 방문자 화면처럼 `visitor_enabled`일 때만 열린다. 생략하면 디스플레이 API가 404 |
| `eco_token_file` | `null`. 분리수거 성공률(`POST /api/v1/eco`) 토큰 파일. 환경 변수 `ECO_TOKEN`이 우선. 로봇 토큰과 같으면 서버가 시작하지 않는다 |
| `eco_state_file` | `null`(컨테이너는 `/data/eco_state.json`). 수거함 비움 기준점 파일. 서버가 쓰므로 **쓸 수 있는 곳**에 둔다. 생략하면 기준점을 메모리에만 두어 서버를 다시 켜면 잊는다(시작 때 경고). 읽을 수 없는 파일이면 로그에 남기고 기준점 없이 시작 |
| `eco_tree_low_percent` · `eco_positive_percent` · `eco_tree_high_percent` | `60` · `80` · `90`. 나무 그림 단계의 경계(%): 미만 1단계(25P), 이상 2단계(50P), 긍정 이상 3단계(75P)·긍정 문구, 높은 것 이상 4단계(100P). 이 순서로 커야 한다(아니면 서버가 시작하지 않음) |
| `eco_min_samples` · `eco_max_age_s` · `eco_clock_skew_warn_s` | `20` · `600` · `600`. 판정에 필요한 최소 건수, 서버가 마지막으로 받은 뒤 초기 나무(0P)로 돌아가는 시간(초), 보낸 쪽 시계가 이만큼 어긋나면 로그 경고(초) |
| `robot_token_file` | `null`. 로봇용 경로 토큰 파일. 환경 변수 `ROBOT_TOKEN`이 우선 (「로봇 토큰과 인터넷 공개」) |
| `allow_no_robot_token` | 기본 `config.json`은 `true`(로컬 개발), 설정에서 빼면 `false`. 토큰이 없을 때 로봇용 경로를 열어 둘지. **인터넷에 열 때는 `false`** |

예전 `patrol_ros_domain_id`·`patrol_use_sim_time`은 지웠다(서버가 순찰 노드를 띄우지 않으므로). 설정 파일에 남아 있으면 서버가 시작하지 않으니 지운다. 같은 역할은 Bridge 프로세스의 `ROS_DOMAIN_ID`와 `bridge.yaml`의 `patrol_launch.use_sim_time`이 한다.

`map_yaml`·`waypoints_yaml`·`guide_yaml`은 절대경로이거나 **저장소 루트 기준** 상대경로다. 지도는 8비트 P5 PGM만 읽으며 서버 시작 때 한 번만 읽는다. 읽기에 실패하면 서버는 그대로 뜨고 로그에 `map not loaded`를 남기며, 화면에는 「서버에 지도가 설정되지 않았습니다」가 보인다. 지도를 읽을 때 자동 약도(SVG)도 같이 만들며, 관제 화면 지도 카드의 **원본 / 약도** 버튼으로 바꿔 본다(기본은 약도, 고른 것은 브라우저에 기억). 약도를 못 만들어도 원본 지도는 그대로 쓴다(`docs/CONTROL_SCREEN.md` B). 지도나 waypoint를 바꾸면 서버를 다시 실행한다.

적용 설정은 서버 스냅샷으로 UI에 전달된다. 토픽별 기준은 실제 발행 주기를 측정한 뒤 조정한다. motion freshness는 odom 지연 기준을 motion 자체 age에 적용한다. ROS 헤더는 freshness 판정에 사용하지 않는다. 현재 세션의 마지막 유효 속도는 별도로 보존하고 현재 값이 없으면 `마지막 수신 값`으로만 표시한다.

- Bridge 연결: 유효한 새 스냅샷의 서버 수신 이후 **단조 증가 시간**으로 판정한다. 중복·역순·잘못된 요청은 heartbeat를 갱신하지 않는다.
- 토픽 수신: Bridge가 전달한 `age_ms`에 서버 수신 이후 단조 증가 경과 시간을 더한다. heartbeat가 와도 센서 수신으로 간주하지 않는다.
- 브라우저 연결: WebSocket 종료·오류 또는 상태 갱신 지연 시 현재 상태를 확인 불가로 덮어 표시한다. 1·2·4·8·10초 간격으로 재접속하고 전체 스냅샷을 받은 뒤 복구한다. 서버 내부 Bridge 판정은 바꾸지 않는다.
- 시각은 UTC 기록을 Asia/Seoul로 표시하며, 브라우저는 서버 age에 `performance.now()` 경과만 더한다. 탭 복귀 시 현재 표시를 보류하고 HTTP 전체 상태를 다시 조회한다.
- `—`는 미수신/미확인이다. 유효한 0은 `0.00 m/s`다. 수신 중은 데이터 도착 여부이며 센서 성능 판정이 아니다. 속도 0이나 Bridge 재연결은 명령 성공 근거가 아니다.
- 상태 한 줄 요약: 서버 문제·로봇 연결 끊김이면 `연결 끊김`, 연결 확인 중·수신 지연이나 수신 중이 아닌 토픽이 있으면 `확인 필요`(해당 토픽 이름 표시), 그 외는 `정상`.
- 순찰 카드: v2 `patrol.state`(위치 확인 중·순찰 중·멈추는 중·일시정지·순찰 완료·순찰 실패)와 다음 목표를 보인다. 연결이 원활하지 않으면 회색 `(마지막 상태)`로 표시한다. 받은 적은 있는데 상태가 비면 `순찰 상태 확인 불가`(순찰 노드 꺼짐)다. 순찰 노드가 사유로 이동 실패를 알리면 `순찰 중 · 이동 다시 시도 (n/m)` 또는 `이동 실패 · 확인 후 재개`로 바꾸고, 서버가 알림도 남긴다(순찰이 다시 진행되면 닫힘).
- 지도: 로봇 위치는 v2 `pose`(지도 좌표)로 그리며, 원은 위치 표준편차의 2배다. pose age가 odom 지연 기준 이상이거나 연결이 불확실하면 `위치 확인 불가 · 마지막 위치`로 흐리게 표시한다. 「로봇 따라가기」는 로봇 중심 10 m 범위를 보인다.
- 버튼 잠금: 서버 문제나 로봇 연결이 `연결됨`이 아니면 모두 잠긴다. 주행 시작·순찰 종료는 Bridge가 v3 `launcher`를 보고해야 열리고, 순찰 종료는 Bridge가 띄운 노드가 실행 중일 때만 열린다. 처리 중인 요청이 있어도 잠긴다. 일시정지는 순찰 노드가 이미 `paused`·`pausing`이라고 알린 경우만 잠그며, **순찰 상태를 모를 때(v1 연결, 순찰 노드 꺼짐)는 열어 둔다**(멈추는 쪽은 막지 않음). 순찰 재개는 순찰 노드의 `has_resumable_task`가 참일 때만 열린다(속도로 추정하지 않음).
- 명령 결과: 서버 단계 `queued → delivered → accepted → confirmed`를 화면의 3단계(서버 접수·로봇 응답·상태 확인)로 보인다. **성공은 서버가 `confirmed`라고 판정한 것만**이다. 서버는 명령 이후 Bridge가 센 순찰 상태 수신 횟수가 늘고, 재개는 `patrolling`, 일시정지는 `paused`이면서 odom 기준 정지 속도, 주행 시작은 `waiting_localization`·`patrolling`일 때 확인한다. 순찰 종료는 Bridge의 노드 종료 보고나 순찰 상태가 사라진 것으로 확인한다. 그 밖의 결과는 `rejected`·`service_unavailable`·`expired`(실패), `no_response`·`unconfirmed`·`connection_lost`(확인 불가)다. 자동 재전송하지 않으며 결과는 1분 뒤 한 줄로 접힌다.

## 여러 로봇

서버 하나가 여러 로봇의 상태를 받는다. 로봇마다 relay_prog `bridge.yaml`의 `robot_id`만 다르게 주면 된다(토큰은 같아도 됨, Bridge 코드 변경 없음).

- **자동 등록**: 토큰이 맞는 텔레메트리가 처음 보는 `robot_id`로 오면 그 로봇을 목록에 넣는다. `robot_id`는 1~64자 영문·숫자·`.`·`_`·`-`만(그 밖은 422). `max_robots`를 넘으면 429. 자동 등록한 로봇은 서버를 다시 시작하면 목록에서 사라진다(설정의 `robot_id`·`robots`는 연결 전에도 `연결 확인 중`으로 보임)
- **로봇마다 따로**: 연결 판정·순찰 상태·명령(한 로봇에 하나)·알림·세션. 한 로봇에 낸 명령은 그 로봇의 Bridge만 가져간다
- **지도·waypoint**: `robots`에 적은 로봇은 그 파일, 나머지는 공통 `map_yaml`·`waypoints_yaml`. 같은 waypoint 파일을 쓰는 로봇 중 하나라도 순찰 중(또는 시작·종료 처리 중)이면 그 파일 편집이 잠긴다

```json
"robot_id": "LIMBO-01",
"robots": { "LIMBO-02": { "waypoints_yaml": "limbo/src/limbo_patrol/config/limbo02_waypoints.yaml" } }
```

화면: 헤더의 로봇 이름(`LIMBO-01 ▾`)을 누르면 로봇 목록과 각 연결 상태가 열린다. 고르면 화면 전체(순찰·이동·지도·제어·알림·센서)가 그 로봇으로 바뀌고, 주소에 `?robot=LIMBO-02`가 붙는다(이 브라우저에 기억함). 서버가 모르는 로봇이 주소에 있으면 기본 로봇으로 돌아간다. 진행 중이던 요청은 원래 로봇에서 계속 처리된다. 데모(`/demo`)는 로봇 하나만 보인다.

지도에는 **같은 지도 파일을 쓰는 다른 로봇**도 회색 화살표와 이름으로 그린다(선택한 로봇은 빨간 화살표). 연결이 늦거나 위치가 오래되면 흐리게 그린다. 회색 화살표를 누르면(키보드는 Tab 후 Enter) 그 로봇으로 전환한다. 지점 편집 중에는 지도 클릭이 위치 선택이라 누를 수 없다. 다른 로봇의 위치는 1초마다 갱신된다(서버 주기 갱신). 지도가 다른 로봇은 좌표가 맞지 않아 그리지 않는다.

## 방문자 안내 (/visitor)

행사 방문객이 휴대폰으로 LIMBO 위치를 보는 **로그인 없는 읽기 전용** 화면이다. 설정 `visitor_enabled`가 `true`일 때만 열리고(기본 `false`), 꺼져 있으면 `/visitor`와 아래 API가 모두 404 `visitor_disabled`다. 로컬 개발 `config.json`은 켜 두었고, 클라우드는 `.env`의 `VISITOR_ENABLED=true`로 켠다([docs/AWS_DEPLOY.md](../docs/AWS_DEPLOY.md) 「방문자 안내 켜고 끄기」).

- **주소를 아는 사람은 누구나 본다.** 접속 주소(IP)로 거르지 않으므로 공개해도 되는 것만 내보낸다: 로봇 이름, 쉬운 상태, 0.5 m 단위로 반올림한 위치(방향 없음). 경고·센서·명령·순찰 경로·다음 목표는 내보내지 않고 명령을 받는 경로도 없다. 행사 때만 켜고 끝나면 끈다
- 상태: `patrolling` 순찰 중, `paused` 잠시 멈춤(순찰 노드 `pausing`·`paused`), `idle` 대기 중, `checking` 상태 확인 중(처음 확인 중·수신 지연), `offline` 연결 끊김. 운행 대수(`operating`)는 앞의 셋을 센다
- 위치: 기본 로봇(`robot_id`)의 지도에 그린다. 지도가 다른 로봇은 위치 없이 이름·상태만. 오래된 위치(odom 지연 기준 이상·연결 불확실)는 회색 점선 원과 「마지막 위치 · n초 전」, **1분이 넘은 위치는 보내지 않는다**(방문객을 엉뚱한 곳으로 보내지 않게)
- 화면은 3초마다 받는다. 받지 못하면 「정보를 새로 받을 수 없습니다」와 함께 모든 위치를 마지막 위치로, 운행 대수는 「확인할 수 없습니다」로 바꾼다. 서버가 꺼지면(404) 「지금은 안내를 하지 않습니다」
- 방문자 요청은 운영자 화면의 알림·revision을 바꾸지 않는다
- **안내 약도**: 관제 화면 「약도 편집」에서 그린 약도(구역·이름 또는 그림)가 있으면 그것을 가운데에 크게 그리고 위치를 그 위에 바로 표시한다(약도가 지도와 같은 m 좌표). 왼쪽 아래 작은 창은 실제 지도(자동 약도)와 위치이고, 누르면 크게 열린다. 약도 범위 밖의 로봇은 「안내 약도 밖에 있습니다」. 약도가 없거나 비었거나 **다른 지도로 그린 것**이면 자동 약도가 메인. 약도는 판(`guide`)이 바뀔 때만 다시 받는다
- 데모: `/visitor?demo`(서버를 부르지 않는 가상 로봇 3대). 서버 설정과 관계없이 열린다
- 넣지 않은 것: 적재량(센서 없음), 내 위치·거리(실내 측위 없음), 수거 호출(로그인 없는 명령은 위험), 만족도 같은 근거 없는 숫자, 순찰 지점

| 경로 | 역할 |
|---|---|
| `GET /visitor` | 방문자 화면(`ui/dist/index.html`) |
| `GET /display` | 로봇 하단 디스플레이 화면(`ui/dist/index.html`). 방문자 화면과 같은 조건으로 열린다 |
| `GET /api/v1/visitor/state` | `{"server_utc", "operating", "robots": [{"robot_id", "status", "position": {"x","y","stale","age_s"} \| null, "area", "next_area", "progress": {"done","total"} \| null, "moving"}], "map": {"resolution","origin","width","height","image","sketch"} \| null, "guide": "<판>" \| null, "display": "<판>" \| null, "theme": "winter" \| null, "eco": {"state", "rate_percent", "correct", "total", "method"}, "bin_fill": {"<로봇>": "empty"\|"filling"\|"near_full"}}`. `theme`: `display.json`의 계절 꾸밈(`/visitor`·`/display`가 같이 따름, 내용을 읽을 수 없으면 `null`). `guide`는 안내 약도의, `display`는 하단 디스플레이 내용의 revision(없으면 `null`). `area`: 로봇이 들어 있는 약도 구역 이름(겹치면 가장 작은 구역, 위치를 숨기면 같이 `null`). `progress`: 순찰 중·일시정지 중일 때 `done`=다음 목표 번호(0부터), `total`=지점 수. `next_area`: 다음 목표가 들어 있는 구역 이름(서버 waypoint 파일이 로봇이 도는 경로와 같을 때만). waypoint 이름·좌표는 내보내지 않는다. `moving`: 순찰 중이면서 직진 속도 ≥ `linear_threshold_mps`(제자리 회전 아님), 속도 값이 오래됐으면 `null`. `eco`: 분리수거 성공률 판정(`initial`·`positive`·`negative`), 숫자는 `positive`·`negative`일 때만(아래 「분리수거 성공률」). `bin_fill`: 로봇별 재활용 통 채움 단계(최근에 받은 로봇만, 모르면 그 로봇은 없음). `Cache-Control: no-store` |
| `GET /api/v1/visitor/map.png` | 기본 로봇 지도 PNG |
| `GET /api/v1/visitor/map_sketch.svg` | 기본 로봇 지도의 자동 약도 |
| `GET /api/v1/visitor/guide` | (지금 `/visitor`는 쓰지 않음) 안내 약도 `{revision, bounds, categories, areas, markers, image: {file, width, height, transform, show_areas, url} \| null}`. 기준점·지도 이름·순찰 지점은 없다. 없으면 404 `guide_not_available` |
| `GET /api/v1/visitor/guide/image/{file}` | 지금 약도가 쓰는 그림 하나만(올렸지만 저장하지 않은 그림은 404) |
| `GET /api/v1/display/content` | 로봇 하단 디스플레이(`/display`) 내용 `{revision, message, schedule: [{date, start, end, title, place}], slides: [{file, width, height, type, url}], sound: {file, type, url} | null, eco: {enabled, text}, timing, theme}`(`text`는 `display.json`의 `eco.text` 중 준 것만). `display_dir`의 `display.json`(형식은 `server/display.py` 맨 위). 잘못 고치면 마지막 정상본(로그에 이유), 처음부터 없거나 잘못됐으면 503 `display_unavailable`, 설정이 없으면 404 `display_not_configured` |
| `GET /api/v1/display/slides/{file}` | `display.json`의 `slides`에 적은 그림만(폴더에 있어도 목록에 없으면 404). 주소의 `?v=`가 내용 해시 |
| `GET /api/v1/display/sound/{file}` | `display.json`의 `sound`에 적은 소리 파일만(MP3·WAV·OGG, 확장자와 실제 형식이 같아야 함). 「LIMBO가 지나갑니다」 때 한 번 |

### 분리수거 성공률 (`POST /api/v1/eco`, 하단 디스플레이 장면 ⑤ 나무)

Raspberry Pi(로봇 ROS 2 네트워크 밖)가 서버로 직접 HTTPS로 보낸다. 근거는 `signage/docs/PRD_로봇_하단_디스플레이_v0.3.md` 「분리수거 성공률 계약」, 검사는 `server/eco.py`.

- **로봇마다 수거함과 Pi가 한 대씩**(PRD v0.3.11). 본문: `{"schema_version": 2, "robot_id", "observed_at", "window_start", "window_end", "source", "evaluation_method", "verified_correct_count", "verified_total_count", "quality"}`. `robot_id`는 그 수거함을 싣고 있는 로봇(텔레메트리와 같은 이름). `schema_version` 1(`robot_id` 없음)은 기본 로봇(`robot_id` 설정)의 값으로 받는다. 시각은 시간대를 적은 ISO 8601이고 `window_start ≤ window_end ≤ observed_at`. 모든 Pi가 공용 토큰 하나를 쓰고, 받는 로봇 수는 `max_robots`까지(넘으면 422)
- **하단 화면 나무는 모든 로봇의 합계**: 서버가 받은 시각 기준 `eco_max_age_s` 안에 받았고 `quality`가 `ok`이며 아래 확인 방법인 로봇들의 「비운 뒤」 건수를 더해 판정한다(꺼진 Pi의 오래된 값은 빠짐, 최소 건수도 합계에). 로봇마다 방법이 다르면 `method`를 빼고 내보낸다
- **재활용 통 채움(PRD v0.3.13)**: `schema_version` 3 = 2 + `"bin_fill": {"level": "empty"|"filling"|"near_full", "smooth": 0~100|null, "measured_at": "<ISO 8601>"|null}` 또는 `null`(모름). 성공률·나무·수거함 비움과 따로인 지금 상태. 관제 화면 로봇 줄에는 마지막 값(거의 가득이면 노란 줄), `visitor/state`의 `bin_fill`에는 `eco_max_age_s` 안에 받았고 `quality` `ok`인 로봇의 단계만 → 하단 화면 장면 ⑤의 칸 3개. 예전 서버는 3을 422로 거부하고, Pi 전송기는 그때 2로 다시 보낸다
- **건수는 Pi 카운터를 시작한 뒤 평생 누적**이다(PRD v0.3.10). `window_start` = 카운터를 시작한 시각(바뀌지 않음). Pi는 스스로 0으로 되돌리지 않는다
- **수거함 비움은 서버가 로봇별로 기억한다**: 관제 화면 「플릿 현황」의 「분리수거 수거함」 → 「<로봇> 수거함 비움」(`POST /api/v1/eco/reset?robot_id=<로봇>`, 로그인)이 그 순간 그 로봇 Pi의 마지막 누적을 기준점으로 `eco_state_file`에 저장하고, 그 로봇의 「비운 뒤」는 `누적 − 기준점`이다(다른 로봇은 그대로). v0.3.10의 로봇 하나짜리 파일은 기본 로봇의 기준점으로 읽는다. `robot_id`가 없거나 틀리면 422 `invalid_robot_id`. 받은 값이 오래됐어도(Pi가 꺼져 있어도) 그 값으로 잡으므로 Pi를 다시 켜면 이어 센다. 아직 받은 값이 없으면 다음에 처음 받은 누적이 기준점. 감사 로그에 누가 비웠는지 남는다
- `window_start`가 바뀌면 Pi 카운터를 처음부터 다시 센 것으로 보고 기준점을 0으로 둔다(스스로 0으로 되돌리던 예전 방식도 그대로 맞음). 같은 `window_start`에서 건수가 줄거나(직전 값·기준점보다) 맞은 건수가 확인한 건수보다 많이 늘면 422
- `GET /api/v1/eco`(로그인): `{eco: <합계 판정>, robots: [{robot_id, receiving, included, last_received_at, age_s, quality, method, since_reset: {correct, total} | null, reset_at, reset_pending, bin_fill: {level, smooth, measured_at} | null}], min_samples, saved}`. `robots`는 기본 로봇·텔레메트리로 알려진 로봇·값을 보낸 로봇(값이 없어도 줄이 있어 비울 수 있음). `included`는 지금 합계에 들어가는지, `since_reset`은 비운 뒤 건수(오래된 값이어도), `reset_pending`은 비웠는데 아직 기준점이 없음, `saved`는 `eco_state_file`을 쓰는지. 수거함 비움도 같은 모양을 돌려준다. 기준점을 저장하지 못하면 503 `eco_state_unavailable`(기준점 그대로)
- 판정(서버): `quality`가 `ok`이고, `evaluation_method`가 `ai_bin_inspection`(수거함에 들어간 뒤 AI 확인)·`verified_route_log`·`human_audit`·`sensor_verified` 중 하나이고, 확인한 건수가 `eco_min_samples`(20) 이상이면 판정한다. 문구는 성공률 ≥ `eco_positive_percent`(80 %)면 `positive`, 미만은 `negative`. 그림은 `level` 1~4: 60 % 미만 1(Tree - 25P), 60~79 % 2(50P), 80~89 % 3(75P), 90 % 이상 4(100P). 판정하지 못하면 `initial`(숫자·단계 없음, 빈 나무 0P). 판정이 나면 성적이 낮아도 최소 1단계. 보이는 %는 내림
- **오래됨은 서버가 받은 시각으로** 잰다(Pi는 시간 동기화가 보장되지 않음). 마지막으로 받은 뒤 `eco_max_age_s`(600초)가 지나면 `initial`. 그래서 Pi는 값이 그대로여도 1분쯤마다 보낸다. Pi 시계가 `eco_clock_skew_warn_s` 넘게 어긋나면 로그에 한 번 경고
- 응답: 정상이면 `{"accepted": true, "eco": <판정>}`. 형식이 틀리면 422 `invalid_payload`(이유가 메시지에)이고 마지막 정상 값은 그대로. 토큰이 틀리면 401
- 서버를 다시 켜면 받은 값은 비어서 `initial`부터(Pi가 다음에 보내면 돌아온다). 기준점은 `eco_state_file`에 남는다
- 시험: `python3 dashboard/tools/send_eco.py --correct 18 --total 20` (클라우드는 `--url https://<도메인>`과 `ECO_TOKEN=...`). 한 번씩 보내면 `window_start`가 매번 달라 보낸 숫자가 그대로 쓰인다. 수거함 비움을 시험하려면 같은 `--start`로 늘어나는 누적을 보낸다(`send_eco.py` 맨 위 예). 다른 로봇의 수거함은 `--robot LIMBO-02`, 채움 단계까지 보내려면 `--fill near_full`(`schema_version` 3)

## 인터페이스와 구조

| 경로 | 역할 |
|---|---|
| `POST /api/v1/telemetry` | 텔레메트리 v1, v2(`patrol`·`pose` 추가) 또는 v3(`launcher` 추가), 최대 UTF-8 8192바이트 |
| `GET /api/v1/robots` | `{"default": "LIMBO-01", "robots": [{"robot_id", "status", "last_received_at"}]}`. 헤더 로봇 목록용 |
| `GET /api/v1/state` | `?robot_id=`(생략하면 기본 로봇, 모르면 404 `unknown_robot`). 전체 현재 판정, 마지막 값, 순찰·위치, 마지막 명령, 설정, 알림 |
| `POST /api/v1/stream-ticket` | WebSocket 일회용 입장표 `{"ticket"}` (30초 유효). 로그인 세션이 있어야 받는다 |
| `WS /api/v1/stream` | `?ticket=`(필수, 없거나 틀리면 거절) `&robot_id=`(모르면 4404로 닫음). 연결 즉시, 새 유효 수신·명령 변화 시, 1초 타이머마다 전체 상태. 입장표를 받은 세션이 끝나면(로그아웃·사용 중지·만료) 30초 안에 4401로 닫는다 |
| `POST /api/v1/commands` | 화면 → 서버. `{"command":"pause"\|"resume"\|"start"\|"stop", "robot_id"?: "LIMBO-02"}`(생략하면 기본 로봇, 모르면 404 `unknown_robot`). 202와 요청 정보(`issued_by`: 요청한 아이디), 처리 중이면 409 `command_in_progress`, 로봇 연결이 `connected`가 아니면 409 `bridge_not_connected`. start·stop은 추가로 409 `bridge_unsupported`(이전 Bridge)·`patrol_already_running`·`patrol_not_running`·`invalid_route`, 503 `waypoints_unavailable` |
| `GET /api/v1/commands/next` | Bridge → 서버. `robot_id`, `bridge_session_id`, `wait_s`(최대 10초 long poll). 명령이 있으면 `request_id`·`command`·`ttl_ms`(start는 `route`도: `revision`·`bounds`·`waypoints`), 없으면 204(아직 텔레메트리를 보내지 않은 로봇도 204). 현재 세션에 한 번만 내준다 |
| `POST /api/v1/commands/{request_id}/claim` | Bridge가 서비스를 부르기 직전 아직 유효한지 확인. 허락되면 응답 제한을 이 시각부터 다시 센다. 끝난 명령이거나 다른 로봇의 명령이면 409 `command_closed`·`unknown_robot` |
| `POST /api/v1/commands/{request_id}/result` | Bridge의 결과 보고(`accepted`·`rejected`·`no_response`·`service_unavailable`·`expired`). 끝난 명령의 늦은 보고는 결과를 바꾸지 않는다 |
| `GET /api/v1/map` | `?robot_id=`. 그 로봇의 지도 메타데이터(`image`·`sketch`에 `?robot_id=`가 붙음)(해상도·원점·크기·waypoint). 지도 미설정 시 404 `map_not_configured` |
| `GET /api/v1/map.png` | `?robot_id=`. SLAM PGM을 변환한 회색조 PNG |
| `GET /api/v1/guide` | 방문자 안내 약도 `{revision, exists, file, guide, map, map_matches, map_bounds}`. 파일이 없으면 `exists: false`, `revision: ""`와 빈 약도(기본 구역 종류, 지도보다 사방 10 m 넓은 `bounds`). `map_matches`가 `false`면 다른 지도 좌표로 그린 약도. 파일이 깨졌으면 503 `guide_unavailable` |
| `PUT /api/v1/guide` | `{"revision", "guide"}`로 문서 전체 저장(본문 256 KiB까지). 처음은 `revision: ""`. 다른 화면이 먼저 저장했으면 409 `revision_conflict`, 검사 실패는 422 `invalid_guide`(이름 1~32자·제어 문자 없음, 종류는 `categories`에 있는 것, 색 `#RRGGBB`, 아이콘은 내장 이름, 다각형 3~64점·변이 엇갈리지 않음, 좌표는 `bounds` 안, 구역 300·표시점 200·종류 50 이하). 순찰 중에도 저장된다(로봇과 무관). 형식은 `server/guide.py` 맨 위 |
| `PUT /api/v1/guide/image` | 약도 그림 올리기. 본문은 그림 그대로, `Content-Type`은 `image/png`·`image/jpeg`·`image/webp`(아니면 415), 10 MB까지(413), 머리 부분으로 형식·크기를 확인(422 `invalid_image`, 한 변 12000 px까지). 201 `{file, width, height, type}`. 이름은 내용의 해시(`image-<16자>.png`)라 같은 그림은 한 번만 저장. 약도의 `image.file`에 넣고 저장해야 쓰인다. 저장된 약도가 쓰지 않는 그림은 올린 지 1시간 뒤 다음 저장 때 지운다 |
| `GET /api/v1/guide/image/{file}` | 올린 약도 그림(`Cache-Control: immutable`, `nosniff`, `Content-Security-Policy: default-src 'none'`). 없으면 404 `image_not_found` |
| `GET /api/v1/guide/file` | 저장된 약도 파일 그대로 내려받기(`Content-Disposition: attachment`). 아직 저장 전이면 404 `guide_not_saved` |
| `GET /api/v1/map_sketch.svg` | `?robot_id=`. 서버가 지도를 읽을 때 만든 자동 약도(원본과 영역·크기 같음). 못 만들었으면 404 `map_sketch_unavailable`이고 `GET /api/v1/map`의 `sketch`가 `null` |
| `GET /healthz` | `{"status":"ok"}`, 서버 생존 확인만 의미 |
| `POST /api/v1/auth/login` | `{"username","password"}` → 200과 `limbo_session` 쿠키, 틀리면 401 `invalid_credentials`(없는 아이디와 틀린 비밀번호를 구분하지 않음), 너무 많이 틀리면 429 `too_many_attempts` |
| `POST /api/v1/auth/logout` | 세션을 지우고 쿠키 삭제 |
| `GET /api/v1/auth/me` | `{"login_required", "user": {"id","username","display_name","must_change_password"}}`. 로그인 없이 연 서버면 `{"login_required": false, "user": null}` |
| `PUT /api/v1/auth/password` | `{"current_password","new_password"}`. 현재 비밀번호가 틀리면 403 `wrong_password`. 임시 비밀번호 상태에서는 이 경로와 `auth/*`만 쓸 수 있고 나머지는 403 `password_change_required` |
| `GET·POST /api/v1/users` | 회원 목록(해시 제외) / 계정 추가 `{"username","password","display_name"?}` → 201(임시 비밀번호). 같은 아이디면 409 `username_taken` |
| `PATCH·DELETE /api/v1/users/{id}` | `{"display_name"?, "active"?, "password"?}`(password는 초기화, 임시가 됨) / 삭제 204. 자기 계정은 409 `cannot_disable_self`·`cannot_delete_self`, 마지막 계정은 409 `last_admin` |

명령 API 본문도 텔레메트리와 같이 `application/json`, 8192바이트 이하만 받는다. 명령은 한 번에 하나만 처리하며 마지막 명령은 다음 명령 전까지 스냅샷에 남는다.

스냅샷에는 `server_run_id`, `revision`, `server_utc`, `robot_id`, `bridge`, `topics`, `motion`, `alerts`, `settings`, `patrol`, `pose`, `command`, `map_available`, `launcher`, `patrol_running`, `robots`(서버가 아는 로봇 전체와 연결 상태, 같은 지도를 쓰는 다른 로봇은 `pose`: x·y·yaw·`age_s`·`stale`)가 포함된다. v1 Bridge면 `patrol`·`pose`, v1·v2 Bridge면 `launcher`가 null이다. `patrol_running`은 서버가 판단한 "순찰 노드가 돌고 있음"(시작 거절·편집 잠금 기준)이다. `motion.current`와 `motion.last_valid`, 토픽 `receive_hz`와 `last_receive_hz`를 구분한다. `patrol`·`pose`·`command`의 `age_s`는 서버가 잰 값이며 브라우저 시계와 비교하지 않는다. 이전 run의 revision과 새 서버 revision을 비교하지 않는다.

스키마는 누락·추가 필드, 숫자 강제 변환, bool 숫자, NaN/Infinity, 음수 범위, 비UTC 시각, null 관계를 검사한다. v2는 `patrol`·`pose`가 모두 있어야 하고 v1은 둘 다 없어야 한다. motion은 최신 odom과 같은 시각·age여야 한다. 오류 코드는 Bridge PRD를 따른다. 종료된 세션은 최근 100개만 기억한다. 느린 WebSocket에는 대기 스냅샷 한 개만 유지하고 전송이 3초 이상 막히면 연결을 닫는다. UI 빌드가 없으면 `/`와 `/demo`는 안내 JSON과 503을 반환한다.

아래 파일 구조의 기준 디렉터리는 `dashboard/`다.

```text
server/models.py     텔레메트리 v1·v2, 명령, 설정 검증
server/state.py      시계·세션·판정·알림, 명령 단계·확인 판정, 순찰 이동 실패 알림
server/mapdata.py    지도 PGM → PNG 변환, waypoint 읽기
server/app.py        FastAPI, 주기 갱신, HTTP/WebSocket, 명령·지도 API, 정적 UI
ui/src/live.ts       실제 공급자와 브라우저 연결 감시
ui/src/control.ts    실제 제어: 명령 전송, 서버 단계 → 화면 3단계, 버튼 잠금 사유
ui/src/map.ts        지도 좌표 → 그림 좌표 변환
ui/src/demo.ts       별도 가상 상태·순찰·위치·알림 공급자, 데모 지도
ui/src/commands.ts   명령 이름·결과 문구, 데모용 요청 ID 기반 3단계 상태 머신
ui/src/App.tsx       공통 화면·상태 요약·순찰·지도·제어·모달
tests/               서버 시험 (test_server.py 수신, test_control.py 명령·v2·지도, test_robots.py 여러 로봇)
tools/               개발용 송신기 및 통합 검증 도구
```

## 가상 송신기로 독립 검증

가상 송신기는 개발 도구다. **텔레메트리 v1만 보내므로** 순찰 카드·지도 위 로봇·실제 제어는 검증하지 않는다. 순찰 상태가 없으므로 순찰 재개는 잠기지만 일시정지는 눌러서 서버에 요청을 만들 수 있다. 그러나 송신기는 `commands/next`로 명령을 가져가거나 실행하지 않으므로, 그 요청은 `command_ttl_s`(5초) 뒤 `expired`(「정지 요청 실패: 로봇에 제때 전달되지 않아 실행 안 함」)로 끝난다. 이 부분은 서버 시험 `tests/test_control.py`, UI 단위 시험, `/demo`, 실제 Bridge 통합으로 확인한다. **실제 Bridge와 함께 같은 서버에 보내지 않는다.** v1 계약에는 실제/가상 출처 필드가 없으므로 수신 화면은 전송자의 진위를 판별할 수 없다. 반드시 Bridge가 연결되지 않은 전용 서버를 사용한다. `/demo`와는 별개의 테스트다.

첫 번째 터미널에서 위 「실행·종료」 명령으로 테스트 서버를 8000에 실행한 뒤, **두 번째 터미널**에서 아래 명령을 실행한다. 송신기 실행 디렉터리도 `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard`다. 두 시나리오는 각각 20초씩 순서대로 실행된다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
.venv/bin/python tools/sender.py --scenario normal --duration 20
.venv/bin/python tools/sender.py --scenario partial --duration 20
```

`--url`, `--robot-id`, `--duration`을 지원한다. 시나리오:

| 이름 | 입력 |
|---|---|
| `normal`, `empty` | 정상 수신 / 모든 토픽 미수신 heartbeat |
| `partial`, `all-stopped` | 필터 LiDAR만 / 모든 토픽 중단, heartbeat 유지 |
| `bridge-stopped` | 첫 스냅샷 뒤 전송 중단 |
| `new-session` | 5초 후 새 세션의 미수신 스냅샷 |
| `duplicate`, `out-of-order`, `invalid` | 동일 순번 / 역순 / 추가 필드 오류 |
| `zero`, `rotation`, `invalid-motion` | 속도 0 / 제자리 회전 / motion null |

격리 임시 서버와 CLI 송신기를 자동 실행·종료하는 검증은 **별도 서버를 미리 실행할 필요가 없다.** 실행 디렉터리는 `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard`다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
.venv/bin/python tools/validate_http.py
```

## 가상 제어 검증

`/demo` 상단에서 화면 상태(정상 수신·일부 토픽 지연·로봇 상태 수신 지연·로봇 연결 끊김·최초 접속·서버 연결 문제), 가상 순찰 상태, **일시정지·순찰 재개 각각의** 결과와 두 제한 시간을 선택한다. 데모 지도는 그림 없이 `test_waypoints.yaml`과 같은 배치의 순찰 지점만 그리며, 가상 로봇은 순찰 중일 때 1초에 0.5 m씩 다음 지점으로 움직인다. 일시정지에 성공하면 가상 순찰이 `일시정지`로 바뀐다. 전송 완료는 비동기 0.1초, 로봇 응답은 그 후 0.5초, 확인 이벤트는 응답 후 1초다. 기본 응답/확인 제한 시간은 각각 5초다.

성공, 명시적 거절, 응답 없음, 응답 후 상태 확인 없음 및 제한 시간 후 늦은 결과를 제공한다. `진행 중 연결 끊기`는 요청 결과를 확인 불가로 마감한다. 시나리오 변경/초기화는 진행 요청·타이머·알림을 취소한다. 결과는 다음 요청까지 유지된다. 이전 ID, 종료된 요청의 이벤트는 무시하고 자동 재전송하지 않는다. 순찰 재개 여부는 별도의 가상 순찰 상태로 판단하며 속도와 관계없다.

## 테스트

서버 테스트 및 독립 HTTP 검증 — 실행 디렉터리: `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard`.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard
.venv/bin/python -m pytest -q
.venv/bin/python tools/validate_http.py
```

UI 단위 테스트·빌드·브라우저 테스트 — 실행 디렉터리: `/home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui`.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui
corepack pnpm test
corepack pnpm build
# 최초 브라우저 설치가 필요한 경우
corepack pnpm exec playwright install chromium
corepack pnpm test:e2e
```

기존 Chrome을 사용하려면 위 브라우저 설치와 `test:e2e` 명령 대신 다음을 실행한다. 실행 디렉터리는 동일하게 `dashboard/ui`다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7/dashboard/ui
CHROME_PATH=/opt/google/chrome/chrome corepack pnpm test:e2e
```

E2E는 테스트용 FastAPI를 127.0.0.1:8017(로그인 없음)과 127.0.0.1:8018(로그인 켬, `ui/e2e/login-config.json`, 실행할 때마다 빈 사용자 DB `dashboard/artifacts/e2e-users.db`에서 첫 관리자부터)에서 자동 실행한다. 기존 8017·8018 서버를 종료하고 실행한다. 저장소 루트 기준으로 1440·1024·768·390px 스크린샷은 `dashboard/artifacts/`에 생성되고, 테스트 실패 자료는 `dashboard/ui/test-results/`에 남는다. 모든 생성물·가상환경·의존성은 git에서 제외한다.

## 기존 Bridge 통합

첫 번째 터미널에서는 위 「실행·종료」 명령으로 `dashboard` 디렉터리에서 Dashboard를 8000에 실행한다. **두 번째 터미널에서는 저장소 루트 `/home/itkwon/limbo_ros2_workspace/final_team7`로 이동한 뒤** 아래 명령으로 Bridge를 실행한다. 기존 로봇과 같은 ROS_DOMAIN_ID/discovery 환경을 사용하며, 기존 Mock receiver와 가상 송신기는 종료한다. 아래 명령은 `limbo/`와 `relay_prog/`가 빌드되어 있다는 전제다. Bridge는 순찰 상태 메시지 `limbo_interfaces/msg/PatrolState`를 쓰므로 **Jazzy → `limbo/` 설치본 → `relay_prog/` 설치본** 순서로 source한다(빠뜨리면 `ModuleNotFoundError: No module named 'limbo_interfaces'`). 자세한 빌드·문제 해결은 [relay_prog README](../relay_prog/README.md)를 따른다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7
source /opt/ros/jazzy/setup.bash
source limbo/install/setup.bash
source relay_prog/install/setup.bash
ros2 run limbo_telemetry_bridge bridge --config relay_prog/src/limbo_telemetry_bridge/config/bridge.yaml
```

Bridge는 텔레메트리 v2(센서 4개 + `/patrol/state` 순찰 상태 + TF `map → base_footprint` 위치, `/amcl_pose` 불확실성)를 보내고, `commands/next`를 long poll로 기다렸다가 `/patrol/pause`·`/patrol/resume`(`std_srvs/srv/Trigger`)을 부른다. 따라서 순찰 카드·지도 위치·버튼까지 보려면 시뮬레이션(또는 실물)에서 navigation과 순찰 노드가 함께 실행 중이어야 한다. 순찰 노드가 꺼져 있으면 순찰 카드는 `순찰 상태 확인 불가`, 명령은 `service_unavailable`로 끝난다. 토픽·서비스 이름과 제한 시간은 `bridge.yaml`의 `control:` 항목에서 바꾼다.

다른 서버 주소를 사용할 경우 기존 설정을 저장소 루트 기준 `dashboard/artifacts/bridge.yaml` 등에 복사하고 그 파일의 `server_url`을 변경하여 `--config`로 전달한다. Bridge 프로그램이나 기존 설정을 변경할 필요가 없다.

실제 ROS2 테스트 발행자 → 기존 Bridge → Dashboard → Chrome 자동 검증은 **저장소 루트 `/home/itkwon/limbo_ros2_workspace/final_team7`에서** 다음으로 실행한다. 도구가 테스트 서버·Bridge·발행자·브라우저를 준비하므로 검증용 프로세스를 다른 터미널에서 따로 실행할 필요가 없다. 기존 Bridge Python/ROS 메시지 및 UI 테스트 의존성과 빌드된 UI를 사용한다. `--domain`은 운영 도메인과 겹치지 않는 값을 직접 선택한다.

```bash
cd /home/itkwon/limbo_ros2_workspace/final_team7
source /opt/ros/jazzy/setup.bash
source limbo/install/setup.bash
PYTHONDONTWRITEBYTECODE=1 CHROME_PATH=/opt/google/chrome/chrome \
  relay_prog/venvs/bridge/bin/python dashboard/tools/validate_bridge.py --domain 91
```

Node.js가 PATH에 없으면 `--node /absolute/path/to/node`를 추가한다. 도구는 임시 서버 포트, 임시 Bridge 설정, 별도 ROS 도메인 및 `dashboard/artifacts/` 로그를 사용하고 종료 시 자식 프로세스를 정리한다. 헤더 0·역행, 0 속도·회전·무효 odom·재수신을 확인하고 발행 직후부터 브라우저 표시 확인까지 2초 미만인지 측정한다. 실제 Gazebo 주행이나 실물 로봇 검증을 대신하지 않는다. 이 도구는 v1 시절에 만든 것으로 센서 수신·속도 표시만 확인하며, 순찰 상태·위치·일시정지/재개는 검증하지 않는다. 제어 기능의 시뮬레이션 시험 절차와 결과는 [관제 화면 설계 A](../docs/CONTROL_SCREEN.md#a-일시정지순찰-재개)에 있다.

검증 결과 및 미검증 항목은 [검증 보고서](docs/VALIDATION.md)에 구분해 기록한다. 이 보고서는 v1 기준이며, 관제 기능 추가 뒤의 시험 기록은 [CHANGELOG](../docs/CHANGELOG.md)와 [관제 화면 설계](../docs/CONTROL_SCREEN.md)에 있다.

## 서버 운영 시: 실물 지도·경로 적용 (2026-11-11)

이 절은 **AWS 서버(Docker)로 실물 로봇을 운영할 때만** 해당한다. 저장소의 기본값(`config.json`, `deploy/config.json`, `docker-compose.yml`, `deploy/entrypoint.sh`)은 로컬 개발·시험용 시뮬레이션 지도·경로(`human_test_map.yaml` + `test_waypoints.yaml`)로 두고, 운영 값은 **서버의 `.env`에만** 넣는다. 서버는 저장소를 받기만 하고 파일을 직접 고치지 않는다(고치면 다음 `git pull`이 막힌다).

- 운영 지도는 `real_open_space_20261111.yaml`/`.pgm`(W1 코너 장애물 A·B를 지운 판), 경로는 `real_loop_waypoints.yaml`의 W1 → W2 → MID → W3 → W4 → HOME이다
- 서버 `dashboard/.env`:
  ```bash
  MAP_YAML=limbo/src/limbo_navigation/maps/real_open_space_20261111.yaml
  INITIAL_WAYPOINTS=real_loop_waypoints.yaml
  ```
- `INITIAL_WAYPOINTS`는 볼륨이 비었을 때(처음)만 복사된다. 이미 쓰던 볼륨의 경로를 바꾸려면 기존 `/data/waypoints.yaml`을 따로 백업한 뒤 교체한다
- 로봇의 AMCL·Nav2도 같은 지도 YAML을 써야 화면의 로봇 위치가 맞는다
- 받은 뒤 반영: `git pull` → `cd dashboard && docker compose up -d --build --force-recreate` (지도와 기본 waypoint는 이미지에 들어가므로 다시 빌드, Caddyfile은 bind mount라 Caddy를 다시 만들어야 반영됨)
