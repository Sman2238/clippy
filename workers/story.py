"""Gaming Story Mode: narration + gameplay in, one finished vertical video out. Runs inside the same job machinery as clips."""
from __future__ import annotations

import json
import logging
import re
import shutil
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from agent import memory, story, story_service
from agent.llm import LLMError
from agent.service import notify
from config.resources import detect
from config.settings import get_settings
from database.models import Clip, Narration, Video
from database.session import session_scope
from tools import footage, narration, story_quality, story_render, timeline, voice
from tools.ffmpeg import MediaError, MediaInfo, extract_wav, load_wav, read_frames
from tools.files import check_disk
from tools.specs import Word
from tools.story_specs import Moment, Shot, StoryPlan, StorySpec
from workers.pipeline import Runner

log = logging.getLogger(__name__)
STAGES = {"ingest": (0, 4), "voice": (4, 14), "words": (14, 26), "footage": (26, 52), "match": (52, 60), "render": (60, 90), "check": (90, 100)}


class StoryRunner(Runner):
    stages = STAGES

    def load_plan(self) -> StoryPlan:
        return StoryPlan.model_validate(self.job.plan["story"])

    # ------------------------------------------------ inputs

    def gather(self) -> None:
        self.videos: dict[str, Video] = {}
        for i, ref in enumerate(self.plan.videos):
            with session_scope() as s:
                v = s.scalar(select(Video).where(Video.owner == self.job.owner, Video.id == ref))
            v = v or self.fetch(ref, f"downloaded{i}")
            if v.deleted or not Path(v.path).exists():
                raise MediaError(f"The gameplay video “{v.name}” is no longer on the server.")
            self.videos[v.id] = v
            self.guard()
        self.video = next(iter(self.videos.values()))
        self._update(video_id=self.video.id)
        self.sources = {k: story_render.Source(Path(v.path), MediaInfo(v.duration, v.width, v.height, v.fps, v.has_audio, "", v.size_bytes)) for k, v in self.videos.items()}

    def speak(self) -> Narration:
        """The narration to use: the one that was sent, or the script read out by the chosen voice."""
        ref = self.plan.narration or self.state.get("narration")
        if ref:
            with session_scope() as s:
                n = s.scalar(select(Narration).where(Narration.owner == self.job.owner, Narration.id == ref))
            if n and Path(n.path).exists():
                return n
            if self.plan.narration:
                raise MediaError("The narration file is no longer on the server.")
        st, script = self.plan.style, self.plan.script
        provider, name = voice.resolve(st.voice_provider, st.voice)
        key = voice.cache_key(script, provider, name, st.voice_speed)
        with session_scope() as s:
            n = s.scalar(select(Narration).where(Narration.owner == self.job.owner, Narration.tts_key == key))
        if n is None or not Path(n.path).exists():
            report = self.progress("voice", "recording the narration")
            path = get_settings().voices / f"{key[:32]}.wav"
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.exists():
                voice.synthesize(script, path, provider, name, st.voice_speed, report, self.cancelled)
            n = story_service.register_narration(self.job.owner, path, f"{name} voice", "generated", script, (key, provider, name))
        self.checkpoint(narration=n.id)
        return n

    def listen(self, n: Narration, base: StorySpec | None) -> tuple[Path, list[Word], int]:
        """-> (tightened narration, timed words, length in frames)"""
        st = self.plan.style
        wav = self.dir / "narration.wav"
        self.progress("words", "timing every word")
        if not wav.exists():
            narration.tighten(Path(n.path), wav, st.max_pause, cancelled=self.cancelled)
        x, rate = narration.read_wav(wav)
        frames = round(len(x) / rate * st.fps)
        if "words" in self.state:
            return wav, [Word(**w) for w in self.state["words"]], frames
        if base and base.narration == n.id and base.style.max_pause == st.max_pause and base.script == self.plan.script:
            words = base.words  # corrections made last time are kept
        else:
            a16 = self.dir / "words.wav"
            extract_wav(wav, a16, cancelled=self.cancelled)
            sound = load_wav(a16)
            report = self.progress("words", "timing every word")
            words, _ = narration.time_words(sound, self.plan.script, get_settings().whisper_language, lambda t: report(t * 16000 / len(sound)), self.cancelled)
        self.checkpoint(words=[w.model_dump() for w in words])
        return wav, words, frames

    # ------------------------------------------------ footage

    def survey(self) -> list[Moment]:
        """Everything known about the gameplay. Cached per file, so the same recording is only studied once."""
        out: list[Moment] = []
        s_ = get_settings()
        for i, (vid, v) in enumerate(self.videos.items()):
            tell = self.progress("footage", f"studying gameplay {i + 1} of {len(self.videos)}" if len(self.videos) > 1 else "studying the gameplay")
            part = lambda f, i=i, tell=tell: tell((i + f) / len(self.videos))  # noqa: E731
            src = self.sources[vid]
            data = self.cached("footage:v1", lambda: footage.analyse(src.path, src.info, self.dir, lambda f: part(f * 0.7), self.cancelled), v.sha256)
            notes = None
            try:
                def look():
                    tiles = footage.tiles_for(src.path, src.info, data["moments"], self.dir)
                    return {"v": story.describe(self.llm, footage.sheets(tiles), len(tiles), s_.claude_review_effort)}
                notes = self.cached("scenes:v1", look, v.sha256)["v"]
            except LLMError as e:
                self.without_ai(e)
            part(1)
            out += footage.to_moments(vid, data, notes)
            self.guard()
        if not out:
            raise MediaError("I found no usable picture in the gameplay footage.")
        return out

    def without_ai(self, e: Exception) -> None:
        log.warning("job %s: continuing without Claude: %s", self.job.id, e)
        self.notes["ai"] = f"Claude was not available ({e}) so I matched the footage by action level only."

    # ------------------------------------------------ the edit

    def arrange(self, words: list[Word], frames: int, moments: list[Moment], base: StorySpec | None) -> StorySpec:
        if "spec" in self.state:
            return StorySpec.model_validate(self.state["spec"])
        p, st = self.plan, self.plan.style
        report = self.progress("match", "matching gameplay to the story")
        lines = timeline.phrases(words)
        same_cut = bool(base) and (base.words, base.frames, base.style.shot_seconds, base.style.fps) == (words, frames, st.shot_seconds, st.fps)
        same_footage = bool(base) and base.videos == list(self.videos) and base.seed == p.seed and base.wishes == p.wishes
        title = base.title if base else ""
        banned = list(base.banned) if base else []
        keep: dict[int, Shot] = {}
        if same_cut and same_footage:
            keep = {i: s for i, s in enumerate(base.shots) if i + 1 not in p.replace_shots}
            banned += [self.span(base.shots[i - 1]) for i in p.replace_shots]
        wanted: dict[int, list[int]] = {}
        if not same_cut or len(keep) < len(base.shots):
            try:
                found, wanted = story.match(self.llm, lines, moments, p.wishes, memory.rules_text(self.job.owner))
                title = title or found
            except LLMError as e:
                self.without_ai(e)
        report(0.8)
        cuts = [s.f0 for s in base.shots] + [frames] if same_cut else timeline.plan_cuts(words, frames, st.fps, st.shot_seconds)
        self.wanted, self.lines, self.cuts = wanted, lines, cuts
        shots = self.assign(moments, banned, keep)
        for _ in range(3):  # look at the chosen footage before rendering: black and frozen stretches go
            dull = [i for i in story_quality.dull_shots(shots, self.sources, st.fps, self.cancelled) if i not in keep]
            self.guard()
            if not dull:
                break
            banned += [self.span(shots[i]) for i in dull]
            shots = self.assign(moments, banned, {i: s for i, s in enumerate(shots) if i not in dull})
        title = title or " ".join(w.text for w in words[:7]).strip(" ,.;:") or "Story"
        spec = StorySpec(title=title[:80], style=st, videos=list(self.videos), narration=self.state["narration_id"], generated=self.state["generated"], script=p.script,
                         seed=p.seed, wishes=p.wishes, words=words, frames=frames, shots=shots, banned=banned)
        self.checkpoint(spec=spec.model_dump())
        return spec

    def assign(self, moments: list[Moment], banned: list, keep: dict[int, Shot]) -> list[Shot]:
        return timeline.assign(self.cuts, self.plan.style.fps, self.lines, moments, self.wanted, {k: v.duration for k, v in self.videos.items()}, self.plan.seed, banned, keep)

    def span(self, s: Shot) -> tuple[str, float, float]:
        return s.video, s.src, round(s.src + (s.f1 - s.f0) / self.plan.style.fps, 3)

    # ------------------------------------------------ render, check, correct

    def look_over(self, clip: Path, spec: StorySpec, rep: story_quality.StoryReport, work: Path) -> story.StoryReview | None:
        if not get_settings().qc_vision or "ai" in self.notes:
            return None
        w, h = footage.TILE
        fps, tiles, k, want = spec.style.fps, [], 0, [(s.f0 + s.f1) // 2 for s in spec.shots]
        for i, f in enumerate(read_frames(clip, width=w, height=h)):
            if k < len(want) and i == want[k]:
                tiles.append(f.copy())
                k += 1
        measured = "; ".join(f"{i.code}: {i.detail}" for i in rep.issues) or "no technical problems"
        try:
            return story.review(self.llm, footage.sheets(tiles), len(tiles), " ".join(x.text for x in spec.words), f"{measured}; {spec.frames / fps:.0f}s", get_settings().claude_review_effort)
        except LLMError as e:
            log.warning("job %s: review skipped: %s", self.job.id, e)
            return None

    def produce(self, spec: StorySpec, wav: Path, moments: list[Moment]) -> tuple[Path, StorySpec, dict, float, int]:
        """Render, measure, correct, and keep the best version."""
        s_ = get_settings()
        best = None
        limit = 1 + (s_.qc_max_corrections if s_.qc_enabled else 0)
        for attempt in range(limit):
            again = " again with corrections" if attempt else ""
            report = self.progress("render" if not attempt else "check", f"editing {len(spec.shots)} shots{again}")
            files = story_render.render_shots(spec.shots, self.sources, spec.style, self.dir / "shots", lambda f, r=report: r(f * 0.65), self.cancelled)
            out, work = self.dir / f"try{attempt}.mp4", self.dir / f"work{attempt}"
            story_render.assemble(spec.shots, files, spec.words, wav, spec.frames, spec.style, work, out, lambda f, r=report: r(0.65 + 0.35 * f), self.cancelled)
            self.guard()
            if not s_.qc_enabled:
                return out, spec, {}, 10.0, 1
            self.progress("check", "checking the result")
            rep = story_quality.check(out, spec, files, wav, work, self.cancelled)
            self.guard()
            opinion = self.look_over(out, spec, rep, work)
            replace = sorted({n - 1 for n in opinion.replace if 1 <= n <= len(spec.shots)}) if opinion else []
            score = rep.score
            if opinion:
                score = max(0.0, score - 0.25 * max(0, 7 - opinion.footage_fit) - 0.35 * max(0, 7 - opinion.readability) - min(2.0, 0.3 * len(replace)))
            quality = {"technical": rep.model_dump() | {"score": rep.score}, "review": opinion.model_dump() if opinion else None, "attempt": attempt + 1}
            if best is None or score > best[3]:
                best = (out, spec, quality, round(score, 1), attempt + 1)
            codes = {i.code: i for i in rep.issues}
            bad = sorted({*replace, *(codes["black_frames"].shots if "black_frames" in codes else [])})
            shift = rep.audio_offset if "audio_shift" in codes else 0
            if attempt + 1 == limit or (not bad and not shift):
                break
            change: dict = {}
            if bad:
                change["banned"] = [*spec.banned, *(self.span(spec.shots[i]) for i in bad)]
                self.cuts = [s.f0 for s in spec.shots] + [spec.frames]
                change["shots"] = self.assign(moments, change["banned"], {i: s for i, s in enumerate(spec.shots) if i not in bad})
            if shift:
                change["words"] = story_quality.moved(spec.words, shift)
            log.info("job %s: score %.1f, replacing shots %s, moving captions %.3f s", self.job.id, score, [i + 1 for i in bad], shift)
            spec = spec.model_copy(update=change)
        return best

    def work(self) -> str:
        self.notes: dict[str, str] = {}
        st = self.plan.style
        self.gather()
        base = None
        if self.plan.base_clip:
            with session_scope() as s:
                base = StorySpec.model_validate(s.get(Clip, self.plan.base_clip).spec["story"])
        n = self.speak()
        self.state |= {"narration_id": n.id, "generated": n.kind == "generated"}
        wav, words, frames = self.listen(n, base)
        self.wanted, self.lines = {}, timeline.phrases(words)
        moments = self.survey()
        spec = self.arrange(words, frames, moments, base)
        file, spec, quality, score, tries = self.produce(spec, wav, moments)
        clip = self.save(file, spec, quality, score, tries, n)
        pace = timeline.stats(spec.shots, st.fps)
        self.announce(clip, spec, pace)
        return self.closing(spec, quality, pace)

    def save(self, file: Path, spec: StorySpec, quality: dict, score: float, tries: int, n: Narration) -> Clip:
        check_disk()
        folder = get_settings().completed / memory.preferences(self.job.owner).get("output_folder", "") / self.job.id
        folder.mkdir(parents=True, exist_ok=True)
        final = folder / f"{re.sub(r'[^A-Za-z0-9]+', '-', spec.title).strip('-')[:60] or 'story'}.mp4"
        shutil.move(file, final)
        project = {"story": spec.model_dump(), "narration_file": n.path, "video_files": {k: {"name": v.name, "path": v.path, "sha256": v.sha256} for k, v in self.videos.items()},
                   "score": score, "quality": quality, "made_on": {"encoder": detect().video_encoder}}
        final.with_suffix(".project.json").write_text(json.dumps(project, indent=1, default=str), encoding="utf-8")
        values = dict(title=spec.title, start=0.0, end=spec.frames / spec.style.fps, candidate={}, spec={"story": spec.model_dump()}, path=str(final), size_bytes=final.stat().st_size,
                      status="done", score=score if quality else None, quality=quality, renders=tries)
        with session_scope() as s:
            return s.scalar(insert(Clip).values(id=uuid.uuid4().hex[:12], job_id=self.job.id, rank=1, **values)
                            .on_conflict_do_update(constraint="uq_clip_rank", set_=values).returning(Clip))

    def announce(self, clip: Clip, spec: StorySpec, pace: dict) -> None:
        score = f" · {clip.score:g}/10" if clip.score is not None else ""
        notify(self.job.platform, self.job.chat_id, f"{spec.title}\n{clip.end:.0f}s · {pace['shots']} shots{score} · {clip.id}", clip_id=clip.id, dedupe_key=f"clip:{clip.id}")

    def closing(self, spec: StorySpec, quality: dict, pace: dict) -> str:
        text = f"Your story “{spec.title}” is finished: {spec.frames / spec.style.fps:.0f} seconds, a cut every {pace['average']:g}s."
        if pace["reused"] > 0.1 * pace["shots"]:
            text += f" There was not enough fresh footage, so {pace['reused']} of {pace['shots']} shots reuse earlier moments with a different crop. More gameplay will fix that."
        left = [i["detail"] for i in quality.get("technical", {}).get("issues", [])]
        if left:
            text += f" Not perfect yet: {'; '.join(left)}."
        elif quality.get("review") and quality["review"]["problem"]:
            text += f" Weakest point: {quality['review']['problem']}"
        if self.notes.get("ai"):
            text += f" {self.notes['ai']}"
        return text + " Tell me what to change, for example “bigger captions” or “faster cuts”."
