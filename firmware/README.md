# firmware

STM32F401CCU6(WeAct Blackpill) 펌웨어 자리 (로드셀, 그릇 무게, 온습도, 배출·회수 모터, 그릇 위치 스위치). WBS 2.3~2.5, 담당 구범준.
Pi와는 USB-C 케이블로 UART(USB CDC 가상 시리얼)로 연결하고, 한 줄에 JSON 하나씩 주고받는다. 명령·값·오류 코드 목록은 WBS 2.4에서 정한다. (2026-12-06)
