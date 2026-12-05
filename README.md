# 밥결 (BAPGYEOL)

반려동물의 행동과 식습관을 살피는 스마트 자율 급식기.
강아지가 카메라 앞에서 앉기를 3초 유지하면 사료가 나온다. 보호자는 웹에서 급식 기록, 먹은 양, 알림, 사료통 상태를 확인한다.

팀 88Ag9: 구범준(하드웨어·AI), 여은혜(기획·백엔드·프론트)

## 주요 기능 (MVP)

- **행동 기반 급식**: 앉기를 인식하면 하루 총량, 최소 간격, 식사 중 여부를 확인한 뒤 사료를 내보낸다.
- **섭취량 측정**: 배출 전후 사료통 무게와 회수 직전 그릇 무게로 먹은 양을 계산한다. 배출 20분 뒤부터 카메라로 확인해 강아지가 가면 남은 사료를 회수한다.
- **급식 기록·알림**: 모든 급식을 기록하고, 식사가 끝나면 "초코가 오전 8:12에 98g 잘 먹었어요"처럼 알려 준다.
- **사료통 관리**: 사료통 온도·습도·남은 무게를 1분마다 재고, 온도 30°C 또는 습도 65% 이상이면 주의를 표시한다.
- **보호자 웹**: 기기 코드로 가입하고, 급식량·간격을 설정하고, 상태를 5초마다 확인한다.

예약 급식, 식습관 그래프, 웹 푸시, 실시간 영상은 MVP 이후에 붙인다. ([docs/01-mvp-scope.md](docs/01-mvp-scope.md))

## 시스템 구성

| 장비 | 하는 일 |
| --- | --- |
| Raspberry Pi 4 (4GB) | Flask 서버, MySQL, 카메라 AI, 급식 순서, 웹 화면 |
| Pi 카메라 모듈 | 앉기 인식용 영상 (저장·전송하지 않는다) |
| STM32 | 로드셀(HX711), 온습도(DHT22), 모터(MG996R), 그릇 위치 스위치 |
| Arduino UNO R4 WiFi | Pi가 켜져 있는지 확인하고, QR 주소에서 Pi 웹으로 연결 |

```
보호자 폰 ─QR→ Arduino ─302→ Pi 웹(가입·대시보드) ⇄ Flask API ⇄ MySQL
                                                    ↑
                               Pi 급식 프로그램(카메라 AI) ⇄ STM32(센서·모터)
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
web/                   보호자 웹: css/style.css, js/api.js(API), js/icons.js(아이콘), js/app.js(화면)
device/                Pi 급식기 프로그램
  sim/sim.py             가짜 급식기 (STM32·카메라 없이 서버와 한 바퀴)
firmware/              STM32 펌웨어
arduino/               UNO R4 WiFi 스케치
tests/                 pytest
docs/                  명세서
```

## 시작하기

Python 3.10 이상, MySQL 8 이상. 명령은 모두 프로젝트 폴더에서 실행한다.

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
- 포트는 `server/.env`의 `BAPGYEOL_PORT`(기본 8080). 바꾸면 아두이노 리다이렉트 주소(`http://<Pi 주소>:8080/`)와 급식기 프로그램의 서버 주소도 같이 바꾼다.
- 처음에는 웹에서 가입(급식기에 적힌 기기 코드 입력) → 급식 설정 순서로 준비한다. 설정 전에는 급식이 거절된다.

### Raspberry Pi에서 실행

1. `git clone` 한 뒤 위 순서를 Pi에서 똑같이 한다. `.env`의 비밀값과 기기 키는 Pi에서 새로 만든다.
2. 폰에서 `http://<Pi 주소>:8080/`이 열리는지 본다.

## 문서

| 파일 | 내용 |
| --- | --- |
| [docs/01-mvp-scope.md](docs/01-mvp-scope.md) | MVP 범위 |
| [docs/02-features.md](docs/02-features.md) | 기능명세서 (F-01~F-18) |
| [docs/03-api-spec.md](docs/03-api-spec.md) | API 명세서 (API 22개, 응답·에러 형식) |
| [docs/04-db-design.md](docs/04-db-design.md) | DB 설계 (테이블 7개, 계산 규칙) |
| [docs/05-ai-spec.md](docs/05-ai-spec.md) | AI 행동 인식 명세서 |
| [docs/06-screens.md](docs/06-screens.md) | 웹 화면 명세 |

기준 문서는 팀 Notion(88Ag9)이다.
