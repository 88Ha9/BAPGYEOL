"""장면을 가져온다. Pi 카메라, 맥 웹캠, 사진 폴더(시험용) 중 하나.

장면은 판정에만 쓰고 저장하지 않는다.
"""
import time
from pathlib import Path

from feeder import config
from feeder.leave_check import CameraError


def pi_camera():
    """Raspberry Pi 카메라 모듈 (picamera2는 Pi OS에 apt로 설치돼 있다)."""
    try:
        from picamera2 import Picamera2
    except ImportError as e:
        raise CameraError("picamera2가 없습니다 (Pi에서만 씁니다)") from e
    cam = Picamera2()
    cam.configure(cam.create_video_configuration(main={"size": config.FRAME_SIZE, "format": "RGB888"}))
    cam.start()
    try:
        while True:
            yield cam.capture_array()  # picamera2의 RGB888은 OpenCV처럼 BGR 순서다
    finally:
        cam.stop()


def webcam(index=0):
    """맥이나 USB 웹캠 (OpenCV)"""
    import cv2
    cap = cv2.VideoCapture(index)
    if not cap.isOpened():
        raise CameraError("웹캠을 열 수 없습니다. 맥은 터미널 앱에 카메라 권한이 필요합니다")
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, config.FRAME_SIZE[0])
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, config.FRAME_SIZE[1])
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                raise CameraError("영상이 끊겼습니다")
            yield frame
    finally:
        cap.release()


def image_folder(path):
    """사진 폴더를 이름 순서대로 (시험용). 인터넷의 강아지 사진으로 모델을 확인할 때 쓴다."""
    import cv2
    files = sorted(p for p in Path(path).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not files:
        raise CameraError(f"사진이 없습니다: {path}")
    for p in files:
        frame = cv2.imread(str(p))
        if frame is None:
            continue
        yield p.name, frame


def paced(frames, fps=config.FRAMES_PER_SEC):
    """초당 fps장을 넘지 않게 (판정이 느리면 그만큼 느려진다)"""
    gap = 1.0 / fps
    last = 0.0
    for frame in frames:
        wait = last + gap - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        last = time.monotonic()
        yield last, frame
