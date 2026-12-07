"""AI 판정 규칙 (AI 명세서 1.6). 모델 없이 가짜 탐지·관절 값으로 확인한다."""
import hashlib
from types import SimpleNamespace

import pytest

from feeder import config
from feeder.leave_check import NO_DOG, NOT_SIT, SIT
from vision import get_models
from vision.detector import DogPoseDetector, classify, pose_features
from vision.tracker import SitTracker


def kpts(shoulder, front_paw, hip, back_paw):
    """AP-10K 관절 17개 중 판정에 쓰는 높이(y)만 채운다"""
    k = [(0.0, 0.0, 1.0)] * 17
    for ids, y in (((5, 8), shoulder), ((7, 10), front_paw), ((11, 14), hip), ((13, 16), back_paw)):
        for i in ids:
            k[i] = (0.0, float(y), 1.0)
    return k


SITTING = (0.9, (0, 0, 60, 100), kpts(shoulder=30, front_paw=95, hip=85, back_paw=95))
LYING_SIDE = (0.9, (0, 0, 100, 60), kpts(shoulder=20, front_paw=55, hip=30, back_paw=55))     # 옆으로 넓은 상자
LYING_FRONT = (0.9, (0, 0, 80, 100), kpts(shoulder=60, front_paw=65, hip=55, back_paw=70))    # 정면 엎드림: 앞다리가 누워 있음
STANDING = (0.9, (0, 0, 80, 100), kpts(shoulder=30, front_paw=95, hip=30, back_paw=95))       # 엉덩이가 높음


def test_pose_features():
    f = pose_features(SITTING[1], SITTING[2])
    assert f == pytest.approx({"ratio": 100 / 60, "rear": 0.10, "front": 0.65})


@pytest.mark.parametrize("dogs,expected", [
    ([], (NO_DOG, 1.0)),
    ([(0.2, *SITTING[1:])], (NO_DOG, 1.0)),       # 너무 낮은 탐지는 버린다
    ([SITTING], (SIT, 0.9)),
    ([LYING_SIDE], (NOT_SIT, 0.9)),
    ([LYING_FRONT], (NOT_SIT, 0.9)),
    ([STANDING], (NOT_SIT, 0.9)),
    ([(0.5, *STANDING[1:]), (0.95, *SITTING[1:])], (SIT, 0.95)),   # 가장 확실한 강아지
])
def test_classify(dogs, expected):
    assert classify(dogs) == expected


def test_rule_values_come_from_config(monkeypatch):
    monkeypatch.setattr(config, "SIT_MAX_REAR", 0.05)   # 더 엄격하게 하면 앉음이 아니다
    assert classify([SITTING]) == (NOT_SIT, 0.9)


class Seq(list):
    def tolist(self):
        return list(self)


def fake_detector(monkeypatch, boxes):
    """boxes: [(확신도, 상자)]. 관절 모델은 SITTING 관절을 돌려준다."""
    result = SimpleNamespace(boxes=SimpleNamespace(conf=Seq(c for c, _ in boxes), xyxy=Seq(b for _, b in boxes)))
    det = DogPoseDetector(dog_model=lambda frame, **kw: [result], pose_model=object())
    monkeypatch.setattr(det, "keypoints", lambda frame, box: SITTING[2])
    return det


def test_detector_judges_best_dog(monkeypatch):
    det = fake_detector(monkeypatch, [(0.6, (0, 0, 100, 60)), (0.93, (0, 0, 60, 100))])
    assert det.judge("frame") == (SIT, 0.93)


def test_detector_no_dog(monkeypatch):
    assert fake_detector(monkeypatch, []).judge("frame") == (NO_DOG, 1.0)


def test_model_file_must_match_hash(monkeypatch, tmp_path):
    monkeypatch.setattr(get_models, "MODEL_DIR", tmp_path)
    with pytest.raises(RuntimeError, match="없습니다"):
        get_models.verified_path("dog")
    f = tmp_path / "dog" / config.MODELS["dog"]["file"]
    f.parent.mkdir()
    f.write_bytes(b"other file")
    with pytest.raises(RuntimeError, match="다릅니다"):
        get_models.verified_path("dog")
    monkeypatch.setitem(config.MODELS["dog"], "sha256", hashlib.sha256(b"other file").hexdigest())
    assert get_models.verified_path("dog") == f


def feed(tracker, labels, start=0.0, fps=5):
    """labels를 fps로 넣고, 앉기가 성립한 시각들을 돌려준다."""
    hits = []
    for i, label in enumerate(labels):
        t = start + i / fps
        if tracker.update(t, label, 0.9):
            hits.append(round(t, 1))
    return hits


def test_sit_3_seconds_requests_once():
    tr = SitTracker()
    hits = feed(tr, [SIT] * 50)          # 10초 동안 계속 앉아 있음
    assert len(hits) == 1 and 3.0 <= hits[0] <= 4.0


def test_short_sit_does_not_request():
    assert feed(SitTracker(), [SIT] * 12 + [NOT_SIT] * 10) == []


def test_one_bad_frame_does_not_break_sitting():
    labels = ([SIT] * 9 + [NOT_SIT]) * 3      # 1초마다 한 장 틀림 (90%)
    assert len(feed(SitTracker(), labels)) == 1


def test_must_stand_up_before_next_request():
    tr = SitTracker()
    labels = [SIT] * 25 + [NOT_SIT] * 10 + [SIT] * 25
    assert len(feed(tr, labels)) == 2


def test_low_confidence_sit_is_not_sit():
    tr = SitTracker()
    assert not any(tr.update(i / 5, SIT, 0.6) for i in range(50))


def test_gone_after_dog_leaves():
    tr = SitTracker()
    feed(tr, [SIT] * 10)
    assert not tr.gone()
    feed(tr, [NO_DOG] * 6, start=2.0)
    assert tr.gone()


@pytest.fixture
def slow(monkeypatch):
    monkeypatch.setattr("feeder.config.FRAMES_PER_SEC", 1)


def test_slow_sit_needs_3_in_a_row_then_3_seconds(slow):
    hits = feed(SitTracker(), [SIT] * 10, fps=1)
    # 3장째(2초)에 앉은 상태가 되고, 3초 이어진 5초에 성립
    assert hits == [5.0]


def test_slow_one_bad_frame_breaks_sitting(slow):
    labels = [SIT, SIT, NOT_SIT] * 5     # 3장 연속이 한 번도 없다
    assert feed(SitTracker(), labels, fps=1) == []


def test_slow_must_stand_up_before_next_request(slow):
    labels = [SIT] * 8 + [NOT_SIT] + [SIT] * 8
    assert len(feed(SitTracker(), labels, fps=1)) == 2


def test_slow_gone_needs_3_no_dog_in_a_row(slow):
    tr = SitTracker()
    feed(tr, [SIT] * 3, fps=1)
    feed(tr, [NO_DOG] * 2, start=3, fps=1)
    assert not tr.gone()                  # 2장만으로는 간 것으로 보지 않는다
    feed(tr, [NO_DOG], start=5, fps=1)
    assert tr.gone()
    feed(tr, [SIT], start=6, fps=1)
    assert not tr.gone()                  # 돌아오면 다시 센다


# ---- 시연 모드: 사람 앉기 (2026-12-07) ----
from vision.person import PersonPoseDetector, classify_person, person_features  # noqa: E402


def coco(shoulder, hip, knee, conf=0.9):
    """COCO 관절 17개 중 어깨(5,6)·엉덩이(11,12)·무릎(13,14) 높이만 채운다"""
    k = [(0.0, 0.0, 0.9)] * 17
    for ids, y in (((5, 6), shoulder), ((11, 12), hip), ((13, 14), knee)):
        for i in ids:
            k[i] = (0.0, float(y), conf)
    return k


BOX = (0, 0, 100, 100)
CROSS_LEGGED = (0.9, BOX, coco(shoulder=10, hip=75, knee=80))    # 아빠다리: 무릎이 엉덩이 높이
SQUAT = (0.9, BOX, coco(shoulder=10, hip=70, knee=55))           # 쭈그려 앉기: 무릎이 엉덩이보다 위
STANDING_P = (0.9, BOX, coco(shoulder=20, hip=50, knee=75))      # 서기: 허벅지가 세로
LYING_P = (0.9, BOX, coco(shoulder=60, hip=62, knee=64))         # 누움: 상체가 눕혀 있음
UPPER_ONLY = (0.9, BOX, coco(shoulder=10, hip=75, knee=80, conf=0.2))  # 엉덩이·무릎이 안 보임


def test_person_features():
    assert person_features(BOX, CROSS_LEGGED[2]) == pytest.approx({"thigh": 0.05, "torso": 0.65})
    assert person_features(BOX, UPPER_ONLY[2]) is None


@pytest.mark.parametrize("people,expected", [
    ([], (NO_DOG, 1.0)),
    ([CROSS_LEGGED], (SIT, 0.9)),
    ([SQUAT], (SIT, 0.9)),
    ([STANDING_P], (NOT_SIT, 0.9)),
    ([LYING_P], (NOT_SIT, 0.9)),
    ([UPPER_ONLY], (NOT_SIT, 0.9)),
    ([(0.5, *STANDING_P[1:]), (0.95, *SQUAT[1:])], (SIT, 0.95)),
])
def test_classify_person(people, expected):
    assert classify_person(people) == expected


def test_person_detector_reads_ultralytics_result():
    kp = SimpleNamespace(data=Seq([CROSS_LEGGED[2]]))
    result = SimpleNamespace(keypoints=kp, boxes=SimpleNamespace(conf=Seq([0.88]), xyxy=Seq([BOX])))
    det = PersonPoseDetector(model=lambda frame, **kw: [result])
    assert det.judge("frame") == (SIT, 0.88)
    empty = SimpleNamespace(keypoints=None, boxes=SimpleNamespace(conf=Seq(), xyxy=Seq()))
    assert PersonPoseDetector(model=lambda frame, **kw: [empty]).judge("frame") == (NO_DOG, 1.0)


def test_person_tracker_uses_lower_confidence():
    """시연 모드: 사람 확신도 0.7도 앉음으로 센다 (강아지 기준 0.8이면 못 센다)"""
    from feeder import config as c
    tr_person, tr_dog = SitTracker(min_conf=c.PERSON_MIN_CONFIDENCE), SitTracker()
    got_person = got_dog = False
    for i in range(30):
        t = i / c.FRAMES_PER_SEC
        got_person |= tr_person.update(t, SIT, 0.7)
        got_dog |= tr_dog.update(t, SIT, 0.7)
    assert got_person and not got_dog
