# device

Pi에서 도는 급식기 프로그램 자리 (앉기 인식, 급식 순서, STM32 통신, 서버 API 호출). WBS 2.5, 3.2, 6.1.

- `bridge/`: 서버와 STM32를 잇는 C++ 통역 프로그램. 급식 요청, 배출, 결과 보고를 모두 맡는다. 빌드와 명령은 [bridge/README.md](bridge/README.md)
- `feeder/camera_bridge.py`: 카메라 판정을 통역에 알린다(앉음, 자리를 떠남). 통역을 먼저 켠다: `.venv-ai/bin/python -m feeder.camera_bridge --camera pi`
- `feeder/`의 나머지: `config.py`(판정 설정값)와 `leave_check.py`(갔는지 확인). 카메라 AI(`vision/`)와 `sim/`도 함께 쓴다.
- `sim/sim.py`: 가짜 급식기. STM32·카메라 없이 서버와 한 바퀴 돈다. 실제 프로그램이 서버를 부르는 순서의 예시다.
- `systemd/`: Pi가 켜지면 통역·카메라 프로그램을 저절로 실행하는 설정 (2026-12-07). 설치법은 맨 위 README "시작하기" 7단계. 서버(BAPGYEOL-server)는 따로 켜고, 서버가 다른 컴퓨터에 있으면 통역의 `--server`를 그 주소로 준다.
- 기기 키 파일(`*.key`)은 git에 올리지 않는다.
- `vision/`: 카메라 AI (앉음 판정, 앉기 3초, 강아지가 갔는지). AI 환경은 급식기 안에서 따로(`device/.venv-ai`) 만든다.
  - `python3.11 -m venv .venv-ai && .venv-ai/bin/pip install -r requirements-ai.txt`
  - `.venv-ai/bin/python -m vision.get_models` (모델 파일을 `models/`에 받는다. git에 올리지 않는다)
  - `.venv-ai/bin/python -m vision.run images <폴더>` / `webcam` / `pi`
  - 시연 모드(사람 앉기): `.venv-ai/bin/python -m vision.run --demo webcam`. 서버에서 켜는 법은 `docs/05-ai-spec.md` 11장
