"""급식기 설정값 (AI 명세서 1.6 v0.3, 02-features 6). 시험한 뒤 조정한다."""

# 앉음 판별 모델 (AI 명세서 1.6, 2026-12-07)
# 1) 강아지 찾기: Hugging Face 20-team-daeng-ddang-ai/dog-pose-estimation (YOLO 자세 모델, 라이선스 표기 없음 → 연구용 시험에만)
# 2) 관절 찾기: Hugging Face litert-community/RTMPose-Animal-AP10K-LiteRT (Apache-2.0)
# 파일은 python -m vision.get_models 로 device/models/에 받는다. 받은 파일이 아래 SHA-256과 같아야 쓴다.
MODELS = {
    "dog": {"repo": "20-team-daeng-ddang-ai/dog-pose-estimation", "revision": "012210be18abea3d687694331597be21b2cd7d55",
            "file": "best.pt", "sha256": "cb19205dbe23148d0b47c8b40bf993edd6bef3eff51b5bf58bfd8d1220ce78c9"},
    "pose": {"repo": "litert-community/RTMPose-Animal-AP10K-LiteRT", "revision": "1daee634c9db6889268124735374e6a9c1c2fc7b",
             "file": "rtm_animal_fp16.tflite", "sha256": "7fbfc03239cebc1f657efab722849bc9b30d36d3d4371118aed2aaf4041e742f"},
    # 시연 모드용 사람 관절 모델 (Ultralytics YOLO11n-pose, AGPL-3.0, 2026-12-07). Hugging Face가 아니라 GitHub 릴리스에서 받는다
    "person": {"url": "https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11n-pose.pt",
               "file": "yolo11n-pose.pt", "sha256": "869e83fcdffdc7371fa4e34cd8e51c838cc729571d1635e5141e3075e9319dc0"},
}
DETECT_MIN_CONF = 0.25         # 이보다 낮은 탐지는 버린다. 남는 탐지가 없으면 "강아지 없음"
FRAME_SIZE = (640, 480)
CAMERA_WAIT_SEC = 10           # rpicam 카메라(Ubuntu)에서 이 시간 동안 장면이 없으면 카메라 오류

# 관절로 앉음 판정 (웹 사진 61장으로 맞춘 임시값). 세 가지를 모두 만족해야 앉음
SIT_MIN_BOX_RATIO = 1.0        # 강아지 상자 세로/가로가 이 이상 (옆으로 넓으면 엎드림·서기)
SIT_MAX_REAR = 0.22            # (뒷발 높이 - 엉덩이 높이) / 상자 높이가 이 이하 (엉덩이가 바닥 가까이)
SIT_MIN_FRONT = 0.10           # (앞발 높이 - 어깨 높이) / 상자 높이가 이 이상 (앞다리가 서 있음)

# 앉기 인식 (임시값)
FRAMES_PER_SEC = 5          # 초당 1~5장. Pi 4에서 시험한 결과로 정한다
MIN_CONFIDENCE = 0.8        # 이보다 낮으면 "앉지 않음"으로 본다
WINDOW_RATIO = 0.8          # 최근 1초 중 이 비율 이상이면 그 상태로 본다 (초당 3장 이상일 때)
SLOW_FPS_MAX = 2            # 초당 판별이 이 이하면 "최근 몇 장 연속 앉음" 규칙을 쓴다
SLOW_SIT_STREAK = 3         # 그때 최근 이만큼이 모두 앉음이면 앉은 상태로 본다
SLOW_GONE_STREAK = 3        # 그때 최근 이만큼이 모두 "강아지 없음"이면 간 것으로 본다 (2026-12-07)
SIT_HOLD_SEC = 3

# 강아지가 갔는지 확인하고 회수 (2026-12-04)
LEAVE_FIRST_CHECK_MIN = 20  # 배출 뒤 처음 확인
LEAVE_RECHECK_MIN = 5       # 아직 있으면 다시 확인하는 간격
RETRIEVE_DELAY_SEC = 5      # 간 것을 확인하고 한 번 더 볼 때까지

# 급식기 본 프로그램 (feeder/program.py, 2026-12-07)
SETTINGS_EVERY_SEC = 5      # 설정 받기 (03-api-spec 7-1)
STATUS_EVERY_SEC = 10       # 기기 상태 보고 (7-5)
STORAGE_EVERY_SEC = 60      # 사료통 상태 보고 (7-6)
NO_FOOD_G = 10              # 사료통이 이보다 가벼우면 기기가 NO_FOOD로 거절한다 (임시)
EAT_DROP_G = 2              # 그릇 무게가 이만큼 줄면 먹은 것으로 본다 (로드셀 흔들림 무시, 임시)
STALE_FRAMES = 2            # 오래 기다린 뒤 카메라에 쌓인 옛 장면은 버린다

# 진짜 STM32 (feeder/stm32.py, docs/07-stm32-protocol.md 초안 2026-12-11. 범준 확인 전 제안값)
STM32_REPLY_SEC = 1.0       # 명령의 바로 오는 응답을 기다리는 시간
STM32_RETRIES = 2           # 응답이 없으면 같은 id로 다시 보내는 횟수. 그래도 없으면 NO_RESPONSE
STM32_DISPENSE_SEC = 30     # dispense_done을 기다리는 시간. 넘으면 stop 뒤 NO_OUTPUT
STM32_RETRIEVE_SEC = 15     # retrieve_done을 기다리는 시간. 넘으면 stop 뒤 BOWL_POSITION_ERROR
STM32_READ_CACHE_SEC = 0.3  # 이 시간 안에 다시 물으면 지난 read 값을 쓴다 (무게·온습도를 한 번에 받으므로)

# 시연 모드 (2026-12-07). 연결된 계정이 시연용(GET /device/settings의 demo)이면 강아지 대신 사람이 앉았는지 보고 시간을 줄인다.
# 사람 관절(COCO 17개)로 판정한다. 아래를 모두 만족하면 앉음 (아빠다리·쭈그려 앉기·의자에 앉기)
PERSON_MIN_CONFIDENCE = 0.6    # 사람 확신도가 이보다 낮으면 "앉지 않음" (강아지는 MIN_CONFIDENCE 0.8). 웹캠에서 0.78~0.92가 나와 낮춤 (임시)
PERSON_MIN_KPT_CONF = 0.5      # 어깨·엉덩이·무릎이 이 확신도 이상으로 보여야 판정한다. 안 보이면 "앉지 않음"
PERSON_MAX_THIGH = 0.12        # (무릎 높이 - 엉덩이 높이) / 상자 높이가 이 이하 (허벅지가 눕거나 접힘). 서 있으면 0.25 안팎
PERSON_MIN_TORSO = 0.20        # (엉덩이 높이 - 어깨 높이) / 상자 높이가 이 이상 (상체가 서 있음. 누운 자세 빼기)
DEMO_LEAVE_FIRST_CHECK_SEC = 20   # 배출 뒤 처음 확인 (보통은 20분)
DEMO_LEAVE_RECHECK_SEC = 10       # 아직 있으면 다시 확인하는 간격 (보통은 5분)
DEMO_RETRIEVE_DELAY_SEC = 5       # 간 것을 확인하고 한 번 더 볼 때까지 (보통과 같다)
