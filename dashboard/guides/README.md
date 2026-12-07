# 안내 약도 파일

약도의 구역 이름은 하단 디스플레이(`/display`) 위치 문구에 쓰인다. 방문자 화면(`/visitor`)에는 약도를 그리지 않는다.

관제 화면 **약도 편집** 페이지가 저장하는 파일(`guide_yaml`)을 두는 곳이다. 좌표는 지도와 같은 m(map 프레임)이고,
지도 하나에 약도 하나다. 파일 이름은 `<지도 이름>_guide.yaml`로 맞춘다.

- 로컬 개발: `dashboard/config.json`의 `guide_yaml`이 이 폴더의 파일을 가리킨다. 화면에서 저장하면 여기 바뀌므로 커밋할 수 있다
- 클라우드(Docker): 서버는 볼륨의 `/data/guide.yaml`에 저장한다. 이 폴더의 파일은 이미지에 기본값으로 들어가며,
  `.env`의 `INITIAL_GUIDE`로 고르면 처음 시작 때만 복사된다. 클라우드에서 고친 약도는 편집 화면의 **내려받기**로 받아 여기 커밋한다

약도를 그림 파일로 쓰면 그림은 `<약도 이름>_files/`(예: `human_test_map_guide_files/`)에 저장된다. 커밋할 때 이 폴더도 같이 올린다.
클라우드에서는 그림이 `/data/guide_files/`에 있으므로 `docker compose cp dashboard:/data/guide_files ./`로 받는다.

형식은 `dashboard/server/guide.py` 맨 위 설명을 본다.

## 하단 디스플레이 내용 (`display/`)

로봇 하단 디스플레이(`/display`)에 보일 행사 일정·문구·팜플렛을 `display/`에 둔다(`display_dir`).
`display.json` 하나와 팜플렛 그림(PNG·JPEG·WebP, 1920×1080 권장)을 넣고, 보여 줄 그림 이름을 `display.json`의 `slides`에 적는다.
팜플렛을 만들 때 **위 72 px**(HUD)와 **오른쪽 아래 400 × 460 px**(작은 QR 300 px)를 비워 둔다.
장면 ⑤ 분리수거 나무는 기본으로 순환에 들어간다(`"eco": {"enabled": true}`, 길이 `timing.eco_s` 15초). 빼려면 `"enabled": false`. 문구는 `"text"`로 바꾼다(모두 선택, 빠진 것은 기본 문구):

```json
"eco": {"enabled": true, "text": {
  "kicker": "우리가 함께 키우는 나무",
  "initial": "분리수거 결과를 모으는 중이에요",
  "positive": "분리수거를 잘하고 있어요!",
  "negative": "분리수거가 잘 안 되고 있어요",
  "negative_hint": "재활용할 수 있는 것은 재활용 칸, 나머지는 일반 칸에 넣어 주세요"}}
```

`kicker`는 제목 위 작은 줄, `initial`·`positive`·`negative`는 나무 상태별 큰 제목(각 24자까지), `negative_hint`는 부정일 때 아래 안내 줄(60자까지, `null`이면 줄 없음). 제목 아래 큰 성공률(「90 %」)은 판정값으로 만들어 바꿀 수 없다. 부정 문구는 탓하거나 겁주지 않게 쓴다(PRD v0.3.2). `/display?demo`는 이 문구로 나무 5단계(0 → 25 → 50 → 75 → 100, 문구는 초기 → 부정 → 부정 → 긍정 → 긍정)를 차례로 보여 주므로 미리 보기에 쓴다. 나무 상태는 Raspberry Pi가 서버로 보내는 성공률로 정해지고(`dashboard/README.md` 「분리수거 성공률」), 값이 없으면 빈 나무(0단계)다.
형식은 `dashboard/server/display.py` 맨 위 설명을 본다. 파일을 바꾸면 서버를 다시 켜지 않아도 반영된다. 잘못 고치면 마지막 정상본을 계속 쓰고 서버 로그에 이유를 남긴다.

**겨울(크리스마스) 꾸밈**: `display.json`에 `"theme": "winter"`가 있으면 `/display`와 `/visitor`에 전구 줄·산타 모자·쌓인 눈·내리는 눈을 더한다(내용·순환은 그대로, `ui/DESIGN.md` 6절). 지금 저장소의 기본값은 켜짐이고, 문구도 크리스마스용이다(`message` 「메리 크리스마스! 쓰레기는 LIMBO에게 주세요.」, `eco.text.kicker` 「우리가 함께 꾸미는 크리스마스 트리」).
행사가 끝나면 `"theme"` 줄을 지우거나 `null`로 하고, 문구를 `"쓰레기는 LIMBO에게 주세요."`·`"우리가 함께 키우는 나무"`로 되돌린다(서버를 다시 켜지 않아도 된다). 허용 값은 `"winter"`와 `null`뿐이고, 다른 값이면 잘못된 파일로 보고 마지막 정상본을 쓴다. 켜기 전에 `/display?demo&theme=winter`, `/visitor?demo&theme=winter`로 미리 볼 수 있다. 켜 두면 데모 화면(`?demo`)도 1분 안에 같이 꾸며지고, 데모에서만 끄고 보려면 `?demo&theme=none`.
징글벨 같은 소리로 바꾸려면 저작권 문제 없는 파일을 아래 「지나갑니다」 소리와 같은 방법으로 넣는다(문장 안내가 들어 있어야 한다). 크리스마스 팜플렛도 `slides`에 그대로 넣으면 된다.

**「LIMBO가 지나갑니다」 소리**: 로봇이 순찰 중 출발할 때 화면과 함께 한 번 튼다. 기본으로 `passing.mp3`(Google 번역 TTS로 만든 4초짜리)가 들어 있다.
다른 목소리로 바꾸려면 TTS로 만든 MP3·WAV·OGG(2 MB 이하) 파일을 이 폴더에 넣고 `display.json`의 `"sound"`에 이름을 적는다(같은 이름으로 덮어써도 된다). 문장은 `림보가 지나갑니다. 길을 조금 비켜 주세요.`
(「LIMBO」를 영어 철자로 읽지 않게 한글로 쓴다). 아무 한국어 TTS(클라우드 TTS 서비스, 휴대폰·PC의 읽어 주기 녹음 등)로 만들면 된다.

**「LIMBO가 지나갑니다」 끄기**: `display.json`의 `timing.passing_s`를 `0`으로 하면 창도 소리도 띄우지 않는다(장면 회전도 멈추지 않는다). 이 창은 순찰 중 멈췄다 다시 움직일 때마다 뜨므로, 길이 막혀 섰다가 다시 갈 때도 뜬다. 지금 저장소의 기본값은 **꺼짐**(`0`)이다. 다시 켜려면 `8`(초)로 되돌린다. 서버를 다시 켜지 않아도 되고, 열려 있는 화면은 다음 내용 요청 때 반영된다. `0`은 `passing_s`만 받는다(다른 `timing` 값은 1–600초). 데모 화면(`/display?demo`)도 이 끔을 따른다(페이지를 열 때 한 번 읽으므로 바꾼 뒤에는 새로 고침). 켜져 있으면 데모는 자기 짧은 시간(5초)으로 띄우고, 장면 길이도 데모 값 그대로다.
파일이 없으면 브라우저에 한국어 음성이 있을 때만 그 음성으로 읽고, 없으면 화면만 띄운다.

- 로컬 개발: `dashboard/config.json`의 `display_dir`이 이 폴더를 가리킨다
- 클라우드(Docker): 볼륨의 `/data/display/`를 쓴다. 처음 시작 때만 이 폴더가 복사된다. 바꿀 때는
  `docker compose cp display.json dashboard:/data/display/display.json`처럼 넣는다(그림·소리도 같은 방법)
