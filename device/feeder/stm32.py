"""진짜 STM32 (USB-C 케이블, USB CDC 가상 시리얼, 한 줄에 JSON 하나).

docs/07-stm32-protocol.md 초안(2026-12-11, 범준 확인 전)대로 만들었다. 목록이 바뀌면 이 파일과
config.py의 STM32_ 숫자만 고친다. FakeStm32와 같은 함수(tank_g, bowl_g, environment, dispense, retrieve)를 가진다.
파이썬 기본 모듈(termios)만 쓴다. Pi·맥에서 돈다.

  명령  Pi → STM32  {"id":12,"cmd":"dispense","g":100}
  응답  STM32 → Pi  {"id":12,"ok":true, …} / {"id":12,"ok":false,"code":"BUSY"}
  알림  STM32 → Pi  {"event":"dispense_done","id":12,"tank_before_g":1000,"tank_after_g":902}
"""
import glob
import json
import os
import select
import termios
import time
import tty

from . import config
from .hardware import HardwareError


def find_port():
    """STM32 주소를 찾는다. Pi는 /dev/serial/by-id/… (재부팅해도 같은 이름), 맥은 /dev/cu.usbmodem…"""
    ports = sorted(glob.glob("/dev/serial/by-id/*")) or sorted(glob.glob("/dev/cu.usbmodem*"))
    stm = [p for p in ports if "stm" in p.lower()]
    if len(stm) == 1:
        return stm[0]
    if len(ports) == 1:
        return ports[0]
    if not ports:
        raise HardwareError("NO_RESPONSE", "STM32를 찾지 못했습니다. USB-C 케이블을 확인하세요")
    raise HardwareError("NO_RESPONSE", f"시리얼 장치가 여러 개입니다. --stm32 로 고르세요: {', '.join(ports)}")


class SerialLink:
    """시리얼 장치를 날것(raw)으로 열고 한 줄씩 주고받는다"""

    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(self.fd)
        attrs = termios.tcgetattr(self.fd)
        attrs[4] = attrs[5] = termios.B115200   # USB CDC는 속도를 쓰지 않지만 맞춰 둔다
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)
        termios.tcflush(self.fd, termios.TCIOFLUSH)   # 열기 전에 쌓인 줄은 버린다
        self.buf = b""

    def send(self, line):
        data = (line + "\n").encode()
        while data:
            select.select([], [self.fd], [], 1.0)
            data = data[os.write(self.fd, data):]

    def recv(self, timeout):
        """한 줄을 받는다. timeout초 안에 없으면 None"""
        end = time.monotonic() + timeout
        while b"\n" not in self.buf:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                return None
            try:
                chunk = os.read(self.fd, 512)
            except BlockingIOError:
                continue
            if not chunk:
                raise HardwareError("NO_RESPONSE", "STM32 연결이 끊어졌습니다")
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        return line.decode(errors="replace").strip()

    def close(self):
        os.close(self.fd)


class Stm32Serial:
    """급식기 본 프로그램이 부르는 진짜 STM32. 프로그램이 lock을 잡고 부르므로 한 번에 하나씩만 쓴다."""

    def __init__(self, link, log=print, clock=time.monotonic):
        self.link = link
        self.log = log
        self.clock = clock
        self.next_id = 0
        self.cache = None       # (시각, read 응답) 짧은 시간 안에 같은 값을 여러 번 묻지 않게
        self.error = None       # 따로 온 오류 알림 (id 없음)

    # ---- 주고받기 ----
    def _wait(self, match, timeout):
        """match(줄)가 참인 줄이 올 때까지 기다린다. 다른 줄은 _note로 넘긴다. 시간이 지나면 None"""
        end = self.clock() + timeout
        while (left := end - self.clock()) > 0:
            line = self.link.recv(left)
            if not line:
                continue
            try:
                msg = json.loads(line)
            except ValueError:
                self.log(f"STM32: 읽을 수 없는 줄 무시: {line[:60]}")
                continue
            if match(msg):
                return msg
            self._note(msg)
        return None

    def _note(self, msg):
        if msg.get("event") == "boot":
            self.log(f"STM32가 다시 켜졌습니다 (펌웨어 {msg.get('fw')})")
            self.cache = None
        elif msg.get("event") == "error":
            self.error = msg.get("code")
            self.log(f"STM32 오류 알림: {msg.get('code')} {msg.get('sensor', '')}".strip())

    def request(self, cmd, **values):
        """명령을 보내고 바로 오는 응답을 받는다. 응답이 없으면 같은 id로 다시 보낸다."""
        self.next_id += 1
        mid = self.next_id
        line = json.dumps({"id": mid, "cmd": cmd, **values}, separators=(",", ":"))
        for _ in range(1 + config.STM32_RETRIES):
            self.link.send(line)
            msg = self._wait(lambda m: m.get("id") == mid and "ok" in m and "event" not in m,
                             config.STM32_REPLY_SEC)
            if msg is not None:
                if not msg["ok"]:
                    raise HardwareError(msg.get("code") or "BAD_VALUE", f"{cmd} 거절")
                return mid, msg
        raise HardwareError("NO_RESPONSE", f"STM32가 {cmd}에 답하지 않습니다")

    def _until_done(self, mid, done, timeout):
        """dispense_done·retrieve_done 알림을 기다린다. 오류·재시작이면 그 줄, 시간이 지나면 None"""
        return self._wait(lambda m: m.get("event") == "boot"
                          or (m.get("id") == mid and m.get("event") in (done, "error")), timeout)

    # ---- 프로그램이 부르는 것 (FakeStm32와 같다) ----
    def hello(self):
        return self.request("hello")[1].get("fw")

    def read(self):
        now = self.clock()
        if self.cache and now - self.cache[0] < config.STM32_READ_CACHE_SEC:
            return self.cache[1]
        msg = self.request("read")[1]
        self.cache = (now, msg)
        return msg

    def tank_g(self):
        return int(self.read()["tank_g"])

    def bowl_g(self):
        return int(self.read()["bowl_g"])

    def environment(self):
        msg = self.read()
        return float(msg["temp_c"]), float(msg["hum_pct"])

    def stop(self):
        try:
            self.request("stop")
        except HardwareError as e:
            self.log(f"STM32 멈춤 명령 실패: {e}")

    def dispense(self, target_g):
        """서버에는 배출 실패 이유가 NO_OUTPUT 하나뿐이라 모든 실패를 NO_OUTPUT으로 올린다 (원래 코드는 메시지에)"""
        self.cache = None
        try:
            mid, _ = self.request("dispense", g=int(target_g))
        except HardwareError as e:
            raise HardwareError("NO_OUTPUT", f"배출 시작 못 함 ({e.code})") from e
        msg = self._until_done(mid, "dispense_done", config.STM32_DISPENSE_SEC)
        self.cache = None
        if msg is None:
            self.stop()
            raise HardwareError("NO_OUTPUT", f"{config.STM32_DISPENSE_SEC}초 안에 배출이 끝나지 않았습니다")
        if msg.get("event") == "dispense_done":
            return int(msg["tank_before_g"]), int(msg["tank_after_g"])
        raise HardwareError("NO_OUTPUT", f"배출 중 {msg.get('code') or 'STM32 재시작'}")

    def retrieve(self):
        """회수 실패는 서버 오류 코드 BOWL_POSITION_ERROR로 올린다"""
        self.cache = None
        try:
            mid, _ = self.request("retrieve")
        except HardwareError as e:
            raise HardwareError("BOWL_POSITION_ERROR", f"회수 시작 못 함 ({e.code})") from e
        msg = self._until_done(mid, "retrieve_done", config.STM32_RETRIEVE_SEC)
        self.cache = None
        if msg is None:
            self.stop()
            raise HardwareError("BOWL_POSITION_ERROR", f"{config.STM32_RETRIEVE_SEC}초 안에 회수가 끝나지 않았습니다")
        if msg.get("event") != "retrieve_done":
            raise HardwareError("BOWL_POSITION_ERROR", f"회수 중 {msg.get('code') or 'STM32 재시작'}")
