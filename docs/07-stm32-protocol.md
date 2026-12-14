# STM32 ↔ Pi 명령 목록 (WBS 2.4) — 초안

2026-12-11 초안. 실제로는 C++ 통역 프로그램(`device/bridge`)이 STM32와 주고받는다(2026-12-14). 지금 펌웨어가 초안과 다른 점:

- 사료통 로드셀이 없다. Pi가 `set_tank`(`g`)로 무게를 알려 주면 STM32가 나온 만큼 뺀다. 알려 주기 전에는 `tank_g`가 `null`이고 `dispense`는 `TANK_NOT_SET`으로 거절한다.
- 배출량은 밥그릇 로드셀로 잰다. 한 번에 500g까지다.
- 하단 모터가 보류라 `retrieve`는 `DISABLED`로 거절하고, `bowl_home`은 `null`이다.
- `tare`와 `calibrate`(`g`: 추 무게)는 `target`이 `bowl`일 때만 된다. 실패하면 `NOT_STABLE`, `SENSOR_ERROR`, `BAD_VALUE`, `SAVE_ERROR`.
- `read`에 `total_g`, `eaten_g`, `left_g`(전체, 먹은, 남긴 양)가 있고 `dispense_done`에 `total_g`가 있다. 모르는 값은 `null`이다.
- `power`: 전원 보드(Nexus PDB) 상태. 값은 `device/bridge/README.md`에 있다.

아래는 처음 초안이다.

보드: STM32F401CCU6(WeAct Blackpill). 센서·모터는 이 보드에 연결하고, Pi와는 USB-C 케이블로 연결한다. 전원 기판(PCB)의 F411은 쓰지 않는다. ★ (2026-12-13, 범준 확인)
USB-C는 PA11·PA12 핀을 쓴다. Notion 2.3 핀 배치의 S2(PA11)는 다른 핀으로 옮겨야 한다. ★ (2026-12-13, 범준 확인 필요)
정해진 것(Notion 2.4, 2026-12-06): USB-C 한 줄(USB CDC 가상 시리얼), Pi는 `/dev/serial/by-id/…`로 연다, 한 줄에 JSON 하나(끝은 `\n`), 양쪽 모두 먼저 보낼 수 있다.

## 1. 모양

| 종류 | 방향 | 모양 |
| --- | --- | --- |
| 명령 | Pi → STM32 | `{"id":12,"cmd":"dispense","g":100}` |
| 응답 | STM32 → Pi | 성공 `{"id":12,"ok":true, …값}` / 실패 `{"id":12,"ok":false,"code":"BUSY"}` |
| 알림 | STM32 → Pi | `{"event":"dispense_done","id":12, …}` (오래 걸리는 동작이 끝났을 때, 오류가 났을 때) |

- `id`는 Pi가 1부터 하나씩 늘린다. 같은 `id`가 다시 오면 STM32는 동작을 또 하지 않고 지난 응답을 다시 보낸다(다시 보내기 때문에 사료가 두 번 나오지 않게).
- 무게는 g 정수, 온도는 °C 소수 한 자리, 습도는 % 소수 한 자리.
- 한 줄은 256바이트를 넘지 않는다.

## 2. 명령

| cmd | 보내는 값 | 바로 오는 응답 | 끝나면 오는 알림 | Pi 쪽 함수 |
| --- | --- | --- | --- | --- |
| `hello` | — | `fw`(펌웨어 버전) | — | 연결 확인 |
| `read` | — | `tank_g`, `bowl_g`, `temp_c`, `hum_pct`, `bowl_home`(그릇 제자리 true/false), `state` | — | `tank_g()`, `bowl_g()`, `environment()` |
| `dispense` | `g`(목표량) | `ok`(시작함) | `dispense_done`: `tank_before_g`, `tank_after_g` | `dispense(target_g)` |
| `retrieve` | — | `ok`(시작함) | `retrieve_done` | `retrieve()` |
| `stop` | — | `ok` | — | 모터 바로 멈춤 (회수 중 강아지가 오면, MVP 이후) |
| `clear_error` | — | `ok` | — | 보호자가 문제를 고친 뒤 |
| `tare` | `target`: `tank` 또는 `bowl` | `ok` | — | 영점 (조립·보정 때만) |

- `read`는 Pi가 물을 때만 답한다(1초마다 스스로 보내지 않는다). Pi는 식사 중 1초마다, 평소에는 1분마다 묻는다.
- `state`: `idle`, `dispensing`, `retrieving`, `error`.
- 배출: STM32가 배출 전 사료통 무게를 재고, 사료통이 목표량만큼 가벼워질 때까지 스크류를 돌린 뒤, 1초 기다려 무게가 멈추면 배출 후 무게를 잰다.
- 회수: 밥그릇을 옮기고(랙과 피니언) 칸막이(SG90)로 남은 사료를 회수통에 버린 뒤, 그릇이 제자리로 돌아와 위치 스위치가 눌리면 `retrieve_done`. ★ (2026-12-13, WBS 2.2 설계)

## 3. 오류 코드

응답의 `code` 또는 `{"event":"error","id":…,"code":…}`로 온다.

| STM32 코드 | 뜻 | Pi가 서버에 보내는 것 |
| --- | --- | --- |
| `NO_OUTPUT` | 배출 제한 시간 안에 사료통 무게가 줄지 않음 (막힘·사료 없음) | 배출 결과 failed + `NO_OUTPUT`, 상태 `DISPENSE_FAILED` |
| `MOTOR_STUCK` | 모터가 돌지 않음 | 배출 중이면 위와 같음, 회수 중이면 `BOWL_POSITION_ERROR` |
| `BOWL_POSITION_ERROR` | 회수 뒤 그릇이 제자리 스위치에 안 돌아옴 | 상태 `BOWL_POSITION_ERROR` |
| `SENSOR_ERROR` | 로드셀(HX711)·온습도(DHT22) 값을 못 읽음. `sensor`: `tank`, `bowl`, `dht` | ★ 서버에 맞는 코드가 없다 (정할 것) |
| `BUSY` | 다른 동작 중이라 받지 않음 | 잠시 뒤 다시 |
| `BAD_CMD`, `BAD_VALUE` | 모르는 명령, 값이 틀림 | 로그만 (프로그램 오류) |

STM32가 다시 켜지면 `{"event":"boot","fw":"0.1"}`을 보낸다. Pi는 하던 동작이 있었으면 오류로 본다.

## 4. 기다리는 시간 (제안)

| 무엇 | 시간 | 넘으면 |
| --- | --- | --- |
| 명령의 바로 오는 응답 | 1초 | 같은 `id`로 2번 더 보낸 뒤 연결 오류 |
| `dispense_done` | 30초 | 모터 멈춤(`stop`) 뒤 `NO_OUTPUT` |
| `retrieve_done` | 15초 | `stop` 뒤 `BOWL_POSITION_ERROR` |
| 배출 제한 시간(STM32 안) | 20초 | `NO_OUTPUT` |

## 5. 정할 것

- 위 숫자들(제한 시간, 다시 보내는 횟수)
- `SENSOR_ERROR`를 서버 오류 코드에 더할지 (지금 서버는 `DISPENSE_FAILED`, `BOWL_POSITION_ERROR`, `CAMERA_ERROR`만 받는다)
- 배출 오차를 얼마까지 괜찮다고 볼지 (기능명세서는 ±5g)
- 사료 없음 기준(지금 Pi 임시값 10g)과 먹은 것으로 보는 그릇 무게 변화(임시값 2g)
