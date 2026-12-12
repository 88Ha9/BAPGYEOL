"""진짜 STM32 연결 (device/feeder/stm32.py). 가상 시리얼(pty) 건너편에 가짜 펌웨어를 두고 확인한다."""
import json
import os
import select
import threading
from types import SimpleNamespace

import pytest

from feeder import config
from feeder.hardware import HardwareError
from feeder.leave_check import NO_DOG, SIT
from feeder.program import FeederProgram
from feeder.stm32 import SerialLink, Stm32Serial
from test_feeder_program import FakeApi, Judge, World


class Firmware:
    """pty 건너편의 가짜 STM32. answer(msg) → 보낼 줄(dict) 목록"""

    def __init__(self, answer):
        self.master, slave = os.openpty()
        self.path = os.ttyname(slave)
        self.slave = slave            # 열어 둬야 pty가 닫히지 않는다
        self.answer = answer
        self.got = []
        self.stopped = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def send(self, msg):
        os.write(self.master, (json.dumps(msg) + "\n").encode())

    def _loop(self):
        buf = b""
        while not self.stopped:
            if not select.select([self.master], [], [], 0.05)[0]:
                continue
            try:
                buf += os.read(self.master, 512)
            except OSError:
                return
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                msg = json.loads(line)
                self.got.append(msg)
                for out in self.answer(msg) or []:
                    self.send(out)

    def close(self):
        self.stopped = True
        self.thread.join(1)
        os.close(self.master)
        os.close(self.slave)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(config, "STM32_REPLY_SEC", 0.2)
    monkeypatch.setattr(config, "STM32_DISPENSE_SEC", 0.5)
    monkeypatch.setattr(config, "STM32_RETRIEVE_SEC", 0.5)


@pytest.fixture
def connect(fast):
    made = []

    def make(answer):
        fw = Firmware(answer)
        link = SerialLink(fw.path)
        made.append((fw, link))
        return fw, Stm32Serial(link, log=lambda *_: None)
    yield make
    for fw, link in made:
        link.close()
        fw.close()


def good(state):
    """제대로 동작하는 펌웨어. state: tank, bowl"""
    def answer(m):
        i, cmd = m["id"], m["cmd"]
        if cmd == "hello":
            return [{"id": i, "ok": True, "fw": "0.1"}]
        if cmd == "read":
            return [{"id": i, "ok": True, "tank_g": state["tank"], "bowl_g": state["bowl"],
                     "temp_c": 24.5, "hum_pct": 48.0, "bowl_home": True, "state": "idle"}]
        if cmd == "dispense":
            before = state["tank"]
            state["tank"] -= m["g"] - 2
            state["bowl"] += m["g"] - 2
            return [{"id": i, "ok": True},
                    {"event": "dispense_done", "id": i, "tank_before_g": before, "tank_after_g": state["tank"]}]
        if cmd == "retrieve":
            state["bowl"] = 0
            return [{"id": i, "ok": True}, {"event": "retrieve_done", "id": i}]
        return [{"id": i, "ok": True}]
    return answer


def test_read_and_dispense_and_retrieve(connect):
    state = {"tank": 1000, "bowl": 0}
    fw, hw = connect(good(state))
    assert hw.hello() == "0.1"
    assert (hw.tank_g(), hw.bowl_g(), hw.environment()) == (1000, 0, (24.5, 48.0))
    assert [m["cmd"] for m in fw.got].count("read") == 1     # 짧은 시간 안에는 한 번만 묻는다
    assert hw.dispense(100) == (1000, 902)
    assert fw.got[-1] == {"id": fw.got[-1]["id"], "cmd": "dispense", "g": 100}
    assert hw.bowl_g() == 98                                  # 배출 뒤에는 새로 묻는다
    hw.retrieve()
    assert hw.bowl_g() == 0


def test_resends_same_id_when_no_reply(connect):
    seen = set()

    def answer(m):
        if m["id"] not in seen:     # 처음 한 번은 못 받은 것처럼
            seen.add(m["id"])
            return []
        return [{"id": m["id"], "ok": True, "fw": "0.1"}]
    fw, hw = connect(answer)
    assert hw.hello() == "0.1"
    assert [m["id"] for m in fw.got] == [1, 1]


def test_no_reply_is_no_response(connect):
    fw, hw = connect(lambda m: [])
    with pytest.raises(HardwareError) as e:
        hw.tank_g()
    assert e.value.code == "NO_RESPONSE"
    assert len(fw.got) == 1 + config.STM32_RETRIES


def test_dispense_errors_become_no_output(connect):
    fw, hw = connect(lambda m: [{"id": m["id"], "ok": True},
                                {"event": "error", "id": m["id"], "code": "MOTOR_STUCK"}])
    with pytest.raises(HardwareError) as e:
        hw.dispense(100)
    assert e.value.code == "NO_OUTPUT" and "MOTOR_STUCK" in str(e.value)

    fw, hw = connect(lambda m: [{"id": m["id"], "ok": False, "code": "BUSY"}])
    with pytest.raises(HardwareError) as e:
        hw.dispense(100)
    assert e.value.code == "NO_OUTPUT" and "BUSY" in str(e.value)


def test_dispense_timeout_sends_stop(connect):
    fw, hw = connect(lambda m: [{"id": m["id"], "ok": True}])   # 끝났다는 알림이 안 온다
    with pytest.raises(HardwareError) as e:
        hw.dispense(100)
    assert e.value.code == "NO_OUTPUT"
    assert [m["cmd"] for m in fw.got] == ["dispense", "stop"]


def test_retrieve_errors_become_bowl_position(connect):
    fw, hw = connect(lambda m: [{"id": m["id"], "ok": True},
                                {"event": "error", "id": m["id"], "code": "BOWL_POSITION_ERROR"}])
    with pytest.raises(HardwareError) as e:
        hw.retrieve()
    assert e.value.code == "BOWL_POSITION_ERROR"

    fw, hw = connect(lambda m: [{"id": m["id"], "ok": True}, {"event": "boot", "fw": "0.1"}])
    with pytest.raises(HardwareError) as e:
        hw.retrieve()
    assert e.value.code == "BOWL_POSITION_ERROR" and "재시작" in str(e.value)


def test_skips_bad_lines_and_other_events(connect):
    def answer(m):
        os.write(fw_holder.master, b"garbage\n")
        return [{"event": "error", "code": "SENSOR_ERROR", "sensor": "dht"},
                {"id": m["id"], "ok": True, "fw": "0.1"}]
    fw_holder, hw = connect(answer)
    assert hw.hello() == "0.1"
    assert hw.error == "SENSOR_ERROR"


def test_feeder_program_meal_with_serial_stm32(connect):
    """앉음 → 배출 → 간 것 확인 → 회수가 진짜 STM32 연결로도 한 바퀴 돈다"""
    state = {"tank": 1000, "bowl": 0}
    fw, hw = connect(good(state))
    w = World(lambda t: SIT if t < 5 else NO_DOG)
    api = FakeApi(demo=True)
    log = []
    prog = FeederProgram(api, hw, w.frames(), lambda demo: Judge(), sleep=w.sleep, clock=w.clock, out=log.append)
    prog.background_once()
    prog.run(max_frames=400)
    assert ("dispense", 1000, 902, None) in api.calls
    meal = next(c for c in api.calls if c[0] == "meal")
    assert meal[2] == 98                    # 아무도 안 먹었으니 회수 직전 그릇 무게 그대로
    assert [m["cmd"] for m in fw.got].count("retrieve") == 1
    assert api.states()[-1] == "idle"


def test_program_survives_read_error(connect):
    """사료통 무게를 못 읽으면 급식 요청을 DEVICE_ERROR로 거절한다 (프로그램은 멈추지 않는다)"""
    fw, hw = connect(lambda m: [{"id": m["id"], "ok": False, "code": "SENSOR_ERROR"}])
    api = FakeApi()
    prog = FeederProgram(api, hw, iter(()), lambda demo: Judge(), out=lambda *_: None)
    prog.background_once()                  # 사료통 보고는 건너뛴다
    assert not any(c[0] == "storage" for c in api.calls)
    prog.feed_once()
    assert ("feed", "DEVICE_ERROR") in api.calls
