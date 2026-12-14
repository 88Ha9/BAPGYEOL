"""카메라 → 통역 연결 (device/feeder/camera_bridge.py). 가짜 시계·가짜 카메라·가짜 통역으로 확인한다."""
import json
import os
import socket
import tempfile
import threading

import pytest

from feeder import config
from feeder.camera_bridge import Bridge, CameraProgram
from feeder.leave_check import NO_DOG, NOT_SIT, SIT, CameraError


class FakeBridge:
    def __init__(self, state="idle", allowed=True, demo=True, reason="TOO_SOON"):
        self.state, self.allowed, self.demo, self.reason = state, allowed, demo, reason
        self.down = 0           # 이만큼은 답하지 않는다
        self.got = []

    def send(self, command):
        if self.down:
            self.down -= 1
            return {"ok": False, "code": "NO_BRIDGE"}
        if command == "status":
            state = self.state
            if state == "dispensing":
                self.state = "eating"
            return {"ok": True, "state": state, "demo": self.demo}
        self.got.append(command)
        if command == "sit":
            if self.allowed:
                self.state = "dispensing"
                return {"ok": True, "allowed": True, "feeding_id": 7, "amount_g": 100}
            return {"ok": True, "allowed": False, "feeding_id": 7, "reason": self.reason}
        if command == "gone":
            self.state = "idle"
        return {"ok": True}


class Judge:
    def judge(self, frame):
        return frame, 0.95


def run(bridge, scene, seconds=120):
    """scene(t): 시각마다 카메라 앞 모습. seconds가 지나면 카메라가 끊긴다."""
    now = [0.0]

    def frames():
        while now[0] < seconds:
            now[0] += 1 / config.FRAMES_PER_SEC
            yield now[0], scene(now[0])
        raise CameraError("끝")

    def sleep(sec):
        now[0] += sec
    with pytest.raises(CameraError):
        CameraProgram(bridge, frames(), lambda demo: Judge(), sleep=sleep, out=lambda *_: None).run()
    return bridge.got


def test_one_meal():
    assert run(FakeBridge(), lambda t: SIT if t < 40 else NO_DOG) == ["camera_ok", "sit", "gone", "camera_error"]


def test_waits_while_still_there():
    assert "gone" not in run(FakeBridge(), lambda t: SIT if t < 5 else NOT_SIT)


def test_demo_manual_does_not_dispense_and_does_not_crash():
    """시연 모드: 통역이 sit을 DEMO_MANUAL로 거절한다. 카메라는 알려 주기만 하고, 앉아 있는 동안 다시 요청하지 않는다."""
    bridge = FakeBridge(allowed=False, reason="DEMO_MANUAL")
    logs = []
    now = [0.0]

    def frames():
        while now[0] < 60:
            now[0] += 1 / config.FRAMES_PER_SEC
            yield now[0], SIT
        raise CameraError("끝")

    with pytest.raises(CameraError):
        CameraProgram(bridge, frames(), lambda demo: Judge(), sleep=lambda s: None, out=logs.append).run()
    assert bridge.got.count("sit") == 1 and "gone" not in bridge.got
    assert any("/admin" in line for line in logs)


def test_rejected_asks_again_only_after_standing_up():
    assert run(FakeBridge(allowed=False), lambda t: SIT).count("sit") == 1
    assert run(FakeBridge(allowed=False), lambda t: NOT_SIT if 50 < t < 60 else SIT).count("sit") == 2


def test_restarted_during_meal():
    assert run(FakeBridge(state="eating"), lambda t: NO_DOG) == ["camera_ok", "gone", "camera_error"]


def test_bridge_down_for_a_while():
    bridge = FakeBridge()
    bridge.down = 5
    assert run(bridge, lambda t: SIT if t < 40 else NO_DOG)[:2] == ["sit", "gone"]


def test_socket():
    path = os.path.join(tempfile.mkdtemp(dir="/tmp"), "s")     # 소켓 주소는 짧아야 한다
    assert Bridge(path).send("status") == {"ok": False, "code": "NO_BRIDGE"}
    with socket.socket(socket.AF_UNIX) as srv:
        srv.bind(path)
        srv.listen()
        got = []

        def serve():
            c, _ = srv.accept()
            with c:
                got.append(c.recv(100))
                c.sendall(json.dumps({"ok": True}).encode() + b"\n")
        th = threading.Thread(target=serve)
        th.start()
        assert Bridge(path).send("sit") == {"ok": True}
        th.join(2)
    assert got == [b"sit\n"]
