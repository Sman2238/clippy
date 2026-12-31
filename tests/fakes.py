"""Local HTTP servers that speak the Claude and Telegram wire formats, so the real SDKs run unmodified."""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time

from aiohttp import web


class FakeServers:
    def __init__(self) -> None:
        self.reset()
        ready = threading.Event()

        def run() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            app = web.Application(client_max_size=2**28)
            app.router.add_post("/claude/v1/messages", self.claude)
            app.router.add_post("/v1/text-to-speech/{voice}", self.speech)
            app.router.add_post("/fal/{model:test/video}", self.generate)
            app.router.add_get("/fal/req/{i}", self.generated)
            app.router.add_get("/fal/req/{i}/status", self.generated)
            app.router.add_post("/kling/text-to-video/{model}", self.kling_create)
            app.router.add_get("/kling/tasks", self.kling_tasks)
            app.router.add_get("/v1/videos/search", self.stock)
            app.router.add_post("/v1/audio/speech", self.speech)
            app.router.add_post("/bot{token}/{method}", self.telegram)
            runner = web.AppRunner(app)
            loop.run_until_complete(runner.setup())
            site = web.TCPSite(runner, "127.0.0.1", 0)
            loop.run_until_complete(site.start())
            self.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
            ready.set()
            loop.run_forever()

        threading.Thread(target=run, daemon=True).start()
        ready.wait()

    def reset(self) -> None:
        self.claude_requests: list[dict] = []
        self.chat_script: list[list[dict]] = []  # content blocks per turn
        self.reviews: list[dict] = []
        self.picks: list[dict] | None = None
        self.story_reviews: list[dict] = []
        self.voice_requests: list[tuple[str, dict, dict]] = []
        self.voice_status = 200
        self.game = "Roblox"
        self.drafts: list[dict] = []
        self.verdicts: list[dict] = []
        self.written = 0
        self.boards = 0
        self.extra_scenes: list[dict] = []
        self.video_requests: list[tuple[dict, dict]] = []
        self.video_errors: dict[int, str] = {}
        self.kling_orders: list[dict] = []
        self.kling_refusals: list[tuple[int, int]] = []
        self.kling_failed: set[str] = set()
        self.stock_queries: list[tuple[str, dict]] = []
        self.raw: list[dict] = []  # complete override responses
        self.updates: list[dict] = []
        self.sent: list[tuple[str, dict]] = []
        self.fail_methods: dict[str, int] = {}
        self._mid = 100

    # ---------------------------------------------------------------- Claude

    async def claude(self, req: web.Request) -> web.Response:
        body = await req.json()
        self.claude_requests.append(body)
        for bad in ("temperature", "top_p", "top_k", "tool_choice"):
            if bad in body:
                return web.json_response({"type": "error", "error": {"type": "invalid_request_error", "message": f"{bad} not supported"}}, status=400)
        if self.raw:
            return web.json_response(self._message(body, **self.raw.pop(0)))
        fmt = body.get("output_config", {}).get("format")
        if fmt:
            data = getattr(self, "_" + fmt["schema"]["title"].lower())(body)
            return web.json_response(self._message(body, [{"type": "text", "text": json.dumps(data)}]))
        blocks = self.chat_script.pop(0) if self.chat_script else [{"type": "text", "text": "Okay."}]
        blocks = [{"id": f"toolu_{time.time_ns()}", **b} if b["type"] == "tool_use" else b for b in blocks]
        return web.json_response(self._message(body, blocks, "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"))

    def _message(self, body, content, stop="end_turn") -> dict:
        return {"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant", "model": body["model"], "content": content, "stop_reason": stop,
                "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}

    @staticmethod
    def _text(body) -> str:
        c = body["messages"][-1]["content"]
        return c if isinstance(c, str) else "\n".join(b.get("text", "") for b in c)

    def _picks(self, body) -> dict:
        if self.picks is None:
            base = dict(category="story", hook=8, standalone=8, payoff=8, interest=8, reason="strong")
            self.picks = [dict(base, first_sentence=2, last_sentence=6, title="The $40k mistake"),
                          dict(base, first_sentence=3, last_sentence=7, title="Same story again", hook=6),
                          dict(base, first_sentence=7, last_sentence=11, title="Sell first, hire last", hook=7)]
        return {"candidates": self.picks}

    def _ranking(self, body) -> dict:
        n = [int(x) for x in re.findall(r'<candidate number="(\d+)"', self._text(body))]
        return {"ranking": [{"candidate": i, "score": 9 - i, "duplicate_of": None} for i in n]}

    def _review(self, body) -> dict:
        good = dict(hook=8, context=8, ending=8, framing=8, visual=8, problem="", new_first_sentence=None, new_last_sentence=None,
                    new_framing=None, new_caption_position=None)
        return good | (self.reviews.pop(0) if self.reviews else {})

    # ---------------------------------------------------------------- story mode

    def _scenenotes(self, body) -> dict:
        n = int(re.search(r"There are (\d+) pictures", self._text(body))[1])
        return {"scenes": [{"number": i, "what": f"scene {(i - 1) // 5 + 1}", "kind": "gameplay", "interest": 5 + i % 3} for i in range(1, n + 1)],
                "game": self.game, "environment": "a blocky city", "activities": ["running"], "look": "bright and blocky"}

    def _storymatch(self, body) -> dict:
        text = self._text(body)
        pics = [int(x) for x in re.findall(r"^(\d+) \| video", text, re.M)]
        lines = [int(x) for x in re.findall(r"^(\d+) \[", text, re.M)]
        return {"title": "The Dragon Run", "lines": [{"line": n, "pictures": [pics[(n * 7 + k * 5) % len(pics)] for k in range(4)]} for n in lines]}

    def _storyreview(self, body) -> dict:
        return dict(footage_fit=8, readability=9, replace=[], problem="", visual_quality=8, editing=9, caption_height=None) | (self.story_reviews.pop(0) if self.story_reviews else {})

    def _draft(self, body) -> dict:
        """A story with exactly the number of words that was asked for; every call tells a different one."""
        from tests.game_fixture import story_lines

        n = int(re.search(r"which is (\d+) words", self._text(body))[1])
        self.written += 1
        lines = story_lines(n, self.written)
        beats = ["setup", "build", "reveal", "build", "twist", "punchline"]
        out = dict(premise=" ".join(lines[1:3]), title=f"Story number {self.written}", description="A server nobody should have joined.", hashtags=["roblox", "#story", "gaming"], fictional="Factual" not in self._text(body)
                   and "true facts" not in self._text(body), mood="mysterious", look="snowy night, soft light",
                   sentences=[dict(text=x, show=f"scene for sentence {i + 1}", search=f"snow {i}", beat=beats[min(i, 5)], delivery="tense" if i == 2 else "neutral", speaker="man" if i == 3 else "narrator",
                                   sound={0: "whoosh", 1: "pop", 4: "impact"}.get(i)) for i, x in enumerate(lines)])
        return out | (self.drafts.pop(0) if self.drafts else {})

    def _board(self, body) -> dict:
        """Scenes for exactly the sentences that were asked for. The second call and later ones choose another place."""
        self.boards += 1
        numbers = [int(x) for x in re.search(r"for sentences ([\d, ]+):", self._text(body))[1].split(",")]
        look = dict(second="navy", skin="tan", outfit="hoodie", hair="short", hair_color="brown", hat="none", hat_color="red", extra="none", size="normal")
        actor = dict(name="leo", action="walk", face="scared", where="left", facing="right", holds=None, talks=False, label="-1")
        thing = dict(kind="door", color="red", where="right", words="Keep out", shows="", glow=False)
        return {"cast": [dict(look, name="Leo", kind="person", color="teal"), dict(look, name="zed", kind="zombie", color="purple")],
                "scenes": [dict(number=n, place=("forest", "cave", "city", "farm", "castle", "beach", "kitchen")[(self.boards - 1 + n) % 7], time="night", light="natural", weather="none", figures=[actor], things=[thing], crowd="zed" if n == 2 else "",
                                crowd_size=3, crowd_face="scared", shot="medium", move="push_in", focus="leo", happens="none", happens_to="") for n in numbers] + self.extra_scenes}

    def _verdict(self, body) -> dict:
        return dict(story=8, hook=9, climax=8, doubtful=[], unsafe="", advice="none") | (self.verdicts.pop(0) if self.verdicts else {})

    async def generate(self, req: web.Request) -> web.Response:
        self.video_requests.append((dict(req.headers), await req.json()))
        i = len(self.video_requests) - 1
        base = f"{self.url}/fal/req/{i}"
        return web.json_response({"status": "IN_QUEUE", "request_id": str(i), "status_url": base + "/status", "response_url": base})

    async def generated(self, req: web.Request) -> web.Response:
        i = int(req.match_info["i"])
        if req.path.endswith("/status"):
            return web.json_response({"status": "COMPLETED"} | ({"error": self.video_errors[i]} if i in self.video_errors else {}))
        return web.json_response({"video": {"url": f"https://media.example.com/{i}.mp4"}})

    async def kling_create(self, req: web.Request) -> web.Response:
        if self.kling_refusals:
            status, code = self.kling_refusals.pop(0)
            return web.json_response({"code": code, "message": "no"}, status=status)
        body = await req.json()
        self.kling_orders.append({"model": req.match_info["model"], "auth": req.headers["Authorization"], "id": f"k{len(self.kling_orders)}"} | body)
        return web.json_response({"code": 0, "data": {"id": self.kling_orders[-1]["id"], "status": "submitted"}})

    async def kling_tasks(self, req: web.Request) -> web.Response:
        found = [o for o in self.kling_orders if o["id"] == req.query.get("task_ids") or o["options"]["external_task_id"] == req.query.get("external_task_ids")]
        return web.json_response({"code": 0, "data": [{"id": o["id"], "external_id": o["options"]["external_task_id"], "status": "failed" if o["id"] in self.kling_failed else "succeeded",
                                                       "message": "content risk control", "outputs": [{"type": "video", "url": f"https://media.example.com/{o['id']}.mp4"}]} for o in found]})

    async def stock(self, req: web.Request) -> web.Response:
        self.stock_queries.append((req.query["query"], dict(req.headers)))
        k = len(self.stock_queries)
        return web.json_response({"videos": [{"id": k, "duration": 9, "url": f"https://www.pexels.com/video/{k}/", "user": {"name": f"Artist {k}"},
                                              "video_files": [{"file_type": "video/mp4", "width": 360, "height": 640, "link": "https://media.example.com/tiny.mp4"},
                                                              {"file_type": "video/mp4", "width": 1080, "height": 1920, "link": f"https://media.example.com/{k}.mp4"}]}]})

    async def speech(self, req: web.Request) -> web.Response:
        """Both hosted voice APIs: answers with a real MP3."""
        from tests.game_fixture import speech_mp3

        self.voice_requests.append((req.path_qs, dict(req.headers), await req.json()))
        if self.voice_status != 200:
            return web.json_response({"error": "no"}, status=self.voice_status)
        return web.Response(body=await asyncio.to_thread(speech_mp3, self.voice_requests[-1][2].get("text") or self.voice_requests[-1][2]["input"]), content_type="audio/mpeg")

    # ---------------------------------------------------------------- Telegram

    def push_message(self, text: str | None = None, user: int = 42, **extra) -> None:
        self._mid += 1
        who = {"id": user, "is_bot": False, "first_name": "T"}
        self.updates.append({"update_id": self._mid, "message": {"message_id": self._mid, "date": int(time.time()), "from": who,
                                                                 "chat": {"id": user, "type": "private"}, **({"text": text} if text else {}), **extra}})

    def push_button(self, data: str, message: dict, user: int = 42) -> None:
        self._mid += 1
        self.updates.append({"update_id": self._mid, "callback_query": {"id": "1", "from": {"id": user, "is_bot": False, "first_name": "T"},
                                                                        "chat_instance": "1", "data": data, "message": message}})

    async def telegram(self, req: web.Request) -> web.Response:
        method = req.match_info["method"]
        form = {}
        if req.content_type == "multipart/form-data":
            async for part in await req.multipart():
                form[part.name] = await part.read() if part.filename else await part.text()
        else:
            form = dict(await req.post())
        if self.fail_methods.get(method, 0) > 0:
            self.fail_methods[method] -= 1
            return web.json_response({"ok": False, "error_code": 500, "description": "Internal"}, status=500)
        if method == "getMe":
            r = {"id": 1, "is_bot": True, "first_name": "Clip", "username": "clip_bot"}
        elif method == "getUpdates":
            offset = int(form.get("offset", 0))
            for _ in range(10):
                r = [u for u in self.updates if u["update_id"] >= offset]
                if r:
                    break
                await asyncio.sleep(0.1)
        elif method == "getFile":
            r = {"file_id": form["file_id"], "file_unique_id": "u", "file_path": form["file_id"]}
        elif method in ("sendMessage", "sendVideo", "editMessageText"):
            self._mid += 1
            r = {"message_id": int(form.get("message_id", self._mid)), "date": int(time.time()), "chat": {"id": int(form["chat_id"]), "type": "private"},
                 "text": form.get("text", "")}
            self.sent.append((method, form | {"_message": r}))
        else:
            r = True
        return web.json_response({"ok": True, "result": r})

    def texts(self, method: str = "sendMessage") -> list[str]:
        return [f.get("text") or f.get("caption") or "" for m, f in self.sent if m == method]

    def wait(self, cond, timeout: float = 60, what: str = ""):
        end = time.time() + timeout
        while time.time() < end:
            if r := cond():
                return r
            time.sleep(0.2)
        raise AssertionError(f"timed out waiting for {what}; sent={[(m, (f.get('text') or f.get('caption') or '')[:80]) for m, f in self.sent][-12:]}")
