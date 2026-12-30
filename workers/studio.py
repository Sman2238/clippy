"""The autonomous part of a story job: invent the story, record it sentence by sentence, and find or make the pictures. Used by workers/story.py."""
from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import numpy as np
from sqlalchemy import select, update

from agent import creator, director, memory, service, story_service
from agent.llm import LLMError, check_daily_budget, record_cost
from config.settings import get_settings
from database.models import Clip, Job, Narration, Video
from database.session import session_scope
from tools import footage, visuals, voice
from tools.ffmpeg import MediaError, extract_wav, load_wav
from tools.narration import RATE, read_wav, write_wav
from tools.speech import transcribe, word_error_rate
from tools.story_specs import Moment, Sentence, Tale
from workers.filming import Filming

log = logging.getLogger(__name__)
GAP = {"reveal": 0.42, "twist": 0.45, "punchline": 0.4}  # a breath before the sentence that matters; other sentences follow after 0.2 s
TAIL = 0.8  # the last picture stays for a moment after the last word
MAX_STUDIED = 10
STYLE = {"roblox": "original toy-like blocky 3D game world, smooth plastic characters", "minecraft": "original voxel world made of cubes, soft light"}


class Studio(Filming):
    """Mixin for StoryRunner."""

    # ------------------------------------------------ story

    def invent(self) -> Tale:
        if "tale" in self.state:
            return Tale.model_validate(self.state["tale"])
        report = self.progress("write", "writing the story")
        st = self.plan.style
        provider, name = voice.resolve(st.voice_provider, st.voice or self.genre_voice())
        pace = self.state.get("words_per_second") or creator.WORDS_PER_SECOND[provider] * st.voice_speed
        tale = creator.write(self.llm, self.plan.brief, pace, memory.rules_text(self.job.owner), report, director.NOTE if self.sources_in_order()[0] == "scenes" else "")
        creator.remember(self.job.owner, self.job.id, tale)
        self.checkpoint(tale=tale.model_dump())
        return tale

    def _asked(self, origin: str) -> bool:
        wanted = self.plan.brief.visuals if self.plan.brief else None
        return not wanted or origin in wanted

    def sources_in_order(self) -> list[str]:
        """The sources that can be used now, first choice first."""
        why = visuals.problems()
        return [o for o in get_settings().visual_sources if self._asked(o) and o not in why] or [""]

    def genre_voice(self) -> str | None:
        """Each genre has its own local narrator unless the user chose one."""
        st, s = self.plan.style, get_settings()
        genre = self.plan.brief.genre if self.plan.brief else None
        return voice.GENRE_VOICES.get(genre) if (st.voice_provider or s.tts_provider) == "local" and not s.tts_voice else None

    # ------------------------------------------------ voice

    def record(self, tale: Tale) -> Narration:
        """Every sentence is its own recording, so one can be replaced without touching (or paying for) the others."""
        st = self.plan.style
        if not st.voice and (own := self.genre_voice()):
            st.voice = own
        provider, name = voice.resolve(st.voice_provider, st.voice)
        n = self._read_out(tale, provider, name)
        if self.plan.brief:  # a new story: meet the length that was asked for
            factor = n.duration / tale.seconds
            if 0.8 < factor < 1.25 and abs(factor - 1) > 0.07:
                st.voice_speed = round(min(1.5, max(0.7, st.voice_speed * min(1.13, max(0.88, factor)))), 3)
                n = self._read_out(tale, provider, name)
                factor = n.duration / tale.seconds
            if abs(factor - 1) > 0.15 and not self.state.get("rewritten"):
                words = sum(len(x.text.split()) for x in tale.sentences)
                log.info("job %s: %.0f s instead of %d s, writing again", self.job.id, n.duration, tale.seconds)
                self.state.pop("tale")
                self.checkpoint(rewritten=True, words_per_second=words / n.duration)
                self.tale = self.invent()
                return self.record(self.tale)
            self.checkpoint(voice=st.voice, voice_speed=st.voice_speed)
        return n

    def _read_out(self, tale: Tale, provider: str, name: str) -> Narration:
        folder = get_settings().voices / "lines"
        folder.mkdir(parents=True, exist_ok=True)
        report = self.progress("voice", "recording the narration")
        parts, keys = [], []
        for i, x in enumerate(tale.sentences):
            path, key = self._sentence(tale, i, provider, name, folder)
            keys.append(key)
            a = read_wav(path)[0]
            loud = np.flatnonzero(np.abs(a) > 0.012)
            a = a[max(0, loud[0] - int(0.02 * RATE)): loud[-1] + int(0.06 * RATE)].copy() if len(loud) else a
            k = min(len(a) // 4, int(0.01 * RATE))
            a[:k] *= np.linspace(0, 1, k)
            a[-k:] *= np.linspace(1, 0, k)
            parts += [np.zeros(int(GAP.get(x.beat, 0.2) * RATE), np.float32)] if parts else []
            parts.append(a)
            report((i + 1) / len(tale.sentences))
        whole = hashlib.sha256(json.dumps([keys, [x.beat for x in tale.sentences], TAIL]).encode()).hexdigest()
        with session_scope() as s:
            n = s.scalar(select(Narration).where(Narration.owner == self.job.owner, Narration.tts_key == whole))
        if n and Path(n.path).exists():
            return n
        out = get_settings().voices / f"{whole[:32]}.wav"
        write_wav(out, np.concatenate([*parts, np.zeros(int(TAIL * RATE), np.float32)]), RATE)
        return story_service.register_narration(self.job.owner, out, f"{name} voice", "generated", " ".join(x.text for x in tale.sentences), (whole, provider, name))

    def _sentence(self, tale: Tale, i: int, provider: str, name: str, folder: Path) -> tuple[Path, str]:
        """The recording of one sentence. If a second listen cannot make out the words, it is recorded once more and the clearer take wins."""
        st, x, all_ = self.plan.style, tale.sentences[i], tale.sentences
        s = get_settings()
        who, pitch = voice.character(provider, name, x.speaker)

        def take(n: int) -> tuple[Path, str]:
            key = voice.cache_key(x.text, provider, who, st.voice_speed, x.delivery, st.voice_energy, n, pitch)
            path = folder / f"{key[:40]}.wav"
            if not path.exists():
                self.guard()
                if provider != "local":
                    cost = len(x.text) / 1000 * s.tts_usd_per_1k_chars
                    check_daily_budget(cost)
                    record_cost(self.job.owner, self.job.id, "voice", voice.model_name(provider), cost)
                voice.synthesize(x.text, path, provider, who, st.voice_speed, None, self.cancelled, delivery=x.delivery, energy=st.voice_energy, take=n,
                                 before=all_[i - 1].text if i else "", after=all_[i + 1].text if i + 1 < len(all_) else "", pitch=pitch)
            return path, key

        def unclear(path: Path) -> float:
            w = self.dir / "listen.wav"
            extract_wav(path, w, cancelled=self.cancelled)
            heard, _ = transcribe(load_wav(w), s.whisper_language or "en", cancelled=self.cancelled)
            return word_error_rate(x.text, " ".join(h.text for h in heard))

        first = take(x.take)
        if not s.qc_retranscribe or not s.qc_enabled:
            return first
        known = self.state.setdefault("takes", {})
        mark = first[1][:16]
        if mark not in known:
            bad, best = unclear(first[0]), x.take
            if bad > 0.34 and unclear(take(x.take + 1)[0]) < bad - 0.1:
                best += 1
            known[mark] = best
            self.checkpoint(takes=known)
        return take(known[mark])

    # ------------------------------------------------ pictures

    def find_pictures(self, tale: Tale, seconds: float, when: list[tuple[float, float]]) -> tuple[list[str], dict[int, list[str]]]:
        """-> (video ids, {sentence: videos made or chosen for it}). Raises with a plain explanation when there is nothing to show."""
        self.when = when
        if "pictures" in self.state:
            p = self.state["pictures"]
            return p["videos"], {int(k): v for k, v in p["made_for"].items()}
        s = get_settings()
        why = visuals.problems()
        order = [o for o in s.visual_sources if self._asked(o)]
        game = visuals.game_of(tale.genre, tale.topic)
        videos: list[str] = []
        made_for: dict[int, list[str]] = {}
        got, origins = 0.0, {}
        for origin in order:
            if got >= seconds * (0.95 if origin == "stock" else 1.15) or (origin != order[0] and got >= seconds * 0.7 and origin in ("stock", "generated")):
                break
            if origin in why:
                continue
            if origin == "stock" and game and "stock" not in (self.plan.brief.visuals or []):
                why["stock"] = f"stock libraries have no {game.title()} gameplay"
                continue
            try:
                found = {"scenes": self._scenes, "generated": self._generated, "library": self._library, "stock": self._stock}[origin](tale, seconds, seconds * 1.15 - got, game, made_for)
            except (visuals.VisualError, LLMError) as e:
                log.warning("job %s: %s pictures: %s", self.job.id, origin, e)
                why[origin] = str(e)
                continue
            if not found and origin == "library":
                why["library"] = f"your footage library has no {game.title() + ' ' if game else ''}gameplay"
            for v, usable in found:
                if v.id not in videos:
                    videos.append(v.id)
                    got += usable
                    origins[origin] = origins.get(origin, 0) + 1
            self.guard()
            if origin == "scenes" and found:  # a picture for every sentence: nothing else is needed
                break
        if got < min(8, seconds * 0.4):
            raise MediaError("I have the story, but no suitable pictures for it, so I did not make a video. " + "; ".join(why.get(o, f"{o}: not enough") for o in order)
                             + f". Send me {game.title() + ' ' if game else ''}gameplay you recorded (it stays in your library), or set up one of these sources. The story is kept: /retry {self.job.id}")
        tale.origins = tale.origins if tale.board and tale.spots else origins
        self.checkpoint(tale=tale.model_dump(), pictures={"videos": videos, "made_for": {str(k): v for k, v in made_for.items()}})
        return videos, made_for

    def _keep(self, path: Path, source: str, name: str, license_: dict, card: dict) -> Video:
        v = service.register_video(self.job.owner, path, source, name)
        with session_scope() as s:
            s.execute(update(Video).where(Video.id == v.id).values(license=license_, card=card))
        return v

    def _generated(self, tale, seconds, need, game, made_for) -> list[tuple[Video, float]]:
        clips = self.state.get("clips") or self._clips(tale, seconds)
        orders: dict = self.state.setdefault("orders", {})
        self.checkpoint(clips=clips)  # a restart must want the same clips, or it would pay for others
        report = self.progress("visuals", f"generating {len(clips)} video clips")
        out, failure = [], None
        check_daily_budget(sum(c["cost"] for i, c in enumerate(clips) if str(i) not in orders))  # all or nothing: half the clips would be wasted money
        for i, c in enumerate(clips):  # order everything first: they are made at the same time
            if str(i) not in orders:
                self.guard()
                try:
                    orders[str(i)] = visuals.submit(c["prompt"], c["seconds"], f"{self.job.id}-{i}")
                except visuals.VisualError as e:  # what is ordered is paid for, so use it
                    log.warning("job %s: clip %d not ordered: %s", self.job.id, i, e)
                    failure = e
                    continue
                record_cost(self.job.owner, self.job.id, "visuals", orders[str(i)]["model"], c["cost"])
                self.checkpoint(orders=orders)  # a restart must not order (and pay) again
        for i, c in enumerate(clips):
            if not (o := orders.get(str(i))):
                continue
            first = c["spots"][0][0]
            try:
                if "video" not in o:
                    path = visuals.fetch(visuals.collect(o, self.cancelled), f"{self.job.id}-{i}.mp4", self.cancelled)
                    o["video"] = self._keep(path, f"generated:{o['model']}", path.name, {"kind": "generated for this story", "model": o["model"], "prompt": o["prompt"]},
                                            {"game": f"{tale.genre} style" if game else "", "folder": game or "", "environment": tale.look[:80], "activities": [], "look": tale.look[:80],
                                             "gameplay": True, "what": tale.sentences[first].show[:200]}).id
                    self.checkpoint(orders=orders)
            except visuals.VisualError as e:  # one failed clip does not lose the others
                log.warning("job %s: clip %d: %s", self.job.id, i, e)
                failure = e
                continue
            v = self._video(o["video"])
            for k, *spot in c["spots"]:
                made_for.setdefault(int(k), []).append(v.id)
                if spot:
                    tale.spots[int(k)] = (v.id, *spot)
            out.append((v, v.duration))
            report((i + 1) / len(clips))
        if not out and failure:
            raise failure
        return out

    def _clips(self, tale: Tale, seconds: float) -> list[dict]:
        """What to order. Kling gets a shot list with one shot per sentence; other models get one scene per clip."""
        s = get_settings()
        if s.kling_api_key:
            look = ", ".join(x for x in (STYLE.get(tale.genre), tale.look) if x)[:230]
            return visuals.storyboard([(x.show or x.text, x.beat, b - a) for x, (a, b) in zip(tale.sentences, self.when)], look)
        n = visuals.affordable(seconds)
        return [{"prompt": self._prompt(tale, list(g)), "seconds": s.video_seconds, "cost": s.video_seconds * s.video_usd_per_second, "spots": [[int(k)] for k in g]}
                for g in np.array_split(range(len(tale.sentences)), min(n, len(tale.sentences)))]

    @staticmethod
    def _prompt(tale: Tale, group: list[int]) -> str:
        """Several sentences share one clip, so it is asked to contain visible action."""
        scenes = "; then ".join(dict.fromkeys(tale.sentences[k].show.rstrip(". ") for k in group))
        style = STYLE.get(tale.genre, "")
        return f"{scenes}. Style: {', '.join(x for x in (style, tale.look) if x)}. Vertical shot, moving camera, lively action, no text, no logos, no user interface."[:1500]

    def _library(self, tale, seconds, need, game, made_for) -> list[tuple[Video, float]]:
        """The user's own gameplay. Unknown recordings are looked at once and catalogued."""
        owner = self.job.owner
        with session_scope() as s:
            known = {v.path for v in s.scalars(select(Video).where(Video.owner == owner))}
        for path, folder in visuals.library_files():
            if str(path) not in known:
                self.guard()
                try:
                    v = service.register_video(owner, path, "library", path.name)
                except MediaError as e:
                    log.warning("library file %s skipped: %s", path.name, e)
                    continue
                with session_scope() as s:
                    s.execute(update(Video).where(Video.id == v.id, Video.card.is_(None)).values(card={"folder": folder}))
        with session_scope() as s:
            all_ = list(s.scalars(select(Video).where(Video.owner == owner, ~Video.deleted, ~Video.source.like("stock:%"), ~Video.source.like("scenes:%"))))
        ordered = {o.get("video") for o in self.state.get("orders", {}).values()}  # made for this very video: not library footage
        used = self._usage()
        ranked = sorted(((f, -used.get(v.id, 0), v.created_at, v) for v in all_ if v.id not in ordered and Path(v.path).exists() and (f := visuals.fits(v.card, v.name, game))), key=lambda x: x[:3], reverse=True)
        out, total = [], 0.0
        report = self.progress("visuals", "searching your footage library")
        for i, (_, _, _, v) in enumerate(ranked[:MAX_STUDIED]):
            moments = self.study(v, lambda f: None)
            v = self._video(v.id)
            if visuals.fits(v.card, v.name, game) < (0.3 if not game else 0.5):
                continue
            usable = {(m.a, m.b) for m in moments if m.kind not in footage.UNUSABLE and m.kind == "gameplay"}
            sec = sum(b - a for a, b in usable)
            if sec > 1:
                out.append((v, sec))
                total += sec
            report((i + 1) / min(len(ranked), MAX_STUDIED))
            if total >= need * 1.6 and len(out) >= 2:
                break
        return out

    def _stock(self, tale, seconds, need, game, made_for) -> list[tuple[Video, float]]:
        report = self.progress("visuals", "searching licensed stock footage")
        with session_scope() as s:
            mine = {(v.license or {}).get("id"): v for v in s.scalars(select(Video).where(Video.owner == self.job.owner, Video.source.like("stock:%"), ~Video.deleted))}
        used = self._usage()
        out, taken, total = [], {k for k, v in mine.items() if used.get(v.id)}, 0.0
        for i, x in enumerate(tale.sentences[:24]):
            self.guard()
            for hit in visuals.stock(x.search or x.show, 1, taken) or (visuals.stock(" ".join(x.search.split()[:2]), 1, taken) if len(x.search.split()) > 2 else []):
                taken.add(hit["id"])
                v = mine.get(hit["id"])
                if not v or not Path(v.path).exists():
                    try:
                        path = visuals.fetch(hit["url"], f"{hit['id']}.mp4", self.cancelled)
                        v = self._keep(path, "stock:pexels", path.name, {"id": hit["id"], "kind": visuals.PEXELS_TERMS, "credit": hit["credit"], "page": hit["page"]},
                                       {"game": "", "environment": x.search, "activities": [], "look": "stock footage", "gameplay": False, "what": x.search})
                    except MediaError as e:
                        log.warning("job %s: stock clip %s: %s", self.job.id, hit["id"], e)
                        continue
                made_for.setdefault(i, []).append(v.id)
                if hit["credit"] not in tale.credits:
                    tale.credits.append(hit["credit"])
                out.append((v, min(v.duration, 8.0)))  # a long static view is not eight different shots
                total += min(v.duration, 8.0)
            report((i + 1) / min(24, len(tale.sentences)))
            if total > max(need, 0) * 1.6 and i >= len(tale.sentences) * 0.8:
                break
        return out

    @staticmethod
    def _video(video_id: str) -> Video:
        with session_scope() as s:
            return s.get(Video, video_id)

    # ------------------------------------------------ earlier videos

    def _recent(self, limit: int = 8) -> list[dict]:
        with session_scope() as s:
            return [x["story"] for x in s.scalars(select(Clip.spec).join(Job).where(Job.owner == self.job.owner, Job.kind == "story", Job.id != self.job.id, Clip.path.is_not(None))
                                                  .order_by(Clip.created_at.desc()).limit(limit))]

    def _usage(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for x in self._recent(30):
            for v in {sh["video"] for sh in x["shots"]}:
                out[v] = out.get(v, 0) + 1
        return out

    def seen_before(self) -> list[tuple[str, float, float]]:
        """Footage shown in recent videos; it is used again only when there is nothing fresher."""
        if "seen" not in self.state:
            mine = self.plan.base_clip
            self.checkpoint(seen=[] if mine else [(sh["video"], sh["src"], round(sh["src"] + (sh["f1"] - sh["f0"]) / x["style"]["fps"], 2)) for x in self._recent() for sh in x["shots"]])
        return [tuple(x) for x in self.state["seen"]]

    def made_for_lines(self, tale: Tale, when: list[tuple[float, float]], made_for: dict[int, list[str]], moments: list[Moment]) -> dict[int, list[int]]:
        """Clips made or chosen for a sentence go to exactly that sentence."""
        out = {}
        for ln in self.lines:
            k = next((j for j, (a, b) in enumerate(when) if a - 0.02 <= (ln.start + ln.end) / 2 < b), None)
            if k in self.spots:  # this sentence has its own shot inside a longer clip
                video, a, b = self.spots[k]
                at = a + (b - a) * min(1, max(0, ((ln.start + ln.end) / 2 - when[k][0]) / max(0.1, when[k][1] - when[k][0])))
                mine = [i for i, m in enumerate(moments) if m.video == video and m.kind not in footage.UNUSABLE]
                near = [i for i in mine if a - 0.2 <= moments[i].t <= b + 0.2] or mine
                out[ln.index] = sorted(near, key=lambda i: abs(moments[i].t - at))[:8]
            elif k in made_for:
                out[ln.index] = [i for i, m in enumerate(moments) if m.video in made_for[k] and m.kind not in footage.UNUSABLE][:8]
        return {k: v for k, v in out.items() if v}


def text_of(sentences: list[Sentence]) -> str:
    return " ".join(x.text for x in sentences)
