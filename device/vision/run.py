"""AI 판정 시험 도구.

  python -m vision.run images <폴더>     사진마다 판정 (모델이 우리 강아지를 잘 보는지 확인)
  python -m vision.run webcam            맥 웹캠으로 계속 판정, 앉기 3초면 "급식 요청!"
  python -m vision.run pi                Pi 카메라로 같은 일 (Pi OS)
  python -m vision.run rpicam            Pi 카메라로 같은 일 (Ubuntu)
  python -m vision.run --demo webcam     시연 모드: 사람이 앉았는지 본다 (아빠다리·쭈그려 앉기)

device 폴더에서 실행한다. 모델 파일은 먼저 python -m vision.get_models 로 받는다. 사진·영상은 저장하지 않는다. Ctrl+C로 끝낸다.
"""
import argparse
import sys
import time

from feeder import config
from feeder.leave_check import CameraError
from vision import camera
from vision.detector import DogPoseDetector, classify, pose_features
from vision.person import PersonPoseDetector, classify_person, person_features
from vision.tracker import SitTracker

NAMES = {"sit": "앉음", "not_sit": "앉지 않음", "no_dog": "강아지 없음"}


def run_images(det, folder):
    demo = isinstance(det, PersonPoseDetector)
    for name, frame in camera.image_folder(folder):
        start = time.monotonic()
        label, conf, detail = judge_with_detail(det, frame, demo)
        ms = (time.monotonic() - start) * 1000
        print(f"{name}: {names(demo)[label]} ({conf:.2f})  [{detail}]  {ms:.0f}ms")


def judge_with_detail(det, frame, demo):
    """한 장 → (판정, 확신도, 판정 근거 글). 규칙 숫자를 맞출 때 본다."""
    preds = det.predictions(frame)
    label, conf = (classify_person if demo else classify)(preds)
    if not preds:
        return label, conf, "사람 못 찾음" if demo else "강아지 못 찾음"
    box, kpts = preds[0][1], preds[0][2]
    if demo:
        f = person_features(box, kpts)
        if f is None:
            weak = [n for n, ids in (("어깨", (5, 6)), ("엉덩이", (11, 12)), ("무릎", (13, 14)))
                    if any(kpts[i][2] < config.PERSON_MIN_KPT_CONF for i in ids)]
            return label, conf, f"사람 {conf:.2f}, 안 보임: {'·'.join(weak)}"
        return label, conf, (f"사람 {conf:.2f}, 허벅지 {f['thigh']:.2f}(≤{config.PERSON_MAX_THIGH}), "
                             f"상체 {f['torso']:.2f}(≥{config.PERSON_MIN_TORSO})")
    f = pose_features(box, kpts)
    return label, conf, f"강아지 {conf:.2f}, 세로/가로 {f['ratio']:.2f}, 뒷다리 {f['rear']:.2f}, 앞다리 {f['front']:.2f}"


def names(demo):
    return {**NAMES, "no_dog": "사람 없음"} if demo else NAMES


def run_live(det, frames):
    demo = isinstance(det, PersonPoseDetector)
    min_conf = config.PERSON_MIN_CONFIDENCE if demo else config.MIN_CONFIDENCE
    tracker = SitTracker(min_conf=min_conf)
    count, started = 0, time.monotonic()
    for t, frame in camera.paced(frames):
        label, conf, detail = judge_with_detail(det, frame, demo)
        count += 1
        fps = count / max(time.monotonic() - started, 1e-6)
        low = "  확신도 낮음→앉지 않음" if label == "sit" and conf < min_conf else ""
        line = f"{names(demo)[label]:<6} {conf:.2f}  ({fps:.1f}장/초)  [{detail}]{low}"
        if tracker.update(t, label, conf):
            line += f"  → 앉기 {config.SIT_HOLD_SEC}초: 급식 요청!"
        if tracker.gone():
            line += "  (사람이 간 것 같아요)" if demo else "  (강아지가 간 것 같아요)"
        print(line, flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(description="밥결 AI 판정 시험")
    p.add_argument("--demo", action="store_true", help="시연 모드: 강아지 대신 사람이 앉았는지 본다")
    sub = p.add_subparsers(dest="source", required=True)
    sub.add_parser("images").add_argument("folder")
    sub.add_parser("webcam").add_argument("--index", type=int, default=0)
    sub.add_parser("pi")
    sub.add_parser("rpicam")
    args = p.parse_args(argv)
    try:
        det = PersonPoseDetector() if args.demo else DogPoseDetector()
        if args.source == "images":
            run_images(det, args.folder)
        else:
            run_live(det, camera.open_camera(args.source, getattr(args, "index", 0)))
    except CameraError as e:
        sys.exit(f"카메라 오류: {e}")
    except RuntimeError as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
