"""The real speech models: local voice, Whisper and the word aligner."""
import numpy as np
import pytest

from config.settings import get_settings
from tests.game_fixture import STORY
from tools import aligner, narration, voice
from tools.ffmpeg import extract_wav, load_wav

pytestmark = pytest.mark.skipif(not aligner.available("en") or not (get_settings().models_dir / voice.LOCAL_DIR).exists(), reason="models not downloaded")


def test_words_are_timed_to_about_one_frame(voiceover, tmp_path):
    path, truth = voiceover
    extract_wav(path, tmp_path / "a.wav")
    words, lang = narration.time_words(load_wav(tmp_path / "a.wav"), STORY)
    assert lang == "en" and [w.text for w in words] == [w.text for w in truth]
    exact = [i for i in range(1, len(truth)) if truth[i].start - truth[i - 1].end > 0.2]  # phrase starts are known to the sample
    errors = [abs(words[i].start - truth[i].start) for i in exact]
    assert len(exact) >= 8 and np.mean(errors) < 0.03 and max(errors) < 0.08


def test_local_voice_says_names_slang_and_numbers(tmp_path):
    text = "Kevin found $40 and got no-scoped by xXHussXx."
    ready, extra = voice.prepare_local(text)
    assert "40 dollars" not in ready and len(extra) >= 3 and "found" in ready
    voice.synthesize(text, tmp_path / "v.wav", "local", "adam", 1.1)
    extract_wav(tmp_path / "v.wav", tmp_path / "v16.wav")
    from tools.speech import transcribe

    heard = " ".join(w.text.lower() for w in transcribe(load_wav(tmp_path / "v16.wav"), "en")[0])
    assert "kevin" in heard and "40" in heard and ("scope" in heard)
