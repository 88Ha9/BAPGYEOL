# device

Pi에서 도는 급식기 프로그램 자리 (앉기 인식, 급식 순서, STM32 통신, 서버 API 호출). WBS 2.5, 3.2, 6.1.

- `feeder/`: 실제 급식기 프로그램이 쓸 규칙. `config.py`(설정값), `leave_check.py`(강아지가 갔는지 확인하고 회수할 때)
- `sim/sim.py`: 가짜 급식기. STM32·카메라 없이 서버와 한 바퀴 돈다. 실제 프로그램이 서버를 부르는 순서의 예시다.
- 기기 키 파일(`*.key`)은 git에 올리지 않는다.
- `vision/`: 카메라 AI (앉음 판정, 앉기 3초, 강아지가 갔는지). AI 환경은 서버와 따로 만든다.
  - `python3.11 -m venv .venv-ai && .venv-ai/bin/pip install -r requirements-ai.txt`
  - `.venv-ai/bin/python -m vision.get_models` (모델 파일을 `models/`에 받는다. git에 올리지 않는다)
  - `.venv-ai/bin/python -m vision.run images <폴더>` / `webcam` / `pi`
