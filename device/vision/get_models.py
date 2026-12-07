"""모델 파일 3개(강아지 2개는 Hugging Face, 시연용 사람 1개는 GitHub)를 device/models/에 받는다. 처음 한 번만 하면 된다.

  python -m vision.get_models        (device 폴더에서)

정해 둔 버전(revision)만 받고, 받은 파일의 SHA-256이 설정과 다르면 지운다.
best.pt·yolo11n-pose.pt는 열 때 코드가 실행될 수 있는 형식(pickle)이라, 검사한 그 파일만 쓴다.
"""
import hashlib
import sys
from pathlib import Path

from feeder import config

MODEL_DIR = Path(__file__).resolve().parent.parent / "models"


def path_of(name):
    return MODEL_DIR / name / config.MODELS[name]["file"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verified_path(name):
    """받아 둔 파일 경로. 없거나 SHA-256이 다르면 RuntimeError"""
    p = path_of(name)
    if not p.exists():
        raise RuntimeError(f"모델 파일이 없습니다: {p}\n device 폴더에서 python -m vision.get_models 를 먼저 실행하세요.")
    if sha256(p) != config.MODELS[name]["sha256"]:
        raise RuntimeError(f"모델 파일이 정해 둔 것과 다릅니다: {p}\n 지우고 python -m vision.get_models 로 다시 받으세요.")
    return p


def _download(m, p):
    """Hugging Face(repo·revision) 또는 고정 주소(url)에서 받는다."""
    if "url" in m:
        import urllib.request
        p.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(m["url"], p)
        return p
    from huggingface_hub import hf_hub_download
    return Path(hf_hub_download(m["repo"], m["file"], revision=m["revision"], local_dir=p.parent))


def main():
    for name, m in config.MODELS.items():
        p = path_of(name)
        if p.exists() and sha256(p) == m["sha256"]:
            print(f"{name}: 이미 있음 ({p})")
            continue
        got = _download(m, p)
        if sha256(got) != m["sha256"]:
            got.unlink()
            sys.exit(f"{name}: 받은 파일이 정해 둔 것과 달라 지웠습니다 ({m.get('repo') or m['url']})")
        print(f"{name}: 받음 ({got})")


if __name__ == "__main__":
    main()
