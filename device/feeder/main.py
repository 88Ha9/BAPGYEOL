"""급식기 본 프로그램 실행.

  python -m feeder.main --fake-stm32                   맥 웹캠 + 가짜 STM32로 서버와 한 바퀴
  python -m feeder.main --fake-stm32 --camera pi       Pi 카메라 + 가짜 STM32
  python -m feeder.main --camera pi                    Pi 카메라 + 진짜 STM32 (주소는 자동으로 찾는다)
  python -m feeder.main --camera rpicam                Ubuntu를 깐 Pi의 카메라 + 진짜 STM32
  python -m feeder.main --camera pi --stm32 /dev/serial/by-id/…   STM32 주소를 직접 준다

device 폴더에서 AI 환경(.venv-ai)으로 실행한다. 서버(server/run.py)를 먼저 켠다.
시연용 계정(demo@email.com)에 연결된 급식기면 서버 설정을 받아 자동으로 시연 모드가 된다.
진짜 STM32는 docs/07-stm32-protocol.md 초안(범준 확인 전)대로 주고받는다. Ctrl+C로 끝낸다.
"""
import argparse
import os
import sys
from pathlib import Path

from feeder.api import DeviceApi
from feeder.hardware import FakeStm32, HardwareError
from feeder.leave_check import CameraError
from feeder.program import FeederProgram

HERE = Path(__file__).resolve().parent.parent


def make_detector(demo):
    if demo:
        from vision.person import PersonPoseDetector
        return PersonPoseDetector()
    from vision.detector import DogPoseDetector
    return DogPoseDetector()


def load_key(path):
    env = os.environ.get("BAPGYEOL_DEVICE_KEY")
    if env:
        return env.strip()
    p = Path(path)
    if not p.exists():
        sys.exit(f"기기 키 파일이 없습니다: {p} (server/manage.py add-device로 만든다)")
    return p.read_text(encoding="utf-8").strip()


def main(argv=None):
    p = argparse.ArgumentParser(description="밥결 급식기 본 프로그램")
    p.add_argument("--server", default=os.environ.get("BAPGYEOL_SERVER", "http://localhost:8080"))
    p.add_argument("--key-file", default=str(HERE / "sim" / "BG-0001.key"))
    p.add_argument("--camera", choices=("webcam", "pi", "rpicam"), default="webcam",
                   help="pi: Pi OS의 Pi 카메라, rpicam: Ubuntu의 Pi 카메라")
    p.add_argument("--index", type=int, default=0, help="웹캠 번호")
    p.add_argument("--fake-stm32", action="store_true", help="진짜 STM32 대신 가짜를 쓴다")
    p.add_argument("--stm32", help="진짜 STM32 시리얼 주소 (없으면 /dev/serial/by-id/ 에서 찾는다)")
    p.add_argument("--tank-g", type=int, default=1000, help="가짜 사료통 무게 (g)")
    p.add_argument("--eat-ratio", type=float, default=0.9, help="가짜 강아지가 먹는 비율 (0~1)")
    p.add_argument("--fail-dispense", action="store_true", help="가짜 배출 실패")
    args = p.parse_args(argv)

    from vision import camera
    frames = camera.paced(camera.open_camera(args.camera, args.index))
    if args.fake_stm32:
        hw, hw_name = FakeStm32(tank_g=args.tank_g, eat_ratio=args.eat_ratio, fail_dispense=args.fail_dispense), "가짜 STM32"
    else:
        from feeder.stm32 import SerialLink, Stm32Serial, find_port
        try:
            port = args.stm32 or find_port()
            hw = Stm32Serial(SerialLink(port))
            hw_name = f"STM32 {port} (펌웨어 {hw.hello()})"
        except (HardwareError, OSError) as e:
            sys.exit(f"STM32 연결 실패: {e}")
    prog = FeederProgram(DeviceApi(args.server, load_key(args.key_file)), hw, frames, make_detector)
    prog.background_once()   # 시작 전에 설정(시연 여부)부터 받는다
    prog.log(f"서버 {args.server}, {hw_name}, 카메라 {args.camera}. 앉으면 급식합니다")
    prog.start_background()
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
