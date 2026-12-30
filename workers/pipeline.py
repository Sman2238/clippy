"""Runs one job through its stages. Every completed step is checkpointed, so any restart resumes instead of starting over."""
from __future__ import annotations

import json
import logging
import re
import shutil
import socket
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from agent import analysis, memory
from agent.llm import LLM, LLMError
from agent.service import enqueue, notify, register_video, spent_line
from config.resources import detect
from config.settings import get_settings
from database.models import Analysis, Clip, Job, JobStatus, Video
from database.session import session_scope
from tools import download, ffmpeg, quality, render, speech, vision
from tools.ffmpeg import Cancelled, MediaError, MediaInfo
from tools.files import check_disk, resolve_media
from tools.specs import Candidate, EditPlan, FramingPlan, RenderStyle, Sentence, Word

log = logging.getLogger(__name__)
STAGES = {"ingest": (0, 8), "transcribe": (8, 42), "speakers": (42, 50), "visuals": (50, 58), "select": (58, 66), "clips": (66, 100)}
MIN_WORDS = 25  # fewer spoken words than this means the video is treated as speechless


class LostOwnership(RuntimeError):
    """Another worker took over this job; stop without touching its state."""


def claim(job_id: str) -> tuple[Job, str] | None:
    """Atomic hand-off: only one worker can move a job from queued to running."""
    token = f"{socket.gethostname()}:{uuid.uuid4().hex[:8]}"
    with session_scope() as s:
        job = s.scalar(update(Job).where(Job.id == job_id, Job.status == JobStatus.queued)
                       .values(status=JobStatus.running, worker=token, attempts=Job.attempts + 1, heartbeat_at=func.now(),
                               started_at=func.coalesce(Job.started_at, func.now())).returning(Job))
    return (job, token) if job else None


class Runner:
    stages = STAGES

    def __init__(self, job: Job, token: str):
        self.job, self.token = job, token
        self.plan = self.load_plan()
        self.state: dict[str, Any] = dict(job.state or {})
        self.dir = get_settings().processing / job.id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.llm = LLM(job.owner, job.id)
        self.stop = threading.Event()  # set when the job is cancelled or taken over
        self.lost = False
        self._done = threading.Event()
        self._last = (0.0, "")
        self.video: Video | None = None

    def load_plan(self):
        return EditPlan.model_validate({k: v for k, v in self.job.plan.items() if k != "rerender"})

    # ------------------------------------------------ bookkeeping

    def _update(self, **values) -> None:
        with session_scope() as s:
            if not s.execute(update(Job).where(Job.id == self.job.id, Job.worker == self.token).values(**values)).rowcount:
                raise LostOwnership(self.job.id)

    def heartbeat(self) -> None:
        """Own thread, because Whisper and ffmpeg can block the main one for minutes."""
        while not self._done.wait(3):
            try:
                with session_scope() as s:
                    row = s.execute(update(Job).where(Job.id == self.job.id, Job.worker == self.token)
                                    .values(heartbeat_at=func.now()).returning(Job.cancel_requested)).first()
                if row is None:
                    self.lost = True
                if row is None or row[0]:
                    self.stop.set()
                    return
            except Exception:  # database restarting: keep working, try again
                log.warning("heartbeat failed for %s", self.job.id, exc_info=True)

    def cancelled(self) -> bool:
        return self.stop.is_set()

    def checkpoint(self, **values) -> None:
        self.state.update(values)
        self._update(state=self.state, attempts=1)  # real progress resets the crash counter
        self.guard()

    def guard(self) -> None:
        if self.stop.is_set():
            raise LostOwnership(self.job.id) if self.lost else Cancelled("cancelled")

    def progress(self, stage: str, label: str):
        lo, hi = self.stages[stage]

        def report(frac: float) -> None:
            now = time.monotonic()
            if now - self._last[0] > 2 or label != self._last[1]:
                self._last = (now, label)
                self._update(stage=label, progress=round(lo + (hi - lo) * min(1, max(0, frac)), 1))
        report(0)
        return report

    def cached(self, kind: str, compute, sha: str | None = None) -> dict:
        """Results that depend only on file content are shared between jobs."""
        sha = sha or self.video.sha256
        with session_scope() as s:
            hit = s.scalar(select(Analysis.data).where(Analysis.sha256 == sha, Analysis.kind == kind))
        if hit is not None:
            return hit
        data = compute()
        with session_scope() as s:
            s.execute(insert(Analysis).values(sha256=sha, kind=kind, data=data).on_conflict_do_nothing())
        self.guard()
        return data

    # ------------------------------------------------ stages

    def ingest(self) -> None:
        if self.job.video_id:
            with session_scope() as s:
                self.video = s.get(Video, self.job.video_id)
            if self.video.deleted or not Path(self.video.path).exists():
                raise MediaError("The original video file is no longer on the server.")
            return
        self.video = self.fetch(self.job.source_ref)
        self._update(video_id=self.video.id)

    def fetch(self, ref: str, key: str = "downloaded") -> Video:
        """A link or server path -> a registered video. `key` names the checkpoint of its download."""
        if ref.startswith("https://"):
            report = self.progress("ingest", "downloading the video")
            path = Path(self.state[key]) if self.state.get(key) and Path(self.state[key]).exists() else None
            if path is None:
                path = download.download(ref, report, self.cancelled)
                self.checkpoint(**{key: str(path)})
            source = "url"
        else:
            self.progress("ingest", "reading the file")
            path, source = resolve_media(ref), "server"
        video = register_video(self.job.owner, path, source)
        if source == "url" and Path(video.path) != path:
            path.unlink(missing_ok=True)  # we just fetched a second copy of a file we already keep
        return video

    def audio(self):
        wav = self.dir / "audio.wav"
        if not wav.exists():
            ffmpeg.extract_wav(Path(self.video.path), wav, duration=self.video.duration, cancelled=self.cancelled)
        return ffmpeg.load_wav(wav)

    def analyse(self) -> tuple[list[Word], list[Sentence], list[tuple[float, float, int]], dict]:
        r, s_ = detect(), get_settings()
        words: list[Word] = []
        turns: list = []
        loud: list[float] = []
        if self.video.has_audio:
            report = self.progress("transcribe", "transcribing speech")
            data = self.cached(f"transcript:{r.whisper_model}:{s_.whisper_language or 'auto'}", lambda: self._transcript(report))
            words = [Word(**w) for w in data["words"]]
            loud = self.cached("loudness", lambda: {"v": vision.loudness_curve(self.audio())})["v"]
            if len(words) >= MIN_WORDS and speech.diarization_available():
                report = self.progress("speakers", "working out who is speaking")
                turns = self.cached("speakers:v1", lambda: {"v": speech.diarize(self.audio(), report)})["v"]
                speech.assign_speakers(words, turns)
        self.progress("visuals", "looking at scenes and movement")
        visual = self.cached("visuals:v1", self._visuals)
        return words, speech.build_sentences(words), [tuple(t) for t in turns], visual | {"loudness": loud}

    def _transcript(self, report) -> dict:
        words, lang = speech.transcribe_long(self.audio(), self.dir, report, self.cancelled)
        return {"language": lang, "words": [w.model_dump() for w in words]}

    def _visuals(self) -> dict:
        proxy = self.dir / "proxy.mp4"
        if not proxy.exists():
            report = self.progress("visuals", "looking at scenes and movement")
            vision.make_proxy(Path(self.video.path), proxy, width=320, fps=12, cancelled=self.cancelled)
            report(0.7)
        return {"cuts": vision.detect_cuts(proxy), "motion": vision.activity(proxy)}

    def select(self, words, sentences, sig) -> list[Candidate]:
        if "candidates" in self.state:
            return [Candidate(**c) for c in self.state["candidates"]]
        report = self.progress("select", "choosing the best moments")
        total = self.video.duration
        if len(words) < MIN_WORDS:
            cands = analysis.visual_candidates(self.plan, sig["cuts"], sig["motion"], sig["loudness"], total)
        else:
            rules = memory.rules_text(self.job.owner)
            if "shortlist" in self.state:
                cands = [Candidate(**c) for c in self.state["shortlist"]]
            else:
                cands = analysis.select_candidates(self.llm, sentences, words, self.plan, total, sig["loudness"], sig["motion"], rules)
                self.checkpoint(shortlist=[c.model_dump() for c in cands])
            report(0.6)
            cands = analysis.rank_candidates(self.llm, cands, sentences, self.plan, rules)
        if not cands:
            raise MediaError(f"I found no complete moments between {self.plan.min_seconds:g} and {self.plan.max_seconds:g} seconds in this video.")
        self.checkpoint(candidates=[c.model_dump() for c in cands])
        return cands

    # ------------------------------------------------ one clip

    def _render_once(self, c: Candidate, style: RenderStyle, words: list[Word], turns, out: Path, work: Path, report) -> tuple[FramingPlan, quality.TechnicalReport]:
        v, dur = self.video, c.end - c.start
        src = Path(v.path)
        info = MediaInfo(v.duration, v.width, v.height, v.fps, v.has_audio, "", v.size_bytes)
        rel = [(max(0, a - c.start), min(dur, b - c.start), s) for a, b, s in turns if b > c.start and a < c.end]
        framing = vision.plan_framing(src, (v.width, v.height), c.start, dur, style, work, rel, self.cancelled)
        self.guard()
        inside = [w.model_copy(update={"start": max(0, w.start - c.start), "end": min(dur, w.end - c.start)})
                  for w in words if (w.start + w.end) / 2 > c.start and (w.start + w.end) / 2 < c.end]
        ass = render.render(render.RenderRequest(src, info, c.start, dur, style, framing, inside, work, out),
                            lambda f: report(0.15 + 0.6 * f), self.cancelled)
        self.guard()
        tech = quality.check(out, dur, style, framing, ass, work, bool(inside), self.cancelled)
        return framing, tech

    def _correct(self, c: Candidate, style: RenderStyle, framing: FramingPlan, tech, review, words, sentences) -> tuple[Candidate, RenderStyle] | None:
        """Turn the findings into a concrete change, or None if there is nothing useful left to try."""
        codes = {i.code for i in tech.issues}
        new, look = c.model_copy(), style.model_copy()
        if review and c.first_sentence >= 0:
            a = review.new_first_sentence if review.new_first_sentence is not None else c.first_sentence
            b = review.new_last_sentence if review.new_last_sentence is not None else c.last_sentence
            if (a, b) != (c.first_sentence, c.last_sentence):
                r = analysis.fit(sentences, words, a, b, self.plan.min_seconds, self.plan.max_seconds, self.video.duration)
                if r:
                    new = c.model_copy(update=dict(zip(("first_sentence", "last_sentence", "start", "end"), r)))
        if new.start == c.start and "flash_at_start" in codes:
            t = c.start + framing.cuts[0] + 0.04
            first = next((w for w in words if w.end > c.start + 0.05), None)
            if first is None or t <= first.start:
                new.start = round(t, 3)
        if new.end == c.end and "flash_at_end" in codes:
            t = c.start + framing.cuts[-1] - 0.04
            last = next((w for w in reversed(words) if w.start < c.end - 0.05), None)
            if last is None or t >= last.end:
                new.end = round(t, 3)
        if "speaker_out_of_frame" in codes:
            look.framing = "blur"
        elif review and review.new_framing and review.framing < 6:
            look.framing = review.new_framing
        if review and review.new_caption_position and review.visual < 7:
            look.caption_position = review.new_caption_position
        return None if new == c and look == style else (new, look)

    def make_clip(self, rank: int, c: Candidate, words, sentences, turns, report, review: bool = True) -> Clip:
        s_ = get_settings()
        check_disk()
        folder = s_.completed / memory.preferences(self.job.owner).get("output_folder", "") / self.job.id
        work = self.dir / f"clip{rank:02d}"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        style, best, tries = self.plan.style, None, 0
        for attempt in range(1 + (s_.qc_max_corrections if s_.qc_enabled else 0)):
            tries += 1
            out = work / f"try{attempt}.mp4"
            framing, tech = self._render_once(c, style, words, turns, out, work, lambda f: report((attempt + f) / (attempt + 1.3)))
            opinion = None
            if s_.qc_enabled and review and c.first_sentence >= 0:
                sheet = vision.contact_sheet(out, c.end - c.start, work / "sheet.jpg") if s_.qc_vision else None
                measured = "; ".join(f"{i.code}: {i.detail}" for i in tech.issues) or "no technical problems"
                opinion = analysis.review_clip(self.llm, c, sentences, self.plan, sheet, measured, s_.claude_review_effort)
            score = round(max(0.0, (opinion.score if opinion else 10) - (10 - tech.score) * 0.6), 1)
            entry = {"score": score, "candidate": c, "style": style, "file": out,
                     "quality": {"technical": tech.model_dump() | {"score": tech.score}, "review": opinion.model_dump() if opinion else None,
                                 "framing": framing.mode, "attempt": attempt + 1}}
            if best is None or score > best["score"]:
                best = entry
            self.guard()
            if not s_.qc_enabled or (score >= s_.qc_min_score and not tech.issues):
                break
            change = self._correct(c, style, framing, tech, opinion, words, sentences)
            if change is None:
                break
            log.info("job %s clip %d scored %.1f, correcting", self.job.id, rank, score)
            c, style = change
        c = best["candidate"]
        ok = not s_.qc_enabled or not review or best["score"] >= s_.qc_min_score
        folder.mkdir(parents=True, exist_ok=True)
        slug = re.sub(r"[\W_]+", "-", c.title).strip("-")[:60] or "clip"
        final = folder / f"{rank:02d}-{slug}.mp4"
        shutil.move(best["file"], final)
        final.with_suffix(".json").write_text(json.dumps({"title": c.title, "source": self.video.name, "start": c.start, "end": c.end, "category": c.category,
                                                          "reason": c.reason, "score": best["score"], "quality": best["quality"], "style": best["style"].model_dump()}, indent=2, default=str))
        shutil.rmtree(work, ignore_errors=True)
        values = dict(title=c.title, start=c.start, end=c.end, candidate=c.model_dump(), spec={"style": best["style"].model_dump()}, path=str(final),
                      size_bytes=final.stat().st_size, status="done" if ok else "rejected", score=best["score"], quality=best["quality"], renders=tries)
        with session_scope() as s:
            return s.scalar(insert(Clip).values(id=uuid.uuid4().hex[:12], job_id=self.job.id, rank=rank, **values)
                            .on_conflict_do_update(constraint="uq_clip_rank", set_=values).returning(Clip))

    def deliver(self, clip: Clip) -> None:
        score = f" · {clip.score:g}/10" if clip.quality and clip.quality.get("review") else ""
        notify(self.job.platform, self.job.chat_id, f"{clip.title}\n{clip.end - clip.start:.0f}s · from {analysis.clock(clip.start)}{score} · {clip.id}",
               clip_id=clip.id, dedupe_key=f"clip:{clip.id}")

    # ------------------------------------------------ whole job

    def run_clips(self) -> str:
        words, sentences, turns, sig = self.analyse()
        cands = self.select(words, sentences, sig)
        want, handled = self.plan.clip_count, self.state.get("handled", 0)
        with session_scope() as s:
            clips = list(s.scalars(select(Clip).where(Clip.job_id == self.job.id).order_by(Clip.rank)))
        clips = [c for c in clips if c.rank <= handled]
        done = sum(c.status == "done" for c in clips)
        errors = 0
        for c in clips:  # finished before a restart but maybe not announced; the outbox drops duplicates
            if c.status == "done":
                self.deliver(c)
        for i in range(handled, len(cands)):
            if done >= want:
                break
            base = done / want
            tell = self.progress("clips", f"editing clip {done + 1} of {min(want, done + len(cands) - i)}")
            try:
                clip = self.make_clip(i + 1, cands[i], words, sentences, turns, lambda f, base=base, tell=tell: tell(base + f / want))
            except ffmpeg.FFmpegError:
                log.exception("job %s: candidate %d failed to render", self.job.id, i + 1)
                errors += 1
                if errors >= 3:
                    raise
                self.checkpoint(handled=i + 1)
                continue
            clips.append(clip)
            if clip.status == "done":
                done += 1
                self.deliver(clip)
            self.checkpoint(handled=i + 1)
        rejected = [c for c in clips if c.status == "rejected"]
        if not done and not rejected:
            raise MediaError("None of the selected moments could be rendered.")
        text = f"Job {self.job.id} is finished: {done} clip{'s' if done != 1 else ''} from “{self.video.name}”."
        if done < want:
            text += f" You asked for {want}, but no other moments were good enough."
        if rejected:
            text += (f" {len(rejected)} more scored below {get_settings().qc_min_score:g}/10, so I held them back; "
                     f"say “send clip <id>” to see them: {', '.join(c.id for c in rejected)}.")
        return text

    def run_rerender(self) -> str:
        extra = self.job.plan["rerender"]
        with session_scope() as s:
            old = s.get(Clip, extra["clip_id"])
        words, sentences, turns, _ = self.analyse()
        c = Candidate(**old.candidate)
        c.start = round(max(0.0, c.start + extra["start_shift"]), 3)
        c.end = round(min(self.video.duration, c.end + extra["end_shift"]), 3)
        if c.end - c.start < 3:
            raise MediaError("That change would leave less than 3 seconds of video.")
        if extra["start_shift"] or extra["end_shift"]:
            c.first_sentence = c.last_sentence = -1  # exact user-chosen cut points: not to be moved to sentence borders
        clip = self.make_clip(1, c, words, sentences, turns, self.progress("clips", "re-rendering the clip"), review=False)
        self.deliver(clip)
        issues = clip.quality["technical"]["issues"]
        return f"Clip {old.id} is re-rendered as {clip.id}." + (f" Note: {'; '.join(i['detail'] for i in issues)}." if issues else "")

    def work(self) -> str:
        self.ingest()
        self.guard()
        return self.run_rerender() if self.job.kind == "rerender" else self.run_clips()

    def execute(self) -> None:
        threading.Thread(target=self.heartbeat, daemon=True).start()
        try:
            check_disk()
            self.progress("ingest", "preparing")
            text = self.work()
            self._update(status=JobStatus.completed, stage="done", progress=100, finished_at=datetime.now(UTC), error=None)
            notify(self.job.platform, self.job.chat_id, f"{text}{spent_line(self.job.id)}", dedupe_key=f"done:{self.job.id}")
            shutil.rmtree(self.dir, ignore_errors=True)
        finally:
            self._done.set()

    def fail(self, message: str) -> None:
        self._update(status=JobStatus.failed, stage="failed", error=message, finished_at=datetime.now(UTC))
        parked = get_settings().failed / self.job.id
        shutil.rmtree(parked, ignore_errors=True)
        if self.dir.exists():
            shutil.move(self.dir, parked)  # keeps checkpoints for /retry
        notify(self.job.platform, self.job.chat_id, f"Job {self.job.id} failed: {message}\nUse /retry {self.job.id} to continue from the last completed step.",
               dedupe_key=f"fail:{self.job.id}:{time.time():.0f}")


def run(job_id: str) -> None:
    claimed = claim(job_id)
    if not claimed:
        log.info("job %s is not waiting; ignoring duplicate delivery", job_id)
        return
    if claimed[0].kind == "story":
        from workers.story import StoryRunner as runner
    else:
        runner = Runner
    r = runner(*claimed)
    log.info("job %s started (attempt %d)", job_id, r.job.attempts)
    try:
        r.execute()
        log.info("job %s completed", job_id)
    except LostOwnership:
        log.warning("job %s was taken over by another worker", job_id)
    except Cancelled:
        if r.lost:
            return
        r._update(status=JobStatus.cancelled, stage="cancelled", finished_at=datetime.now(UTC))
        notify(r.job.platform, r.job.chat_id, f"Job {job_id} was cancelled. Finished clips are kept.", dedupe_key=f"cancel:{job_id}:{time.time():.0f}")
    except (MediaError, LLMError, FileNotFoundError) as e:  # trying again would give the same answer
        log.warning("job %s failed: %s", job_id, e)
        r.fail(str(e))
    except Exception as e:
        log.exception("job %s crashed", job_id)
        with session_scope() as s:
            attempts = s.scalar(select(Job.attempts).where(Job.id == job_id))
        if attempts >= get_settings().job_max_attempts:
            r.fail(f"It kept failing during “{r._last[1]}” ({type(e).__name__}). Details are in the server log.")
        else:
            r._update(status=JobStatus.queued, stage="waiting to retry", worker=None)
            enqueue(job_id, countdown=15 * 2**attempts)
