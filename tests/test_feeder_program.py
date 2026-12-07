"""급식기 본 프로그램 (device/feeder/program.py). 가짜 시계·가짜 카메라·가짜 STM32로 확인한다."""
from types import SimpleNamespace

import manage
from conftest import make_owner
from feeder import config
from feeder.api import DeviceApi
from feeder.hardware import FakeStm32, HardwareError
from feeder.leave_check import NO_DOG, NOT_SIT, SIT
from feeder.program import EatWatch, FeederProgram


class World:
    """가짜 시계와, 시각마다 카메라 앞 모습을 정한 가짜 카메라"""

    def __init__(self, scene):
        self.t = 0.0
        self.scene = scene        # scene(t) → SIT / NOT_SIT / NO_DOG

    def clock(self):
        return self.t

    def sleep(self, sec):
        self.t += sec

    def frames(self):
        while True:
            self.t += 1 / config.FRAMES_PER_SEC
            yield self.t, self.scene(self.t)


class Judge:
    def __init__(self, conf=0.95):
        self.conf = conf

    def judge(self, frame):
        return frame, self.conf


class FakeApi:
    def __init__(self, demo=False, allowed=True, per_meal=100):
        self.calls = []
        self.demo, self.allowed, self.per_meal = demo, allowed, per_meal

    def settings(self):
        self.calls.append(("settings",))
        return {"daily_max_g": 300, "per_meal_g": self.per_meal, "min_interval_min": 1, "demo": self.demo}

    def feed_request(self, local_reject_reason=None):
        self.calls.append(("feed", local_reject_reason))
        ok = self.allowed and not local_reject_reason
        return {"allowed": ok, "feeding_id": 7, "amount_g": self.per_meal if ok else None,
                "reason": None if ok else (local_reject_reason or "TOO_SOON")}

    def dispense_result(self, fid, before, after, fail_reason=None):
        self.calls.append(("dispense", before, after, fail_reason))

    def meal_result(self, fid, started, ended, left_g, eaten_g=None):
        self.calls.append(("meal", started is not None, left_g, eaten_g))
        return {"feeding_id": fid, "notification_id": 1}

    def status(self, state, error_code=None):
        self.calls.append(("status", state, error_code))

    def storage(self, temp, hum, tank):
        self.calls.append(("storage", tank))

    def states(self):
        return [c[1] for c in self.calls if c[0] == "status"]


def program(scene, api, conf=0.95, **hw_kw):
    w = World(scene)
    hw = FakeStm32(seed=1, clock=w.clock, **hw_kw)
    log = []
    prog = FeederProgram(api, hw, w.frames(), lambda demo: Judge(conf), sleep=w.sleep, clock=w.clock, out=log.append)
    prog.background_once()
    return prog, w, hw, log


def sits_then_leaves_at(leave_t):
    return lambda t: SIT if t < leave_t else NO_DOG


def test_demo_cycle_feeds_and_retrieves_in_seconds():
    api = FakeApi(demo=True)
    prog, w, hw, log = program(sits_then_leaves_at(40), api)
    assert prog.demo
    req = None
    for t, frame in prog.frames:          # run()과 같은 일을 앉기 성립까지만
        if prog.tracker.update(t, *prog.detector().judge(frame)):
            req = prog.feed_once()
            break
    assert req["allowed"]
    meal = [c for c in api.calls if c[0] == "meal"][0]
    dispensed = [c for c in api.calls if c[0] == "dispense"][0]
    served = dispensed[1] - dispensed[2]
    assert meal[1] is True and meal[2] < served and meal[3] == served - meal[2]   # 먹고 남은 양
    assert w.t < 70                                                                # 20분이 아니라 1분 안
    states = api.states()
    assert states.index("dispensing") < states.index("eating") < states.index("retrieving")
    assert states[-1] == "idle" and api.calls.index(("meal", *meal[1:])) < len(api.calls) - 1
    assert hw.bowl_g() == 0


def test_demo_feeds_with_person_confidence_around_0_8():
    """웹캠 사람 확신도가 0.78~0.85로 0.8 언저리여도 시연 모드는 급식한다"""
    api = FakeApi(demo=True)
    prog, w, hw, log = program(sits_then_leaves_at(30), api, conf=0.78)
    prog.run(max_frames=40)
    assert any(c[0] == "meal" for c in api.calls)


def test_normal_mode_needs_dog_confidence_0_8():
    api = FakeApi(demo=False)
    prog, w, hw, log = program(lambda t: SIT, api, conf=0.78)
    prog.run(max_frames=40)
    assert not any(c[0] == "feed" for c in api.calls)
    assert any("확신도 0.8 미만" in line for line in log)


def test_normal_mode_waits_20_minutes():
    api = FakeApi(demo=False)
    prog, w, hw, log = program(sits_then_leaves_at(10), api)
    for t, frame in prog.frames:
        if prog.tracker.update(t, *prog.detector().judge(frame)):
            prog.feed_once()
            break
    assert 20 * 60 <= w.t < 21 * 60


def test_dispense_fail_reports_and_blocks():
    api = FakeApi()
    prog, w, hw, log = program(lambda t: SIT, api, fail_dispense=True)
    prog.feed_once()
    assert ("dispense", 1000, 1000, "NO_OUTPUT") in api.calls
    assert prog.error_code == "DISPENSE_FAILED" and not any(c[0] == "meal" for c in api.calls)
    prog.feed_once()                                  # 다음 요청은 기기가 직접 거절한다
    assert api.calls[-1] == ("feed", "DEVICE_ERROR")


def test_empty_tank_is_no_food():
    api = FakeApi()
    prog, w, hw, log = program(lambda t: SIT, api, tank_g=5)
    prog.feed_once()
    assert ("feed", "NO_FOOD") in api.calls and not any(c[0] == "dispense" for c in api.calls)


def test_rejected_request_does_nothing():
    api = FakeApi(allowed=False)
    prog, w, hw, log = program(lambda t: SIT, api)
    prog.feed_once()
    assert not any(c[0] == "dispense" for c in api.calls)
    assert "TOO_SOON" in log[-1]


def test_bowl_stuck_reports_meal_then_error():
    api = FakeApi(demo=True)
    prog, w, hw, log = program(sits_then_leaves_at(5), api, bowl_stuck=True)
    prog.feed_once()
    assert any(c[0] == "meal" for c in api.calls)
    assert api.calls[-1] == ("status", "error", "BOWL_POSITION_ERROR")


def test_no_eat_has_no_start_time():
    api = FakeApi(demo=True)
    prog, w, hw, log = program(sits_then_leaves_at(5), api, eat_ratio=0)
    prog.feed_once()
    meal = [c for c in api.calls if c[0] == "meal"][0]
    assert meal[1] is False and meal[3] == 0


def test_eat_watch_ignores_jumps():
    w = EatWatch(100)
    for g in (100, 99, 103, 95, 97, 90, 90):     # 흔들림(1g)·튀는 값(103, 97)은 무시
        w.sample(g)
    assert w.lowest == 90 and w.started_at is not None


def test_background_switches_mode_and_reports():
    api = FakeApi(demo=False)
    prog, w, hw, log = program(lambda t: NOT_SIT, api)
    assert not prog.demo and ("storage", 1000) in api.calls
    api.demo = True
    w.t += config.SETTINGS_EVERY_SEC
    prog.background_once()
    assert prog.demo and "시연 모드" in log[-1]


def test_hardware_error_has_code():
    assert HardwareError("NO_OUTPUT").code == "NO_OUTPUT"


# ---- 실제 서버(테스트 DB)와 한 바퀴 ----

class FlaskHttp:
    """requests.request 대신 Flask 테스트 클라이언트로 보낸다"""

    def __init__(self, client):
        self.client = client

    def request(self, method, url, json=None, headers=None, timeout=None):
        r = self.client.open(url.split("8080", 1)[1], method=method, json=json, headers=headers)
        return SimpleNamespace(status_code=r.status_code, json=r.get_json)


def test_demo_account_full_cycle_with_server(app, client, sql):
    owner = make_owner(client, sql, email="demo@example.com")
    owner.configure(daily=300, per_meal=50, interval=1)
    manage.set_demo(app.config["DB_NAME"], "demo@example.com", True)
    api = DeviceApi("http://localhost:8080", owner.key, http=FlaskHttp(client))
    prog, w, hw, log = program(sits_then_leaves_at(30), api)
    assert prog.demo                                   # 서버 설정에서 시연 여부를 받았다
    for t, frame in prog.frames:
        if prog.tracker.update(t, *prog.detector().judge(frame)):
            prog.feed_once()
            break
    rec = owner.get("/feedings").get_json()["data"]["items"][0]
    assert rec["result"] == "done" and rec["eaten_g"] > 0
    assert owner.get("/status").get_json()["data"]["state"] == "idle"
    note = owner.get("/notifications").get_json()["data"]["items"][0]
    assert note["type"] == "MEAL_DONE"
