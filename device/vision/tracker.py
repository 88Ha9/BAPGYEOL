"""판정이 이어지는 것을 보고 앉기 성립과 강아지가 간 것을 정한다 (AI 명세서 1.6 5장, 5-1).

- 최근 1초 동안 판정의 80% 이상이 앉음이면 앉은 상태다.
  판별이 초당 1~2장이면(설정 FRAMES_PER_SEC) 대신 최근 3장이 모두 앉음일 때 앉은 상태다.
- 앉은 상태가 3초 이어지면 앉기가 성립하고, 급식 요청을 한 번만 낸다.
- 요청한 뒤에는 강아지가 일어난 것(앉은 상태가 끝난 것)을 본 다음에야 새 앉기를 센다.
"""
from collections import deque

from feeder import config
from feeder.leave_check import NO_DOG, SIT, dog_gone, judge


class FrameWindow:
    """최근 1초의 (시각, 판정, 확신도)"""

    def __init__(self, seconds=1.0):
        self.seconds = seconds
        self.items = deque()

    def add(self, t, label, conf):
        self.items.append((t, label, conf))
        while self.items and self.items[0][0] <= t - self.seconds:
            self.items.popleft()

    def frames(self):
        return [(label, conf) for _, label, conf in self.items]

    def ratio(self, label):
        if not self.items:
            return 0.0
        return sum(1 for _, l, c in self.items if judge(l, c) == label) / len(self.items)


class SitTracker:
    def __init__(self):
        self.window = FrameWindow()
        self.recent = deque(maxlen=config.SLOW_SIT_STREAK)
        self.sitting_since = None
        self.armed = True  # 일어난 것을 봐야 다시 True

    def update(self, t, label, conf):
        """판정 한 장을 넣는다. 앉기가 성립한 순간에만 True."""
        self.window.add(t, label, conf)
        self.recent.append(judge(label, conf))
        if self._sitting():
            if self.sitting_since is None:
                self.sitting_since = t
            if self.armed and t - self.sitting_since >= config.SIT_HOLD_SEC:
                self.armed = False
                return True
        else:
            self.sitting_since = None
            self.armed = True
        return False

    def _sitting(self):
        if config.FRAMES_PER_SEC <= config.SLOW_FPS_MAX:
            return len(self.recent) == self.recent.maxlen and all(l == SIT for l in self.recent)
        return self.window.ratio(SIT) >= config.WINDOW_RATIO

    def gone(self):
        """지금 최근 1초를 보면 강아지가 간 것 같은지 (회수 확인에 쓴다)"""
        return dog_gone(self.window.frames())

    def reset(self):
        self.__init__()


__all__ = ["FrameWindow", "SitTracker", "NO_DOG"]
