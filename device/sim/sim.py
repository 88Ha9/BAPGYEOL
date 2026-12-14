"""밥결 가짜 급식기 (STM32·카메라 없이 서버와 한 바퀴 돌려 보기).

  python device/sim/sim.py run normal          정상 식사 한 번
  python device/sim/sim.py run reject_interval  정상 식사 뒤 바로 다시 요청 → TOO_SOON
  python device/sim/sim.py storage              사료통 온도·습도·무게를 1분마다 보고 (Ctrl+C로 끝)

시나리오: normal, partial, no_eat, stay, dispense_fail,
          reject_daily, reject_interval, reject_eating, reject_no_food, reject_device_error

시각: 실제로 20분을 기다리지 않도록 '가짜 시계'를 쓴다. 지금 시각에서 시작해서
식사 시간(예: 12분)만큼 앞으로 간다. 서버로 보내는 requested_at·식사 시각이 이 시계의 값이다.
기기 키는 --key-file(기본 device/sim/BG-0001.key) 또는 BAPGYEOL_DEVICE_KEY 환경변수로 준다.
키는 화면과 로그에 찍지 않는다.
"""
import argparse
import os
import random
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

KST = ZoneInfo("Asia/Seoul")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from feeder import config as feeder_config  # noqa: E402
from feeder.leave_check import wait_until_gone  # noqa: E402

SCENARIOS = (
    "normal", "partial", "no_eat", "stay", "dispense_fail",
    "reject_daily", "reject_interval", "reject_eating", "reject_no_food", "reject_device_error",
)




class SimError(Exception):
    pass


class Clock:
    """가짜 시계. 시작은 지금(한국 시간), advance로 앞으로 간다."""

    def __init__(self, start=None):
        self.t = (start or datetime.now(KST)).replace(microsecond=0)

    def now(self):
        return self.t

    def iso(self):
        return self.t.isoformat()

    def advance(self, **kw):
        self.t += timedelta(**kw)


class FakeFeeder:
    def __init__(self, base_url, device_key, tank_g=1000, seed=None, clock=None,
                 step_delay=0.0, out=print, session=None):
        self.base = base_url.rstrip("/") + "/api/v1/device"
        self.http = session or requests.Session()
        self.http.headers.update({"X-Device-Key": device_key})
        self.tank_g = tank_g
        self.rng = random.Random(seed)
        self.clock = clock or Clock()
        self.step_delay = step_delay
        self.out = out
        self.temperature_c = 24.5
        self.humidity_pct = 48.0

    # ---- 서버 호출 ----
    def _call(self, method, path, body=None):
        r = self.http.request(method, self.base + path, json=body, timeout=10)
        try:
            payload = r.json()
        except ValueError:
            raise SimError(f"{method} {path}: JSON이 아닌 응답 ({r.status_code})")
        if not payload.get("success"):
            err = payload.get("error", {})
            raise SimError(f"{method} {path}: {r.status_code} {err.get('code')} {err.get('message')}")
        return payload["data"]

    def _pause(self):
        if self.step_delay:
            time.sleep(self.step_delay)

    def status(self, state, error_code=None):
        self._call("POST", "/status", {"state": state, "error_code": error_code})
        self.out(f"  상태 보고: {state}" + (f" ({error_code})" if error_code else ""))
        self._pause()

    def settings(self):
        return self._call("GET", "/settings")

    def report_storage(self):
        body = {
            "temperature_c": round(self.temperature_c, 1),
            "humidity_pct": round(self.humidity_pct, 1),
            "tank_weight_g": self.tank_g,
            "measured_at": self.clock.iso(),
        }
        self._call("POST", "/storage", body)
        self.out(f"  사료통 보고: {body['temperature_c']}°C, {body['humidity_pct']}%, {self.tank_g}g")

    def request_feed(self, trigger="sit", local_reject_reason=None):
        body = {
            "trigger": trigger,
            "requested_at": self.clock.iso(),
            "local_id": uuid.uuid4().hex,
        }
        if local_reject_reason:
            body["local_reject_reason"] = local_reject_reason
        data = self._call("POST", "/feed-requests", body)
        if data["allowed"]:
            self.out(f"[{self.clock.now():%H:%M}] 급식 요청 #{data['feeding_id']}: 허용, {data['amount_g']}g")
        else:
            self.out(f"[{self.clock.now():%H:%M}] 급식 요청 #{data['feeding_id']}: 거절 ({data['reason']})")
        return data

    def dispense(self, feeding_id, amount_g, fail=False):
        self.status("dispensing")
        before = self.tank_g
        if fail:
            after = before  # 사료가 나오지 않음 (막힘·사료 부족)
            body = {"result": "failed", "tank_before_g": before, "tank_after_g": after,
                    "dispensed_g": 0, "fail_reason": "NO_OUTPUT"}
        else:
            out_g = min(before, amount_g + self.rng.randint(-2, 3))  # 로드셀로 목표량에서 멈춤 (오차 ±5g 안)
            after = before - out_g
            body = {"result": "ok", "tank_before_g": before, "tank_after_g": after, "dispensed_g": out_g}
        self.clock.advance(seconds=20)
        data = self._call("PATCH", f"/feedings/{feeding_id}/dispense", body)
        self.tank_g = after
        if fail:
            self.out(f"  배출 실패 보고 (NO_OUTPUT), 사료통 {before}g 그대로")
            self.status("error", "DISPENSE_FAILED")
        else:
            self.out(f"  배출: 사료통 {before}g → {after}g, 나간 양 {body['dispensed_g']}g")
        return data, body.get("dispensed_g", 0)

    def eat_and_retrieve(self, feeding_id, dispensed_g, eat_ratio, eat_minutes=12, stay_minutes=15):
        """식사 → 회수 → 결과 보고. eat_ratio=0이면 안 먹고 회수.
        강아지는 배출 뒤 stay_minutes분 동안 그릇 앞에 있다가 간다.
        급식기는 feeder.leave_check 규칙대로 확인하고 회수한다."""
        dispensed_at = self.clock.now()
        leaves_at = dispensed_at + timedelta(minutes=stay_minutes)
        self.status("eating")
        if eat_ratio > 0:
            self.clock.advance(seconds=30)
            started = self.clock.iso()
            self.clock.advance(minutes=eat_minutes)
            ended = self.clock.iso()
            eaten_g = round(dispensed_g * eat_ratio)
            self.out(f"  식사: {started[11:16]} ~ {ended[11:16]}")
        else:
            started = ended = None
            eaten_g = 0
            self.out("  먹지 않음")
        self.clock.t = dispensed_at
        checks = wait_until_gone(lambda: self.clock.now() >= leaves_at,
                                 lambda sec: self.clock.advance(seconds=sec))
        waited = int((self.clock.now() - dispensed_at).total_seconds() // 60)
        self.out(f"  {checks}번째 확인에서 강아지가 간 것을 확인 (배출 {waited}분 뒤)")
        ended = ended or self.clock.iso()  # 안 먹었으면 회수 시각
        left_g = dispensed_g - eaten_g  # 회수 직전 그릇 무게
        self.status("retrieving")
        self.clock.advance(minutes=1)
        self.out(f"  회수: 그릇에 남은 {left_g}g을 회수통으로")
        body = {"eat_started_at": started, "eat_ended_at": ended, "eaten_g": eaten_g, "left_g": left_g}
        data = self._call("PATCH", f"/feedings/{feeding_id}/meal", body)
        self.out(f"  식사 결과 보고: 먹은 양 {eaten_g}g (알림 #{data['notification_id']})")
        self.status("idle")
        return data, eaten_g, left_g

    def full_cycle(self, eat_ratio=0.96, fail=False, stay_minutes=15):
        self.status("idle")
        req = self.request_feed()
        result = {"request": req}
        if not req["allowed"]:
            return result
        _, dispensed = self.dispense(req["feeding_id"], req["amount_g"], fail=fail)
        result["dispensed_g"] = dispensed
        if fail:
            return result
        self.report_storage()
        meal, eaten, left = self.eat_and_retrieve(req["feeding_id"], dispensed, eat_ratio,
                                                 stay_minutes=stay_minutes)
        result.update(meal=meal, eaten_g=eaten, left_g=left)
        return result


def run_scenario(feeder, name):
    """시나리오를 돌리고 결과를 dict로 돌려준다 (테스트에서 확인한다)."""
    out = feeder.out
    out(f"== 시나리오: {name}")
    if name == "normal":
        return feeder.full_cycle(eat_ratio=0.96)
    if name == "partial":
        return feeder.full_cycle(eat_ratio=0.6)
    if name == "no_eat":
        return feeder.full_cycle(eat_ratio=0)
    if name == "stay":  # 강아지가 47분 동안 그릇 앞에 있다가 간다 → 50분 뒤 확인에서 회수
        return feeder.full_cycle(eat_ratio=0.96, stay_minutes=47)
    if name == "dispense_fail":
        return feeder.full_cycle(fail=True)

    if name == "reject_interval":
        first = feeder.full_cycle()
        if not first["request"]["allowed"]:
            return {"first": first, "rejected": first["request"]}
        feeder.clock.advance(minutes=1)
        return {"first": first, "rejected": feeder.request_feed()}

    if name == "reject_eating":
        feeder.status("idle")
        req = feeder.request_feed()
        if not req["allowed"]:
            return {"first": req, "rejected": req}
        _, dispensed = feeder.dispense(req["feeding_id"], req["amount_g"])
        feeder.status("eating")
        feeder.clock.advance(minutes=2)
        out("  강아지가 먹는 중에 다시 앉음")
        rejected = feeder.request_feed()
        feeder.eat_and_retrieve(req["feeding_id"], dispensed, 0.96)
        return {"first": req, "rejected": rejected}

    if name == "reject_daily":
        # 최소 간격만큼 시계를 넘기며 급식해서 하루 총량에 닿게 한다
        s = feeder.settings()
        if s is None:
            raise SimError("급식 설정이 없습니다. 웹(PUT /settings)에서 먼저 설정하세요.")
        start_day = feeder.clock.now().date()
        meals = []
        for _ in range(s["daily_max_g"] // max(s["per_meal_g"], 1) + 2):
            r = feeder.full_cycle()
            if not r["request"]["allowed"]:
                return {"meals": meals, "rejected": r["request"]}
            meals.append(r)
            feeder.clock.advance(minutes=s["min_interval_min"])
            if feeder.clock.now().date() != start_day:
                raise SimError("하루 안에 총량에 닿지 않았습니다 (날짜가 바뀜). "
                               "min_interval_min을 줄이거나 더 이른 시각에 실행하세요.")
        raise SimError("하루 총량 거절이 나오지 않았습니다.")

    if name == "reject_no_food":
        feeder.status("idle")
        feeder.tank_g = 0
        feeder.report_storage()
        return {"rejected": feeder.request_feed(local_reject_reason="NO_FOOD")}

    if name == "reject_device_error":
        feeder.status("error", "BOWL_POSITION_ERROR")
        return {"rejected": feeder.request_feed(local_reject_reason="DEVICE_ERROR")}

    raise SimError(f"없는 시나리오: {name}")


def storage_loop(feeder, interval_sec=60, count=0):
    """사료통 상태를 interval_sec마다 보낸다. count=0이면 계속."""
    n = 0
    while True:
        feeder.clock = Clock()  # 사료통 측정은 실제 시각으로
        feeder.temperature_c += feeder.rng.uniform(-0.3, 0.3)
        feeder.humidity_pct = min(100, max(0, feeder.humidity_pct + feeder.rng.uniform(-1, 1)))
        feeder.report_storage()
        n += 1
        if count and n >= count:
            return n
        time.sleep(interval_sec)


def _load_key(path):
    env = os.environ.get("BAPGYEOL_DEVICE_KEY")
    if env:
        return env.strip()
    p = Path(path)
    if not p.exists():
        sys.exit(f"기기 키 파일이 없습니다: {p} (서버 저장소 BAPGYEOL-server의 manage.py add-device로 만든다)")
    return p.read_text(encoding="utf-8").strip()


def main(argv=None):
    p = argparse.ArgumentParser(description="밥결 가짜 급식기")
    p.add_argument("--server", default=os.environ.get("BAPGYEOL_SERVER", "http://localhost:8080"))
    p.add_argument("--key-file", default=str(HERE / "BG-0001.key"))
    p.add_argument("--tank-g", type=int, default=1000, help="사료통 안 사료 무게 (g)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--step-delay", type=float, default=0.0,
                   help="단계마다 실제로 쉬는 초 (웹에서 상태 변화를 보고 싶을 때)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("scenario", choices=SCENARIOS)
    s = sub.add_parser("storage")
    s.add_argument("--interval", type=float, default=60)
    s.add_argument("--count", type=int, default=0, help="보낼 횟수 (0이면 계속)")
    s.add_argument("--temp", type=float, default=24.5)
    s.add_argument("--humidity", type=float, default=48.0)
    args = p.parse_args(argv)

    feeder = FakeFeeder(args.server, _load_key(args.key_file), tank_g=args.tank_g,
                        seed=args.seed, step_delay=args.step_delay)
    try:
        if args.cmd == "run":
            run_scenario(feeder, args.scenario)
        else:
            feeder.temperature_c, feeder.humidity_pct = args.temp, args.humidity
            storage_loop(feeder, args.interval, args.count)
    except SimError as e:
        sys.exit(f"오류: {e}")
    except requests.ConnectionError:
        sys.exit(f"서버에 연결할 수 없습니다: {args.server}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
