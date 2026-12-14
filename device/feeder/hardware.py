"""STM32에게 시키는 일 (사료통·그릇 무게, 온습도, 배출, 회수).

급식기 본 프로그램은 이 목록만 부른다. 가짜는 아래 FakeStm32, 진짜는 stm32.py의 Stm32Serial
(USB-C 시리얼, 한 줄에 JSON 하나, docs/07-stm32-protocol.md 초안)이다. 둘은 같은 함수를 가진다.
진짜는 읽기 실패·연결 끊김에 HardwareError("SENSOR_ERROR"/"NO_RESPONSE")를 낸다.

  tank_g()            사료통 안 사료 무게 (g)
  bowl_g()            그릇 무게 (g, 빈 그릇이 0)
  environment()       (온도 °C, 습도 %)
  dispense(target_g)  목표량만큼 배출하고 (배출 전, 배출 후) 사료통 무게를 준다. 안 나오면 HardwareError("NO_OUTPUT")
  retrieve()          밥그릇을 옮기고 칸막이로 남은 사료를 회수통에 버린 뒤 제자리로. 제자리가 아니면 HardwareError("BOWL_POSITION_ERROR")
"""
import random
import time


class HardwareError(Exception):
    """STM32가 알려 준 오류. code는 서버로 보내는 오류 코드와 같다 (NO_OUTPUT, BOWL_POSITION_ERROR 등)."""

    def __init__(self, code, message=""):
        super().__init__(f"{code} {message}".strip())
        self.code = code


class FakeStm32:
    """진짜 STM32 대신 쓰는 가짜. 무게를 지어내서 답한다.

    배출하면 그릇에 사료가 생기고, eat_delay초 뒤부터 초당 eat_rate g씩 줄어 eat_ratio만큼 먹는다.
    fail_dispense=True면 배출이 실패하고, bowl_stuck=True면 회수 뒤 그릇 위치 오류가 난다.
    """

    def __init__(self, tank_g=1000, eat_ratio=0.9, eat_delay=3.0, eat_rate=2.0,
                 fail_dispense=False, bowl_stuck=False, seed=None, clock=time.monotonic):
        self.tank = tank_g
        self.eat_ratio = eat_ratio
        self.eat_delay = eat_delay
        self.eat_rate = eat_rate
        self.fail_dispense = fail_dispense
        self.bowl_stuck = bowl_stuck
        self.rng = random.Random(seed)
        self.clock = clock
        self.served = 0          # 이번에 그릇에 나간 양
        self.served_at = None
        self.temperature = 24.5
        self.humidity = 48.0

    def tank_g(self):
        return self.tank

    def bowl_g(self):
        if self.served_at is None:
            return 0
        eating = max(0.0, self.clock() - self.served_at - self.eat_delay)
        eaten = min(self.served * self.eat_ratio, eating * self.eat_rate)
        return round(self.served - eaten)

    def environment(self):
        self.temperature += self.rng.uniform(-0.2, 0.2)
        self.humidity = min(100.0, max(0.0, self.humidity + self.rng.uniform(-0.5, 0.5)))
        return round(self.temperature, 1), round(self.humidity, 1)

    def dispense(self, target_g):
        if self.fail_dispense or self.tank <= 0:
            raise HardwareError("NO_OUTPUT", "정해진 시간 안에 사료가 나오지 않았습니다")
        before = self.tank
        out = min(before, max(0, target_g + self.rng.randint(-2, 3)))  # 목표 오차 ±5g 안
        self.tank = before - out
        self.served, self.served_at = out, self.clock()
        return before, self.tank

    def retrieve(self):
        self.served, self.served_at = 0, None
        if self.bowl_stuck:
            raise HardwareError("BOWL_POSITION_ERROR", "그릇이 제자리로 돌아오지 않았습니다")
