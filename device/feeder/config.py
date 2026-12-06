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
}
DETECT_MIN_CONF = 0.25         # 이보다 낮은 탐지는 버린다. 남는 탐지가 없으면 "강아지 없음"
FRAME_SIZE = (640, 480)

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
SIT_HOLD_SEC = 3

# 강아지가 갔는지 확인하고 회수 (2026-12-04)
LEAVE_FIRST_CHECK_MIN = 20  # 배출 뒤 처음 확인
LEAVE_RECHECK_MIN = 5       # 아직 있으면 다시 확인하는 간격
RETRIEVE_DELAY_SEC = 5      # 간 것을 확인하고 한 번 더 볼 때까지
