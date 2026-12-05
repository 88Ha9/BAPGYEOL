"""강아지가 갔는지 확인하고 회수할 때를 정한다 (05-ai-spec 5-1).

1. 배출 20분 뒤 처음 확인한다.
2. 아직 있으면 갈 때까지 5분마다 다시 확인한다. 시간 제한은 없다.
3. 갔으면 5초 뒤 한 번 더 본다. 그대로 없으면 회수하고, 돌아왔으면 5분 뒤 다시 확인한다.

카메라가 고장 나면 is_gone이 CameraError를 낸다. 이때는 회수하지 않고,
부른 쪽이 기기 상태를 CAMERA_ERROR로 보고한다.
"""
from . import config

SIT, NOT_SIT, NO_DOG = "sit", "not_sit", "no_dog"


class CameraError(Exception):
    pass


def judge(label, confidence):
    """한 장의 판정. 확신도가 낮으면 "앉지 않음"으로 본다 (애매하면 급식·회수하지 않는다)."""
    if confidence < config.MIN_CONFIDENCE:
        return NOT_SIT
    return label


def dog_gone(frames):
    """최근 1초의 (판정, 확신도) 목록. 80% 이상이 "강아지 없음"이면 간 것으로 본다."""
    if not frames:
        return False
    gone = sum(1 for label, conf in frames if judge(label, conf) == NO_DOG)
    return gone >= len(frames) * config.WINDOW_RATIO


def wait_until_gone(is_gone, sleep):
    """강아지가 갈 때까지 기다린다. 회수해도 될 때 돌아오고, 확인한 횟수를 준다.

    is_gone(): 지금 최근 1초를 보고 간 것 같으면 True
    sleep(seconds): 기다리기 (가짜 시계를 쓰면 시계를 앞으로 돌린다)
    """
    sleep(config.LEAVE_FIRST_CHECK_MIN * 60)
    checks = 0
    while True:
        checks += 1
        if is_gone():
            sleep(config.RETRIEVE_DELAY_SEC)
            if is_gone():
                return checks
        sleep(config.LEAVE_RECHECK_MIN * 60)
