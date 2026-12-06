"""AI 판정 시험 도구.

  python -m vision.run images <폴더>     사진마다 판정 (모델이 우리 강아지를 잘 보는지 확인)
  python -m vision.run webcam            맥 웹캠으로 계속 판정, 앉기 3초면 "급식 요청!"
  python -m vision.run pi                Pi 카메라로 같은 일

device 폴더에서 실행한다. 모델 파일은 먼저 python -m vision.get_models 로 받는다. 사진·영상은 저장하지 않는다. Ctrl+C로 끝낸다.
"""
import argparse
import sys
import time

from feeder import config
from feeder.leave_check import CameraError
from vision import camera
from vision.detector import DogPoseDetector, classify, pose_features
from vision.tracker import SitTracker

NAMES = {"sit": "앉음", "not_sit": "앉지 않음", "no_dog": "강아지 없음"}


def run_images(det, folder):
    for name, frame in camera.image_folder(folder):
        start = time.monotonic()
        preds = det.predictions(frame)
        label, conf = classify(preds)
        ms = (time.monotonic() - start) * 1000
        if preds:
            box, kpts = preds[0][1], preds[0][2]
            f = pose_features(box, kpts)
            detail = f"강아지 {conf:.2f}, 세로/가로 {f['ratio']:.2f}, 뒷다리 {f['rear']:.2f}, 앞다리 {f['front']:.2f}"
        else:
            detail = "강아지 못 찾음"
        print(f"{name}: {NAMES[label]} ({conf:.2f})  [{detail}]  {ms:.0f}ms")


def run_live(det, frames):
    tracker = SitTracker()
    count, started = 0, time.monotonic()
    for t, frame in camera.paced(frames):
        label, conf = det.judge(frame)
        count += 1
        fps = count / max(time.monotonic() - started, 1e-6)
        line = f"{NAMES[label]:<6} {conf:.2f}  ({fps:.1f}장/초)"
        if tracker.update(t, label, conf):
            line += f"  → 앉기 {config.SIT_HOLD_SEC}초: 급식 요청!"
        if tracker.gone():
            line += "  (강아지가 간 것 같아요)"
        print(line, flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description="밥결 AI 판정 시험")
    sub = p.add_subparsers(dest="source", required=True)
    sub.add_parser("images").add_argument("folder")
    sub.add_parser("webcam").add_argument("--index", type=int, default=0)
    sub.add_parser("pi")
    args = p.parse_args(argv)
    try:
        det = DogPoseDetector()
        if args.source == "images":
            run_images(det, args.folder)
        elif args.source == "webcam":
            run_live(det, camera.webcam(args.index))
        else:
            run_live(det, camera.pi_camera())
    except CameraError as e:
        sys.exit(f"카메라 오류: {e}")
    except RuntimeError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
