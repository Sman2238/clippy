"""Gaming Story Mode: narration + gameplay in, one finished vertical video out. Runs inside the same job machinery as clips."""
from __future__ import annotations

import json
import logging
import re
import shutil
import uuid
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert

from agent import creator, memory, story, story_service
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
from tools.visuals import VisualError
from workers.filming import sentence_at
from workers.pipeline import Runner
from workers.studio import Studio, text_of

log = logging.getLogger(__name__)
SCENE_CROPS = ((1.0, 0.5), (1.14, 0.5), (1.05, 0.48), (1.2, 0.51))
STAGES = {"ingest": (0, 2), "write": (2, 8), "voice": (8, 16), "words": (16, 24), "visuals": (24, 40), "footage": (40, 54), "match": (54, 60), "render": (60, 90), "check": (90, 100)}


class StoryRunner(Studio, Runner):
    stages = STAGES

    def load_plan(self) -> StoryPlan:
        return StoryPlan.model_validate(self.job.plan["story"])

    # ------------------------------------------------ inputs

    def gather(self, refs: list[str]) -> None:
        self.videos: dict[str, Video] = {}
        for i, ref in enumerate(refs):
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
        if self.tale:
            return self.record(self.tale)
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
        if base and base.narration == n.id and base.style.max_pause == st.max_pause and base.script == self.script:
            words = base.words  # corrections made last time are kept
        else:
            a16 = self.dir / "words.wav"
            extract_wav(wav, a16, cancelled=self.cancelled)
            sound = load_wav(a16)
            report = self.progress("words", "timing every word")
            words, _ = narration.time_words(sound, self.script, get_settings().whisper_language, lambda t: report(t * 16000 / len(sound)), self.cancelled)
        self.checkpoint(words=[w.model_dump() for w in words])
        return wav, words, frames

    # ------------------------------------------------ footage

    def study(self, v: Video, tell) -> list[Moment]:
        """What is in one recording. Cached per file, so the same footage is only looked at once."""
        src = story_render.Source(Path(v.path), MediaInfo(v.duration, v.width, v.height, v.fps, v.has_audio, "", v.size_bytes))
        data = self.cached("footage:v1", lambda: footage.analyse(src.path, src.info, self.dir, lambda f: tell(f * 0.7), self.cancelled), v.sha256)
        if v.source.startswith(("generated:", "stock:", "scenes:")):  # made or searched for a known scene
            what = (v.card or {}).get("what", "")
            return footage.to_moments(v.id, data, [{"what": what, "kind": "gameplay", "interest": 6}] * len(data["moments"]))
        notes = None
        try:
            def look():
                tiles = footage.tiles_for(src.path, src.info, data["moments"], self.dir)
                return story.describe(self.llm, footage.sheets(tiles), len(tiles), get_settings().claude_review_effort)
            seen = self.cached("scenes:v2", look, v.sha256)
            notes = seen["v"]
            if not (v.card or {}).get("look"):
                with session_scope() as s:
                    s.execute(update(Video).where(Video.id == v.id).values(card=(v.card or {}) | seen["card"]))
        except LLMError as e:
            self.without_ai(e)
        tell(1)
        return footage.to_moments(v.id, data, notes)

    def survey(self) -> list[Moment]:
        """Everything known about the gameplay."""
        out: list[Moment] = []
        for i, v in enumerate(self.videos.values()):
            tell = self.progress("footage", f"studying footage {i + 1} of {len(self.videos)}" if len(self.videos) > 1 else "studying the footage")
            out += self.study(v, lambda f, i=i, tell=tell: tell((i + f) / len(self.videos)))
            self.guard()
        whats = self.shown(self.tale) if self.tale else []
        for k, (video, a, b) in (self.tale.spots if self.tale else {}).items():  # say what each part of a generated clip was made to show
            out = [m.model_copy(update={"what": whats[k]}) if m.video == video and a <= m.t < b else m for m in out]
        if not out:
            raise MediaError("I found no usable picture in the footage.")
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
        tale, seconds = self.tale, frames / st.fps
        when = self.when = timeline.spans(tale.sentences, words, seconds) if tale else []
        if tale and (not base or same_footage or tale.board):  # after "choose other footage" the generated clips are ordinary material
            self.spots = {k: v for k, v in tale.spots.items() if v[0] in self.videos}
        wanted: dict[int, list[int]] = self.made_for_lines(tale, when, self.made_for, moments) if tale else {}
        self.tied = set(wanted)
        if tale:
            title = title or tale.title
        if (not same_cut or len(keep) < len(base.shots)) and len(wanted) < len(lines):
            try:
                found, matched = story.match(self.llm, lines, moments, p.wishes, memory.rules_text(self.job.owner))
                title = title or found
                wanted = matched | wanted
            except LLMError as e:
                self.without_ai(e)
        report(0.8)
        cuts = [s.f0 for s in base.shots] + [frames] if same_cut else timeline.plan_cuts(words, frames, st.fps, st.shot_seconds, [(a, b, timeline.PACE[x.beat]) for x, (a, b) in zip(tale.sentences, when)] if tale else None)
        self.wanted, self.lines, self.cuts = wanted, lines, cuts
        shots = self.assign(moments, banned, keep)
        for _ in range(3):  # look at the chosen footage before rendering: black and frozen stretches go
            dull = [i for i in story_quality.dull_shots(shots, self.sources, st.fps, self.cancelled) if i not in keep and not self.is_scene(shots[i])]
            self.guard()
            if not dull:
                break
            banned += [self.span(shots[i]) for i in dull]
            shots = self.assign(moments, banned, {i: s for i, s in enumerate(shots) if i not in dull})
        if tale and len(keep) < len(shots):
            shots = [k if i in keep else d for i, (k, d) in enumerate(zip(shots, timeline.direct(shots, st.fps, tale.sentences, when)))]
        title = title or " ".join(w.text for w in words[:7]).strip(" ,.;:") or "Story"
        spec = StorySpec(title=title[:80], style=st, videos=list(self.videos), narration=self.state["narration_id"], generated=self.state["generated"], script=self.script,
                         seed=p.seed, wishes=p.wishes, words=words, frames=frames, shots=shots, banned=banned,
                         tale=tale, cues=timeline.cues(tale.sentences, when) if tale else [])
        self.checkpoint(spec=spec.model_dump())
        return spec

    def assign(self, moments: list[Moment], banned: list, keep: dict[int, Shot]) -> list[Shot]:
        if self.spots:
            scenes = bool(self.tale.board)  # composed to the edge: closer crops would cut something off, and a poor scene is made anew instead of ruled out
            keep = timeline.follow(self.cuts, self.plan.style.fps, self.when, self.spots, [] if scenes else banned, self.shown(self.tale), *([SCENE_CROPS] if scenes else [])) | keep
        return timeline.assign(self.cuts, self.plan.style.fps, self.lines, moments, self.wanted, {k: v.duration for k, v in self.videos.items()}, self.plan.seed, banned, keep, self.seen_before(), self.tied)

    def is_scene(self, s: Shot) -> bool:
        return self.videos[s.video].source.startswith("scenes:")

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
        best, moved_captions = None, False
        limit = 1 + (s_.qc_max_corrections if s_.qc_enabled else 0)
        for attempt in range(limit):
            again = " again with corrections" if attempt else ""
            report = self.progress("render" if not attempt else "check", f"editing {len(spec.shots)} shots{again}")
            files = story_render.render_shots(spec.shots, self.sources, spec.style, self.dir / "shots", lambda f, r=report: r(f * 0.65), self.cancelled)
            out, work = self.dir / f"try{attempt}.mp4", self.dir / f"work{attempt}"
            story_render.assemble(spec.shots, files, spec.words, wav, spec.frames, spec.style, work, out, lambda f, r=report: r(0.65 + 0.35 * f), self.cancelled,
                                  cues=spec.cues, clean=not spec.generated)
            self.guard()
            if not s_.qc_enabled:
                return out, spec, {}, 10.0, 1
            self.progress("check", "checking the result")
            rep = story_quality.check(out, spec, files, wav, work, self.cancelled)
            self.guard()
            opinion = self.look_over(out, spec, rep, work)
            card = story_quality.scorecard(rep, opinion, spec.tale, s_.story_min_score, spec.style.voice_provider or s_.tts_provider)
            replace = sorted({n - 1 for n in opinion.replace if 1 <= n <= len(spec.shots)}) if opinion else []
            score = rep.score
            if opinion:
                score = max(0.0, score - 0.25 * max(0, 7 - opinion.visual_quality) - 0.2 * max(0, 7 - opinion.editing) - 0.25 * max(0, 7 - opinion.footage_fit) - 0.35 * max(0, 7 - opinion.readability) - min(2.0, 0.3 * len(replace)))
            quality = {"technical": rep.model_dump() | {"score": rep.score}, "review": opinion.model_dump() if opinion else None, "attempt": attempt + 1, "scorecard": card}
            if best is None or score > best[3]:
                best = (out, spec, quality, round(score, 1), attempt + 1)
            codes = {i.code: i for i in rep.issues}
            bad = sorted({*replace, *(codes["black_frames"].shots if "black_frames" in codes else [])})
            shift = rep.audio_offset if "audio_shift" in codes else 0
            change: dict = {}
            style: dict = {}
            if "caption_look" in card["below"] and opinion and opinion.caption_height and abs(opinion.caption_height - spec.style.caption_y) >= 4 and not moved_captions:
                style["caption_y"], moved_captions = float(min(72, max(25, opinion.caption_height))), True
            if "audio_mix" in card["below"] and spec.style.music and (rep.sound.get("music_below_voice_db") or 99) < 14:
                style["music_volume"] = round(spec.style.music_volume * 0.6, 3)
            if attempt + 1 == limit or not (bad or shift or style):
                break
            if style:
                change["style"] = spec.style.model_copy(update=style)
            if spec.tale and spec.tale.board and any(self.is_scene(spec.shots[i]) for i in bad):
                try:
                    redone, moments = self.film_again(spec, bad, opinion.problem if opinion else "", attempt)
                    change |= redone
                except (LLMError, VisualError) as e:
                    log.warning("job %s: scenes stay as they are: %s", self.job.id, e)
                    if not (shift or style):
                        break
            elif bad:
                change["banned"] = [*spec.banned, *(self.span(spec.shots[i]) for i in bad)]
                self.cuts = [s.f0 for s in spec.shots] + [spec.frames]
                fresh = self.assign(moments, change["banned"], {i: s for i, s in enumerate(spec.shots) if i not in bad})
                change["shots"] = [n.model_copy(update={"move": o.move, "enter": o.enter}) for n, o in zip(fresh, spec.shots)]
            if shift:
                change["words"] = story_quality.moved(spec.words, shift)
            log.info("job %s: score %.1f, replacing shots %s, moving captions %.3f s, style %s", self.job.id, score, [i + 1 for i in bad], shift, style)
            spec = spec.model_copy(update=change)
        return best

    def film_again(self, spec: StorySpec, bad: list[int], why: str, attempt: int) -> tuple[dict, list[Moment]]:
        """New scenes for the sentences whose shots do not work; everything else stays. -> (changes to the spec, moments)"""
        fps, before, files = spec.style.fps, self.videos, self.sources
        self.when, self.tale = timeline.spans(spec.tale.sentences, spec.words, spec.frames / fps), spec.tale.model_copy(deep=True)
        self.stage_scenes(self.tale, sorted({sentence_at(self.when, spec.shots[i], fps) for i in bad}), f"A viewer said about the finished video: {why}" if why else "", f"board{attempt}")
        film = self.film(self.tale, self.when)
        self.gather([film.id, *(x for x in spec.videos if not self.videos[x].source.startswith("scenes:"))])
        self.spots, moments, mine = {k: x for k, x in self.tale.spots.items() if x[0] in self.videos}, self.survey(), list(self.videos)
        self.cuts = [s.f0 for s in spec.shots] + [spec.frames]
        fresh = self.assign(moments, spec.banned, {i: s for i, s in enumerate(spec.shots) if s.video in self.videos and i not in bad})
        self.videos, self.sources = before | self.videos, files | self.sources  # the earlier version may still win
        return {"tale": self.tale, "videos": mine, "shots": [n.model_copy(update={"move": o.move, "enter": o.enter}) for n, o in zip(fresh, spec.shots)]}, moments

    def work(self) -> str:
        self.notes: dict[str, str] = {}
        self.made_for: dict[int, list[str]] = {}
        self.tied: set[int] = set()
        self.spots: dict[int, tuple[str, float, float]] = {}  # sentence -> what was generated for it
        self.when: list[tuple[float, float]] = []
        st, p = self.plan.style, self.plan
        base = None
        if p.base_clip:
            with session_scope() as s:
                base = StorySpec.model_validate(s.get(Clip, p.base_clip).spec["story"])
        if p.brief:
            self.tale = self.invent()
            st.voice, st.voice_speed = self.state.get("voice", st.voice), self.state.get("voice_speed", st.voice_speed)
            if not st.music and "music" not in memory.story_preferences(self.job.owner):
                st.music = f"mood:{self.tale.mood}"
        else:
            self.tale = base.tale if base and p.script == base.script else None
            if not (self.tale and self.tale.board):
                self.gather(p.videos)
            for i in p.respeak if self.tale else []:
                self.tale.sentences[i - 1].take += 2  # the odd takes belong to the automatic second try
        n = self.speak()
        self.script = text_of(self.tale.sentences) if self.tale else p.script
        self.state |= {"narration_id": n.id, "generated": n.kind == "generated"}
        wav, words, frames = self.listen(n, base)
        if p.brief:
            refs, self.made_for = self.find_pictures(self.tale, frames / st.fps, timeline.spans(self.tale.sentences, words, frames / st.fps))
            self.gather(refs)
        elif self.tale and self.tale.board:
            self.gather(self.restage(self.tale, base, timeline.spans(self.tale.sentences, words, frames / st.fps), [v for v in p.videos if v not in base.videos]))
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
        project = {"story": spec.model_dump(), "narration_file": n.path, "video_files": {k: {"name": v.name, "path": v.path, "sha256": v.sha256} for k, v in self.videos.items() if k in spec.videos},
                   "score": score, "quality": quality, "made_on": {"encoder": detect().video_encoder}}
        final.with_suffix(".project.json").write_text(json.dumps(project, indent=1, default=str), encoding="utf-8")
        values = dict(title=spec.title, start=0.0, end=spec.frames / spec.style.fps, candidate={}, spec={"story": spec.model_dump()}, path=str(final), size_bytes=final.stat().st_size,
                      status="done", score=score if quality else None, quality=quality, renders=tries)
        if final.stat().st_size > (limit := getattr(get_settings(), f"{self.job.platform}_max_upload_mb", 49) * 1_000_000):
            self.progress("check", "making a copy that fits into the chat")
            story_render.small_copy(final, limit, self.cancelled)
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
        card = quality.get("scorecard")
        if card:
            marks = ", ".join(f"{story_quality.NAMES[k]} {v:g}" for k, v in card["marks"].items() if v is not None)
            if card["passed"]:
                text += f"\n\nQuality check passed (every category at least {card['minimum']:g}/10): {marks}."
            else:
                short = [story_quality.NAMES[k] for k in card["below"]]
                text += "\n\nQuality check NOT passed: " + "; ".join(x for x in (f"below {card['minimum']:g}/10 in {', '.join(short)}" if short else "",
                                                                                f"not judged: {', '.join(story_quality.NAMES[k] for k in card['unrated'])}" if card["unrated"] else "") if x) + f". Marks: {marks}."
        if card and spec.tale:
            text += " Narration, audio and caption marks are measured; whether the voice sounds natural is for you to judge."
        left = [i["detail"] for i in quality.get("technical", {}).get("issues", [])]
        if left:
            text += f" Known flaws: {'; '.join(left)}."
        elif quality.get("review") and quality["review"]["problem"]:
            text += f" Weakest point: {quality['review']['problem']}"
        if spec.tale:
            t = spec.tale
            made = {"scenes": "animated 3D scenes made for it", "generated": "generated clips", "library": "videos from your library", "stock": "licensed stock clips"}
            text += "\nPictures: " + ", ".join(f"{n} {made[k]}" for k, n in t.origins.items()) + "." if t.origins else ""
            text += "\nThis is an invented story." if t.fictional else "\nThese are meant as facts. They were checked by a second AI reading, not against sources: please verify them before you post."
            text += f"\n\nTo paste under the video:\n{t.title}\n{creator.caption(t)}"
        if self.notes.get("ai"):
            text += f"\n{self.notes['ai']}"
        return text + "\n\nTell me what to change, for example “bigger captions” or “faster cuts”."
