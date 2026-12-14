# 밥결 (BAPGYEOL)

반려동물의 행동과 식습관을 살피는 스마트 자율 급식기.
강아지가 카메라 앞에서 앉기를 3초 유지하면 사료가 나온다. 보호자는 웹에서 급식 기록, 먹은 양, 알림, 사료통 상태를 확인한다.

팀 88Ag9: 구범준(하드웨어·AI), 여은혜(기획·백엔드·프론트)

## 주요 기능 (MVP)

- **행동 기반 급식**: 앉기를 인식하면 하루 총량, 최소 간격, 식사 중 여부를 확인한 뒤 사료를 내보낸다.
- **섭취량 측정**: 밥그릇 로드셀로 나온 양과 남은 양을 재서 먹은 양을 계산한다. 배출 20분 뒤부터 카메라로 확인해 강아지가 가면 남은 사료를 회수한다(회수 모터는 보류라 지금은 식사 결과만 올린다).
- **급식 기록·알림**: 모든 급식을 기록하고, 식사가 끝나면 "초코가 오전 8:12에 98g 잘 먹었어요"처럼 알려 준다.
- **사료통 관리**: 온도·습도·남은 사료를 1분마다 보고하고, 온도 30°C 또는 습도 65% 이상이면 주의를 표시한다. 남은 사료는 알려 준 무게에서 나온 만큼 뺀 값이고, 온습도 센서는 밥그릇 안에 있다.
- **보호자 웹**: 기기 코드로 가입하고, 급식량·간격을 설정하고, 상태를 5초마다 확인한다.

예약 급식, 식습관 그래프, 웹 푸시, 실시간 영상은 MVP 이후에 붙인다. ([docs/01-mvp-scope.md](docs/01-mvp-scope.md))

## 시스템 구성

| 장비 | 하는 일 |
| --- | --- |
| Raspberry Pi 4 (4GB) | Flask 서버, MariaDB, 카메라 AI, 급식 순서, 웹 화면 |
| Pi 카메라 모듈 | 앉기 인식용 영상 (저장·전송하지 않는다) |
| STM32 | 밥그릇 로드셀(HX711), 온습도(DHT22), 배출 모터. 회수 모터(MG996R, 칸막이 SG90)와 그릇 위치 스위치는 보류 |

```
보호자 폰·PC ──→ Pi 웹(가입·대시보드) ⇄ Flask API ⇄ MySQL
                                       ↑
       카메라 AI ──→ Pi 통역 프로그램(C++) ⇄ STM32(센서·모터)
```

**기술 스택**: Python, Flask, MySQL, OpenCV, HTML·CSS·JavaScript

## 폴더 구조

```
server/                Flask 서버
  schema.sql             MySQL 테이블 7개
  config.py              설정 (환경변수 / server/.env)
  manage.py              DB 만들기, 급식기 등록
  run.py                 서버 실행
  bapgyeol/              기능별 코드
    common/                DB, 응답·에러 형식, 한국 시간, 인증
    accounts/              회원가입·로그인
    settings/              급식 설정
    feedings/              급식 요청·배출·식사 보고, 기록·요약, 거절 규칙
    notifications/         알림
    status/                급식기 상태
    storage/               사료통 온도·습도·무게
    web/                   web/ 폴더를 / 에서 보여준다
web/                   보호자 웹: css/style.css, js/api.js(API), js/icons.js(아이콘)
                         js/app.js(주소·메뉴), js/ui.js·util.js(공통), js/views/(화면별)
device/                Pi 급식기 프로그램
  bridge/                서버와 STM32를 잇는 통역 프로그램 (C++)
  vision/                카메라 AI (앉음 판정)
  feeder/camera_bridge.py  카메라 판정을 통역에 알린다
  systemd/               자동 실행 설정
  sim/sim.py             가짜 급식기 (STM32·카메라 없이 서버와 한 바퀴)
arduino/               (MVP에서 뺌, 2026-12-07)
tests/                 pytest
docs/                  명세서
```

## 시작하기

Python 3.10 이상, MySQL 8 이상 또는 MariaDB 10.6 이상. 명령은 모두 프로젝트 폴더에서 실행한다.

### 1. 설치

```bash
python3 -m venv .venv
.venv/bin/pip install -r server/requirements.txt
cp server/.env.example server/.env
```

`server/.env`에 DB 비밀번호와 `BAPGYEOL_JWT_SECRET`(아무 긴 임의 문자열)을 채운다. 이 파일은 git에 올리지 않는다.

DB와 급식기 등록은 서버를 설치하는 사람이 처음 한 번만 한다. 방법은 [server/README.md](server/README.md)에 있다.

### 2. 서버 실행

```bash
.venv/bin/python server/run.py
```

- 웹: `http://localhost:8080/`, API: `http://localhost:8080/api/v1`
- 포트는 `server/.env`의 `BAPGYEOL_PORT`(기본 8080). 바꾸면 보호자가 들어가는 주소(`http://<Pi 주소>:8080/`)와 급식기 프로그램의 서버 주소도 같이 바꾼다.
- 처음에는 웹에서 가입(급식기에 적힌 기기 코드 입력) → 급식 설정 순서로 준비한다. 설정 전에는 급식이 거절된다.

### Raspberry Pi에 설치하기

Raspberry Pi 4 (4GB), Raspberry Pi OS 64-bit (Bookworm, Python 3.11) 기준. DB는 Pi OS 기본인 MariaDB를 쓴다(MySQL과 같은 명령·코드로 동작, 제안 2026-12-07). 맥의 개발 DB는 옮기지 않고 Pi에서 새로 만든다.

1. **Pi 준비**: 맥에서 Raspberry Pi Imager로 microSD 카드에 Pi OS를 쓴다(이미 OS가 깔린 Pi면 건너뛴다). 이때 와이파이·SSH·사용자 이름을 정한다. 이름을 `bapgyeol`로 하면 폰에서 `http://bapgyeol.local:8080/`로 들어온다.
   ```bash
   sudo apt update && sudo apt full-upgrade -y
   sudo apt install -y git mariadb-server python3-venv python3-picamera2
   sudo usermod -aG dialout $USER    # STM32(USB 시리얼) 쓰기 권한. 다시 로그인해야 적용된다
   ```
2. **코드 받기**: `git clone <저장소 주소> ~/BAPGYEOL && cd ~/BAPGYEOL`. 이후 명령은 모두 이 폴더에서 한다. 고친 코드는 `git pull`로 받는다.
3. **서버 설치**
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r server/requirements.txt
   cp server/.env.example server/.env    # DB 비밀번호와 BAPGYEOL_JWT_SECRET을 Pi에서 새로 정해 채운다
   ```
4. **DB 만들기**: `sudo mariadb`로 들어가 [server/README.md](server/README.md)의 SQL을 그대로 실행한다. 그다음
   ```bash
   .venv/bin/python server/manage.py init-db
   .venv/bin/python server/manage.py add-device BG-0001 --key-file device/sim/BG-0001.key
   ```
5. **카메라 AI 설치**: Pi 카메라(picamera2)는 apt로 깔린 것을 써야 해서 `--system-site-packages`로 만든다. 시간이 오래 걸린다.
   ```bash
   cd device
   python3 -m venv --system-site-packages .venv-ai
   .venv-ai/bin/pip install -r requirements-ai.txt
   .venv-ai/bin/python -m vision.get_models
   rpicam-hello -t 3000              # 카메라가 보이는지
   .venv-ai/bin/python -m vision.run pi   # 판정과 초당 장수 확인
   ```
   picamera2가 numpy 버전 오류를 내면 `.venv-ai/bin/pip install "numpy<2"`로 맞춘다.
6. **실행** (창 세 개). STM32를 USB-C로 꽂고, 서버와 STM32를 잇는 통역 프로그램([device/bridge](device/bridge/README.md))을 먼저 빌드한다.
   ```bash
   sudo apt install -y build-essential cmake libcurl4-openssl-dev nlohmann-json3-dev
   cmake -S device/bridge -B device/bridge/build && cmake --build device/bridge/build
   ```
   ```bash
   .venv/bin/python server/run.py
   device/bridge/build/bapgyeol_bridge --key-file device/sim/BG-0001.key --state device/bridge/bridge-state.json
   cd device && .venv-ai/bin/python -m feeder.camera_bridge --camera pi
   ```
   처음에는 저울 영점(`tare`)과 보정(`calibrate`), 사료통 무게(`tank`)를 한 번씩 알려 줘야 급식이 된다. 사료통 무게는 사료를 채울 때마다 다시 알려 준다.
   ```bash
   device/bridge/build/bapgyeol_bridge send tare            # 빈 그릇
   device/bridge/build/bapgyeol_bridge send calibrate 200   # 200g 추를 올린 뒤
   device/bridge/build/bapgyeol_bridge send tank 1500       # 사료통에 든 사료(g)
   device/bridge/build/bapgyeol_bridge send status
   ```
   잘 되면 세 창을 Ctrl+C로 끄고 다음 단계로 간다.
7. **자동 실행**: Pi가 켜지면 서버, 통역, 카메라 프로그램이 저절로 시작하고, 멈추면 다시 켜진다. 처음 한 번만 한다.
   ```bash
   mkdir -p ~/.config/systemd/user
   cp device/systemd/*.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now bapgyeol-server bapgyeol-bridge bapgyeol-feeder
   sudo loginctl enable-linger $USER    # 로그인하지 않아도 켜지자마자 시작
   ```
   - 상태: `systemctl --user status bapgyeol-bridge bapgyeol-feeder`, 로그: `journalctl --user -u bapgyeol-bridge -u bapgyeol-feeder -f`
   - `git pull` 뒤에는 `cmake --build device/bridge/build`로 다시 빌드하고 `systemctl --user restart bapgyeol-server bapgyeol-bridge bapgyeol-feeder`. `device/systemd/`가 바뀌었으면 위의 `cp`부터 다시 한다
   - 손으로 실행해 볼 때는 먼저 `systemctl --user stop bapgyeol-bridge bapgyeol-feeder` (카메라와 STM32는 한 프로그램만 쓴다)
8. **보호자 확인**: 폰에서 `http://bapgyeol.local:8080/`(또는 Pi IP)로 가입 → 기기 코드 BG-0001 → 급식 설정. 시연 계정이면 `.venv/bin/python server/manage.py demo <이메일> on`.
9. **확인할 것**: AI + 서버 + DB를 같이 돌릴 때 초당 장수와 메모리(`htop`). 느리면 `device/feeder/config.py`의 `FRAMES_PER_SEC`를 낮춘다.

#### Pi에 Ubuntu 24.04가 깔려 있을 때 (2026-12-13, 실제 Pi에서 확인 전)

`picamera2`가 없어서 Pi 카메라를 `rpicam-vid`로 읽는다. 위 순서에서 이것만 다르다.

- 1단계: `python3-picamera2`를 빼고 설치한다. 카메라 권한도 준다: `sudo usermod -aG dialout,video $USER`
- 5단계: `.venv-ai`를 `--system-site-packages` 없이 만들고, 카메라 프로그램은 소스로 만든다(Raspberry Pi 공식 문서의 화면 없는 방법).
  ```bash
  sudo apt install -y git meson ninja-build cmake pkg-config g++ python3-jinja2 python3-yaml python3-ply libyaml-dev libboost-dev libboost-program-options-dev libgnutls28-dev openssl libtiff-dev libjpeg-dev libpng-dev libexif-dev libdrm-dev
  git clone https://github.com/raspberrypi/libcamera.git ~/libcamera && cd ~/libcamera
  meson setup build --buildtype=release -Dpipelines=rpi/vc4 -Dipas=rpi/vc4 -Dv4l2=true -Dgstreamer=disabled -Dtest=false -Dlc-compliance=disabled -Dcam=disabled -Dqcam=disabled -Ddocumentation=disabled -Dpycamera=disabled
  ninja -C build -j 3 && sudo ninja -C build install && sudo ldconfig
  git clone https://github.com/raspberrypi/rpicam-apps.git ~/rpicam-apps && cd ~/rpicam-apps
  meson setup build --buildtype=release -Denable_libav=disabled -Denable_drm=enabled -Denable_egl=disabled -Denable_qt=disabled -Denable_opencv=disabled -Denable_tflite=disabled -Denable_hailo=disabled
  ninja -C build -j 3 && sudo ninja -C build install && sudo ldconfig
  rpicam-hello --list-cameras
  ```
- 실행할 때 `pi` 대신 `rpicam`을 쓴다: `python -m vision.run rpicam`, `python -m feeder.camera_bridge --camera rpicam`
- 7단계: 복사한 `~/.config/systemd/user/bapgyeol-feeder.service`에서 `--camera pi`를 `--camera rpicam`으로 바꾼다.

보호자가 찍을 QR은 `.venv/bin/python server/manage.py qr`로 만든다(`qr/` 폴더에 이름 주소·IP 주소 두 장, SVG). 주소가 바뀌면 다시 만든다.

Pi 주소는 `http://bapgyeol.local:8080/`이다(2026-12-11). 학교 와이파이처럼 기기끼리 이름 찾기를 막는 곳에서는 Pi IP(`hostname -I`)로 들어간다.

## 문서

| 파일 | 내용 |
| --- | --- |
| [docs/01-mvp-scope.md](docs/01-mvp-scope.md) | MVP 범위 |
| [docs/02-features.md](docs/02-features.md) | 기능명세서 (F-01~F-18) |
| [docs/03-api-spec.md](docs/03-api-spec.md) | API 명세서 (API 22개, 응답·에러 형식) |
| [docs/04-db-design.md](docs/04-db-design.md) | DB 설계 (테이블 7개, 계산 규칙) |
| [docs/05-ai-spec.md](docs/05-ai-spec.md) | AI 행동 인식 명세서 |
| [docs/06-screens.md](docs/06-screens.md) | 웹 화면 명세 |
| [docs/07-stm32-protocol.md](docs/07-stm32-protocol.md) | STM32 ↔ Pi 명령 목록 |

기준 문서는 팀 Notion(88Ag9)이다.
