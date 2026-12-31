"""Things on the set and in the hand, and words in space. Each is a few boxes; a thing that is not here is reported, never guessed."""
import math
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix

from character import COLORS, HEAD, NECK, add, block, merge
from sets import ball, cone, join, put

FONT = Path(__file__).resolve().parents[2] / "assets" / "fonts" / "Poppins-ExtraBold.ttf"


def words(text, size, color, width=99.0, name="words"):
    """Flat letters that look towards -Y, centred on their own origin."""
    c = bpy.data.curves.new(name, "FONT")
    if FONT.is_file():
        c.font = next((f for f in bpy.data.fonts if f.filepath == str(FONT)), None) or bpy.data.fonts.load(str(FONT))
    c.body, c.size, c.align_x, c.align_y, c.resolution_u = text, size, "CENTER", "CENTER", 3
    o = bpy.data.objects.new(name, c)
    me = bpy.data.meshes.new_from_object(o)
    bpy.data.objects.remove(o)
    bpy.data.curves.remove(c)
    bm = bmesh.new()
    bm.from_mesh(me)
    bpy.data.meshes.remove(me)
    if bm.verts:
        w = max(v.co.x for v in bm.verts) - min(v.co.x for v in bm.verts)
        bm.transform(Matrix.Rotation(math.pi / 2, 4, "X") @ Matrix.Scale(min(1, width / max(w, .01)), 4))
    return add(name, bm, color, glow=True, smooth=False)


def label(text):
    """A number floating above a head: white letters with a dark edge."""
    out = []
    for dx, dz in ((-.07, 0), (.07, 0), (0, -.07), (0, .07), (-.05, -.05), (.05, -.05), (-.05, .05), (.05, .05)):
        o = words(text, 1.1, "#1b1719")
        o.data.transform(Matrix.Translation((dx, .03, dz)))
        out.append(o)
    out.append(words(text, 1.1, "#ffd84a"))
    for o in out:
        o.visible_shadow = False
    return merge(out, "label")


def car(color, police):
    c = "#f1f1f5" if police else color
    out = [join("car", [((3.4, 7.4, 1.1), (0, 0, 1.15)), ((3.0, 3.8, 1.15), (0, .3, 2.2), (1.1, 1.18))], c, bevel=.16),
           join("glass", [((2.7, 3.95, .75), (0, .3, 2.2), (1.08, 1.12)), ((3.12, 3.0, .75), (0, .3, 2.2), (1.08, 1.1))], "#27364f", bevel=.05),
           join("wheels", [((.6, 1.45, 1.45), (s * 1.5, y, .72)) for s in (-1, 1) for y in (-2.3, 2.4)], "#1b1719", bevel=.3),
           join("bumpers", [((3.5, .3, .4), (0, s * 3.7, .85)) for s in (-1, 1)], "#8a909c", bevel=.08), join("lights", [((.6, .12, .35), (s * 1.15, -3.72, 1.4)) for s in (-1, 1)], "#fff3c0", glow=True)]
    if police:
        out += [join("doors", [((3.46, 3.1, .95), (0, .2, 1.2)), ((3.0, .5, .3), (0, -3.6, 1.15))], "#1d2c5c", bevel=.05), join("bar", [((2.0, .5, .12), (0, .2, 2.85))], "#1b1719")]
        for s, k in ((-1, "#ff2f3c"), (1, "#3f7bff")):
            o = join("siren", [((.85, .5, .34), (s * .5, .2, 3.05))], k, glow=True)
            o["blink"] = s
            out.append(o)
    return out


def thing(kind, color, x, y, turn=0.0, text="", glow=False):
    """-> its parts, or None if it does not exist here."""
    c = COLORS.get(color, "#8a5a34")
    z = 0.0
    if kind in ("bench", "chair", "sofa"):
        w, seat = {"bench": (3.4, "#9a6236"), "chair": (2.6, c), "sofa": (5.4, c)}[kind]
        out = [join("seat", [((w, 1.3, .22 if kind == "bench" else .4), (0, 0, 1.0 if kind == "bench" else .91)), ((w, .2, .5), (0, .7, 1.9)), ((w, .2, .4), (0, .7, 2.5))], seat),
               join("legs", [((.25, 1.2, 1), (s * (w / 2 - .3), 0, .5)) for s in (-1, 1)] + [((.2, .2, 1.8), (s * (w / 2 - .3), .8, 1.8)) for s in (-1, 1)], "#2a2d3a")]
    elif kind == "present":
        out = [join("present", [((1.3, 1.3, 1.1), (0, 0, .55)), ((1.42, 1.42, .3), (0, 0, 1.18))], c, bevel=.05), join("ribbon", [((.26, 1.46, 1.38), (0, 0, .69)), ((1.46, .26, 1.38), (0, 0, .69)), ((.5, .2, .34), (-.27, 0, 1.52)), ((.5, .2, .34), (.27, 0, 1.52))], "#f7c21c", bevel=.04)]
    elif kind == "suitcase":  # a full travelling bag
        out = [join("bag", [((2.0, .95, 1.1), (0, 0, .55), (1.05, 1.1))], c, bevel=.2), join("handle", [((.12, .12, .5), (s * .4, 0, 1.25)) for s in (-1, 1)] + [((.92, .14, .14), (0, 0, 1.5))], "#1b1719", bevel=.04),
               join("notes", [((.5, .1, .5), (-.5, -.1, 1.15)), ((.5, .1, .4), (.1, .1, 1.2)), ((.45, .1, .45), (.6, -.05, 1.1))], "#58b368", bevel=.02), put(words("$", .85, "#ffffff"), 0, -.56, .55)]
    elif kind == "table":
        out = [join("table", [((3.2, 1.8, .2), (0, 0, 2.0))] + [((.22, .22, 1.9), (a * 1.4, b * .7, .95)) for a in (-1, 1) for b in (-1, 1)], c if color != "white" else "#f1f1f5")]
    elif kind == "box":
        out = [join("box", [((1.7, 1.5, 1.4), (0, 0, .7))], "#c99558"), join("tape", [((.3, 1.54, 1.44), (0, 0, .7))], "#ead2a4", bevel=.02)]
    elif kind == "plant":
        out = [join("pot", [((1.0, 1.0, .9), (0, 0, .45), (.8, .8))], "#d9713c", bevel=.08), join("leaves", [((.34, .34, 1.7), (.3 * math.cos(a), .3 * math.sin(a), 1.7 + .25 * (i % 2))) for i, a in enumerate(math.pi * k / 3 for k in range(6))] + [((.4, .4, 2.2), (0, 0, 2.0))], "#2f9a54", bevel=.14)]
    elif kind in ("sign", "poster"):
        z = 7.6
        out = [join("sign", [((5.6, .3, 1.7), (0, 0, 0))], "#7a4b17" if color == "gold" else c, bevel=.08), join("sign edge", [((5.9, .2, 2.0), (0, .08, 0))], "#f2b01e", bevel=.08)]
        out.append(put(words(text or "?", 1.35, "#ffffff", 5.0), 0, -.2, 0))
    elif kind == "car":
        out = car(c, glow)
    elif kind == "clock":
        z = 7.4
        disc = lambda r, d, k: add("clock", _disc(r, d), k)  # noqa: E731
        out = [disc(1.1, .25, "#2a2d3a"), disc(.95, .32, "#ffffff"), join("hands", [((.12, .1, .75), (0, -.2, .3)), ((.5, .1, .12), (.2, -.2, 0))], "#1b1719", bevel=0)]
    elif kind in HELD:
        out = held(kind, c)
        z = 1.1
    else:
        return None
    for o in out:
        o.data.transform(o.matrix_world.copy())  # what was moved inside the thing stays there
        put(o, x, y, z, turn)
    return out


def _disc(r, d):
    bm = cone(r, r, d, 28)
    bm.transform(Matrix.Rotation(math.pi / 2, 4, "X"))
    return bm


HELD = {"letter", "coin", "phone", "suitcase", "trophy", "present", "book", "lantern", "key"}


def held(kind, c):
    """Small things, made around the point where the hand is."""
    if kind == "letter":
        return [join("letter", [((.75, .06, 1.0), (0, 0, 0))], "#ffffff", bevel=.01), join("lines", [((.5, .08, .07), (0, 0, z)) for z in (.25, .08, -.09)], "#8a909c", bevel=0)]
    if kind == "coin":
        return [add("coin", _disc(.42, .12), "#f2b01e"), put(words("$", .6, "#8a5a10"), 0, -.08, 0)]
    if kind == "phone":
        return [join("phone", [((.62, .1, 1.1), (0, 0, 0))], "#1b1719", bevel=.04), join("screen", [((.52, .02, .94), (0, -.06, 0))], "#8fd0ff", glow=True)]
    if kind == "trophy":  # a medal on a ribbon
        return [add("medal", _disc(.5, .14), "#f2b01e"), join("ribbon", [((.3, .08, .9), (0, .03, .75))], "#d0141a", bevel=.01)]
    if kind == "present":
        return [join("present", [((.9, .9, .8), (0, 0, 0))], c, bevel=.05), join("ribbon", [((.18, .94, .84), (0, 0, 0)), ((.94, .18, .84), (0, 0, 0))], "#f7c21c", bevel=.02)]
    if kind == "book":
        return [join("book", [((.95, .25, 1.2), (0, 0, 0))], c, bevel=.03), join("pages", [((.9, .18, 1.1), (.05, 0, 0))], "#f1f1f5", bevel=0)]
    if kind == "lantern":
        return [join("lantern", [((.6, .6, .12), (0, 0, .4)), ((.6, .6, .12), (0, 0, -.4))], "#2a2d3a", bevel=.03), join("flame", [((.44, .44, .7), (0, 0, 0))], "#ffd27a", glow=True)]
    if kind == "key":
        return [add("key", _disc(.25, .1), "#f2b01e"), join("bit", [((.1, .1, .7), (0, 0, -.5)), ((.3, .1, .1), (.12, 0, -.75))], "#f2b01e", bevel=.02)]
    return []


def give(who, kind, color, both):
    """Puts a thing into a figure's right hand, or between both hands. The arm hangs down while it is modelled."""
    c = COLORS.get(color, "#d0141a")
    if kind == "suitcase":
        out = thing(kind, color, 0, 0)
        move = Matrix.Translation((-1.5, 0, .5))
        if both:  # carried in front of the body
            move = Matrix.Translation((0, 1.35, 1.6)) @ Matrix.Rotation(math.pi / 2, 4, "X")
    elif kind in HELD:
        out = held(kind, c)
        move = Matrix.Translation((0 if both else -1.5, -.15, 1.75)) @ Matrix.Rotation(math.pi / 2, 4, "X")  # upright once the arm is raised
    else:
        return None
    b = who.rig.data.bones["arm.R"]
    for o in out:
        o.data.transform(move @ o.matrix_world)
        o.matrix_world = Matrix.Identity(4)
        o.parent, o.parent_type, o.parent_bone = who.rig, "BONE", "arm.R"
        o.matrix_parent_inverse = (b.matrix_local @ Matrix.Translation((0, b.length, 0))).inverted()
    return out


# ---------------------------------------------------------------- what the base character wears besides clothes
def wear(part, look):
    """part(name, bm, colour, bone, **how) adds one piece to the figure. Returns what does not exist here."""
    w, d, h = HEAD
    top, mid, front = NECK + h, NECK + h / 2, -d / 2
    hat, extra, c = look.get("hat") or "none", look.get("extra") or "none", COLORS.get(look.get("hat_color") or "red", "#d0141a")
    missing = set()
    if hat in ("beanie", "santa_hat"):
        c = "#d0141a" if hat == "santa_hat" else c
        part("hat", block((w + .22, d + .22, .55), (0, 0, top + .06), (1.0, 1.0)), c, "head", bevel=.2)
        part("hat band", block((w + .3, d + .3, .3), (0, 0, top - .2)), "#f1f1f5" if hat == "santa_hat" else c, "head", bevel=.1)
        bm = ball(.24, 2)
        bm.transform(Matrix.Translation((0, 0, top + .45)))
        part("hat ball", bm, "#f1f1f5", "head")
    elif hat in ("cap", "helmet"):
        part("hat", block((w + .22, d + .22, .5), (0, 0, top + .02)), c, "head", bevel=.18)
        part("hat band", block((w + .24, d + .24, .14), (0, 0, top - .2)), "#1b1719", "head", bevel=.04)
        part("hat brim", block((w + .1, .6, .1), (0, front - .3, top - .22)), "#1b1719" if look.get("outfit") == "uniform" else c, "head", bevel=.04)
        if look.get("outfit") == "uniform":
            part("hat badge", block((.26, .08, .26), (0, front - .13, top + .04)), "#f2b01e", "head", bevel=.04)
    elif hat == "top_hat":
        part("hat", block((w - .1, d - .1, 1.0), (0, 0, top + .55)), "#1b1719", "head", bevel=.08)
        part("hat brim", block((w + .6, d + .6, .12), (0, 0, top + .06)), "#1b1719", "head", bevel=.05)
        part("hat band", block((w - .07, d - .07, .2), (0, 0, top + .22)), c, "head", bevel=.02)
    elif hat != "none":
        missing.add(hat)
    if extra == "ski_mask":  # knitted: the head itself is painted dark by the caller
        part("mask rim", block((w + .1, d + .1, .22), (0, 0, NECK + .1)), "#262a35", "head", bevel=.07)
        part("mask top", block((w + .1, d + .1, .5), (0, 0, top - .12)), "#262a35", "head", bevel=.18)
        part("mask eyes", block((1.02, .03, .5), (0, front + .013, mid + .04)), look["skin_color"], "head", bevel=.012)
        part("mask mouth", block((.72, .03, .36), (0, front + .013, mid - .35)), look["skin_color"], "head", bevel=.012)
    elif extra in ("glasses", "sunglasses"):
        dark = extra == "sunglasses"
        y = front - .05
        for s in (-1, 1):
            if dark:
                part("glass", block((.42, .05, .36), (s * .25, y, mid + .02)), "#14141c", "head", bevel=.02)
            else:
                part("glass", block((.46, .05, .05), (s * .25, y, mid + .22)), "#14141c", "head")
                part("glass", block((.46, .05, .05), (s * .25, y, mid - .2)), "#14141c", "head")
                for k in (-1, 1):
                    part("glass", block((.05, .05, .46), (s * .25 + k * .21, y, mid + .01)), "#14141c", "head")
            part("glass side", block((.05, .7, .06), (s * (w / 2 + .03), front + .3, mid + .1)), "#14141c", "head")
    elif extra == "tie":
        part("tie", block((.3, .06, 1.15), (0, -.55, NECK - .72), (1.25, 1)), c, "torso", bevel=.02)
        part("tie knot", block((.24, .1, .2), (0, -.55, NECK - .1)), c, "torso", bevel=.03)
    elif extra == "backpack":
        part("backpack", block((1.5, .7, 1.7), (0, .85, 3.1)), c, "torso", bevel=.15)
        for s in (-1, 1):
            part("strap", block((.22, 1.06, 1.5), (s * .62, 0, 3.3)), c, "torso", bevel=.03)
    elif extra == "moustache":
        part("moustache", block((.56, .08, .14), (0, front - .03, mid - .18), (1.15, 1)), look["hair_paint"], "head", bevel=.04)
    elif extra == "beard":
        part("beard", block((w + .06, .3, .34), (0, front + .1, NECK + .1), (.85, 1)), look["hair_paint"], "head", bevel=.08)
    elif extra != "none":
        missing.add(extra)
    return missing
