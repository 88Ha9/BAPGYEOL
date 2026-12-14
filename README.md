# 밥결 (BAPGYEOL) — 라즈베리파이 급식기

반려동물의 행동과 식습관을 살피는 스마트 자율 급식기의 **급식기(라즈베리파이) 쪽** 저장소다.
강아지가 카메라 앞에서 앉기를 3초 유지하면 사료가 나오고, Pi는 그 결과를 서버에 올린다. 보호자는 서버가 내려주는 웹에서 급식 기록, 먹은 양, 알림, 사료통 상태를 확인한다.

팀 88Ag9: 구범준(하드웨어·AI), 여은혜(기획·백엔드·프론트)

## 저장소 나눔

예전에는 서버(Flask·MySQL·보호자 웹)와 급식기 프로그램이 이 저장소에 함께 있었다. 지금은 둘로 나눴다.

| 저장소 | 어디서 도나 | 하는 일 |
| --- | --- | --- |
| **BAPGYEOL** (이 저장소) | 라즈베리파이 4 (STM32·카메라와 함께) | 카메라 AI(앉기 판정), STM32↔서버 통역(C++), 가짜 급식기(`device/sim`) |
| [BAPGYEOL-server](https://github.com/88Ha9/BAPGYEOL-server) | 서버 컴퓨터(급식기 Pi이거나 다른 서버) | Flask API, MySQL, 보호자 웹사이트 |

```
                       BAPGYEOL-server (Flask + MySQL + 보호자 웹)
                              ▲
                              │  /api/v1/device/…  (X-Device-Key)
                              │
보호자 폰·PC ──HTTP───────────┘
                              │
       Pi 카메라 AI ──▶ bapgyeol_bridge ──USB 시리얼──▶ STM32(센서·모터)
                       (device/bridge)
```

- 이 저장소에는 서버 코드(`server/`, `web/`), DB, 보호자 웹이 없다. 그것들은 BAPGYEOL-server로 옮겼다.
- 급식기는 서버 주소를 `--server` 옵션(또는 `BAPGYEOL_SERVER` 환경변수)으로 받는다. 서버를 급식기 Pi에 같이 두면 기본값(`http://localhost:8080`) 그대로 쓰고, 다른 컴퓨터에 올렸으면 `http://<서버 주소>:8080`으로 준다.
- 기기 키는 BAPGYEOL-server에서 `manage.py add-device`로 만들고, 그 파일을 이쪽 Pi로 옮겨 `device/sim/BG-0001.key`(또는 원하는 경로)로 둔다.
- 서버가 꺼져 있거나 닿지 않으면 통역 프로그램이 그동안의 결과를 파일에 쌓아 두었다가 다시 올린다. 그동안 새 급식은 받지 않는다.

## 주요 기능 (MVP)

- **행동 기반 급식**: 앉기를 인식하면 서버에 급식 요청을 보내고, 서버가 하루 총량·최소 간격·식사 중 여부를 확인해 허용하면 사료를 내보낸다.
- **섭취량 측정**: 밥그릇 로드셀로 나온 양과 남은 양을 재서 올린다. 배출 20분 뒤부터 카메라로 확인해 강아지가 가면 남은 사료를 회수한다(회수 모터는 보류라 지금은 식사 결과만 올린다).
- **사료통 관리**: 온도·습도·남은 사료를 1분마다 서버에 보고한다. 온습도 센서는 밥그릇 안에 있다.
- **카메라 AI**: 강아지 찾기(YOLO)·자세 관절 모델로 앉음/아님/강아지 없음/사람(시연)을 판정한다. 영상은 저장·전송하지 않는다.

예약 급식, 식습관 그래프, 웹 푸시, 실시간 영상은 MVP 이후에 붙인다. ([docs/01-mvp-scope.md](docs/01-mvp-scope.md))

## 폴더 구조

```
device/                Pi 급식기 프로그램
  bridge/                서버와 STM32를 잇는 통역 프로그램 (C++17)
  vision/                카메라 AI (앉음 판정, 앉기 3초, 강아지가 갔는지)
  feeder/camera_bridge.py  카메라는 판정을 통역에 알린다
  feeder/config.py       판정 설정값
  feeder/leave_check.py  배출 20분 뒤부터 갔는지 확인하고 회수 시점을 정한다
  systemd/               Pi가 켜지면 통역·카메라 프로그램을 저절로 실행
  sim/sim.py             가짜 급식기 (STM32·카메라 없이 서버와 한 바퀴)
  requirements-ai.txt    카메라 AI용 패키지
  README.md              device 폴더 설명
arduino/               (MVP에서 뺌, 2026-12-07)
tests/                 pytest (카메라·판정·회수 확인) — 서버·DB 없이 돈다
docs/                  명세서
```

## 시작하기

이 저장소는 급식기(Pi)에만 설치한다. 보호자 웹·DB·API 설치는 [BAPGYEOL-server](https://github.com/88Ha9/BAPGYEOL-server)의 README를 따른다.

Raspberry Pi 4 (4GB), Raspberry Pi OS 64-bit (Bookworm, Python 3.11) 기준. 명령은 저장소 폴더(`~/BAPGYEOL`)에서 실행한다.

### 1. Pi 준비

맥에서 Raspberry Pi Imager로 microSD 카드에 Pi OS를 쓴다(이미 OS가 깔린 Pi면 건너뛴다). 이때 와이파이·SSH·사용자 이름을 정한다. 이름을 `bapgyeol`로 하면 급식기가 `bapgyeol.local`로 보인다.

```bash
sudo apt update && sudo apt full-upgrade -y
sudo apt install -y git python3-venv python3-picamera2 \
  build-essential cmake libcurl4-openssl-dev nlohmann-json3-dev
sudo usermod -aG dialout $USER    # STM32(USB 시리얼) 쓰기 권한. 다시 로그인해야 적용된다
```

### 2. 코드 받기

```bash
git clone <이 저장소 주소> ~/BAPGYEOL && cd ~/BAPGYEOL
```

이후 명령은 모두 이 폴더에서 한다. 고친 코드는 `git pull`로 받는다.

서버를 이 Pi에 같이 올릴 때는 서버 저장소도 옆에 둔다. 서버 설치·DB·기기 등록은 그 저장소 README에 있다.

```bash
git clone <서버 저장소 주소> ~/BAPGYEOL-server
```

### 3. 카메라 AI 설치

Pi 카메라(picamera2)는 apt로 깔린 것을 써야 해서 `--system-site-packages`로 만든다. 시간이 오래 걸린다.

```bash
cd device
python3 -m venv --system-site-packages .venv-ai
.venv-ai/bin/pip install -r requirements-ai.txt
.venv-ai/bin/python -m vision.get_models
rpicam-hello -t 3000              # 카메라가 보이는지
.venv-ai/bin/python -m vision.run pi   # 판정과 초당 장수 확인
cd ..
```

picamera2가 numpy 버전 오류를 내면 `.venv-ai/bin/pip install "numpy<2"`로 맞춘다.

### 4. 통역 프로그램 빌드

```bash
cmake -S device/bridge -B device/bridge/build && cmake --build device/bridge/build
ctest --test-dir device/bridge/build --output-on-failure    # C++ 시험
```

더 자세한 옵션은 [device/bridge/README.md](device/bridge/README.md)에 있다.

### 5. 기기 키 받기

BAPGYEOL-server에서 기기를 등록하고(`manage.py add-device BG-0001 --key-file BG-0001.key`) 만든 키 파일을 Pi로 옮긴다.

```bash
# 서버 컴퓨터에서
scp BG-0001.key bapgyeol@bapgyeol.local:~/BAPGYEOL/device/sim/BG-0001.key
```

키 파일은 git에 올리지 않는다. 잃어버리면 서버에서 새 기기 코드로 다시 등록한다.

### 6. 실행 (창 세 개)

STM32를 USB-C로 꽂는다. 서버는 이미 어딘가에서 돌고 있어야 한다(BAPGYEOL-server README).

```bash
# 1) 통역 — 서버가 다른 컴퓨터에 있으면 --server 를 준다
device/bridge/build/bapgyeol_bridge --key-file device/sim/BG-0001.key --state device/bridge/bridge-state.json
#    서버가 다른 컴퓨터일 때
device/bridge/build/bapgyeol_bridge --key-file device/sim/BG-0001.key --server http://<서버 주소>:8080

# 2) 카메라 판정
cd device && .venv-ai/bin/python -m feeder.camera_bridge --camera pi
```

처음에는 저울 영점(`tare`)과 보정(`calibrate`), 사료통 무게(`tank`)를 한 번씩 알려 줘야 급식이 된다. 사료통 무게는 사료를 채울 때마다 다시 알려 준다.

```bash
device/bridge/build/bapgyeol_bridge send tare            # 빈 그릇
device/bridge/build/bapgyeol_bridge send calibrate 200   # 200g 추를 올린 뒤
device/bridge/build/bapgyeol_bridge send tank 1500       # 사료통에 든 사료(g)
device/bridge/build/bapgyeol_bridge send status
```

잘 되면 두 창을 Ctrl+C로 끄고 다음 단계로 간다.

### 7. 자동 실행

Pi가 켜지면 통역과 카메라 프로그램이 저절로 시작하고, 멈추면 다시 켜진다. 처음 한 번만 한다. 서버는 자기 저장소의 `systemd/bapgyeol-server.service`로 따로 켠다.

```bash
mkdir -p ~/.config/systemd/user
cp device/systemd/*.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now bapgyeol-bridge bapgyeol-feeder
sudo loginctl enable-linger $USER    # 로그인하지 않아도 켜지자마자 시작
```

- 상태: `systemctl --user status bapgyeol-bridge bapgyeol-feeder`, 로그: `journalctl --user -u bapgyeol-bridge -u bapgyeol-feeder -f`
- 서버가 다른 컴퓨터에 있으면 복사한 `bapgyeol-bridge.service`의 `ExecStart` 끝에 `--server http://<서버 주소>:8080`을 붙이고 `systemctl --user daemon-reload && systemctl --user restart bapgyeol-bridge`
- `git pull` 뒤에는 `cmake --build device/bridge/build`로 다시 빌드하고 `systemctl --user restart bapgyeol-bridge bapgyeol-feeder`. `device/systemd/`가 바뀌었으면 위의 `cp`부터 다시 한다
- 손으로 실행해 볼 때는 먼저 `systemctl --user stop bapgyeol-bridge bapgyeol-feeder` (카메라와 STM32는 한 프로그램만 쓴다)

### 8. 확인할 것

- STM32·카메라 AI·서버를 같이 돌릴 때 초당 장수와 메모리(`htop`). 느리면 `device/feeder/config.py`의 `FRAMES_PER_SEC`를 낮춘다.
- 보호자 쪽에서 급식기가 보이는지는 BAPGYEOL-server의 웹(기본 `http://<서버 주소>:8080/`)과 서버 로그로 확인한다.

### Pi에 Ubuntu 24.04가 깔려 있을 때 (2026-12-13, 실제 Pi에서 확인 전)

`picamera2`가 없어서 Pi 카메라를 `rpicam-vid`로 읽는다. 위 순서에서 이것만 다르다.

- 1단계: `python3-picamera2`를 빼고 설치한다. 카메라 권한도 준다: `sudo usermod -aG dialout,video $USER`
- 3단계: `.venv-ai`를 `--system-site-packages` 없이 만들고, 카메라 프로그램은 소스로 만든다(Raspberry Pi 공식 문서의 화면 없는 방법).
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

## 시험이 필요할 때

### 가짜 급식기로 서버 한 바퀴

STM32·카메라 없이 서버 API를 부르는 순서를 그대로 흉내 낸다. 서버와 기기 키가 필요하다.

```bash
# 정상 식사 한 번
device/.venv-ai/bin/python device/sim/sim.py run normal \
  --server http://<서버 주소>:8080 --key-file device/sim/BG-0001.key
# 사료통 보고를 1분마다 (Ctrl+C로 끝)
device/.venv-ai/bin/python device/sim/sim.py storage --server http://<서버 주소>:8080
```

시나리오: `normal`, `partial`, `no_eat`, `stay`, `dispense_fail`, `reject_daily`, `reject_interval`, `reject_eating`, `reject_no_food`, `reject_device_error`

### pytest

카메라·판정·회수 확인만 돈다. 서버·MySQL·모델 파일이 없어도 된다.

```bash
python3 -m pip install pytest      # 또는 Pi의 .venv-ai
python3 -m pytest
```

`tests/test_camera.py`, `tests/test_camera_bridge.py`, `tests/test_leave_check.py`, `tests/test_vision.py`

## 문서

| 파일 | 내용 |
| --- | --- |
| [docs/01-mvp-scope.md](docs/01-mvp-scope.md) | MVP 범위 |
| [docs/02-features.md](docs/02-features.md) | 기능명세서 (F-01~F-18) |
| [docs/03-api-spec.md](docs/03-api-spec.md) | API 명세서 (급식기가 부르는 `/api/v1/device/…` 포함) |
| [docs/05-ai-spec.md](docs/05-ai-spec.md) | AI 행동 인식 명세서 |
| [docs/07-stm32-protocol.md](docs/07-stm32-protocol.md) | STM32 ↔ Pi 명령 목록 |

DB 설계·화면 명세는 서버 저장소(BAPGYEOL-server)의 `docs/`에 있다. 기준 문서는 팀 Notion(88Ag9)이다.
