# 밥결 통역 프로그램 (Raspberry Pi)

STM32가 USB로 보내는 JSON과 밥결 서버의 급식기 API를 서로 옮기는 C++17 프로그램이다.

```
카메라 AI ──sit / gone──▶ bapgyeol_bridge ──HTTP──▶ 밥결 서버
                               │
                            USB 시리얼
                               ▼
                             STM32
```

## 무엇을 옮기나

| 일 | STM32 | 서버 |
|---|---|---|
| 앉음(`sit`) | 허락받으면 `dispense` | `POST /feed-requests` |
| 배출 끝 | `dispense_done` | `PATCH /feedings/{id}/dispense` |
| 먹는 중 | 1초마다 `read` (전체, 먹은, 남긴 양) | 10초마다 `POST /status` |
| 자리를 떠남(`gone`) | `retrieve`, `retrieve_done` | `PATCH /feedings/{id}/meal` |
| 온습도, 사료통 무게 | `read` | 60초마다 `POST /storage` |
| 전원 상태 | 2초마다 `power` | `status` 명령과 로그로 전부 보여 주고, 12V·5V 레일 전압만 아래 기기 세부정보로 올린다 |
| 기기 세부정보 (STM32 연결, 모터, 12V·5V 전압) | `read`, `power` | 60초마다, 전원 상태가 바뀌면 바로 `POST /details` |
| 시연 모드의 모터 명령 | `dispense`, `retrieve`, `tray`, `stop` | 1초마다 `GET /motor-commands`, 결과는 `PATCH /motor-commands/{id}` (아래 "시연 모드") |

- 사료통 로드셀이 없어서 무게는 이 프로그램이 저장해 두고, STM32가 다시 켜지면 `set_tank`로 알려 준다.
- 하단 모터는 `tray` 명령으로만 움직인다. 자동 회수는 보류라 STM32가 `retrieve`에 `DISABLED`로 답한다. 이때는 회수를 건너뛰고 식사 결과만 올린다.
- 서버가 꺼져 있으면 결과를 파일에 보관했다가 다시 올린다. 그동안 새 급식은 받지 않는다.
- STM32가 빠졌거나 무게를 모르면 배출하지 않고 `DEVICE_ERROR`로 거절을 기록한다.

## 코드 구성

| 파일 (`src/`) | 하는 일 |
|---|---|
| `translator.cpp` | STM32가 보내는 것 처리, 주기 작업 |
| `translator_meal.cpp` | 급식 한 번: 앉음 → 배출 → 식사 → 회수 |
| `translator_server.cpp` | 서버에 올리기와 가져오기 |
| `translator_motor.cpp` | 시연 모드: `/admin`이 만든 모터 명령 가져오기·실행·결과 보고 |
| `translator_command.cpp` | 카메라 프로그램과 사람이 보내는 명령 |
| `translator_state.cpp` | 상태 저장과 복구 |
| `stm_link.cpp` | STM32 명령 보내기, 다시 보내기, 응답 맞추기 |
| `main.cpp`, `serial_port`, `server_api`, `control_socket`, `state_file` | 실제 입출력 (시험에서는 가짜로 바꾼다) |

## 빌드

이 폴더(`device/bridge`)에서 한다.

```bash
sudo apt install build-essential cmake libcurl4-openssl-dev nlohmann-json3-dev
cmake -S . -B build && cmake --build build
ctest --test-dir build --output-on-failure
```

## 실행

```bash
build/bapgyeol_bridge --key-file ../sim/BG-0001.key
```

| 옵션 | 기본값 |
|---|---|
| `--key-file` 기기 키 파일 | 없음. `BAPGYEOL_DEVICE_KEY` 환경 변수가 있으면 그것을 먼저 쓴다 |
| `--server` 서버 주소 | `BAPGYEOL_SERVER` 또는 `http://localhost:8080` |
| `--port` 시리얼 포트 | `/dev/serial/by-id/`에서 찾는다 |
| `--state` 저장 파일 | `bridge-state.json` |
| `--socket` 명령 소켓 | `$XDG_RUNTIME_DIR/bapgyeol-bridge.sock` |

시리얼 포트를 열 권한이 없으면 `sudo usermod -aG dialout $USER` 뒤 다시 로그인한다.

자동 실행은 맨 위 README "시작하기" 7단계를 따른다.

## 명령

다른 터미널에서 보낸다. 처음에는 `tare`, `calibrate`, `tank`를 한 번씩 해야 급식이 된다.

```bash
build/bapgyeol_bridge send tare            # 빈 그릇 영점
build/bapgyeol_bridge send calibrate 200   # 200g 추를 올린 뒤
build/bapgyeol_bridge send tank 1500       # 사료통에 든 사료(g). 채울 때마다
build/bapgyeol_bridge send status
build/bapgyeol_bridge send tray in         # 하단 모터를 안쪽으로 (펌웨어 0.2부터)
build/bapgyeol_bridge send tray out        # 하단 모터를 앞으로
build/bapgyeol_bridge send tray stop       # 멈춤. 보내지 않아도 5초 뒤 멈춘다
build/bapgyeol_bridge send reset           # 배출 실패를 고친 뒤
```

카메라 프로그램(`../feeder/camera_bridge.py`)은 강아지가 앉으면 `sit`, 자리를 떠나면 `gone`을 보낸다. 카메라가 고장 나면 `camera_error`, 돌아오면 `camera_ok`를 보낸다.

실패하면 `{"ok": false, "code": ...}`가 온다: `BUSY`, `NOT_EATING`, `NO_SERVER`, `SERVER_ERROR`, `NO_STM32`, `BAD_COMMAND`, 또는 STM32의 에러 코드.

## 시연 모드 (/admin)

서버가 `GET /settings`의 `demo`로 시연 모드라고 알리면(시연용 계정, 급식 설정을 저장한 상태) 이렇게 바뀐다.

| | 일반 | 시연 모드 |
|---|---|---|
| `sit` | 서버에 급식 요청 → 허용되면 `dispense` | `DEMO_MANUAL`로 거절. 서버에 요청도, STM32에 명령도 없다 |
| `gone` (시연 모드가 되기 전에 시작한 식사) | `retrieve` | 보내지 않고 식사 결과만 올린다 |
| 배출·회수가 제때 안 끝남 | `stop`을 보낸다 | 보내지 않고 실패로 처리한다 |
| 서버 `/admin`에서 누른 명령 | 가져오지 않는다 | 1초마다 `GET /motor-commands`로 가져와 `dispense`, `retrieve`, `tray`, `stop`만 보내고 결과를 `PATCH`한다 |
| 센서(`read`, `power`), `set_tank`, 서버 보고 | 그대로 | **그대로** |
| 기기 세부정보(`POST /details`), `power` 읽기 | 60초, 2초마다 | **1초마다** (웹 "추가정보"가 실시간으로 바뀐다) |

- 가져온 명령도 값을 다시 검사한다(배출 1~500g, `tray`는 in·out·stop). 이상하면 STM32에 보내지 않고 `BAD_VALUE`로 알린다.
- 전체 멈춤은 `stop`과 `tray stop`을 함께 보낸다.
- STM32의 거절(`DISABLED`: SG90이 없거나 보류, `BUSY`: 다른 동작 중)은 `/admin` 목록에 그대로 보인다. 오류 상태로 가지 않는다.
- `send tray …`, `tare`, `calibrate`, `tank`, `reset`을 사람이 직접 보내는 것은 시연 모드에서도 된다.

## 전원 상태 (Nexus PDB)

STM32가 Nexus PDB를 I2C로 1초마다 읽고, 이 프로그램이 `power`로 가져온다. `status` 응답의 `power`에 들어 있다.

```json
{"state": "battery", "fault": null, "charge": "idle", "out_12v": true, "pd": false, "inhibit": false,
 "bt_mv": 15210, "v12_mv": 12030, "v5_mv": 5012, "vdda_mv": 3298, "retry": 0, "uptime_s": 123}
```

| 이름 | 값 |
|---|---|
| `state` | `init`, `usb_only`, `pd`(어댑터), `battery`, `low_batt`, `fault` |
| `fault` | `null`(정상), `12v_uv`(전압 낮음), `12v_ov`(전압 높음), `watchdog` |
| `charge` | `unknown`, `no_battery`, `charging`, `done`, `idle` |
| `out_12v`, `pd`, `inhibit` | 12V 출력이 켜짐, PD 어댑터 연결됨, 명령이나 PDB 설정으로 12V를 막아 둠 |
| `*_mv` | 배터리, 12V, 5V, PDB 내부 전압(mV). 측정하지 못하면 `null` |

- `power`가 `null`이면 STM32가 PDB를 읽지 못하는 것이다(`PDB_ERROR`). 급식은 그대로 된다.
- 펌웨어가 모르는 값은 `unsupported`로 온다.
- `charge`가 `no_battery`면 `bt_mv`는 배터리가 아니라 충전기 전압이다.
- 전류와 배터리 잔량(%)은 PDB가 재지 않는다.
- 상태, 12V, 충전, 오류가 바뀔 때만 로그에 남긴다.

## 알아 둘 것

- 서버는 먹은 양을 `이번에 나온 양 - 남은 양`으로 다시 계산한다. 회수를 안 해서 전에 남은 밥이 있으면 서버 값이 실제보다 작다. 실제 값은 `status`와 로그에 나온다.
- 온습도 센서는 밥그릇 안에 있지만 서버에는 사료통 값으로 저장된다.
- STM32는 한 번에 500g까지만 배출한다. 그보다 큰 급식은 실패로 기록된다.
