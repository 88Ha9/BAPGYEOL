"""시연 모드: 사람이 앉았는지 판정한다 (2026-12-07).

발표 시연에서 강아지 대신 사람이 카메라 앞에 앉는다 (아빠다리·쭈그려 앉기).
YOLO11n-pose 한 모델로 사람 상자와 관절 17개(COCO)를 같이 찾는다.
판정은 강아지와 같은 3가지다: 앉음(SIT), 앉지 않음(NOT_SIT), 없음(NO_DOG를 "사람 없음"으로 쓴다).
그래서 앉기 3초, 갔는지 확인 같은 나머지 흐름은 그대로 쓴다.
사진은 저장하거나 보내지 않는다.
"""
from feeder import config
from feeder.leave_check import NO_DOG, NOT_SIT, SIT

# COCO 관절 번호
SHOULDERS, HIPS, KNEES = (5, 6), (11, 12), (13, 14)


def _mean_y(kpts, ids):
    return sum(kpts[i][1] for i in ids) / len(ids)


def person_features(box, kpts):
    """상자 (x1, y1, x2, y2)와 관절 [(x, y, 확신), ...] → 판정에 쓰는 값 (위아래는 아래쪽이 +).
    어깨·엉덩이·무릎이 잘 안 보이면 None"""
    if any(kpts[i][2] < config.PERSON_MIN_KPT_CONF for i in SHOULDERS + HIPS + KNEES):
        return None
    h = box[3] - box[1]
    return {
        "thigh": (_mean_y(kpts, KNEES) - _mean_y(kpts, HIPS)) / h,
        "torso": (_mean_y(kpts, HIPS) - _mean_y(kpts, SHOULDERS)) / h,
    }


def is_person_sitting(f):
    return f is not None and f["thigh"] <= config.PERSON_MAX_THIGH and f["torso"] >= config.PERSON_MIN_TORSO


def classify_person(people):
    """찾은 사람 목록 [(확신도, 상자, 관절), ...] → (판정, 확신도). 가장 확실한 사람 하나로 본다."""
    people = [p for p in people if p[0] >= config.DETECT_MIN_CONF]
    if not people:
        return NO_DOG, 1.0
    conf, box, kpts = max(people, key=lambda p: p[0])
    return (SIT if is_person_sitting(person_features(box, kpts)) else NOT_SIT), conf


class PersonPoseDetector:
    def __init__(self, model=None):
        if model is None:
            from ultralytics import YOLO  # AI 환경(device/requirements-ai.txt)에만 있다

            from vision.get_models import verified_path
            model = YOLO(str(verified_path("person")))
        self.model = model

    def predictions(self, frame):
        """frame(BGR) → [(확신도, 상자, 관절), ...]"""
        r = self.model(frame, verbose=False, conf=config.DETECT_MIN_CONF)[0]
        if r.keypoints is None:
            return []
        kpts = r.keypoints.data.tolist()
        return [(float(c), [float(v) for v in b], [tuple(map(float, k)) for k in kp])
                for c, b, kp in zip(r.boxes.conf.tolist(), r.boxes.xyxy.tolist(), kpts)]

    def judge(self, frame):
        """한 장 → (판정, 확신도)"""
        return classify_person(self.predictions(frame))
