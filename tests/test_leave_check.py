"""강아지가 갔는지 확인하고 회수할 때 (05-ai-spec 5-1)."""
import pytest

from feeder import config
from feeder.leave_check import NO_DOG, NOT_SIT, SIT, CameraError, dog_gone, judge, wait_until_gone


class Fake:
    """가짜 시계와, 시각마다 강아지가 있는지 정한 카메라."""

    def __init__(self, gone_from=None, back=()):
        self.t = 0
        self.gone_from = gone_from  # 이 초부터 강아지가 없다
        self.back = back            # 이 초들에는 잠깐 돌아와 있다
        self.looks = []

    def sleep(self, sec):
        self.t += sec

    def is_gone(self):
        self.looks.append(self.t)
        return self.gone_from is not None and self.t >= self.gone_from and self.t not in self.back


def m(minutes, sec=0):
    return minutes * 60 + sec


def test_left_early_retrieves_at_20_min():
    f = Fake(gone_from=m(8))
    assert wait_until_gone(f.is_gone, f.sleep) == 1
    assert f.looks == [m(20), m(20, 5)] and f.t == m(20, 5)


def test_stays_rechecks_every_5_min():
    f = Fake(gone_from=m(33))
    assert wait_until_gone(f.is_gone, f.sleep) == 4
    assert f.looks == [m(20), m(25), m(30), m(35), m(35, 5)]


def test_came_back_within_5_sec_waits_5_more_min():
    f = Fake(gone_from=m(10), back={m(20, 5)})
    wait_until_gone(f.is_gone, f.sleep)
    assert f.looks == [m(20), m(20, 5), m(25, 5), m(25, 10)]


def test_no_time_limit():
    f = Fake(gone_from=m(300))
    assert wait_until_gone(f.is_gone, f.sleep) == 57
    assert f.t == m(300, 5)


def test_camera_error_does_not_retrieve():
    def broken():
        raise CameraError("영상이 끊김")
    with pytest.raises(CameraError):
        wait_until_gone(broken, lambda s: None)


def test_judge_low_confidence_is_not_sit():
    assert judge(NO_DOG, 0.79) == NOT_SIT and judge(SIT, 0.5) == NOT_SIT
    assert judge(NO_DOG, 0.8) == NO_DOG


@pytest.mark.parametrize("frames,gone", [
    ([(NO_DOG, 0.9)] * 5, True),
    ([(NO_DOG, 0.9)] * 4 + [(SIT, 0.9)], True),             # 80%
    ([(NO_DOG, 0.9)] * 3 + [(NOT_SIT, 0.9)] * 2, False),
    ([(NO_DOG, 0.9)] * 4 + [(NO_DOG, 0.5)], True),
    ([(NO_DOG, 0.9)] * 3 + [(NO_DOG, 0.5)] * 2, False),     # 애매한 장은 강아지가 있는 것으로
    ([], False),
])
def test_dog_gone(frames, gone):
    assert dog_gone(frames) is gone


def test_config_values():
    assert (config.LEAVE_FIRST_CHECK_MIN, config.LEAVE_RECHECK_MIN, config.RETRIEVE_DELAY_SEC) == (20, 5, 5)


def test_demo_checks_at_20_sec_then_every_10_sec():
    """시연 모드 (2026-12-07): 20초 뒤 처음 보고, 있으면 10초마다, 갔으면 5초 뒤 회수"""
    f = Fake(gone_from=35)
    assert wait_until_gone(f.is_gone, f.sleep, demo=True) == 3
    assert f.looks == [20, 30, 40, 45]
