"""Download the local AI models (about 260 MB, plus Whisper on first use or with --whisper)."""
from __future__ import annotations

import hashlib
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config.settings import get_settings  # noqa: E402
from tools.aligner import MODEL_DIR as ALIGNER  # noqa: E402
from tools.speech import EMB_MODEL, SEG_MODEL  # noqa: E402
from tools.vision import FACE_MODEL  # noqa: E402
from tools.voice import LEXICON, LOCAL_DIR  # noqa: E402

HF = "https://huggingface.co/Xenova/wav2vec2-base-960h/resolve/a19f851b3d42865797e410752b4c570c871e4825"
GH = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
FILES = {
    FACE_MODEL: ("https://raw.githubusercontent.com/ShiqiYu/libfacedetection.train/master/onnx/yunet_n_640_640.onnx",
                 "25a606a145a5b6d7271ae138fbd00eba91dad8b83222ae3f2c7ecd0f4a7b0e31"),
    EMB_MODEL: (f"{GH}/speaker-recongition-models/{EMB_MODEL}", "ce2c5db3fb2c438f1d58de35577c951bc27ea0d41ef74968de4a480a1a59e39b"),
    SEG_MODEL: (f"{GH}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
                "220ad67ca923bef2fa91f2390c786097bf305bceb5e261d4af67b38e938e1079"),
    LEXICON: (f"{GH}/tts-models/{LEXICON}", "8b67ae549a465eee78f92ecb74644ad90c3c58ce65f19c68baf85878a10ef73a"),
    f"{ALIGNER}/model_quantized.onnx": (f"{HF}/onnx/model_quantized.onnx", "cd5040c147381580ed73258143dd8e0c28e800a09e74ee42ee2b3e8cb4d760a3"),
    f"{ALIGNER}/vocab.json": (f"{HF}/vocab.json", "4178db26b3c7570f6a47f14ac6a1c7b32950b8c2800fb097287e53776934f1c5"),
}
# The narrator voice is a folder: the archive is checked as a whole, then these files are taken out of it.
VOICE = (f"{GH}/tts-models/{LOCAL_DIR}.tar.bz2", "c9f0dd393615805b0bab050c340834d5e684e732aec91c0e860cd30e982c08bd")
VOICE_FILES = ("model.int8.onnx", "voices.bin", "tokens.txt", "LICENSE")


def voice(root: Path) -> None:
    dst = root / LOCAL_DIR
    if all((dst / f).exists() for f in VOICE_FILES):
        print(f"ok       {LOCAL_DIR}")
        return
    print(f"fetching {LOCAL_DIR}")
    dst.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t) / "f"
        urllib.request.urlretrieve(VOICE[0], tmp)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != VOICE[1]:
            sys.exit(f"checksum mismatch for {LOCAL_DIR}: refusing to install it")
        with tarfile.open(tmp) as tar:
            for f in VOICE_FILES:
                part = dst / f"{f}.part"
                part.write_bytes(tar.extractfile(f"{LOCAL_DIR}/{f}").read())
                part.rename(dst / f)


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
    voice(root)
    if "--whisper" in sys.argv:
        from config.resources import detect
        from faster_whisper import download_model

        model = detect().whisper_model
        print(f"fetching whisper {model}")
        download_model(model, cache_dir=str(root / "whisper"))


if __name__ == "__main__":
    main()
