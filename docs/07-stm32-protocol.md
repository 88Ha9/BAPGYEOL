# STM32 ↔ Pi 명령 목록 (WBS 2.4)

Pi의 통역 프로그램(`device/bridge`)이 STM32와 실제로 주고받는 내용이다. 펌웨어 소스는 이 저장소에 없으므로, 바뀌면 이 문서와 `translator.cpp`를 함께 고친다. (2026-12-14)

## 1. 연결

- 보드: STM32F401CCU6(WeAct Blackpill). 센서·모터는 이 보드에 연결한다. 전원 기판(PCB)의 F411은 쓰지 않는다. (2026-12-13, 범준 확인)
- Pi와는 USB-C 케이블(USB CDC 가상 시리얼). Pi는 `/dev/serial/by-id/…`로 연다.
- USB-C는 PA11·PA12 핀을 쓴다. Notion 2.3 핀 배치의 S2(PA11)는 다른 핀으로 옮겨야 한다. (2026-12-13, 범준 확인 필요)
- 한 줄에 JSON 하나(끝은 `\n`). Pi가 보내는 줄은 255바이트를 넘지 않는다.

| 종류 | 방향 | 모양 |
| --- | --- | --- |
| 명령 | Pi → STM32 | `{"id":12,"cmd":"dispense","g":100}` |
| 응답 | STM32 → Pi | 성공 `{"id":12,"ok":true, …값}` / 실패 `{"id":12,"ok":false,"code":"BUSY"}` |
| 알림 | STM32 → Pi | `{"event":"dispense_done","id":12, …}` |

- 명령은 한 번에 하나씩 보낸다. 1초 안에 답이 없으면 같은 `id`로 다시 보내며, 모두 세 번 보낸다.
- 같은 `id`가 다시 오면 STM32는 동작을 또 하지 않고 지난 응답을 다시 보낸다.
- 무게는 g 정수, 온도는 °C, 습도는 %. 모르는 값은 `null`이다.

## 2. 명령

| cmd | 보내는 값 | 응답의 값 | 끝나면 오는 알림 | 언제 보내나 |
| --- | --- | --- | --- | --- |
| `hello` | — | `fw` | — | 연결했을 때, STM32가 다시 켜졌을 때 |
| `read` | — | `tank_g`, `bowl_g`, `temp_c`, `hum_pct`, `bowl_home`, `state`, `total_g`, `eaten_g`, `left_g` | — | 1초마다 |
| `set_tank` | `g` | — | — | 사료통 무게를 새로 알았거나 STM32가 잊었을 때 |
| `power` | — | `device/bridge/README.md`의 "전원 상태" | — | 2초마다 |
| `dispense` | `g`(목표량) | 시작함 | `dispense_done`: `tank_before_g`, `tank_after_g`, `total_g` | 급식이 허용됐을 때 |
| `retrieve` | — | 시작함 | `retrieve_done`: `left_g` | 강아지가 자리를 떠났을 때 |
| `tray` | `dir`: `in`, `out`, `stop` | — | — | 사람이 하단 모터를 직접 움직일 때. 펌웨어 0.2부터 |
| `stop` | — | — | — | 배출·회수가 제때 끝나지 않을 때 |
| `clear_error` | — | — | — | `reset` 명령을 받았을 때 |
| `tare` | `target`: `bowl` | — | — | 저울 영점 |
| `calibrate` | `target`: `bowl`, `g`: 추 무게 | — | — | 저울 보정 |

- `state`: `idle`, `dispensing`, `retrieving`, `error`.
- 사료통 로드셀은 없다. STM32는 Pi가 `set_tank`로 알려 준 무게에서 나온 만큼 뺀다. 알려 주기 전에는 `tank_g`가 `null`이고 `dispense`는 `TANK_NOT_SET`으로 거절한다.
- 배출량은 밥그릇 로드셀로 잰다. 한 번에 500g까지다.
- 하단 모터는 `tray`로만 움직인다. `stop`을 받거나 5초가 지나면 멈추고, 배출 중 `in`·`out`은 `BUSY`다. 위치는 모른다. 자동 회수는 보류라 `retrieve`는 `DISABLED`로 거절하고 `bowl_home`은 `null`이다.
- 온습도 센서는 밥그릇 안에 있다. 서버에는 사료통 값으로 저장된다.

- 시연 모드(서버의 시연용 계정)에서는 Pi가 `dispense`, `retrieve`, `stop`, `tray`를 저절로 보내지 않는다. 서버 `/admin` 페이지에서 사람이 누른 것만 보낸다. `read`, `power`, `hello`, `set_tank`는 그대로다. (2026-12-14, `device/bridge/README.md` "시연 모드")
- 멈춤 버튼은 `stop`과 `tray`(`dir`: `stop`)를 함께 보낸다. 펌웨어 0.1은 `tray`를 몰라 거절하지만 그 답은 보지 않는다.
- SG90(칸막이)이 없는 기기는 `retrieve`가 `DISABLED`다. 시연 페이지에는 실패로 보인다.

## 3. 알림과 오류

| 알림 | 값 | Pi가 하는 일 |
| --- | --- | --- |
| `boot` | `fw` | `hello`, `read`부터 다시 |
| `dispense_done` | 위 표 | 배출 결과를 서버에 보고. 알림을 놓치면 `read`의 `state`와 `tank_g`로 판단 |
| `retrieve_done` | 위 표 | 식사 결과를 서버에 보고 |
| `error` | `id`, `code`, `sensor` | 로그. `id`가 진행 중인 배출·회수면 실패로 처리 |

| 응답 `code` | 뜻 | Pi가 하는 일 |
| --- | --- | --- |
| `TANK_NOT_SET` | 사료통 무게를 모름 | 배출 실패 |
| `DISABLED` | 자동 회수 보류 | 회수를 건너뛰고 식사 결과만 보고 |
| `PDB_ERROR` | 전원 기판을 못 읽음 | `power`를 `null`로 둔다. 급식은 그대로 |
| `BUSY`, `NOT_STABLE`, `SENSOR_ERROR`, `BAD_VALUE`, `SAVE_ERROR` | 명령을 처리하지 못함 | `tare`·`calibrate`면 보낸 사람에게 그대로 알린다 |

서버에는 오류를 두 가지로만 보낸다. 배출이 어떤 이유로든 실패하면 `NO_OUTPUT`과 `DISPENSE_FAILED`, 회수가 실패하면 `BOWL_POSITION_ERROR`다.

## 4. Pi가 기다리는 시간

| 무엇 | 시간 | 넘으면 |
| --- | --- | --- |
| 명령의 응답 | 1초 × 3번 | 다시 `hello`, `read`부터 |
| `dispense_done` | 45초 | `stop`을 보내고 5초 뒤 배출 실패 |
| `retrieve_done` | 30초 | `stop`을 보내고 5초 뒤 `BOWL_POSITION_ERROR` |

## 5. 정할 것

- `SENSOR_ERROR`를 서버 오류 코드에 더할지 (지금 서버는 `DISPENSE_FAILED`, `BOWL_POSITION_ERROR`, `CAMERA_ERROR`만 받는다)
- 배출 오차를 얼마까지 괜찮다고 볼지 (기능명세서는 ±5g)
- 사료 없음 기준(지금 10g)과 먹은 것으로 보는 그릇 무게 변화(지금 2g)
