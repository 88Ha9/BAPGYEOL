"""급식기 설정값 (05-ai-spec, 02-features 6). 시험한 뒤 조정한다."""

# 앉기 인식 (임시값)
FRAMES_PER_SEC = 5
MIN_CONFIDENCE = 0.8        # 이보다 낮으면 "앉지 않음"으로 본다
WINDOW_RATIO = 0.8          # 최근 1초 중 이 비율 이상이면 그 상태로 본다
SIT_HOLD_SEC = 3

# 강아지가 갔는지 확인하고 회수 (2026-12-04)
LEAVE_FIRST_CHECK_MIN = 20  # 배출 뒤 처음 확인
LEAVE_RECHECK_MIN = 5       # 아직 있으면 다시 확인하는 간격
RETRIEVE_DELAY_SEC = 5      # 간 것을 확인하고 한 번 더 볼 때까지
