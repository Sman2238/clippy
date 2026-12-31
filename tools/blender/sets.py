"""Places. A set is built once and used from every camera angle. The stage is around (0, 0); cameras stand on the -Y side."""
import math
import random

import bmesh
import bpy
from mathutils import Matrix, Vector

from character import COLORS, add, block, merge, rgb, star

LIGHTS = ("#ffd34d", "#ff5a4d", "#58d878", "#5ab4ff", "#ffe9f6")
TIMES = {  # sky at the horizon, sky above, sun colour, sun strength, sun direction (degrees), sky light
    "day": ("#bfe6ff", "#3f9bf0", "#fff4e0", 3.6, (48, 0, -32), 1.0), "sunset": ("#ffb070", "#6a5ac0", "#ffc48a", 3.2, (62, 0, -48), .9),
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
    return add(name, bm, color, glow=glow, bevel=0 if glow else bevel, segments=2)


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


def sky(time, rnd):
    low, high, *_ = TIMES[time]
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
    n["Background"].inputs[1].default_value = TIMES[time][5]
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




def build(place, time, weather):
    """One set with its light. Places that do not exist yet are played in the village: green, or white when it snows."""
    rnd = random.Random(3)
    village(weather == "snow" or place == "snow", time == "night", rnd)
    sky(time, rnd)
    bpy.context.view_layer.update()
    groups = {}
    for o in bpy.context.scene.objects:
        if o.type == "MESH" and not o.hide_render:
            groups.setdefault((o.data.materials[0].name, o.visible_shadow), []).append(o)
    for (material, _), still in groups.items():
        merge(still, f"set {material}")
    _, _, color, strength, turn, _ = TIMES[time]
    sun(turn, color, strength)
    sun((74, 0, 48), "#ffdfc0", 1.9 if time == "night" else .5, shadow=False)  # keeps faces warm and readable
    sun((64, 0, 150), "#8fb2ff" if time == "night" else "#ffffff", 1.6 if time == "night" else .8, shadow=False)  # an edge of light from behind


def flakes(first, last, centre):
    """Falling snow in front of and around the camera's view."""
    rnd, mesh = random.Random(5), None
    for i in range(70):
        if mesh is None:
            mesh = o = add("flake", ball(.06), "#ffffff", glow=True)
        else:
            o = mesh.copy()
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


# ---------------------------------------------------------------- things
def thing(kind, color, x, y, turn=0.0):
    c = COLORS.get(color, "#8a5a34")
    if kind == "bench":
        out = [join("bench", [((3.4, 1.3, .22), (0, 0, 1.0)), ((3.4, .2, .5), (0, .7, 1.9)), ((3.4, .2, .4), (0, .7, 2.5))], "#9a6236"), join("bench legs", [((.25, 1.2, 1), (s * 1.4, 0, .5)) for s in (-1, 1)] + [((.2, .2, 1.8), (s * 1.4, .8, 1.8)) for s in (-1, 1)], "#2a2d3a")]
    elif kind == "present":
        out = [join("present", [((1.3, 1.3, 1.1), (0, 0, .55)), ((1.42, 1.42, .3), (0, 0, 1.18))], c, bevel=.05), join("ribbon", [((.26, 1.46, 1.38), (0, 0, .69)), ((1.46, .26, 1.38), (0, 0, .69)), ((.5, .2, .34), (-.27, 0, 1.52)), ((.5, .2, .34), (.27, 0, 1.52))], "#f7c21c", bevel=.04)]
    else:
        return None
    for o in out:
        put(o, x, y, 0, turn)
    return out
