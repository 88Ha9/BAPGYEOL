"""Ubuntu용 Pi 카메라(rpicam-vid 파이프) 시험. 진짜 카메라 대신 바이트를 내보내는 작은 프로그램을 쓴다."""
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "device"))

from feeder import config  # noqa: E402
from feeder.leave_check import CameraError  # noqa: E402
from vision import camera  # noqa: E402

SIZE = config.FRAME_SIZE[0] * config.FRAME_SIZE[1] * 3 // 2


def fake(code):
    return [sys.executable, "-c", f"import sys, time\nout = sys.stdout.buffer\nN = {SIZE}\n{code}"]


def first(data):
    assert len(data) == SIZE
    return data[0]


def test_skips_old_frames():
    """판정이 느리면 쌓인 장면을 건너뛰고 가장 새 장면을 준다"""
    frames = camera.rpicam_camera(fake(
        "out.write(bytes([1]) * N); out.flush(); time.sleep(0.5)\n"
        "for i in range(2, 8): out.write(bytes([i]) * N)\n"
        "out.flush(); time.sleep(30)"), convert=first)
    assert next(frames) == 1
    time.sleep(1.5)
    assert next(frames) == 7
    frames.close()


def test_camera_stops():
    frames = camera.rpicam_camera(fake("out.write(b'x' * 10)"), convert=first)
    with pytest.raises(CameraError, match="꺼졌습니다"):
        next(frames)


def test_no_frames(monkeypatch):
    monkeypatch.setattr(config, "CAMERA_WAIT_SEC", 0.3)
    with pytest.raises(CameraError, match="오지 않습니다"):
        next(camera.rpicam_camera(fake("time.sleep(30)"), convert=first))


def test_not_installed():
    with pytest.raises(CameraError, match="rpicam-vid"):
        next(camera.rpicam_camera(["/없는/rpicam-vid"]))
