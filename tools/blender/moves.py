"""What the character can do. Every move is a function of time that returns a pose, so moves can be blended and repeated freely.

Angles are radians. Around x: negative swings a limb forward. Around y: `out` lifts an arm sideways.
"""
import math

s, pi = math.sin, math.pi


def ease(t, a, b):
    k = max(0.0, min(1.0, (t - a) / (b - a))) if b > a else float(t >= a)
    return k * k * (3 - 2 * k)


def body(lean=0.0, sway=0.0, twist=0.0, head=(0, 0, 0), right=(0, .07), left=(0, .07), legs=(0, 0), spread=.03, lift=0.0, squash=1.0):
    """right / left arm: (forward, out). legs: right and left forward."""
    return {"torso": (lean, sway, twist), "head": head, "arm.R": (-right[0], right[1], 0), "arm.L": (-left[0], -left[1], 0),
            "leg.R": (-legs[0], spread, 0), "leg.L": (-legs[1], -spread, 0), "lift": lift, "squash": squash}


def idle(t, n):
    b = s(t * 2.2)
    return body(lean=.012 * b, sway=.012 * s(t * 1.1), head=(.02 * s(t * 1.3), 0, .07 * s(t * .7)), right=(.03 * b, .09 + .02 * b), left=(-.03 * b, .09 + .02 * b), squash=1 + .006 * b)


def walk(t, n):
    a = t * 2 * pi * 1.15
    return body(lean=.04, twist=.07 * s(a), head=(-.02, 0, -.06 * s(a)), right=(-.62 * s(a), .06), left=(.62 * s(a), .06), legs=(.62 * s(a), -.62 * s(a)), lift=.09 * abs(math.cos(a)) - .06, spread=0)


def run(t, n):
    a = t * 2 * pi * 1.75
    return body(lean=.2, twist=.13 * s(a), head=(-.14, 0, -.1 * s(a)), right=(-1.2 * s(a), .12), left=(1.2 * s(a), .12), legs=(1.02 * s(a), -1.02 * s(a)), lift=.42 * abs(math.cos(a)) - .1, spread=0)


def jump(t, n):
    """Again and again: bend, leap, land."""
    t %= 1.15
    down, up = ease(t, 0, .2) - ease(t, .2, .3), max(0.0, min(1.0, (t - .26) / .62))
    air = 4 * up * (1 - up)
    land = ease(t, .86, .92) - ease(t, .92, 1.12)
    arms = ease(t, .2, .42) - ease(t, .78, 1.0)
    return body(lean=.10 * down, head=(-.12 * air, 0, 0), right=(-.5 * down, .1 + 2.35 * arms), left=(-.5 * down, .1 + 2.35 * arms), legs=(.32 * air, -.12 * air), spread=.03 + .2 * air,
                lift=1.7 * air, squash=1 - .13 * down - .1 * land + .04 * air)


def wave(t, n):
    up, b = ease(t, 0, .35), s(t * 2.2)
    return body(sway=-.04 * up, head=(0, .07 * up, 0), right=(.12 * up, .09 + up * (2.5 + .3 * s(t * 9.5))), left=(-.03 * b, .1), squash=1 + .006 * b)


def talk(t, n):
    g, h = .5 + .5 * s(t * 2.9), .5 + .5 * s(t * 2.1 + 1.9)
    return body(lean=.03 * s(t * 2.4), twist=.05 * s(t * 1.7), head=(.05 * s(t * 5.1), .03 * s(t * 2.3), .08 * s(t * 1.5)), right=(.2 + .75 * g, .12 + .1 * g), left=(.1 + .55 * h * h, .12 + .08 * h))


def sit(t, n):
    b = s(t * 2.0)
    return body(lean=.05 + .012 * b, head=(.03 * s(t * 1.2), 0, .08 * s(t * .8)), right=(.5, .05), left=(.5, .05), legs=(1.5 + .05 * s(t * 3), 1.5 - .05 * s(t * 3)), spread=.04, lift=-.42)


def turn(t, n):
    """Small steps on the spot; the turning itself is done where the figure is placed."""
    busy = 1 - ease(t, .55, .75)
    a = t * 2 * pi * 1.8
    return body(head=(0, 0, .22 * busy * s(min(t, .6) / .6 * pi)), right=(-.25 * busy * s(a), .1), left=(.25 * busy * s(a), .1), legs=(.32 * busy * s(a), -.32 * busy * s(a)), lift=.05 * busy * abs(s(a)))


# a few held poses that stories cannot do without
def point(t, n):
    up = ease(t, 0, .28)
    return body(lean=.05 * up, head=(-.03, 0, .04 * s(t * 1.5)), right=(1.5 * up + .03 * s(t * 3), .06), left=(0, .1))


def sorrow(t, n):
    b = s(t * 2.4)
    return body(lean=.13, head=(.34 + .03 * b, 0, .04 * s(t)), right=(.12, .03), left=(.12, .03), squash=.985 + .005 * b)


def tremble(t, n):
    q = s(t * 38) * .025
    return body(lean=-.07, sway=q, head=(.02, 0, q), right=(1.35, -.16 + q), left=(1.35, -.16 - q), spread=.05)


def hold(t, n):
    b = s(t * 2.0)
    return body(lean=.01 * b, head=(.12, 0, .05 * s(t)), right=(1.15 + .03 * b, -.12), left=(1.15 + .03 * b, -.12))


def cheer(t, n):
    a = abs(s(t * 6.2))
    return body(head=(-.12, 0, 0), right=(0, 2.5 + .2 * s(t * 12)), left=(0, 2.5 - .2 * s(t * 12)), lift=.32 * a, spread=.08, squash=.97 + .04 * a)


def fallen(t, n):
    k = ease(t, 0, .35)
    return body(right=(0, 1.2 * k), left=(0, 1.2 * k), spread=.03 + .22 * k) | {"root": (1.5 * k, 0, 0), "lift": .5 * k}


def lying(t, n):
    b = s(t * 2.0)
    return fallen(9, n) | {"squash": 1 + .012 * b, "head": (.03 * b, 0, .1 * s(t * .9))}


def snooze(t, n):
    """Asleep on a seat: the head sinks, and jerks up now and then."""
    k = (t % 2.6) / 2.6
    return sit(0, n) | {"head": (.1 + .42 * ease(k, 0, .8) - .42 * ease(k, .88, .97), .12, 0), "torso": (.1 + .05 * ease(k, 0, .8) - .05 * ease(k, .88, .97), .05, 0)}


def throw(t, n):
    """Far back, then forward."""
    back, go = ease(t, 0, .45), ease(t, .5, .66)
    return body(lean=-.16 * back + .42 * go, twist=-.3 * back + .55 * go, head=(.05, 0, .1 * back), right=(2.2 * back - .9 * go, .25 * back), left=(.7 * back - .9 * go, .15), legs=(-.3 * back + .1 * go, .35 * back), lift=-.03 * back)


MOVES = {f.__name__: f for f in (idle, walk, run, jump, wave, talk, sit, turn, point, sorrow, tremble, hold, cheer, fallen, lying, snooze, throw)}
SPEED = {"walk": 2.6, "run": 6.4}  # blocks per second, matched to the steps
# every action word of the agent's scene descriptions -> the closest move
ACTIONS = {"stand": "idle", "look_around": "idle", "look_up": "idle", "look_down": "sorrow", "wave": "wave", "walk": "walk", "run": "run", "sneak": "walk", "jump": "jump", "dance": "cheer", "cheer": "cheer",
           "point": "point", "reach": "hold", "hold": "hold", "show": "point", "cry": "sorrow", "laugh": "cheer", "tremble": "tremble", "hide": "tremble", "sit": "sit", "sleep": "lying", "fall": "fallen",
           "kneel": "sorrow", "fight": "throw", "creep": "idle", "work": "hold", "hug": "hold", "clap": "hold", "nod": "talk", "read": "hold"}


def mix(a, b, k):
    if k <= 0:
        return a
    if k >= 1:
        return b
    out = {}
    for j in {*a, *b}:
        u, v = a.get(j, (0, 0, 0) if j not in ("lift", "squash") else float(j == "squash")), b.get(j, (0, 0, 0) if j not in ("lift", "squash") else float(j == "squash"))
        out[j] = tuple(p + (q - p) * k for p, q in zip(u, v)) if isinstance(u, tuple) else u + (v - u) * k
    return out
