"""가입·로그인·인증 실패·권한."""
from datetime import datetime, timedelta, timezone

import jwt

from conftest import PASSWORD, add_device, make_owner


def err(r):
    body = r.get_json()
    assert body["success"] is False
    return body["error"]


def test_signup_and_login_shape(client, sql):
    add_device(sql)
    r = client.post("/api/v1/auth/signup", json={
        "email": "a@example.com", "password": PASSWORD, "name": "여은혜", "device_code": "BG-0001"})
    assert r.status_code == 201
    assert r.get_json() == {"success": True, "data": {"user_id": 1, "name": "여은혜"}}
    # 기기가 보호자와 연결된다
    assert sql("SELECT user_id, linked_at FROM devices")[0]["user_id"] == 1

    r = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD})
    d = r.get_json()["data"]
    assert r.status_code == 200
    assert d["expires_in"] == 86400 and d["user"] == {"id": 1, "name": "여은혜"} and d["token"]


def test_password_is_hashed(client, sql):
    make_owner(client, sql)
    row = sql("SELECT password_hash FROM users")[0]
    assert row["password_hash"] != PASSWORD
    assert row["password_hash"].startswith("$2b$")


def test_device_key_stored_as_sha256(client, sql, owner):
    import hashlib
    row = sql("SELECT device_key_hash FROM devices")[0]
    assert row["device_key_hash"] == hashlib.sha256(owner.key.encode()).hexdigest()
    assert owner.dev("GET", "/settings").status_code == 200


def test_signup_validation(client, sql):
    add_device(sql)
    r = client.post("/api/v1/auth/signup", json={"email": "bad", "password": "short", "name": "", "device_code": "BG-0001"})
    e = err(r)
    assert r.status_code == 400 and e["code"] == "VALIDATION_ERROR"
    assert {f["field"] for f in e["fields"]} == {"email", "password", "name"}
    # JSON이 아닌 본문
    r = client.post("/api/v1/auth/signup", data="x", content_type="text/plain")
    assert r.status_code == 400 and err(r)["code"] == "VALIDATION_ERROR"


def test_signup_errors(client, sql):
    make_owner(client, sql)  # owner@example.com + BG-0001
    add_device(sql, "BG-0002")
    body = {"password": PASSWORD, "name": "x"}
    r = client.post("/api/v1/auth/signup", json={**body, "email": "owner@example.com", "device_code": "BG-0002"})
    assert r.status_code == 409 and err(r)["code"] == "EMAIL_EXISTS"
    r = client.post("/api/v1/auth/signup", json={**body, "email": "n@example.com", "device_code": "NOPE"})
    assert r.status_code == 400 and err(r)["code"] == "DEVICE_CODE_INVALID"
    r = client.post("/api/v1/auth/signup", json={**body, "email": "n@example.com", "device_code": "BG-0001"})
    assert r.status_code == 409 and err(r)["code"] == "DEVICE_ALREADY_LINKED"
    # 실패한 가입은 사용자를 남기지 않는다
    assert len(sql("SELECT id FROM users")) == 1


def test_login_invalid_credentials(client, sql):
    make_owner(client, sql)
    for body in ({"email": "owner@example.com", "password": "wrong-password"},
                 {"email": "nobody@example.com", "password": PASSWORD}):
        r = client.post("/api/v1/auth/login", json=body)
        assert r.status_code == 401 and err(r)["code"] == "INVALID_CREDENTIALS"


def test_user_auth_failures(app, client, sql, owner):
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": owner.token}):
        r = client.get("/api/v1/status", headers=headers)
        assert r.status_code == 401 and err(r)["code"] == "UNAUTHORIZED"
    expired = jwt.encode({"sub": str(owner.user_id), "exp": datetime.now(timezone.utc) - timedelta(seconds=1)},
                         app.config["JWT_SECRET"], algorithm="HS256")
    r = client.get("/api/v1/status", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and err(r)["code"] == "UNAUTHORIZED"
    forged = jwt.encode({"sub": str(owner.user_id), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                        "other-secret-that-is-long-enough-32b", algorithm="HS256")
    r = client.get("/api/v1/status", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


def test_device_auth_failures(client, owner):
    for headers in ({}, {"X-Device-Key": "wrong"}):
        r = client.get("/api/v1/device/settings", headers=headers)
        assert r.status_code == 401 and err(r)["code"] == "UNAUTHORIZED"
    # 보호자 토큰으로는 급식기 API를 못 쓴다
    r = client.get("/api/v1/device/settings", headers={"Authorization": f"Bearer {owner.token}"})
    assert r.status_code == 401
    # 급식기 키로는 보호자 API를 못 쓴다
    r = client.get("/api/v1/status", headers={"X-Device-Key": owner.key})
    assert r.status_code == 401


def test_forbidden_other_owner(client, sql, owner, clock):
    other = make_owner(client, sql, email="other@example.com", code="BG-0002")
    owner.configure()
    fid = owner.full_meal(clock.t - timedelta(minutes=20))
    nid = owner.get("/notifications").get_json()["data"]["items"][0]["id"]

    r = other.get(f"/feedings/{fid}")
    assert r.status_code == 403 and err(r)["code"] == "FORBIDDEN"
    r = other.post(f"/notifications/{nid}/read")
    assert r.status_code == 403 and err(r)["code"] == "FORBIDDEN"
    assert other.get("/feedings").get_json()["data"]["items"] == []
    assert other.get("/notifications").get_json()["data"]["items"] == []
    # 다른 급식기의 기록에 보고할 수 없다
    r = other.dev("PATCH", f"/feedings/{fid}/dispense",
                  {"result": "ok", "tank_before_g": 1, "tank_after_g": 0, "dispensed_g": 1})
    assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND"


def test_not_found(owner):
    assert owner.get("/feedings/999").status_code == 404
    assert owner.post("/notifications/999/read").status_code == 404
    r = owner.get("/nope")
    assert r.status_code == 404 and err(r)["code"] == "NOT_FOUND"


def test_push_subscription_placeholder(owner):
    r = owner.post("/push-subscriptions", {"endpoint": "https://push.example", "keys": {"p256dh": "a", "auth": "b"}})
    assert r.status_code == 501 and err(r)["code"] == "NOT_IMPLEMENTED"
    r = owner.post("/push-subscriptions", {"endpoint": "https://push.example"})
    assert r.status_code == 400 and err(r)["code"] == "VALIDATION_ERROR"
