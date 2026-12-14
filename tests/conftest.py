"""테스트 공통 준비.

라즈베리파이(급식기)에서 도는 프로그램만 시험한다. 카메라·AI 판정은 진짜 카메라나 모델 없이 가짜 값으로 돈다.
서버와 MySQL 없이 돌아간다. 서버(BAPGYEOL-server) 테스트는 그 저장소에 있다.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "device"))
