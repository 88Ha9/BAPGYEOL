"""급식기가 부르는 급식 API (03-api-spec 7-2 ~ 7-4)."""
import logging

import pymysql
from flask import Blueprint, g

from ..common import db, timeutil
from ..common.auth import device_required
from ..common.errors import ApiError, Validator, ok
from ..common.http import body
from ..notifications.service import create_notification, meal_message
from ..accounts.service import pet_name_of
from ..settings.service import get_settings
from ..status.service import set_device_status
from .rules import close_stale_feedings, decide_reject_reason
from .service import feed_request_out

device_bp = Blueprint("feedings_device", __name__)
log = logging.getLogger("bapgyeol.feedings")


def _lock_device():
    """같은 급식기의 요청·보고가 동시에 들어와도 검사가 꼬이지 않도록 기기 줄을 잠근다."""
    db.one("SELECT id FROM devices WHERE id = %s FOR UPDATE", (g.device_id,))


def _get_own_feeding(feeding_id):
    row = db.one(
        "SELECT id, device_id, result, target_g, dispensed_g FROM feedings WHERE id = %s FOR UPDATE",
        (feeding_id,),
    )
    if not row or row["device_id"] != g.device_id:
        raise ApiError(404, "NOT_FOUND", "없는 기록입니다.")
    return row


# 13. 급식 요청
@device_bp.post("/feed-requests")
@device_required
def feed_request():
    v = Validator(body())
    trigger = v.choice("trigger", ("sit", "schedule"))
    requested_at = v.datetime("requested_at")
    local_id = v.string("local_id", max_len=64)
    local_reason = v.choice("local_reject_reason", ("NO_FOOD", "DEVICE_ERROR"), required=False)
    v.check()

    _lock_device()
    existing = db.one(
        "SELECT id, result, target_g, reject_reason FROM feedings WHERE device_id = %s AND local_id = %s",
        (g.device_id, local_id),
    )
    if existing:  # 같은 요청이 다시 왔다: 새로 기록하지 않고 처음 결과를 돌려준다
        return ok(feed_request_out(existing))

    close_stale_feedings(g.device_id)
    settings = get_settings(g.device_id)
    reason = decide_reject_reason(g.device_id, requested_at, local_reason, settings)
    if reason is None:
        result, target = "in_progress", settings["per_meal_g"]
    else:
        result, target = "rejected", None
    now = timeutil.now()
    try:
        fid, _ = db.execute(
            "INSERT INTO feedings (device_id, local_id, trigger_type, requested_at, result, reject_reason, "
            "target_g, created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (g.device_id, local_id, trigger, requested_at, result, reason, target, now, now),
        )
    except pymysql.err.IntegrityError:
        raise ApiError(409, "CONFLICT", "이미 처리된 요청입니다.")
    return ok({
        "allowed": reason is None,
        "feeding_id": fid,
        "amount_g": target,
        "reason": reason,
    })


# 14. 배출 결과 보고
@device_bp.patch("/feedings/<int:feeding_id>/dispense")
@device_required
def report_dispense(feeding_id):
    v = Validator(body())
    result = v.choice("result", ("ok", "failed"))
    is_ok = result == "ok"
    before = v.integer("tank_before_g", required=is_ok, min_value=0)
    after = v.integer("tank_after_g", required=is_ok, min_value=0)
    dispensed = v.integer("dispensed_g", required=is_ok, min_value=0)
    fail_reason = v.choice("fail_reason", ("NO_OUTPUT",), required=(result == "failed"))
    if before is not None and after is not None and dispensed is not None and dispensed != before - after:
        v.fail("dispensed_g", "배출 전 − 배출 후와 다름")
    v.check()

    _lock_device()
    close_stale_feedings(g.device_id)
    row = _get_own_feeding(feeding_id)
    if row["result"] != "in_progress" or row["dispensed_g"] is not None:
        raise ApiError(409, "CONFLICT", "이미 보고된 기록입니다.")

    if is_ok:
        db.execute(
            "UPDATE feedings SET tank_before_g = %s, tank_after_g = %s, dispensed_g = %s, updated_at = %s "
            "WHERE id = %s",
            (before, after, dispensed, timeutil.now(), feeding_id),
        )
    else:
        db.execute(
            "UPDATE feedings SET result = 'failed', fail_reason = %s, tank_before_g = %s, tank_after_g = %s, "
            "dispensed_g = %s, updated_at = %s WHERE id = %s",
            (fail_reason, before, after, dispensed, timeutil.now(), feeding_id),
        )
        create_notification(
            g.device_user_id, "DISPENSE_FAILED", "배출 실패",
            "사료가 나오지 않아 급식을 멈췄어요. 사료통을 확인해 주세요.", feeding_id,
        )
        # 해결될 때까지 급식은 멈춘다 (기기 상태는 error)
        set_device_status(g.device_id, "error", "DISPENSE_FAILED")
    return ok({"feeding_id": feeding_id, "result": "ok" if is_ok else "failed"})


# 15. 식사 결과 보고
@device_bp.patch("/feedings/<int:feeding_id>/meal")
@device_required
def report_meal(feeding_id):
    v = Validator(body())
    reported_eaten = v.integer("eaten_g", required=False)  # 참고값. 저장은 서버 계산값
    left = v.integer("left_g", min_value=0)
    started = v.datetime("eat_started_at", required=False)
    ended = v.datetime("eat_ended_at")
    if started and ended and ended < started:
        v.fail("eat_ended_at", "시작 시각보다 빠름")
        v.check("식사 끝 시각이 시작 시각보다 빠릅니다.")
    v.check()

    _lock_device()
    close_stale_feedings(g.device_id)
    row = _get_own_feeding(feeding_id)
    if row["result"] != "in_progress":
        raise ApiError(409, "CONFLICT", "이미 처리된 기록입니다.")
    if row["dispensed_g"] is None:
        raise ApiError(409, "CONFLICT", "배출 결과가 먼저 보고되어야 합니다.")
    # 먹은 양 = 나간 양 − 회수한 양 (서버가 계산한다. 음수면 0)
    eaten = max(0, row["dispensed_g"] - left)
    if reported_eaten is not None and reported_eaten != eaten:
        log.warning(
            "feeding %s: 기기가 보낸 eaten_g=%s, 서버 계산값=%s (dispensed_g=%s, left_g=%s) → 서버 값 저장",
            feeding_id, reported_eaten, eaten, row["dispensed_g"], left,
        )
    # 안 먹고 회수한 경우(먹은 양 0)에만 식사 시작 시각을 비울 수 있다
    if eaten > 0 and started is None:
        raise ApiError(400, "VALIDATION_ERROR", "식사 시작 시각이 필요합니다.",
                       [{"field": "eat_started_at", "reason": "필수값"}])

    db.execute(
        "UPDATE feedings SET result = 'done', eat_started_at = %s, eat_ended_at = %s, eaten_g = %s, "
        "left_g = %s, updated_at = %s WHERE id = %s",
        (started, ended, eaten, left, timeutil.now(), feeding_id),
    )
    nid = create_notification(
        g.device_user_id, "MEAL_DONE", "식사 완료", meal_message(ended, eaten, pet_name_of(g.device_user_id)), feeding_id,
    )
    return ok({"feeding_id": feeding_id, "notification_id": nid})
