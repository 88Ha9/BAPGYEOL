"""급식기(Pi) → 서버 API 호출 (03-api-spec 7장). 인증은 X-Device-Key.

키는 화면과 로그에 찍지 않는다. 여러 스레드에서 불러도 되게 호출마다 따로 보낸다.
"""
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import requests

KST = ZoneInfo("Asia/Seoul")


def now_iso():
    return datetime.now(KST).replace(microsecond=0).isoformat()


class ApiError(Exception):
    def __init__(self, status, code, message):
        super().__init__(f"{status} {code} {message}")
        self.status, self.code = status, code


class DeviceApi:
    def __init__(self, server, device_key, timeout=10, http=requests):
        self.base = server.rstrip("/") + "/api/v1/device"
        self.headers = {"X-Device-Key": device_key}
        self.timeout = timeout
        self.http = http

    def _call(self, method, path, body=None):
        r = self.http.request(method, self.base + path, json=body, headers=self.headers, timeout=self.timeout)
        try:
            payload = r.json()
        except ValueError:
            raise ApiError(r.status_code, "BAD_RESPONSE", "JSON이 아닌 응답")
        if not payload.get("success"):
            e = payload.get("error") or {}
            raise ApiError(r.status_code, e.get("code"), e.get("message"))
        return payload["data"]

    def settings(self):
        """설정 전이면 None. 시연용 계정이면 demo가 True"""
        return self._call("GET", "/settings")

    def feed_request(self, local_reject_reason=None):
        body = {"trigger": "sit", "requested_at": now_iso(), "local_id": uuid.uuid4().hex}
        if local_reject_reason:
            body["local_reject_reason"] = local_reject_reason
        return self._call("POST", "/feed-requests", body)

    def dispense_result(self, feeding_id, before, after, fail_reason=None):
        body = {"result": "failed" if fail_reason else "ok", "tank_before_g": before,
                "tank_after_g": after, "dispensed_g": before - after}
        if fail_reason:
            body["fail_reason"] = fail_reason
        return self._call("PATCH", f"/feedings/{feeding_id}/dispense", body)

    def meal_result(self, feeding_id, eat_started_at, eat_ended_at, left_g, eaten_g=None):
        body = {"eat_started_at": eat_started_at, "eat_ended_at": eat_ended_at, "left_g": left_g}
        if eaten_g is not None:
            body["eaten_g"] = eaten_g
        return self._call("PATCH", f"/feedings/{feeding_id}/meal", body)

    def status(self, state, error_code=None):
        return self._call("POST", "/status", {"state": state, "error_code": error_code})

    def storage(self, temperature_c, humidity_pct, tank_weight_g):
        return self._call("POST", "/storage", {"temperature_c": temperature_c, "humidity_pct": humidity_pct,
                                               "tank_weight_g": tank_weight_g, "measured_at": now_iso()})
