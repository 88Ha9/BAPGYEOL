"""장면을 가져온다. Pi 카메라(Pi OS·Ubuntu), 맥 웹캠, 사진 폴더(시험용) 중 하나.

장면은 판정에만 쓰고 저장하지 않는다.
"""
import subprocess
import threading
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


def _yuv_to_bgr(data):
    """rpicam-vid가 주는 YUV420 한 장 → OpenCV 장면(BGR)"""
    import cv2
    import numpy as np
    w, h = config.FRAME_SIZE
    return cv2.cvtColor(np.frombuffer(data, np.uint8).reshape(h * 3 // 2, w), cv2.COLOR_YUV2BGR_I420)


def rpicam_camera(cmd=None, convert=_yuv_to_bgr):
    """Ubuntu용 Pi 카메라 (picamera2가 없는 곳). rpicam-vid를 켜고 장면을 파이프로 받는다. 파일로 저장하지 않는다.

    판정이 카메라보다 느려도 옛 장면이 쌓이지 않게, 뒤에서 계속 읽고 가장 새 장면 하나만 들고 있는다.
    """
    w, h = config.FRAME_SIZE
    cmd = cmd or ["rpicam-vid", "-t", "0", "-n", "-v", "0", "--codec", "yuv420", "--width", str(w), "--height", str(h),
                  "--framerate", str(config.FRAMES_PER_SEC), "-o", "-"]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
    except OSError as e:
        raise CameraError("rpicam-vid가 없습니다 (README의 Ubuntu 카메라 설치를 먼저 하세요)") from e
    size = w * h * 3 // 2
    ready = threading.Condition()
    latest, ended = None, False

    def read():
        nonlocal latest, ended
        while True:
            data = proc.stdout.read(size)
            with ready:
                if len(data) == size:
                    latest = data
                else:
                    ended = True
                ready.notify()
                if ended:
                    return

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    try:
        while True:
            with ready:
                if not ready.wait_for(lambda: latest is not None or ended, timeout=config.CAMERA_WAIT_SEC):
                    raise CameraError("카메라에서 장면이 오지 않습니다")
                if latest is None:
                    raise CameraError("카메라가 꺼졌습니다. rpicam-hello --list-cameras 로 카메라가 보이는지 확인하세요")
                data, latest = latest, None
            yield convert(data)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        reader.join(timeout=3)
        proc.stdout.close()


def open_camera(kind, index=0):
    """webcam(맥·USB 웹캠), pi(Pi OS의 picamera2), rpicam(Ubuntu의 rpicam-vid)"""
    if kind == "webcam":
        return webcam(index)
    return pi_camera() if kind == "pi" else rpicam_camera()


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
