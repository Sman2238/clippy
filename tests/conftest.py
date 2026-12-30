"""Tests use real PostgreSQL and Redis (deploy/dev_services.sh start), never the production database."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="auto-clipper-test-"))
from tests.fakes import FakeServers  # noqa: E402

FAKES = FakeServers()
WORKER_ID = os.environ.get("PYTEST_SUITE", "a")  # lets independent parts of the suite run side by side
DB = f"autoclipper_test_{WORKER_ID}"
REDIS_DB = 8 + "abcdefg".index(WORKER_ID)
os.environ.update({
    "DATABASE_URL": f"postgresql+psycopg://autoclipper@127.0.0.1:5440/{DB}", "REDIS_URL": f"redis://127.0.0.1:6390/{REDIS_DB}",
    "STORAGE_DIR": str(TMP / "storage"), "LOGS_DIR": str(TMP / "logs"), "ANTHROPIC_API_KEY": "test-key-not-real",
    "ANTHROPIC_BASE_URL": FAKES.url + "/claude", "TELEGRAM_BOT_TOKEN": "123456:TESTTOKEN", "TELEGRAM_API_BASE": FAKES.url,
    "TELEGRAM_ALLOWED_USERS": "42", "DISCORD_ALLOWED_USERS": "77", "DISCORD_ALLOWED_GUILDS": "9", "QC_RETRANSCRIBE": "false",
    "MIN_FREE_DISK_GB": "0.5", "LINK_SIGNING_KEY": "k" * 32, "PUBLIC_BASE_URL": "https://clips.example.com", "JOB_STALE_SECONDS": "12",
    "WORKER_CONCURRENCY": "1", "TELEGRAM_MAX_DOWNLOAD_MB": "20", "ELEVENLABS_BASE_URL": FAKES.url, "OPENAI_BASE_URL": FAKES.url, "PEXELS_BASE_URL": FAKES.url,
    "KLING_BASE_URL": FAKES.url + "/kling",
    "FAL_BASE_URL": FAKES.url + "/fal", "VISUAL_SOURCES": "library,stock,generated",  # tests/test_scenes.py switches the 3D scenes on
    "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
})


@pytest.fixture(scope="session", autouse=True)
def database():
    from config.settings import get_settings

    get_settings().ensure_dirs()
    import psycopg

    with psycopg.connect("postgresql://autoclipper@127.0.0.1:5440/postgres", autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {DB}")
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, check=True)


@pytest.fixture(autouse=True)
def clean(database):
    from sqlalchemy import text

    from agent.service import redis_client
    from config.settings import get_settings
    from database.models import Base
    from database.session import session_scope

    with session_scope() as s:
        s.execute(text("TRUNCATE " + ", ".join(t.name for t in Base.metadata.sorted_tables) + " CASCADE"))
    redis_client().flushdb()
    FAKES.reset()
    saved = get_settings().model_dump()
    yield
    for k, v in saved.items():
        setattr(get_settings(), k, v)


@pytest.fixture
def fakes():
    return FAKES


@pytest.fixture(scope="session")
def podcast():
    """(path, words, turns) of the synthetic two-person video."""
    from tests.fixture import build

    (TMP / "fx").mkdir(exist_ok=True)
    p = TMP / "fx" / "podcast.mp4"
    words, turns = build(p)
    return p, words, turns


@pytest.fixture
def video(podcast):
    """The podcast registered for owner telegram:42, with its transcript and speakers already analysed."""
    import shutil

    from agent import service
    from config.resources import detect
    from config.settings import get_settings
    from database.models import Analysis
    from database.session import session_scope

    src, words, turns = podcast
    path = get_settings().uploads / "podcast.mp4"
    if not path.exists():
        shutil.copy(src, path)
    v = service.register_video("telegram:42", path, "telegram")
    with session_scope() as s:
        s.add(Analysis(sha256=v.sha256, kind=f"transcript:{detect().whisper_model}:auto",
                       data={"language": "en", "words": [w.model_dump(exclude={"speaker"}) for w in words]}))
        s.add(Analysis(sha256=v.sha256, kind="speakers:v1", data={"v": [list(t) for t in turns]}))
    return v


@pytest.fixture(scope="session")
def game_files():
    """Two short gameplay recordings: 8 scenes, a frozen pause menu and a black stretch."""
    from tests.game_fixture import build

    d = TMP / "fx"
    d.mkdir(exist_ok=True)
    build(d / "run1.mp4", [0, 1, 2, 3], menu=True, black=True)
    build(d / "run2.mp4", [4, 5, 6, 7], fps=60)
    return d / "run1.mp4", d / "run2.mp4"


@pytest.fixture(scope="session")
def voiceover():
    """(path, words) of a spoken story with exactly known word times."""
    from tests.game_fixture import narrate

    (TMP / "fx").mkdir(exist_ok=True)
    return TMP / "fx" / "story.wav", narrate(TMP / "fx" / "story.wav")


@pytest.fixture
def gameplay(game_files):
    import shutil

    from agent import service
    from config.settings import get_settings

    out = []
    for f in game_files:
        path = get_settings().uploads / f.name
        if not path.exists():
            shutil.copy(f, path)
        out.append(service.register_video("telegram:42", path, "telegram"))
    return out


@pytest.fixture
def story_voice(voiceover, monkeypatch):
    """A registered narration; its words come from the fixture instead of Whisper (tests/test_story_speech.py covers the real thing)."""
    from agent import story_service
    from tools import narration

    path, words = voiceover
    monkeypatch.setattr(narration, "time_words", lambda x, script, *a, **k: ([w.model_copy() for w in words], "en"))
    return story_service.register_narration("telegram:42", path, "story.wav")
