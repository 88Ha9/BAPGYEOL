"""가짜 급식기로 한 바퀴 (실제 HTTP). 서버 시계와 시뮬레이터 시계를 오늘 01:00에 맞춰 날짜가 넘어가지 않게 한다."""
import re
from datetime import timedelta

import pytest

import sim
from conftest import make_owner

ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+09:00$")


@pytest.fixture()
def setup(client, sql, clock, live_server):
    start = clock.t.replace(hour=1, minute=0, second=0)
    clock.set(start)
    owner = make_owner(client, sql)
    lines = []
    feeder = sim.FakeFeeder(live_server, owner.key, tank_g=1000, seed=1,
                            clock=sim.Clock(start.replace(tzinfo=sim.KST)), out=lines.append)
    return owner, feeder, lines


def test_normal(setup):
    owner, feeder, _ = setup
    owner.configure(300, 100, 180)
    r = sim.run_scenario(feeder, "normal")
    assert r["request"]["allowed"]
    fid = r["request"]["feeding_id"]
    item = owner.get(f"/feedings/{fid}").get_json()["data"]
    assert item["result"] == "done"
    assert item["eaten_g"] == item["dispensed_g"] - item["left_g"] == r["eaten_g"] > 0
    assert abs(item["dispensed_g"] - 100) <= 5
    assert owner.get("/notifications").get_json()["data"]["items"][0]["type"] == "MEAL_DONE"
    assert owner.get("/status").get_json()["data"]["state"] == "idle"
    assert owner.get("/storage").get_json()["data"]["remaining_g"] == 1000 - item["dispensed_g"]


def test_partial(setup):
    owner, feeder, _ = setup
    owner.configure()
    r = sim.run_scenario(feeder, "partial")
    item = owner.get(f"/feedings/{r['request']['feeding_id']}").get_json()["data"]
    assert 0 < item["eaten_g"] < item["dispensed_g"] and item["left_g"] == item["dispensed_g"] - item["eaten_g"]


def test_no_eat(setup):
    owner, feeder, _ = setup
    owner.configure()
    r = sim.run_scenario(feeder, "no_eat")
    item = owner.get(f"/feedings/{r['request']['feeding_id']}").get_json()["data"]
    assert item["result"] == "done" and item["eaten_g"] == 0 and item["left_g"] == item["dispensed_g"]
    assert item["eat_started_at"] is None and item["eat_ended_at"] is not None


def test_dog_stays(setup):
    """강아지가 47분 있다가 가면 20·25·…·50분에 확인하고 50분 뒤 회수한다. 서버는 기록을 닫지 않는다."""
    owner, feeder, lines = setup
    owner.configure()
    r = sim.run_scenario(feeder, "stay")
    item = owner.get(f"/feedings/{r['request']['feeding_id']}").get_json()["data"]
    assert item["result"] == "done" and item["eaten_g"] == r["eaten_g"] > 0
    assert any("7번째 확인" in l and "50분 뒤" in l for l in lines)


def test_dispense_fail(setup):
    owner, feeder, _ = setup
    owner.configure()
    r = sim.run_scenario(feeder, "dispense_fail")
    item = owner.get(f"/feedings/{r['request']['feeding_id']}").get_json()["data"]
    assert item["result"] == "failed"
    assert owner.get("/notifications").get_json()["data"]["items"][0]["type"] == "DISPENSE_FAILED"
    st = owner.get("/status").get_json()["data"]
    assert st["state"] == "error" and st["error_code"] == "DISPENSE_FAILED"


@pytest.mark.parametrize("scenario,reason", [
    ("reject_interval", "TOO_SOON"),
    ("reject_eating", "EATING"),
    ("reject_daily", "DAILY_LIMIT"),
    ("reject_no_food", "NO_FOOD"),
    ("reject_device_error", "DEVICE_ERROR"),
])
def test_rejections(setup, scenario, reason):
    owner, feeder, _ = setup
    owner.configure(300, 100, 60)
    r = sim.run_scenario(feeder, scenario)
    assert r["rejected"]["allowed"] is False and r["rejected"]["reason"] == reason
    item = owner.get(f"/feedings/{r['rejected']['feeding_id']}").get_json()["data"]
    assert item["result"] == "rejected" and item["reject_reason"] == reason


def test_not_configured(setup):
    owner, feeder, _ = setup
    r = sim.run_scenario(feeder, "normal")
    assert r["request"]["reason"] == "NOT_CONFIGURED"


def test_storage_loop(setup):
    owner, feeder, _ = setup
    feeder.temperature_c = 31.0
    assert sim.storage_loop(feeder, interval_sec=0, count=2) == 2
    d = owner.get("/storage").get_json()["data"]
    assert d["warning"] == "HIGH_TEMP" and d["remaining_g"] == 1000


def test_bad_key(live_server):
    feeder = sim.FakeFeeder(live_server, "wrong-key", out=lambda *_: None)
    with pytest.raises(sim.SimError, match="UNAUTHORIZED"):
        feeder.status("idle")


def test_completion_criteria(setup):
    """완료 기준: 새 DB에서 정상 식사 한 번 + 거절 한 번 → 조회 API 5개가 문서 형식·계산 규칙대로."""
    owner, feeder, _ = setup
    owner.configure(300, 100, 180)
    feeder.report_storage()
    meal = sim.run_scenario(feeder, "normal")
    feeder.clock.advance(minutes=5)
    rej = feeder.request_feed()
    assert rej["reason"] == "TOO_SOON"

    status = owner.get("/status").get_json()
    assert status["success"] is True
    assert set(status["data"]) == {"online", "last_seen_at", "state", "error_code"}
    assert status["data"]["online"] is True and status["data"]["state"] == "idle"
    assert ISO.match(status["data"]["last_seen_at"])

    items = owner.get("/feedings").get_json()["data"]["items"]
    assert [i["result"] for i in items] == ["rejected", "done"]
    done, rejected = items[1], items[0]
    assert rejected["reject_reason"] == "TOO_SOON" and rejected["target_g"] is None
    assert done["target_g"] == 100 and done["eaten_g"] == done["dispensed_g"] - done["left_g"]
    for key in ("requested_at", "eat_started_at", "eat_ended_at"):
        assert ISO.match(done[key])

    summary = owner.get("/feedings/summary").get_json()["data"]
    assert summary["meal_count"] == 1
    assert summary["total_dispensed_g"] == done["dispensed_g"]
    assert summary["total_eaten_g"] == done["eaten_g"] == meal["eaten_g"]
    assert summary["daily_max_g"] == 300
    assert summary["last_meal"] == {"eat_ended_at": done["eat_ended_at"], "eaten_g": done["eaten_g"]}

    storage = owner.get("/storage").get_json()["data"]
    assert set(storage) == {"temperature_c", "humidity_pct", "remaining_g", "measured_at", "warning"}
    assert storage["remaining_g"] == 1000 - done["dispensed_g"] and storage["warning"] is None

    notes = owner.get("/notifications").get_json()["data"]["items"]
    assert len(notes) == 1  # 거절은 알림을 만들지 않는다
    n = notes[0]
    assert n["type"] == "MEAL_DONE" and n["data"]["feeding_id"] == done["id"]
    assert n["message"] == f"초코가 오전 1:{done['eat_ended_at'][14:16]}에 {done['eaten_g']}g 잘 먹었어요."
