"""Places. A set is built once and used from every camera angle. The stage is around (0, 0); cameras stand on the -Y side."""
import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

from character import add, block, merge, rgb, star

LIGHTS = ("#ffd34d", "#ff5a4d", "#58d878", "#5ab4ff", "#ffe9f6")
TIMES = {  # sky at the horizon, sky above, sun colour, sun strength, sun direction (degrees), sky light
    "day": ("#bfe6ff", "#3f9bf0", "#ffedcf", 2.7, (48, 0, -32), .5), "sunset": ("#ffb070", "#6a5ac0", "#ffc48a", 3.2, (62, 0, -48), .9),
    "dawn": ("#ffd0c0", "#7aa2e8", "#ffe0c8", 2.8, (60, 0, -40), .9), "night": ("#4a63c8", "#0a1140", "#ffe9d2", 2.4, (50, 0, -34), .62)}


def cone(r1, r2, h, n=10):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=n, radius1=r1, radius2=r2, depth=h)
    return bm


def ball(r, n=1):
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=n, radius=r)
    return bm


def put(o, x, y, z=0.0, turn=0.0, size=1.0):
    o.matrix_world = Matrix.Translation((x, y, z)) @ Matrix.Rotation(turn, 4, "Z") @ Matrix.Scale(size, 4)
    return o


def join(name, boxes, color, glow=False, bevel=0.06):
    """Many boxes as one object: (size, place, taper)."""
    bm = bmesh.new()
    for size, at, *taper in boxes:
        one = block(size, at, *taper)
        me = bpy.data.meshes.new("part")
        one.to_mesh(me)
        one.free()
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    return add(name, bm, color, glow=glow, bevel=0 if glow else bevel, segments=2, smooth=bevel > 0)


def roof(w, d, h, z, thick, over=.5):
    bm = bmesh.new()
    x, y = w / 2 + over, d / 2 + over
    vs = [bm.verts.new(p) for p in ((-x, -y, z), (0, -y, z + h), (x, -y, z), (x, -y, z + thick), (0, -y, z + h + thick * 1.25), (-x, -y, z + thick),
                                    (-x, y, z), (0, y, z + h), (x, y, z), (x, y, z + thick), (0, y, z + h + thick * 1.25), (-x, y, z + thick))]
    for f in ((0, 1, 4, 5), (1, 2, 3, 4), (7, 6, 11, 10), (8, 7, 10, 9), (5, 4, 10, 11), (4, 3, 9, 10), (1, 0, 6, 7), (2, 1, 7, 8), (0, 5, 11, 6), (3, 2, 8, 9)):
        bm.faces.new([vs[i] for i in f])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


def house(x, y, turn, wall, snow, lit, w=6.4, h=5.0):
    d, timber, m = 5.0, "#4a2c1c", Matrix.Translation((x, y, 0)) @ Matrix.Rotation(turn, 4, "Z")
    gable = bmesh.new()
    vs = [gable.verts.new(p) for q in (-d / 2, d / 2) for p in ((-w / 2, q, 0), (w / 2, q, 0), (w / 2, q, h), (0, q, h + 2.9), (-w / 2, q, h))]
    gable.faces.new(vs[:5])
    gable.faces.new(vs[5:][::-1])
    for i in range(5):
        gable.faces.new((vs[i], vs[i + 5], vs[(i + 1) % 5 + 5], vs[(i + 1) % 5]))
    bmesh.ops.recalc_face_normals(gable, faces=gable.faces)
    f, wins = -d / 2 - .06, [(-1.9, 1.9), (1.9, 1.9), (0, 5.0)]
    beams = [((.28, .2, h), (s * (w / 2 - .1), f, h / 2)) for s in (-1, 1)] + [((w, .2, .28), (0, f, z)) for z in (.2, 3.5, h)]
    panes, frames = [], []
    for wx, wz in wins:
        frames += [((1.7, .16, 1.75), (wx, f, wz))]
        panes += [((.6, .1, .64), (wx + a * .36, f - .1, wz + b * .37)) for a in (-1, 1) for b in (-1, 1)]
    parts = [add("walls", gable, wall, smooth=False), join("beams", beams, timber), join("frames", frames, "#6b4028"), join("panes", panes, "#ffc34a" if lit else "#a9d8f5", glow=lit),
             join("door", [((1.15, .2, 2.3), (0, f - .02, 1.15))], "#8c3a26"), add("roof", roof(w, d, 2.9, h, .22), "#7a3b2c" if snow else "#b5472f", smooth=False),
             join("chimney", [((.8, .8, 2.4), (w * .27, .6, h + 2.3))], "#83584a")]
    if snow:
        parts += [add("snow roof", roof(w, d, 2.9, h + .2, .5, .62), "#eef3ff", smooth=False, bevel=.16), join("snow sill", [((1.9, .4, .2), (wx, f - .08, wz - .92)) for wx, wz in wins] + [((1, 1, .3), (w * .27, .6, h + 3.6))], "#eef3ff", bevel=.08)]
    for o in parts:
        o.matrix_world = m


def fir(x, y, size, snow, lights=0, rnd=random.Random(1)):
    join_z, parts = 1.0, []
    parts.append(add("trunk", cone(.42, .36, 1.6, 8), "#5a3622"))
    put(parts[0], x, y, .8 * size, 0, size)
    for i, (r, h) in enumerate(((2.7, 2.5), (2.15, 2.3), (1.6, 2.1), (1.02, 1.9))):
        z = join_z + i * 1.45 + h / 2
        put(add("fir", cone(r, r * .22, h, 9), "#1f6b43" if i % 2 else "#1b5f3c", smooth=False, bevel=.12, segments=2), x, y, z * size, i * .4, size)
        if snow:
            put(add("fir snow", cone(r * .8, r * .2, h * .7, 9), "#e8f0ff", smooth=False, bevel=.12, segments=2), x, y, (z + h * .2) * size, i * .4 + .2, size)
        for k in range(lights and round(lights * r)):
            a = 2 * math.pi * k / round(lights * r) + i
            put(bulb(k + i), x + math.cos(a) * r * .93 * size, y + math.sin(a) * r * .93 * size, (z - h * .42 + .22 * math.sin(a * 3)) * size, 0, 1.25)
    if lights:
        bm = bmesh.new()
        q = [bm.verts.new((p[0], 0, p[1])) for p in star(.75)]
        bmesh.ops.solidify(bm, geom=[bm.faces.new(q)], thickness=.2)
        put(add("star", bm, "#ffd84a", glow=True, smooth=False), x, y - .1, 8.0 * size, 0, size)


_bulbs = {}


def bulb(i):
    c = LIGHTS[i % len(LIGHTS)]
    if c not in _bulbs or c not in bpy.data.objects:
        o = _bulbs[c] = add("bulb", ball(.16), c, glow=True)
        o.visible_shadow, o.hide_render = False, True  # only its copies are seen
    o = _bulbs[c].copy()  # the same mesh again
    o.hide_render = False
    bpy.context.scene.collection.objects.link(o)
    return o


def garland(a, b, sag, n):
    for i in range(n + 1):
        k = i / n
        p = Vector(a).lerp(Vector(b), k)
        put(bulb(i), p.x, p.y, p.z - sag * 4 * k * (1 - k))


def lamp(x, y, snow, lit):
    put(join("post", [((.24, .24, 5.0), (0, 0, 2.5)), ((.6, .6, .4), (0, 0, .2)), ((.95, .95, .16), (0, 0, 5.05)), ((1.0, 1.0, .2), (0, 0, 6.15))], "#2a2d3a"), x, y)
    put(join("lamp", [((.66, .66, .95), (0, 0, 5.6))], "#ffd27a" if lit else "#fff6dc", glow=True), x, y)
    if snow:
        put(join("lamp snow", [((1.06, 1.06, .26), (0, 0, 6.35))], "#eef3ff", bevel=.1), x, y)


def ground(color, bumps):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=44, y_segments=44, size=60)
    for v in bm.verts:
        far = max(0, min(1, (v.co.length - 9) / 14))
        v.co.z = far * bumps * (.5 + .5 * math.sin(v.co.x * .31 + 1) * math.cos(v.co.y * .27)) + max(0, v.co.y - 22) * .06 * (bumps > 0)
    add("ground", bm, color)


def village(snow, night, rnd):
    ground("#dfe6fb" if snow else "#5cc05a", .9 if snow else .5)
    if not snow:
        put(join("path", [((5, 60, .06), (0, 0, .02))], "#ecd9a8", bevel=0), 0, 0)
    for x, y, a, c in ((-15.5, 13, .62, "#c98a5a"), (-9, 20, .3, "#d9a066"), (-1.5, 24, .05, "#c97b52"), (6, 21.5, -.2, "#dba56c"), (12.5, 15.5, -.55, "#c4835a"), (19, 8, -.95, "#d49a62"), (-20, 5, 1.0, "#d8a36a")):
        house(x, y, a, c, snow, night)
    fir(-7.2, 9.5, 1.12, snow, lights=5 if snow else 0)
    for x, y, q in ((9.2, 10.2, .62), (15.5, 11, .8), (-12.5, 7.5, .7), (3.2, 18, .55), (-3.8, 17.5, .6), (24, 18, 1.2), (-26, 16, 1.3), (-14, 25, 1.2), (11, 27, 1.3), (1, 32, 1.4)):
        fir(x, y, q, snow)
    for x, y in ((-3.9, 11), (5.4, 11.5), (12, 4.5), (-12, 2.8)):
        lamp(x, y, snow, night)
    if snow:
        garland((-3.9, 11, 5.9), (5.4, 11.5, 5.9), 1.1, 15)
        garland((5.4, 11.5, 5.9), (12, 4.5, 5.9), 1.1, 14)
        garland((-12, 2.8, 5.9), (-7, 9.2, 6.4), 1.0, 12)
    for i in range(9):
        x, h = -46 + i * 11.5 + rnd.uniform(-2, 2), rnd.uniform(10, 17)
        o = put(add("mountain", cone(h * .95, .3, h, 6), "#8ea6e0" if night else "#9fb8dc", smooth=False), x, 56, h / 2 - 1, rnd.uniform(0, 1))
        o.visible_shadow = False


def hall(rnd):
    """Inside a big public room with a counter: a bank, a shop, an office. Stand at `far` to be behind the counter."""
    for i in range(-8, 9):  # a marble floor
        put(join("tiles", [((2.6, 2.6, .1), (i * 2.6, j * 2.6, -.05)) for j in range(-9, 6) if (i + j) % 2], "#f3ead6", bevel=0), 0, 0)
        put(join("tiles", [((2.6, 2.6, .1), (i * 2.6, j * 2.6, -.05)) for j in range(-9, 6) if not (i + j) % 2], "#d9c7a4", bevel=0), 0, 0)
    room = [join("walls", [((44, .5, 13), (0, 13.6, 6.5)), ((.5, 44, 13), (-15, -8, 6.5)), ((.5, 44, 13), (15, -8, 6.5))], "#f6dfb4", bevel=0), join("ceiling", [((44, 46, .4), (0, -8, 12.6))], "#fff4dc", bevel=0),
            join("panel", [((44, .6, 3.2), (0, 13.5, 1.6)), ((.6, 44, 3.2), (-14.9, -8, 1.6)), ((.6, 44, 3.2), (14.9, -8, 1.6))], "#1f8f8a", bevel=0), join("moulding", [((44, .8, .3), (0, 13.4, 3.3)), ((.8, 44, .3), (-14.8, -8, 3.3)), ((.8, 44, .3), (14.8, -8, 3.3)), ((44, .9, .5), (0, 13.3, 11.6))], "#f2b01e", bevel=.05),
            join("ceiling lights", [((3.2, 1.2, .16), (x, y, 12.35)) for x in (-7, 0, 7) for y in (-6, 1, 8)], "#ffffff", glow=True)]
    for o in room:
        o.visible_shadow = False
    for x in (-13, -7.6, 7.6, 13):
        join("pillar", [((1.3, 1.3, 10), (x, 12.6, 5.6)), ((1.8, 1.8, .6), (x, 12.6, .3)), ((1.8, 1.8, .6), (x, 12.6, 11))], "#fff4dc", bevel=.12)
    for s in (-1, 1):  # tall windows at the sides
        for y in (-3, 4, 11):
            join("window", [((.3, 3.4, 6), (s * 14.7, y, 7))], "#ffffff", bevel=.05).visible_shadow = False
            join("pane", [((.3, 1.4, 2.6), (s * 14.6, y + a * .8, 7 + b * 1.42)) for a in (-1, 1) for b in (-1, 1)], "#a9defa", glow=True).visible_shadow = False
    join("counter", [((19, 1.5, 3.0), (0, 6.6, 1.5))], "#9a5a2c", bevel=.08)
    join("counter top", [((19.6, 2.0, .28), (0, 6.6, 3.1))], "#1f8f8a", bevel=.08)
    join("counter panels", [((2.7, .12, 1.9), (x, 5.82, 1.5)) for x in (-7.6, -4.55, -1.5, 1.5, 4.55, 7.6)], "#b9743c", bevel=.05)
    join("counter posts", [((.22, .22, 3.6), (x, 6.6, 5.0)) for x in (-9.3, -3.1, 3.1, 9.3)] + [((19, .3, .3), (0, 6.6, 6.8))], "#f2b01e", bevel=.05)
    vault = [put(o, 5.2, 13.1, 4.6) for o in (add("vault", _wheel(2.6, .5), "#8a909c"), add("vault", _wheel(2.1, .8), "#b9c0cc"), add("vault", _wheel(.6, 1.2), "#f2b01e"))]
    put(join("vault bars", [((3.0, .2, .22), (0, -.55, 0)), ((.22, .2, 3.0), (0, -.55, 0))], "#f2b01e", bevel=.05), 5.2, 13.1, 4.6)
    assert vault
    for x in (-9.5, -5.6, 5.6, 9.5):  # ropes for the queue
        join("post", [((.2, .2, 2.4), (x, 1.8, 1.2)), ((.8, .8, .14), (x, 1.8, .07)), ((.36, .36, .3), (x, 1.8, 2.5))], "#f2b01e", bevel=.05)
    for a, b in ((-9.5, -5.6), (5.6, 9.5)):
        join("rope", [((.5, .2, .2), (a + (b - a) * (k + .5) / 9, 1.8, 2.25 - .75 * math.sin(math.pi * (k + .5) / 9))) for k in range(9)], "#c0202a", bevel=.06)
    for x in (-12.2, 12.2):
        join("pot", [((1.5, 1.5, 1.3), (x, 9.6, .65), (.8, .8))], "#d9713c", bevel=.1)
        join("plant", [((.45, .45, 2.6), (x + .55 * math.cos(k), 9.6 + .55 * math.sin(k), 2.6 + .3 * (k % 2))) for k in range(6)] + [((.5, .5, 3.4), (x, 9.6, 3))], "#2f9a54", bevel=.18)


def _wheel(r, d):
    bm = cone(r, r, d, 24)
    bm.transform(Matrix.Rotation(math.pi / 2, 4, "X"))
    return bm


def street(night, rnd):
    """A road between houses; at the back a public building with columns and steps."""
    ground("#b9bfcc", 0)
    join("road", [((130, 9, .06), (0, -5.2, .02))], "#4b5164", bevel=0)
    join("line", [((2.2, .3, .03), (x * 5, -5.2, .07)) for x in range(-10, 11)], "#f7e9a8", bevel=0)
    join("kerb", [((130, .4, .3), (0, y, .12)) for y in (-.6, -9.9)], "#e8ebf2", bevel=.05)
    join("steps", [((15 - i * .8, 4 - i, .35), (0, 13.5 + i * .5, .17 + i * .35)) for i in range(3)], "#efe6d2", bevel=.05)
    join("bank", [((14.6, 6, 11), (0, 18.5, 5.5)), ((16, 7.4, 1.2), (0, 18.2, 11.4))], "#f6ead0", bevel=.1)
    gable = bmesh.new()
    vs = [gable.verts.new(p) for q in (14.6, 21.6) for p in ((-8.2, q, 12), (8.2, q, 12), (0, q, 15.4))]
    for f in ((0, 1, 2), (5, 4, 3), (0, 3, 4, 1), (1, 4, 5, 2), (2, 5, 3, 0)):
        gable.faces.new([vs[i] for i in f])
    add("gable", gable, "#1f8f8a", smooth=False)
    join("columns", [((1.1, 1.1, 9.4), (x, 15, 6)) for x in (-6.4, -3.6, 3.6, 6.4)], "#ffffff", bevel=.2)
    join("door", [((4, .3, 5.6), (0, 15.4, 3.8))], "#9a5a2c", bevel=.08)
    join("door glass", [((1.4, .2, 4.2), (s * .9, 15.2, 4)) for s in (-1, 1)], "#ffd98a" if night else "#a9defa", glow=True)
    x = 0
    for s in (-1, 1):
        x = 8.6
        for i in range(5):
            w, h = rnd.uniform(6, 8.5), rnd.uniform(9, 19)
            join("house", [((w, 7, h), (s * (x + w / 2), 19, h / 2)), ((w + .5, 7.4, .6), (s * (x + w / 2), 19, h))], ("#e8734a", "#f2b84b", "#5aa9e0", "#e58fb0", "#7cc48a", "#a98be0")[(i * 2 + (s > 0)) % 6], bevel=.1)
            wins = [((1.1, .2, 1.4), (s * (x + w / 2) + a * w * .27, 15.42, z)) for a in (-1, 0, 1) for z in (4.6 + 2.6 * k for k in range(int((h - 5) / 2.6)))]
            join("windows", wins, "#ffd98a" if night else "#d5f0ff", glow=True)
            join("shop front", [((w * .8, .3, 2.3), (s * (x + w / 2), 15.4, 1.5))], "#2a3350", bevel=.05)
            join("awning", [((w * .9, 1.5, .3), (s * (x + w / 2), 14.9, 3.1))], ("#ffffff", "#d0141a", "#2468dc")[i % 3], bevel=.08)
            x += w + .4
    for px in (-9.5, 9.5):
        lamp(px, 1.2, False, night)
    for px in (-13.5, 13.5):
        fir(px, 9, .55, False)


def sky(time, rnd, inside=False):
    low, high, *_ = TIMES[time] if not inside else ("#fff0d8", "#ffe9cc")
    w = bpy.data.worlds.new("sky")
    bpy.context.scene.world = w
    w.use_nodes = True
    n, link = w.node_tree.nodes, w.node_tree.links.new
    ramp, sep, coord, mapr = n.new("ShaderNodeValToRGB"), n.new("ShaderNodeSeparateXYZ"), n.new("ShaderNodeTexCoord"), n.new("ShaderNodeMapRange")
    link(coord.outputs["Generated"], sep.inputs[0])
    link(sep.outputs["Z"], mapr.inputs[0])
    mapr.inputs[1].default_value, mapr.inputs[2].default_value = -.05, .6
    link(mapr.outputs[0], ramp.inputs[0])
    ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = rgb(low), rgb(high)
    link(ramp.outputs[0], n["Background"].inputs[0])
    n["Background"].inputs[1].default_value = TIMES[time][5] if not inside else .55
    if inside:
        return
    if time == "night":
        o = put(add("moon", ball(2.6, 3), "#fff3cf", glow=True), 21, 70, 40)
        o.visible_shadow = False
        for i in range(70):
            a, e, r = rnd.uniform(-.75, .75), rnd.uniform(.16, .95), 90
            put(bulb(4), math.sin(a) * math.cos(e) * r, math.cos(a) * math.cos(e) * r, math.sin(e) * r, 0, rnd.uniform(.5, 1.3))
    else:
        for i in range(9):
            x, y, z = rnd.uniform(-45, 45), 62, rnd.uniform(17, 34)
            for k in range(4):
                o = put(add("cloud", ball(1, 2), "#ffffff", glow=True), x + (k - 1.5) * 2.4, y, z + (k % 2) * .8, 0, 2.2 + (k in (1, 2)) * .9)
                o.visible_shadow = False


def sun(turn, color, strength, soft=.4, shadow=True):
    d = bpy.data.lights.new("sun", "SUN")
    d.color, d.energy, d.angle, d.use_shadow = rgb(color)[:3], strength, math.radians(soft), shadow
    o = bpy.data.objects.new("sun", d)
    o.rotation_euler = [math.radians(a) for a in turn]
    bpy.context.scene.collection.objects.link(o)
    return o


HALLS = {"shop", "hallway", "laboratory", "classroom", "hospital"}
STREETS = {"city", "town", "town_square"}


def build(place, time, weather, light="natural"):
    """One set with its light. Rooms that do not exist yet are played in the hall or, like all other places, in the village: green, or white when it snows."""
    rnd = random.Random(3)
    if place in HALLS:
        hall(rnd)
    elif place in STREETS:
        street(time == "night", rnd)
    else:
        village(weather == "snow" or place == "snow", time == "night", rnd)
    sky(time, rnd, place in HALLS)
    bpy.context.view_layer.update()
    groups = {}
    for o in bpy.context.scene.objects:
        if o.type == "MESH" and not o.hide_render:
            groups.setdefault((o.data.materials[0].name, o.visible_shadow), []).append(o)
    for (material, _), still in groups.items():
        merge(still, f"set {material}")
    _, _, color, strength, turn, _ = TIMES[time]
    sun(turn, color, strength * (.85 if place in HALLS else 1))
    sun((74, 0, 48), "#ffdfc0", 1.9 if time == "night" else .75, shadow=False)  # keeps faces warm and readable
    if light == "danger":  # an alarm: red light that comes and goes; `studio` lets it blink
        sun((60, 0, 20), "#ff2020", 2.6, shadow=False).data["alarm"] = True
    sun((64, 0, 150), "#8fb2ff" if time == "night" else "#ffffff", 1.6 if time == "night" else .5, shadow=False)  # an edge of light from behind


def flakes(first, last, centre, colors=("#ffffff",)):
    """Falling snow, or paper in many colours, in front of and around the camera's view."""
    rnd, meshes = random.Random(5), {}
    for i in range(70):
        c = colors[i % len(colors)]
        if c not in meshes:
            meshes[c] = o = add("flake", ball(.06) if len(colors) == 1 else block((.2, .03, .14)), c, glow=True)
        else:
            o = meshes[c].copy()
            bpy.context.scene.collection.objects.link(o)
        o.visible_shadow = False
        x, y, z, v = centre[0] + rnd.uniform(-6, 6), centre[1] + rnd.uniform(-7, 9), rnd.uniform(2, 13), rnd.uniform(.035, .06)
        for f in (first, last + 1):
            o.location = (x + .012 * (f - first), y, z - v * (f - first))
            o.keyframe_insert("location", frame=f)
        for f, hidden in ((first - 1, True), (first, False), (last + 1, True)):
            o.hide_render = hidden
            o.keyframe_insert("hide_render", frame=f)
        o["flake"] = True
