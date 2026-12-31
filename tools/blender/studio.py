"""Films scene descriptions with Blender: `python studio.py job.json`.

A job is {"out": folder, "size": [w, h], "fps": 24, "cast": {name: look}, "shots": [description, ...]}. The descriptions are the agent's own
(`tools/scenes.clean`): place, time, weather, who does what where, camera shot and movement. Everything else is decided here: exact
positions, the way somebody walks, which animation follows which, where the camera stands. The job is data; nothing in it is run.
"""
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402

import sets  # noqa: E402
from character import FACES, Character  # noqa: E402
from moves import ACTIONS, MOVES, SPEED, ease, mix  # noqa: E402

SPOTS = {"center": (0, 0), "left": (-2.5, 0), "right": (2.5, 0), "back": (0, 4), "back_left": (-3.8, 4), "back_right": (3.8, 4), "far": (0, 9), "front_left": (-2.1, -2.6), "front_right": (2.1, -2.6)}
FACE = {"evil": "angry", "asleep": "laughing", "loving": "happy", "crying": "sad"}
VIEW = {"wide": 12.5, "medium": 7.6, "close": 3.7, "extreme": 2.5, "low": 7.0, "high": 8.5, "over_shoulder": 6.0}  # height of the picture at the subject, in blocks
FOV = math.radians(36)
FADE = .22  # seconds from one move to the next


def forward(turn):
    return Vector((math.sin(turn), -math.cos(turn), 0))


def act(who, plan, shot, first, fps):
    """Bakes one figure's part of a shot into keyframes. Returns a function: seconds -> where the figure is."""
    n, seconds = round(shot["seconds"] * fps), shot["seconds"]
    spot, others = Vector((*SPOTS[plan["where"]], 0)), plan["others"]
    facing = plan["facing"]
    turn = {"camera": .12 if spot.x < 0 else -.12 if spot.x > 0 else 0, "left": -math.pi / 2, "right": math.pi / 2, "away": math.pi}.get(facing, 0)
    if facing == "other" and others:
        d = others[0] - spot
        turn = math.atan2(d.x, -d.y)
        turn -= .45 * math.copysign(1, turn) if .8 < abs(turn) < 2.4 else 0  # a little towards the camera, so the face stays visible
    move = ACTIONS.get(plan["action"], "idle")
    if move == "idle" and plan["talks"]:
        move = "talk"
    parts, spin = [(0.0, move)], None
    if plan["event"] == "turn_around":
        spin = min(seconds * .3, 1.0)
        parts = [(0.0, "idle"), (spin, "turn"), (spin + .7, move if move != "turn" else "idle")]
    if plan["event"] == "appear" or plan["event"] == "jump":
        parts = [(0.0, move), (min(seconds * .3, .8), "jump")]
    speed = SPEED.get(move, 0) * who.scale * (.6 if plan["action"] == "sneak" else 1)

    def at(t):
        a = turn + (math.pi * ease(t, spin, spin + .6) if spin is not None else 0)
        return spot + forward(turn) * speed * (t - seconds * .6), a

    phase = plan["index"] * .37
    for i in range(n + 1):
        t = i / fps
        k = max(j for j, (t0, _) in enumerate(parts) if t >= t0)
        t0, name = parts[k]
        pose = MOVES[name](t - t0 + (phase if name not in ("wave", "point", "turn") else 0), plan["index"])
        if k and t - t0 < FADE:
            before = parts[k - 1]
            pose = mix(MOVES[before[1]](t - before[0] + phase, plan["index"]), pose, ease(t - t0, 0, FADE))
        p, a = at(t)
        who.place(p.x, p.y, a, first + i)
        who.pose(pose, first + i)
        blink = (t + 1.3 + phase) % 3.1 < .11
        mouth, opening = None, 1.0
        if plan["talks"] and t < seconds - .15:
            loud = .5 + .5 * math.sin(t * 21 + phase) * math.sin(t * 7.3 + 1)
            mouth = "talk" if plan["face"] in ("happy", "laughing", "neutral") else "o"  # nobody tells sad news with a grin
            mouth, opening = (mouth, round(.4 + .7 * loud, 1)) if loud > .3 else ("flat", 1.0)
        who.express(plan["face"], first + i, blink, mouth, opening)
    for hidden, f in ((False, first), (True, first + n)):
        for o in who.rig.children:
            o.hide_render = hidden
            o.keyframe_insert("hide_render", frame=f)
    return at


def aim(shot, cast, plans, tracks, first, fps):
    """Chooses where the camera stands for this shot, and moves it."""
    names = list(plans)
    near = [k for k in names if not k[-1].isdigit()] or names  # not the crowd
    main = shot["focus_name"] if shot["focus_name"] in plans else names[0] if names else None
    kind, move, seconds = shot["shot"], shot["move"], shot["seconds"]
    n = round(seconds * fps)
    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    bpy.context.scene.collection.objects.link(cam)
    cam.data.sensor_fit, cam.data.angle = "VERTICAL", FOV
    size = cast[main].scale if main else 1
    side = -1 if shot["seed"] % 2 else 1
    if kind in ("close", "extreme") and plans.get(main, {}).get("action") in ("walk", "run", "jump", "dance", "sneak"):
        kind = "medium"  # whoever moves with the whole body is shown whole
    view = VIEW[kind] * (size if kind in ("close", "extreme") else max(.8, size))
    if kind == "medium" and any(plans[k]["action"] in ("wave", "show") for k in near):
        view *= 1.14  # room for the hand
    group = [tracks[k](seconds * .5)[0] for k in near] if kind in ("wide", "medium", "low") else []
    turn = tracks[main](seconds * .75)[1] if main else 0
    angle = {"wide": .1, "medium": .3, "close": .28, "extreme": .12, "low": .3, "high": .25, "over_shoulder": .35}[kind] * side
    if main and .4 < abs(turn) < 2.7:
        angle = math.copysign(min(.75, abs(turn) * .5), turn)  # go to the side somebody looks to
    lift = {"wide": .2, "medium": .1, "close": .03, "extreme": .0, "low": -.2, "high": .5, "over_shoulder": .1}[kind]
    behind = None
    if kind == "over_shoulder" and main:
        o = next((k for k in names if k != main), None)
        behind = (o or main, None if o else main)

    def centre(t):
        if not main:
            return Vector((0, 0, 2.5)), view
        p = tracks[main](t)[0]
        leap = 1.0 if kind not in ("close", "extreme") and any(plans[k]["action"] in ("jump", "cheer", "dance") for k in near) else 0
        z = {"wide": 4.3, "close": 4.42, "extreme": 4.55, "low": 3.0}.get(kind, 2.85) * size
        if plans[main]["action"] == "sit":
            z -= .3 * size
        if len(group) > 1:
            xs, ys = [q.x for q in group], [q.y for q in group]
            c = Vector(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, z))
            if kind == "low":
                c = c.lerp(Vector((p.x, p.y, z)), .5)
            c.z += .5 * leap * (kind != "wide")
            return c, max(view + leap, (max(xs) - min(xs) + 4.6) * 16 / 9 * (.92 if kind != "low" else .7))
        if leap:  # room to jump
            return Vector((p.x, p.y, z + (.7 if kind != "wide" else 0) * size)), view * (1.3 if kind != "wide" else 1)
        return Vector((p.x, p.y, z)), view

    for i in range(n + 1):
        t = i / fps
        k, u = t / max(seconds, .1), ease(t, -.3 * seconds, 1.3 * seconds) * 1.3 - .15
        look, high = centre(t)
        a, e, dist, shift = angle, lift, high / 2 / math.tan(FOV / 2), 0.0
        if move == "push_in":
            dist *= 1.08 - .16 * u
        elif move == "pull_back":
            dist *= .92 + .2 * u
        elif move == "slide":
            shift = (k - .5) * high * .16 * side
        elif move == "orbit":
            a += (k - .5) * .5 * side
        elif move == "rise":
            e += .22 * (k - .5)
        else:
            dist *= 1.02 - .04 * u
        eye = look + Vector((math.sin(a) * math.cos(e) * dist + shift, -math.cos(a) * math.cos(e) * dist, math.sin(e) * dist))
        if behind:  # look past one figure's shoulder at the other, or at what it sees
            p, q = tracks[behind[0]](t)
            to = tracks[main](t)[0] - p if behind[1] is None else forward(q) * 12
            to.z = 0
            ahead, right = to.normalized(), Vector((to.y, -to.x, 0)).normalized()
            s = cast[behind[0]].scale
            eye = p - ahead * (6.8 - .7 * u) * s + right * 1.7 * side * s + Vector((0, 0, 5.4 * s))
            look = p + to + Vector((0, 0, 3.6 * (size if behind[1] is None else 1))) - right * .1 * side
        eye.z = max(.45, eye.z)
        if move == "shake":
            eye += Vector((math.sin(t * 47), 0, math.sin(t * 39 + 1))) * .05
            look = look + Vector((math.sin(t * 41 + 2), 0, math.sin(t * 53))) * .05
        cam.location = eye
        cam.rotation_euler = (look - eye).to_track_quat("-Z", "Y").to_euler()
        for path in ("location", "rotation_euler"):
            cam.keyframe_insert(path, frame=first + i)
        d = cam.data.dof
        d.use_dof, d.focus_distance = True, (look - eye).length
        d.keyframe_insert("focus_distance", frame=first + i)
        d.aperture_fstop = .22 if kind != "wide" else .4
    m = bpy.context.scene.timeline_markers.new(f"shot {first}", frame=first)
    m.camera = cam
    return cam


def prepare(shot):
    """The agent's description -> plans for each figure."""
    figures = [f for f in shot["figures"]]
    if crowd := shot.get("crowd"):  # neighbours in a half circle behind
        n = min(6, crowd["count"])  # a small town
        for i in range(n):
            x, name = (i - (n - 1) / 2) * 2.3, f"{crowd['name']} {i + 1}"
            SPOTS[name] = (x, 4.6 + abs(x) * -.12 + (i % 2) * 1.1)
            figures.append({**crowd, "name": name, "where": name, "facing": "camera", "talks": False, **NEIGHBOURS[i]})
    plans = {}
    spots = {f["name"]: Vector((*SPOTS[f["where"]], 0)) for f in figures}
    kind, on = shot["event"]["kind"], shot["event"]["on"]
    for i, f in enumerate(figures):
        plans[f["name"]] = {**f, "index": i, "others": [p for k, p in spots.items() if k != f["name"]], "event": kind if on == f"figure:{i}" else "", "face": f["face"] if f["face"] in FACES else FACE.get(f["face"], "neutral")}
    if shot["shot"] == "over_shoulder" and len(figures) == 1:
        plans[figures[0]["name"]]["facing"] = "away"
    where, _, i = shot["focus"].partition(":")
    shot["focus_name"] = figures[int(i)]["name"] if where == "figure" else ""
    return plans


NEIGHBOURS = [dict(color=c, second=t, outfit=o, hair=h, hair_color=k, skin=s, size=z) for c, t, o, h, k, s, z in (
    ("green", "brown", "hoodie", "short", "black", "brown", "normal"), ("purple", "purple", "dress", "long", "red", "light", "normal"), ("blue", "gray", "shirt", "bun", "blond", "light", "small"),
    ("orange", "navy", "coat", "spiky", "black", "tan", "normal"), ("teal", "black", "shirt", "none", "white", "dark", "big"), ("pink", "blue", "hoodie", "long", "brown", "tan", "small"))]


def look_of(f):
    """The agent's words for a figure -> the options of the base character."""
    outfit = {"hoodie": "hoodie", "sweater": "hoodie", "pajamas": "hoodie", "suit": "jacket", "coat": "jacket", "uniform": "jacket", "dress": "dress"}.get(f["outfit"], "shirt")
    style = {"spiky": "spiky", "curly": "messy", "short": "messy", "long": "long", "ponytail": "long", "bun": "neat", "none": "none"}[f["hair"]]
    return {"skin": f["skin"], "shirt": f["color"], "trousers": f["second"], "shoes": f.get("shoes", "white"), "hair": style, "hair_color": f["hair_color"], "outfit": outfit, "size": f["size"]}


def set_keys():
    """Every frame is written out, so nothing may be blended in between: faces switch at once. Only snow glides."""
    for action in bpy.data.actions:
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    glide = bag.slot.name_display.startswith("flake")
                    for c in bag.fcurves:
                        c.keyframe_points.foreach_set("interpolation", [1 if glide and c.data_path == "location" else 0] * len(c.keyframe_points))
                        c.update()


def settings(size, fps, samples):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = *size, 100
    sc.render.fps = fps
    sc.render.image_settings.file_format, sc.render.image_settings.quality = "JPEG", 94
    sc.render.use_motion_blur = False
    sc.view_settings.view_transform, sc.view_settings.look = "Standard", "None"
    e = sc.eevee
    e.taa_render_samples, e.use_raytracing, e.use_shadows = samples, False, True
    e.shadow_ray_count, e.shadow_step_count, e.shadow_resolution_scale = 1, 2, .5
    e.use_volumetric_shadows = False
    e.shadow_pool_size, sc.world.probe_resolution, sc.world.sun_threshold = "16", "128", 0  # small buffers: most of a frame's time went there
    e.bokeh_max_size, e.use_bokeh_jittered = 40, False
    return sc


def main(job):
    started = time.time()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    fps, shots = job["fps"], job["shots"]
    first_shot = shots[0]
    if any((s["place"], s["time"], s["weather"] == "snow") != (first_shot["place"], first_shot["time"], first_shot["weather"] == "snow") for s in shots):
        raise SystemExit("one job films in one place at one time of day")
    sets.build(first_shot["place"], first_shot["time"], first_shot["weather"])
    sc = settings(job["size"], fps, job.get("samples", 1))
    cast, frame, missing = {}, 1, set()
    for shot in shots:
        plans = prepare(shot)
        for name, p in plans.items():
            if name not in cast:
                cast[name] = Character(name, job.get("cast", {}).get(name) or look_of(p))
                for o in cast[name].rig.children:
                    o.hide_render = True
                    o.keyframe_insert("hide_render", frame=0)
        last = frame + round(shot["seconds"] * fps) - 1
        tracks = {name: act(cast[name], p, shot, frame, fps) for name, p in plans.items()}
        things = [(t["kind"], t["color"], *SPOTS[t["where"]]) for t in shot["things"]]
        things = [t for t in things if t[0] not in ("chair", "sofa")] + [("bench", "brown", *SPOTS[p["where"]]) for p in plans.values() if p["action"] == "sit"]
        for kind, color, x, y in things:
            made = sets.thing(kind, color, x, y + (.1 if kind == "bench" else 0))
            if not made:
                missing.add(kind)
            for o in made or []:
                for f, hidden in ((0, True), (frame, False), (last + 1, True)):
                    o.hide_render = hidden
                    o.keyframe_insert("hide_render", frame=f)
        cam = aim(shot, cast, plans, tracks, frame, fps)
        if shot["weather"] == "snow":
            sets.flakes(frame, last, cam.location.lerp(Vector((0, 0, 3)), .5))
        shot["frames"] = [frame, last]
        frame = last + 1
    set_keys()
    sc.frame_start, sc.frame_end = 1, frame - 1
    sc.camera = next(m.camera for m in sc.timeline_markers)
    out = Path(job["out"])
    out.mkdir(parents=True, exist_ok=True)
    if job.get("save"):
        bpy.ops.wm.save_as_mainfile(filepath=str(out / "scene.blend"), compress=True)
    ready = time.time()
    part, of = job.get("part", 0), job.get("parts", 1)
    wanted = job.get("stills") or range(1 + part, frame, of)
    for f in wanted:
        sc.frame_set(f)
        cams = [m for m in sc.timeline_markers if m.frame <= f]
        sc.camera = max(cams, key=lambda m: m.frame).camera
        sc.render.filepath = str(out / f"{f:05d}.jpg")
        bpy.ops.render.render(write_still=True)
        print("FRAME", f, flush=True)
    print("DONE", json.dumps({"build": round(ready - started, 1), "render": round(time.time() - ready, 1), "frames": len(list(wanted)), "missing": sorted(missing), "shots": [s["frames"] for s in shots]}), flush=True)


def serve():
    """One job per line on the input, until it ends."""
    for line in sys.stdin:
        try:
            main(json.loads(line))
        except Exception as e:  # the caller decides whether to go on
            print("FAILED", f"{type(e).__name__}: {e}".replace("\n", " "), flush=True)


if __name__ == "__main__":
    serve() if sys.argv[-1] == "--serve" else main(json.loads(Path(sys.argv[-1]).read_text()))
    sys.stdout.flush()
    os._exit(0)  # Blender's own clean-up is slow and not needed
