"""카메라 판정을 C++ 통역 프로그램(device/bridge)에 알린다. 급식 요청·배출·결과 보고는 모두 통역이 한다.

  python -m feeder.camera_bridge --camera pi        Pi 카메라 (Pi OS)
  python -m feeder.camera_bridge --camera rpicam    Pi 카메라 (Ubuntu)
  python -m feeder.camera_bridge                    맥·USB 웹캠

device 폴더에서 AI 환경(.venv-ai)으로 실행한다. 통역 프로그램을 먼저 켠다. Ctrl+C로 끝낸다.
보내는 말: sit(앉음), gone(자리를 떠남), camera_error, camera_ok. 시연 모드인지는 통역의 status로 안다.
시연 모드에서는 통역이 sit에 DEMO_MANUAL로 거절한다(배출·회수는 서버 /admin에서 누른 것만 한다).
사진은 저장하거나 보내지 않는다.
"""
import argparse
import json
import os
import socket
import sys
import time

from feeder import config
from feeder.leave_check import CameraError, wait_until_gone

SOCKET = os.environ.get("XDG_RUNTIME_DIR", "/tmp") + "/bapgyeol-bridge.sock"
REPLY_SEC = 20      # sit은 서버가 느리면 15초까지 걸린다
CHECK_SEC = 1       # 배출이 끝났는지 묻는 간격


def make_detector(demo):
    if demo:
        from vision.person import PersonPoseDetector
        return PersonPoseDetector()
    from vision.detector import DogPoseDetector
    return DogPoseDetector()


class Bridge:
    """유닉스 소켓에 한 줄을 쓰고 JSON 한 줄을 받는다."""

    def __init__(self, path=SOCKET):
        self.path = path

    def send(self, command):
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(REPLY_SEC)
                s.connect(self.path)
                s.sendall(command.encode() + b"\n")
                return json.loads(s.makefile().readline())
        except (OSError, ValueError):
            return {"ok": False, "code": "NO_BRIDGE"}


class CameraProgram:
    def __init__(self, bridge, frames, make_detector=make_detector, sleep=time.sleep, out=print):
        """frames: (시각, 장면)을 계속 주는 것. make_detector(demo): 판정기를 만든다 (demo면 사람)."""
        self.bridge, self.frames, self.make_detector = bridge, iter(frames), make_detector
        self.sleep, self.out = sleep, out
        self.demo = False
        self.detectors = {}
        self.tracker = self.new_tracker()

    def log(self, msg):
        self.out(f"[{time.strftime('%H:%M:%S')}] {msg}")

    def new_tracker(self):
        from vision.tracker import SitTracker
        return SitTracker(min_conf=config.PERSON_MIN_CONFIDENCE if self.demo else config.MIN_CONFIDENCE)

    def judge(self, frame):
        if self.demo not in self.detectors:
            self.detectors[self.demo] = self.make_detector(self.demo)
        return self.detectors[self.demo].judge(frame)

    def status(self):
        """통역의 상태 이름(idle, dispensing, eating 등). 답이 없으면 None"""
        s = self.bridge.send("status")
        if not s.get("ok"):
            return None
        if s["demo"] != self.demo:
            self.demo = s["demo"]
            self.tracker = self.new_tracker()
            self.log("시연 모드: 사람을 봅니다" if self.demo else "일반 모드: 강아지를 봅니다")
        return s["state"]

    def is_gone(self):
        """지금 몇 장을 새로 보고 간 것 같은지"""
        tracker = self.new_tracker()
        for _ in range(config.STALE_FRAMES):      # 기다리는 동안 쌓인 옛 장면은 버린다
            next(self.frames)
        for _ in range(max(config.FRAMES_PER_SEC, config.SLOW_GONE_STREAK)):
            t, frame = next(self.frames)
            tracker.update(t, *self.judge(frame))
        gone = tracker.gone()
        self.log("갔는지 확인: " + ("갔음" if gone else "아직 있음"))
        return gone

    def finish_meal(self):
        """배출이 끝나기를 기다렸다가, 자리를 떠나면 gone을 보낸다. 통역이 잠깐 꺼져도 이어서 한다."""
        while (state := self.status()) in (None, "dispensing"):
            self.sleep(CHECK_SEC)
        if state == "eating":
            wait_until_gone(self.is_gone, self.sleep, demo=self.demo)
            while not (r := self.bridge.send("gone")).get("ok") and r.get("code") == "NO_BRIDGE":
                self.sleep(CHECK_SEC)
            self.log("자리를 떠남" if r.get("ok") else f"자리를 떠났지만 통역이 받지 않음: {r.get('code')}")
        self.tracker = self.new_tracker()

    def sit(self):
        r = self.bridge.send("sit")
        if not r.get("ok"):
            self.log(f"급식 요청 실패: {r.get('code')}")
            self.tracker = self.new_tracker()     # 계속 앉아 있으면 다시 요청한다
        elif r["allowed"]:
            self.log(f"급식 허용 #{r['feeding_id']}: {r['amount_g']}g")
            self.finish_meal()
        elif r["reason"] == "DEMO_MANUAL":        # 시연 모드: 급식은 서버 /admin에서 누른 것만 한다
            self.log("시연 모드: 앉음을 봤지만 배출은 /admin에서 직접 합니다")
        else:                                     # 일어났다 다시 앉아야 또 요청한다
            self.log(f"급식 거절 #{r['feeding_id']}: {r['reason']}")

    def run(self):
        next_status = None
        try:
            for t, frame in self.frames:
                if next_status is None:
                    self.bridge.send("camera_ok")
                if next_status is None or t >= next_status:
                    next_status = t + config.SETTINGS_EVERY_SEC
                    if self.status() in ("dispensing", "eating"):     # 식사 중에 다시 켜졌다
                        self.finish_meal()
                        continue
                if self.tracker.update(t, *self.judge(frame)):
                    self.log(f"앉기 {config.SIT_HOLD_SEC}초 → 급식 요청")
                    self.sit()
        except CameraError:
            self.bridge.send("camera_error")
            raise


def main(argv=None):
    p = argparse.ArgumentParser(description="카메라 판정을 통역 프로그램에 알린다")
    p.add_argument("--camera", choices=("webcam", "pi", "rpicam"), default="webcam",
                   help="pi: Pi OS의 Pi 카메라, rpicam: Ubuntu의 Pi 카메라")
    p.add_argument("--index", type=int, default=0, help="웹캠 번호")
    p.add_argument("--socket", default=SOCKET, help="통역 프로그램의 소켓")
    args = p.parse_args(argv)

    from vision import camera
    prog = CameraProgram(Bridge(args.socket), camera.paced(camera.open_camera(args.camera, args.index)))
    prog.log(f"카메라 {args.camera}, 통역 {args.socket}")
    try:
        prog.run()
    except CameraError as e:
        sys.exit(f"카메라 오류: {e}")
    except RuntimeError as e:   # 모델 파일 없음 등
        sys.exit(str(e))
    except KeyboardInterrupt:
        prog.log("끝냅니다")


if __name__ == "__main__":
    main()
