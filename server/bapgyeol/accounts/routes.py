"""회원가입·로그인 API (03-api-spec 6-1, 6-2)."""
import pymysql
from flask import Blueprint

from ..common import db, timeutil
from ..common.auth import check_secret, hash_secret, issue_token
from ..common.errors import ApiError, Validator, ok
from ..common.http import body

user_bp = Blueprint("accounts", __name__)

# 없는 이메일로 로그인할 때도 bcrypt 비교 시간을 비슷하게 맞추기 위한 값
_dummy_hash = None


def _dummy():
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_secret("not-a-real-password")
    return _dummy_hash


# 1. 회원가입
@user_bp.post("/auth/signup")
def signup():
    v = Validator(body())
    email = v.string("email", max_len=255)
    if email and ("@" not in email or email.startswith("@") or email.endswith("@")):
        v.fail("email", "이메일 형식이 아님")
    password = v.string("password", min_len=8)
    if password and len(password.encode("utf-8")) > 72:
        v.fail("password", "72바이트 이하")
    name = v.string("name", max_len=50)
    device_code = v.string("device_code", max_len=32)
    v.check()

    if db.one("SELECT id FROM users WHERE email = %s", (email,)):
        raise ApiError(409, "EMAIL_EXISTS", "이미 가입한 이메일입니다.")
    device = db.one(
        "SELECT id, user_id FROM devices WHERE device_code = %s FOR UPDATE", (device_code,)
    )
    if not device:
        raise ApiError(400, "DEVICE_CODE_INVALID", "없는 급식기 코드입니다.")
    if device["user_id"] is not None:
        raise ApiError(409, "DEVICE_ALREADY_LINKED", "이미 다른 보호자와 연결된 급식기입니다.")

    now = timeutil.now()
    try:
        user_id, _ = db.execute(
            "INSERT INTO users (email, password_hash, name, created_at) VALUES (%s, %s, %s, %s)",
            (email, hash_secret(password), name, now),
        )
    except pymysql.err.IntegrityError:
        raise ApiError(409, "EMAIL_EXISTS", "이미 가입한 이메일입니다.")
    db.execute(
        "UPDATE devices SET user_id = %s, linked_at = %s WHERE id = %s",
        (user_id, now, device["id"]),
    )
    return ok({"user_id": user_id, "name": name}, 201)


# 2. 로그인
@user_bp.post("/auth/login")
def login():
    v = Validator(body())
    email = v.string("email", max_len=255)
    password = v.string("password", min_len=1)
    v.check()
    user = db.one("SELECT id, name, password_hash FROM users WHERE email = %s", (email,))
    if not user:
        check_secret(password, _dummy())
        raise ApiError(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 틀렸습니다.")
    if not check_secret(password, user["password_hash"]):
        raise ApiError(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 틀렸습니다.")
    token, expires = issue_token(user["id"])
    return ok({"token": token, "expires_in": expires, "user": {"id": user["id"], "name": user["name"]}})
