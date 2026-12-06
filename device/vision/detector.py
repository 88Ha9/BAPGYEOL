"""사전 학습된 모델 2개로 한 장을 판정한다 (AI 명세서 1.6, 2026-12-07).

1. 강아지 찾기: 20-team-daeng-ddang-ai/dog-pose-estimation (YOLO 자세 모델) → 강아지 상자
2. 관절 찾기: RTMPose-Animal AP-10K (LiteRT) → 상자 안 관절 17개
3. 관절 규칙: 상자가 세로로 길고, 엉덩이가 바닥 가까이 있고, 앞다리가 서 있으면 앉음

판정은 이 기기 안에서 하고 사진은 저장하거나 보내지 않는다.
모델 파일은 python -m vision.get_models 로 미리 받는다.
"""
from feeder import config
from feeder.leave_check import NO_DOG, NOT_SIT, SIT

# AP-10K 관절 번호
SHOULDERS, FRONT_PAWS, HIPS, BACK_PAWS = (5, 8), (7, 10), (11, 14), (13, 16)
POSE_SIZE = 256
MEAN = (123.675, 116.28, 103.53)  # RGB
STD = (58.395, 57.12, 57.375)


def _mean_y(kpts, ids):
    return sum(kpts[i][1] for i in ids) / len(ids)


def pose_features(box, kpts):
    """상자 (x1, y1, x2, y2)와 관절 [(x, y, 확신), ...] → 판정에 쓰는 값 3개 (위아래는 아래쪽이 +)"""
    x1, y1, x2, y2 = box
    h, w = y2 - y1, x2 - x1
    return {
        "ratio": h / w,
        "rear": (_mean_y(kpts, BACK_PAWS) - _mean_y(kpts, HIPS)) / h,
        "front": (_mean_y(kpts, FRONT_PAWS) - _mean_y(kpts, SHOULDERS)) / h,
    }


def is_sitting(f):
    return (f["ratio"] >= config.SIT_MIN_BOX_RATIO
            and f["rear"] <= config.SIT_MAX_REAR
            and f["front"] >= config.SIT_MIN_FRONT)


def classify(dogs):
    """찾은 강아지 목록 [(확신도, 상자, 관절), ...] → (판정, 확신도). 가장 확실한 강아지 하나로 본다."""
    dogs = [d for d in dogs if d[0] >= config.DETECT_MIN_CONF]
    if not dogs:
        return NO_DOG, 1.0
    conf, box, kpts = max(dogs, key=lambda d: d[0])
    return (SIT if is_sitting(pose_features(box, kpts)) else NOT_SIT), conf


class DogPoseDetector:
    def __init__(self, dog_model=None, pose_model=None):
        if dog_model is None or pose_model is None:
            from vision.get_models import verified_path
        if dog_model is None:
            from ultralytics import YOLO  # AI 환경(device/requirements-ai.txt)에만 있다
            dog_model = YOLO(str(verified_path("dog")))
        if pose_model is None:
            from ai_edge_litert.interpreter import Interpreter
            pose_model = Interpreter(model_path=str(verified_path("pose")))
            pose_model.allocate_tensors()
        self.dog_model = dog_model
        self.pose_model = pose_model

    def find_dogs(self, frame):
        """frame(BGR) → [(확신도, 상자), ...]"""
        r = self.dog_model(frame, verbose=False, conf=config.DETECT_MIN_CONF)[0]
        return [(float(c), [float(v) for v in b]) for c, b in zip(r.boxes.conf.tolist(), r.boxes.xyxy.tolist())]

    def keypoints(self, frame, box):
        """상자 둘레를 정사각형으로 잘라 관절 17개 [(x, y, 확신), ...]를 원래 사진 좌표로 준다."""
        import cv2
        import numpy as np
        x1, y1, x2, y2 = box
        cx, cy, s = (x1 + x2) / 2, (y1 + y2) / 2, max(x2 - x1, y2 - y1) * 1.25
        k = POSE_SIZE / s
        m = np.float32([[k, 0, POSE_SIZE / 2 - cx * k], [0, k, POSE_SIZE / 2 - cy * k]])
        crop = cv2.warpAffine(frame, m, (POSE_SIZE, POSE_SIZE))  # 밖은 검게 채운다
        rgb = crop[:, :, ::-1].astype(np.float32)
        x = ((rgb - np.float32(MEAN)) / np.float32(STD)).transpose(2, 0, 1)[None]
        inp, out = self.pose_model.get_input_details()[0], self.pose_model.get_output_details()
        self.pose_model.set_tensor(inp["index"], x.astype(inp["dtype"]))
        self.pose_model.invoke()
        sx, sy = (self.pose_model.get_tensor(o["index"])[0] for o in out[:2])  # [17, 512] 두 개 (x, y)
        px, py = sx.argmax(-1) / 2, sy.argmax(-1) / 2
        conf = np.minimum(sx.max(-1), sy.max(-1))
        return [(cx + (a - POSE_SIZE / 2) / k, cy + (b - POSE_SIZE / 2) / k, float(c)) for a, b, c in zip(px, py, conf)]

    def predictions(self, frame):
        """frame → [(확신도, 상자, 관절), ...]. 가장 확실한 강아지 하나만 관절을 찾는다."""
        dogs = self.find_dogs(frame)
        if not dogs:
            return []
        conf, box = max(dogs, key=lambda d: d[0])
        return [(conf, box, self.keypoints(frame, box))]

    def judge(self, frame):
        """한 장 → (판정, 확신도)"""
        return classify(self.predictions(frame))
