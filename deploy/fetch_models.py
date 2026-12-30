"""Download the local AI models (about 35 MB, plus Whisper on first use or with --whisper)."""
from __future__ import annotations

import hashlib
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config.settings import get_settings  # noqa: E402
from tools.speech import EMB_MODEL, SEG_MODEL  # noqa: E402
from tools.vision import FACE_MODEL  # noqa: E402

GH = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
FILES = {
    FACE_MODEL: ("https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/master/onnx/yunet_n_640_640.onnx",
                 "25a606a145a5b6d7271ae138fbd00eba91dad8b83222ae3f2c7ecd0f4a7b0e31"),
    EMB_MODEL: (f"{GH}/speaker-recongition-models/{EMB_MODEL}", "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
    SEG_MODEL: (f"{GH}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
                "220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079"),
}


def main() -> None:
    root = get_settings().models_dir
    for name, (url, digest) in FILES.items():
        dst = root / name
        if dst.exists() and hashlib.sha256(dst.read_bytes()).hexdigest() == digest:
            print(f"ok       {name}")
            continue
        print(f"fetching {name}")
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t) / "f"
            urllib.request.urlretrieve(url, tmp)
            data = tmp.read_bytes()
            if url.endswith(".tar.bz2"):
                with tarfile.open(tmp) as tar:
                    data = tar.extractfile(name).read()
        if hashlib.sha256(data).hexdigest() != digest:
            sys.exit(f"checksum mismatch for {name}: refusing to install it")
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    if "--whisper" in sys.argv:
        from config.resources import detect
        from faster_whisper import download_model

        model = detect().whisper_model
        print(f"fetching whisper {model}")
        download_model(model, cache_dir=str(root / "whisper"))


if __name__ == "__main__":
    main()
