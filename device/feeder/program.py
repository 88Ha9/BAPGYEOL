"""급식기 본 프로그램: 카메라 판정 → 급식 요청 → 배출 → 갔는지 확인 → 회수 → 결과 보고 (03-api-spec 8장).

- 앞에서: 카메라 장면마다 판정하고, 앉기 3초가 되면 급식 한 번을 돈다.
- 뒤에서(스레드): 5초마다 설정 받기(시연 여부 포함), 10초마다 기기 상태, 1분마다 사료통 상태를 보낸다.
- STM32는 hardware.py의 함수로만 부른다 (가짜 FakeStm32, 진짜 stm32.Stm32Serial).
- 시연용 계정이면(설정의 demo) 사람을 보고, 갔는지 확인하는 시간이 짧다 (05-ai-spec 11장).
사진은 저장하거나 보내지 않는다.
"""
import threading
import time

from . import config
from .api import ApiError, now_iso
from .hardware import HardwareError
from .leave_check import CameraError, judge, leave_times, wait_until_gone

# 시험 도구와 같은 이름
NAMES = {"sit": "앉음", "not_sit": "앉지 않음", "no_dog": "없음"}


class EatWatch:
    """기다리는 동안 그릇 무게를 보고 식사 시작·끝 시각을 정한다 (F-05).
    무게가 지금까지의 가장 낮은 값보다 EAT_DROP_G 이상 줄면 먹은 것으로 본다. 튀어 오른 값은 무시한다."""

    def __init__(self, served_g):
        self.lowest = served_g
        self.started_at = None
        self.ended_at = None

    def sample(self, bowl_g):
        if bowl_g <= self.lowest - config.EAT_DROP_G:
            self.lowest = bowl_g
            stamp = now_iso()
            self.started_at = self.started_at or stamp
            self.ended_at = stamp


class FeederProgram:
    def __init__(self, api, hw, frames, make_detector, sleep=time.sleep, clock=time.monotonic, out=print):
        """frames: (시각, 장면)을 계속 주는 것. make_detector(demo): 판정기를 만든다 (demo면 사람)."""
        from vision.tracker import SitTracker  # 판정 규칙
        self._Tracker = SitTracker
        self.api, self.hw, self.frames = api, hw, iter(frames)
        self.make_detector = make_detector
        self.sleep, self.clock, self.out = sleep, clock, out
        self.lock = threading.Lock()       # STM32는 한 번에 하나만
        self.state, self.error_code = "idle", None
        self.demo = False
        self.detectors = {}
        self.tracker = self.new_tracker()
        self.next_due = {"settings": 0.0, "status": 0.0, "storage": 0.0}
        self.stopped = threading.Event()

    # ---- 기록 ----
    def log(self, msg):
        self.out(f"[{time.strftime('%H:%M:%S')}] {msg}")

    def _try(self, what, fn, *args, **kw):
        """서버 호출. 실패해도 프로그램은 멈추지 않고 로그만 남긴다."""
        try:
            return fn(*args, **kw)
        except ApiError as e:
            self.log(f"{what} 실패: {e}")
        except Exception as e:  # noqa: BLE001  연결 끊김 등
            self.log(f"{what} 실패: 서버에 연결할 수 없습니다 ({type(e).__name__})")
        return None

    def set_state(self, state, error_code=None):
        self.state, self.error_code = state, error_code
        self._try("기기 상태 보고", self.api.status, state, error_code)
        self.next_due["status"] = self.clock() + config.STATUS_EVERY_SEC

    # ---- 뒤에서 도는 일 ----
    def background_once(self):
        t = self.clock()
        if t >= self.next_due["settings"]:
            self.next_due["settings"] = t + config.SETTINGS_EVERY_SEC
            s = self._try("설정 받기", self.api.settings)
            demo = bool(s and s.get("demo"))
            if demo != self.demo:
                self.demo = demo
                self.tracker = self.new_tracker()
                self.log("시연 모드: 사람이 앉았는지 봅니다" if demo else "일반 모드: 강아지가 앉았는지 봅니다")
        if t >= self.next_due["status"]:
            self.next_due["status"] = t + config.STATUS_EVERY_SEC
            self._try("기기 상태 보고", self.api.status, self.state, self.error_code)
        if t >= self.next_due["storage"]:
            self.next_due["storage"] = t + config.STORAGE_EVERY_SEC
            try:
                with self.lock:
                    (temp, hum), tank = self.hw.environment(), self.hw.tank_g()
            except HardwareError as e:
                self.log(f"사료통 값을 읽지 못했습니다: {e}")
            else:
                self._try("사료통 상태 보고", self.api.storage, temp, hum, tank)

    def start_background(self):
        def loop():
            while not self.stopped.is_set():
                self.background_once()
                self.stopped.wait(1.0)
        threading.Thread(target=loop, daemon=True).start()

    # ---- 카메라 ----
    def min_conf(self):
        return config.PERSON_MIN_CONFIDENCE if self.demo else config.MIN_CONFIDENCE

    def new_tracker(self):
        return self._Tracker(min_conf=self.min_conf())

    def detector(self):
        if self.demo not in self.detectors:
            self.detectors[self.demo] = self.make_detector(self.demo)
        return self.detectors[self.demo]

    def is_gone(self):
        """지금 몇 장을 새로 보고 간 것 같은지. 카메라가 고장 나면 CameraError"""
        tracker = self.new_tracker()
        for _ in range(config.STALE_FRAMES):      # 기다리는 동안 쌓인 옛 장면은 버린다
            next(self.frames)
        for _ in range(max(config.FRAMES_PER_SEC, config.SLOW_GONE_STREAK)):
            t, frame = next(self.frames)
            tracker.update(t, *self.detector().judge(frame))
        gone = tracker.gone()
        self.log("갔는지 확인: " + ("갔음" if gone else "아직 있음"))
        return gone

    # ---- 급식 한 번 ----
    def watch_sleep(self, watch):
        """기다리는 동안 1초마다 그릇 무게를 본다"""
        def sleep(seconds):
            end = self.clock() + seconds
            while (left := end - self.clock()) > 0:
                self.sleep(min(1.0, left))
                try:
                    with self.lock:
                        watch.sample(self.hw.bowl_g())
                except HardwareError as e:   # 한 번 못 읽으면 건너뛴다
                    self.log(f"그릇 무게를 읽지 못했습니다: {e}")
        return sleep

    def feed_once(self):
        try:
            with self.lock:
                tank = self.hw.tank_g()
        except HardwareError as e:
            self.log(f"사료통 무게를 읽지 못했습니다: {e}")
            tank = None
        if self.error_code or tank is None:
            reason = "DEVICE_ERROR"
        else:
            reason = "NO_FOOD" if tank < config.NO_FOOD_G else None
        req = self._try("급식 요청", self.api.feed_request, reason)
        if req is None:
            return None
        if not req["allowed"]:
            self.log(f"급식 거절 #{req['feeding_id']}: {req['reason']}")
            return req
        fid, amount = req["feeding_id"], req["amount_g"]
        self.log(f"급식 허용 #{fid}: {amount}g 배출")

        self.set_state("dispensing")
        try:
            with self.lock:
                before, after = self.hw.dispense(amount)
        except HardwareError as e:
            try:
                with self.lock:
                    tank = self.hw.tank_g()
            except HardwareError:
                tank = 0
            self._try("배출 결과 보고", self.api.dispense_result, fid, tank, tank, fail_reason=e.code)
            self.set_state("error", "DISPENSE_FAILED")
            self.log(f"배출 실패: {e}. 해결될 때까지 급식을 멈춥니다")
            return req
        served = before - after
        self._try("배출 결과 보고", self.api.dispense_result, fid, before, after)
        self.log(f"배출: 사료통 {before}g → {after}g, 나간 양 {served}g")

        self.set_state("eating")
        watch = EatWatch(served)
        first, recheck, _ = leave_times(self.demo)
        self.log(f"{first}초 뒤 처음 확인하고, 아직 있으면 {recheck}초마다 다시 봅니다")
        try:
            wait_until_gone(self.is_gone, self.watch_sleep(watch), demo=self.demo)
        except CameraError as e:
            self.set_state("error", "CAMERA_ERROR")
            self.log(f"카메라 오류로 회수하지 않습니다: {e}")
            raise

        with self.lock:
            left = self.hw.bowl_g()                # 회수 직전 그릇 무게 = 회수한 양
        self.set_state("retrieving")
        error = None
        try:
            with self.lock:
                self.hw.retrieve()
        except HardwareError as e:
            error = e.code
        ended = watch.ended_at or now_iso()        # 안 먹었으면 회수 시각
        r = self._try("식사 결과 보고", self.api.meal_result, fid, watch.started_at, ended, left,
                      eaten_g=max(0, served - left))
        self.log(f"회수: 남은 {left}g, 먹은 양 {max(0, served - left)}g"
                 + (f" (알림 #{r['notification_id']})" if r else ""))
        if error:
            self.set_state("error", error)
            self.log(f"회수 뒤 오류: {error}. 급식을 막습니다")
        else:
            self.set_state("idle")              # 결과 보고 다음에 idle (03-api-spec 7-4)
        return req

    # ---- 앞에서 도는 일 ----
    def run(self, max_frames=None):
        self.set_state("idle")
        n = 0
        last = None
        try:
            for t, frame in self.frames:
                label, conf = self.detector().judge(frame)
                seen = judge(label, conf, self.min_conf())   # 확신도가 낮으면 "앉지 않음"
                if seen != last:
                    low = f", 확신도 {self.min_conf()} 미만" if seen != label else ""
                    self.log(f"{NAMES[seen]} ({conf:.2f}{low})")
                    last = seen
                if self.tracker.update(t, label, conf):
                    self.log(f"앉기 {config.SIT_HOLD_SEC}초 → 급식 요청")
                    self.feed_once()
                    self.tracker = self.new_tracker()
                    last = None
                n += 1
                if max_frames and n >= max_frames:
                    break
        except CameraError as e:
            if self.error_code != "CAMERA_ERROR":
                self.set_state("error", "CAMERA_ERROR")
            raise CameraError(str(e)) from e
        finally:
            self.stopped.set()
