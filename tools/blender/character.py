"""The one base character: six rigid blocks on a small skeleton. Clothes, hair, colours and faces are options.

Runs inside Blender. Units are blocks: a grown-up is about 5.3 high, looks towards -Y and stands on Z = 0.
"""
import math
import random

import bmesh
import bpy
from mathutils import Euler, Matrix, Vector

COLORS = {"red": "#d0141a", "orange": "#f07818", "yellow": "#f7c21c", "green": "#2fa84a", "teal": "#17a9a4", "blue": "#2468dc", "navy": "#1d2c5c", "purple": "#7c3fc8",
          "pink": "#f06aa8", "brown": "#6e4326", "black": "#1b1719", "gray": "#8a909c", "white": "#f1f1f5", "gold": "#f2b01e"}
SKIN = {"light": "#f4bd86", "tan": "#d99a62", "brown": "#9a5f38", "dark": "#5f3823"}
HAIR = {"black": "#17120f", "brown": "#43200f", "blond": "#e6b54a", "red": "#b8401a", "gray": "#8d8d92", "white": "#e9e9ec", "blue": "#2c62d8", "pink": "#ea5f9d", "purple": "#7a3cc0"}
HEAD = (1.3, 1.22, 1.24)  # width, depth, height
NECK, HIP, SHOULDER = 4.0, 2.0, 3.55
JOINTS = {"root": ((0, 0, 0), (0, 0, 1)), "torso": ((0, 0, HIP), (0, 0, NECK)), "head": ((0, 0, NECK), (0, 0, NECK + 1.2)),
          "arm.R": ((-1.5, 0, SHOULDER), (-1.5, 0, 2)), "arm.L": ((1.5, 0, SHOULDER), (1.5, 0, 2)), "leg.R": ((-.5, 0, HIP), (-.5, 0, 0)), "leg.L": ((.5, 0, HIP), (.5, 0, 0))}
# brows: (tilt, height), eyes: open / wide / shut, mouth
FACES = {"neutral": ((0, 0), "open", "smile"), "happy": ((.08, .02), "open", "grin"), "laughing": ((.05, .05), "shut", "laugh"), "surprised": ((.1, .09), "wide", "o"),
         "angry": ((-.42, -.05), "open", "frown"), "sad": ((.36, .02), "open", "frown"), "scared": ((.4, .09), "wide", "scream"), "asleep": ((0, -.02), "down", "flat"), "evil": ((-.42, -.05), "open", "grin")}


def rgb(color):
    c = color.lstrip("#")
    v = [int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return (*(x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in v), 1)


def material(glow=False):
    """Two materials for everything; the colour is painted on the mesh. Few shaders and few objects = fast pictures."""
    name = "glow" if glow else "plastic"
    if m := bpy.data.materials.get(name):
        return m
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    n, link = m.node_tree.nodes, m.node_tree.links.new
    n.clear()
    out, info = n.new("ShaderNodeOutputMaterial"), n.new("ShaderNodeVertexColor")
    s = n.new("ShaderNodeEmission" if glow else "ShaderNodeBsdfPrincipled")
    info.layer_name = "paint"
    link(info.outputs["Color"], s.inputs[0])
    if glow:
        s.inputs["Strength"].default_value = 1.0
    else:
        s.inputs["Roughness"].default_value = .5
        s.inputs["Specular IOR Level"].default_value = .3
    link(s.outputs[0], out.inputs[0])
    return m


def paint(o, color):
    layer = o.data.color_attributes.get("paint") or o.data.color_attributes.new("paint", "FLOAT_COLOR", "CORNER")
    layer.data.foreach_set("color", rgb(color) * len(layer.data))


def merge(objects, name):
    """Many still objects become one. Only for objects with the same material and the same parent."""
    objects = [o for o in objects if o]
    if len(objects) < 2:
        return objects[0] if objects else None
    graph = bpy.context.evaluated_depsgraph_get()
    first, bm = objects[0], bmesh.new()
    back = first.matrix_world.inverted()
    for o in objects:
        me = bpy.data.meshes.new_from_object(o.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
        me.transform(back @ o.matrix_world)
        bm.from_mesh(me)
        bpy.data.meshes.remove(me)
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(first.data.materials[0])
    first.modifiers.clear()
    first.data, first.name = me, name
    for o in objects[1:]:
        bpy.data.objects.remove(o)
    return first


def add(name, bm, color, parent=None, bone=None, glow=False, smooth=True, bevel=0.0, segments=3):
    me = bpy.data.meshes.new(name)
    bm.normal_update()
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(o)
    me.materials.append(material(glow))
    paint(o, color)
    if smooth:
        me.shade_smooth()
    if bevel:
        b = o.modifiers.new("round", "BEVEL")
        b.width, b.segments, b.harden_normals, b.limit_method = bevel, segments, True, "ANGLE"
    if parent:
        o.parent = parent
        if bone:  # keep the place it was modelled in
            o.parent_type, o.parent_bone = "BONE", bone
            b = parent.data.bones[bone]
            o.matrix_parent_inverse = (b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
    return o


def block(size, at=(0, 0, 0), taper=(1, 1)):
    """A box; taper makes the lower end wider or narrower."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        low = v.co.z < 0
        v.co = Vector((v.co.x * size[0] * (taper[0] if low else 1), v.co.y * size[1] * (taper[1] if low else 1), v.co.z * size[2])) + Vector(at)
    return bm


class Line(list):
    """A band: first its upper edge from left to right, then its lower edge back."""


def flat(points, at):
    """A flat shape in the plane of the face, seen from the front."""
    bm = bmesh.new()
    vs = [bm.verts.new((x + at[0], at[1], z + at[2])) for x, z in points]
    n = len(vs)
    if isinstance(points, Line):
        for i in range(n // 2 - 1):
            bm.faces.new((vs[n - 1 - i], vs[n - 2 - i], vs[i + 1], vs[i]))
    else:
        bm.faces.new(vs)
    for f in bm.faces:
        f.normal_update()
        if f.normal.y > 0:
            f.normal_flip()
    return bm


def oval(w, h, n=24):
    return [(math.cos(a) * w / 2, math.sin(a) * h / 2) for a in (2 * math.pi * i / n for i in range(n))]


def arc(w, h, thick, n=14):
    """A curved line: h > 0 smiles, h < 0 frowns."""
    up = [(w * (i / n - .5), -h * (1 - (2 * i / n - 1) ** 2)) for i in range(n + 1)]
    return Line([(x, z + thick / 2 * (1 - .55 * abs(2 * x / w) ** 3)) for x, z in up] + [(x, z - thick / 2 * (1 - .55 * abs(2 * x / w) ** 3)) for x, z in reversed(up)])


def bowl(w, h, n=16):
    """An open mouth: straight above, round below; h < 0 is the other way round."""
    return [(-w / 2, 0), (w / 2, 0)] + [(math.cos(a) * w / 2, -math.sin(a) * h) for a in (math.pi * i / n for i in range(1, n))]


def star(r, n=5):
    return [(math.sin(a) * q, math.cos(a) * q) for a, q in ((math.pi * i / n, r if i % 2 == 0 else r * .45) for i in range(2 * n))]


def tuft(bm, path, width, thick, side):
    """One chunky lock of hair along a path, ending in a point."""
    rings = []
    for i, p in enumerate(path[:-1]):
        k = i / (len(path) - 1)
        ahead = (path[i + 1] - path[max(0, i - 1)]).normalized()
        out = side.cross(ahead).normalized()
        w, d = width * (1 - k ** 2.2) * (.8 + .4 * math.sin(math.pi * min(1, k + .25))), thick * (1 - k ** 2)
        rings.append([bm.verts.new(p + side * (math.cos(a) * w / 2) + out * (math.sin(a) * d / 2)) for a in (math.pi * j / 3 for j in range(6))])
    tip = bm.verts.new(path[-1])
    for a, b in zip(rings, rings[1:]):
        for j in range(6):
            bm.faces.new((a[j], a[(j + 1) % 6], b[(j + 1) % 6], b[j]))
    for j in range(6):
        bm.faces.new((rings[-1][j], rings[-1][(j + 1) % 6], tip))


def hair(style, color, rig):
    if style == "none":
        return
    w, d, h = HEAD
    mid = NECK + h / 2 + .02
    top = NECK + h
    # a cap that leaves the face free: the crown, and the back and sides down to the ears
    add("hair cap", block((w + .1, d + .1, .5), (0, .03, top - .02)), color, rig, "head", bevel=.17)
    add("hair back", block((w + .1, .5, .92 if style != "long" else 1.75), (0, d / 2 - .17, mid + (.12 if style != "long" else -.3))), color, rig, "head", bevel=.13)
    if style == "under hat":  # only the back and the sides look out
        for s in (-1, 1):
            add("hair side", block((.13, .7, .5), (s * (w / 2 + .02), .12, mid + .12), (1, .8)), color, rig, "head", bevel=.055)
        return
    bm, rnd = bmesh.new(), random.Random(7)
    if style in ("messy", "spiky"):
        rows = [(14, 15, .5, .42), (40, 12, .6, .46), (64, 8, .62, .46), (88, 4, .5, .42)]
        for el, n, length, width in rows:
            for i in range(n):
                az = 2 * math.pi * (i + .5 * (el > 30)) / n + rnd.uniform(-.1, .1)
                e = math.radians(el + rnd.uniform(-5, 5))
                front = max(0, -math.sin(az))  # 1 = over the forehead
                radius = Vector((w / 2 + .06, d / 2 + .06, .74))
                q = Vector((math.cos(az) * math.cos(e) * radius.x, math.sin(az) * math.cos(e) * radius.y, math.sin(e) * radius.z))
                box = max(abs(q.x) / radius.x, abs(q.y) / radius.y, .8)  # between a ball and a box
                q.x, q.y = q.x / box * .97, q.y / box * .97
                p0 = q + Vector((0, .03, mid + .3 + .2 * front * (el < 30)))
                out = Vector((math.cos(az), math.sin(az), 0))
                swirl = Vector((-math.sin(az), math.cos(az), 0)) * rnd.uniform(-.25, .5)
                down = (out * math.sin(e) + Vector((0, 0, -math.cos(e)))).normalized()
                if style == "spiky":
                    down = (out * .5 + Vector((0, 0, .8 if el > 30 else -.5))).normalized()
                size = length * rnd.uniform(.85, 1.15) * (1 - .3 * front * (el < 30))
                path = [p0 - down * .12]
                for k in range(1, 5):
                    f = k / 4
                    path.append(p0 + (down + swirl * f) * size * f + out * (.12 * math.sin(math.pi * f * .8) + (.08 * f ** 2 if el < 30 else .05)) + Vector((0, 0, .16 * f * f)))
                tuft(bm, path, width * rnd.uniform(.85, 1.1), .2, out.cross(Vector((0, 0, 1))).normalized())
    else:  # neat and long: a side parting of a few broad locks
        n = 6
        for i in range(n):
            x = (i / (n - 1) - .5) * (w - .02)
            fall = .24 + .2 * abs(i / (n - 1) - .35)
            p0 = Vector((x * .8, -d / 2 + .12, top + .04))
            lean = Vector((.16 if i > 1 else -.12, 0, 0))
            tuft(bm, [p0, p0 + Vector((x * .1, -.17, -.05)) + lean * .3, p0 + Vector((x * .2, -.23, -.2)) + lean * .7, p0 + Vector((x * .24, -.22, -.2 - fall)) + lean], .42, .2, Vector((1, 0, 0)))
        for s in (-1, 1):
            size = (.13, .72, 1.5 if style == "long" else .5)
            side = block(size, (s * (w / 2 + .02), .12, top - .05 - size[2] / 2), (1, .8))
            add("hair side", side, color, rig, "head", bevel=.055)
    if len(bm.verts):
        add("hair locks", bm, color, rig, "head").visible_shadow = False  # no zigzag shadows on the face
    else:
        bm.free()


def face(rig, skin):
    """Every eye, brow and mouth the character can have; `express` shows one of each."""
    y, mid = -HEAD[1] / 2 - .004, NECK + HEAD[2] / 2
    ink, parts = "#120d0d", {}

    def part(name, points, at, color=ink, layer=0):
        o = add(name, flat(points, (0, 0, 0)), color, rig, "head", glow=color != ink and name.startswith(("eye", "mouth")))
        o.location = (at[0], y - .003 * layer, at[1])
        o.visible_shadow = False
        parts.setdefault(name.split(" ")[0], []).append(o)
        return o
    for s in (-1, 1):
        x = s * .235
        part("eye.open", oval(.155, .34), (x, mid + .02))
        part("eye.open light", oval(.055, .1), (x + .025, mid + .1), "#ffffff", 1)
        part("eye.wide", oval(.19, .38), (x, mid + .02))
        part("eye.wide light", oval(.07, .12), (x + .03, mid + .11), "#ffffff", 1)
        part("eye.shut", arc(.27, -.1, .06), (x, mid))
        part("eye.down", arc(.27, .1, .06), (x, mid - .02))
        part("brow." + ("L" if s > 0 else "R"), arc(.32, -.03, .07), (x, mid + .265))
    low = mid - .31
    part("mouth.smile", arc(.4, .1, .05), (0, low + .05))
    part("mouth.frown", arc(.36, -.1, .055), (0, low - .06))
    part("mouth.flat", arc(.28, .0, .05), (0, low))
    part("mouth.o", oval(.24, .3), (0, low - .03))
    part("mouth.o tongue", oval(.15, .1), (0, low - .11), "#c33b45", 1)
    for name, w, h in (("mouth.grin", .56, .21), ("mouth.laugh", .5, .34), ("mouth.talk", .4, .25)):
        part(name, bowl(w, h), (0, low + .08))
        part(name + " teeth", [(-w * .42, 0), (w * .42, 0), (w * .36, -.075), (-w * .36, -.075)], (0, low + .065), "#ffffff", 1)
        if name != "mouth.grin":
            part(name + " tongue", bowl(w * .56, -h * .32), (0, low + .08 - h * .86), "#d8444f", 1)
    part("mouth.scream", bowl(.48, -.32), (0, low - .2))
    part("mouth.scream teeth", [(-.15, 0), (.15, 0), (.17, -.07), (-.17, -.07)], (0, low + .075), "#ffffff", 1)
    part("mouth.scream tongue", bowl(.3, -.1), (0, low - .185), "#d8444f", 1)
    return parts


class Character:
    """look: skin, shirt, trousers, shoes, hair, hair_color, outfit (hoodie / shirt / jacket / dress), size."""

    def __init__(self, name, look):
        from props import wear
        self.name = name
        k = lambda key, default: look.get(key) or default  # noqa: E731
        self.scale = {"small": .72, "normal": 1.0, "big": 1.25, "giant": 1.8}[k("size", "normal")]
        skin, shirt, pants = SKIN[k("skin", "light")], COLORS[k("shirt", "red")], COLORS[k("trousers", "black")]
        shoes, outfit = COLORS[k("shoes", "white")], k("outfit", "hoodie")
        self.rig = rig = self._skeleton(name)
        part = lambda n, bm, c, bone, **q: add(f"{name} {n}", bm, c, rig, bone, **q)  # noqa: E731
        w, d, h = HEAD
        masked = look.get("extra") == "ski_mask"
        part("head", block((w, d, h), (0, 0, NECK + h / 2)), "#262a35" if masked else skin, "head", bevel=.17, segments=5)
        part("torso", block((2, 1, NECK - HIP), (0, 0, (NECK + HIP) / 2), (1.03, 1.03)), shirt, "torso", bevel=.07)
        for s, side in ((-1, "R"), (1, "L")):
            x = s * 1.5
            part("sleeve", block((1, 1, 1.36), (x, 0, 3.32), (1.03, 1.03)), shirt, "arm." + side, bevel=.07)
            part("hand", block((.98, .98, .78), (x, 0, 2.38), (1, 1)), skin, "arm." + side, bevel=.08)
            part("leg", block((.98, .98, 1.62), (s * .5, 0, 1.17), (1.03, 1.03)), pants if outfit != "dress" else skin, "leg." + side, bevel=.06)
            part("shoe", block((1.05, 1.16, .36), (s * .51, -.06, .25), (1.02, 1.03)), shoes, "leg." + side, bevel=.08)
            part("sole", block((1.09, 1.22, .1), (s * .51, -.06, .05)), "#cfd0da" if shoes == COLORS["white"] else "#f1f1f5", "leg." + side, bevel=.03, segments=2)
        if outfit in ("hoodie", "jacket"):
            part("hem", block((2.08, 1.07, .16), (0, 0, HIP + .09)), shirt, "torso", bevel=.05, segments=2)
            for s, side in ((-1, "R"), (1, "L")):
                part("cuff", block((1.06, 1.06, .13), (s * 1.5, 0, 2.72)), shirt, "arm." + side, bevel=.04, segments=2)
                part("hood", block((.72, .34, .24), (0, 0, 0)), shirt, "torso", bevel=.09).matrix_basis = Matrix.Translation((s * .37, -.43, NECK - .02)) @ Euler((0, s * .42, 0)).to_matrix().to_4x4()
                part("hood side", block((.26, 1.0, .26), (s * .66, .08, NECK + .06)), shirt, "torso", bevel=.09)
            part("hood back", block((1.5, .42, .5), (0, .56, NECK - .04), (.8, .7)), shirt, "torso", bevel=.13)
        if outfit == "hoodie":
            pocket = [(-.42, .3), (.42, .3), (.72, -.32), (-.72, -.32)]
            bm = flat(pocket, (0, -.535, 2.62))
            bmesh.ops.solidify(bm, geom=bm.faces[:], thickness=-.05)
            part("pocket", bm, shirt, "torso", bevel=.02, segments=2)
            for s in (-1, 1):
                part("string", block((.055, .05, .78), (s * .2, -.56, 3.42)), "#f1f1f5", "torso", bevel=.02, segments=2)
                part("string end", block((.08, .07, .11), (s * .2, -.56, 3.0)), "#f1f1f5", "torso", bevel=.02, segments=2)
            part("badge", flat(star(.19), (.62, -.525, 3.3)), "#f1f1f5", "torso").visible_shadow = False
        if outfit == "jacket":
            part("lining", block((.5, .05, 1.8), (0, -.5, 3.02)), "#f1f1f5", "torso", bevel=.02, segments=2)
            for s in (-1, 1):
                part("zip", block((.07, .06, 1.8), (s * .28, -.51, 3.02)), COLORS["gray"], "torso", bevel=.02, segments=2)
        if outfit == "shirt":
            part("stripe", block((2.05, 1.05, .34), (0, 0, 3.05)), "#f1f1f5", "torso", bevel=.06)
            part("collar", block((.95, .8, .12), (0, -.04, NECK - .01)), "#f1f1f5", "torso", bevel=.05)
        if outfit == "uniform":
            part("belt", block((2.09, 1.09, .2), (0, 0, 2.16)), "#1b1719", "torso", bevel=.05)
            part("buckle", block((.34, .08, .24), (0, -.56, 2.16)), "#f2b01e", "torso", bevel=.03)
            part("collar", block((1.0, .85, .14), (0, -.04, NECK - .01)), shirt, "torso", bevel=.05)
            part("star", flat(star(.24), (.55, -.525, 3.4)), "#f2b01e", "torso").visible_shadow = False
            for z in (3.6, 3.2, 2.8):
                part("button", block((.1, .05, .1), (0, -.52, z)), "#f2b01e", "torso", bevel=.02)
        if outfit == "dress":
            part("skirt", block((2.1, 1.12, 1.0), (0, 0, 1.75), (1.28, 1.5)), shirt, "torso", bevel=.09)
            part("belt", block((2.09, 1.09, .16), (0, 0, 2.26)), "#f1f1f5", "torso", bevel=.05)
        style, paint_ = k("hair", "messy"), HAIR.get(k("hair_color", "brown"), "#43200f")
        self.missing = wear(part, {**look, "skin_color": skin, "hair_paint": paint_})
        hatted = look.get("hat") not in (None, "none", *self.missing)
        if not masked:
            hair("under hat" if hatted and style != "none" else style, paint_, rig)
        bpy.context.view_layer.update()
        for b in JOINTS:  # one mesh per joint; the hair apart, as it throws no shadow on the face
            merge([o for o in rig.children if o.parent_bone == b and "locks" not in o.name], f"{name} {b}")
        self.parts = face(rig, skin)
        self.body = list(rig.children)
        self.base = {o: o.location.copy() for os in self.parts.values() for o in os}
        self.rest = {b: rig.data.bones[b].matrix_local.to_3x3() for b in JOINTS}
        self._shown = None

    def _skeleton(self, name):
        arm = bpy.data.armatures.new(name)
        rig = bpy.data.objects.new(name, arm)
        bpy.context.scene.collection.objects.link(rig)
        bpy.context.view_layer.objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for b, (a, z) in JOINTS.items():
            e = arm.edit_bones.new(b)
            e.head, e.tail = a, z
        for b in JOINTS:
            if b != "root":
                arm.edit_bones[b].parent = arm.edit_bones["root" if b.startswith("leg") or b == "torso" else "torso"]
        bpy.ops.object.mode_set(mode="OBJECT")
        for p in rig.pose.bones:
            p.rotation_mode = "QUATERNION"
        rig.scale = (self.scale,) * 3
        rig.hide_render = True
        return rig

    def pose(self, pose, frame):
        """pose: joint -> (turn around x, y, z), plus lift (up), squash (1 = normal height)."""
        for b, m in self.rest.items():
            p = self.rig.pose.bones[b]
            q = (m.inverted() @ Euler(pose.get(b, (0, 0, 0))).to_matrix() @ m).to_quaternion()
            if p.rotation_quaternion.dot(q) < 0:
                q.negate()
            p.rotation_quaternion = q
            p.keyframe_insert("rotation_quaternion", frame=frame, group=b)
        root, s = self.rig.pose.bones["root"], pose.get("squash", 1)
        root.location = (0, pose.get("lift", 0), 0)  # the root bone points up
        root.scale = (1 / math.sqrt(s), s, 1 / math.sqrt(s))
        root.keyframe_insert("location", frame=frame, group="root")
        root.keyframe_insert("scale", frame=frame, group="root")

    def place(self, x, y, turn, frame=None, z=0):
        """turn: 0 looks at the camera side (-Y), positive turns to the figure's left."""
        self.rig.location, self.rig.rotation_euler = (x, y, z), (0, 0, turn)
        if frame is not None:
            self.rig.keyframe_insert("location", frame=frame)
            self.rig.keyframe_insert("rotation_euler", frame=frame)

    def express(self, name, frame, blink=False, mouth=None, opening=1.0):
        """Shows one face. While talking the mouth is `talk`, opened more or less."""
        (tilt, up), eyes, normal = FACES[name]
        eyes, mouth = "down" if blink else eyes, mouth or normal
        state = (name, eyes, mouth, round(opening, 2))
        if state == self._shown:
            return
        self._shown = state
        for key, os in self.parts.items():
            kind, which = key.split(".")
            for o in os:
                s = 1.0
                if kind == "brow":
                    o.rotation_euler = (0, tilt if which == "L" else -tilt, 0)
                    o.location.z = self.base[o].z + up
                    o.keyframe_insert("rotation_euler", frame=frame)
                    o.keyframe_insert("location", index=2, frame=frame)
                    continue
                s = float(which == (eyes if kind == "eye" else mouth))
                o.scale = (s, s, s * (opening if which in ("talk", "o") else 1))
                o.keyframe_insert("scale", frame=frame)
