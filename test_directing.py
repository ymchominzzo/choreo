#!/usr/bin/env python3
"""Directing ledger tests: 180-degree axis, shot continuity/scale,
palette deviation detection, exaggerated timing schedule + retime plan.
All constants are assumptions; lint judges declarations, not pixels."""
import engine

BASE = """
physics preset=cinematic
actor knight = biped(mass=80, scale=1.0)
actor mecha = machine(variant=mecha, mass=900, scale=3.0)
knight at(-2,0,0)
mecha at(2,0,0)
axis knight mecha
"""

def run(name, dsl):
    r = engine.evaluate(engine.parse(dsl))
    print(f"== {name} passed={r['passed']} unsupported={r['unsupported']}")
    for l in r["lint"]:
        print(f" lint {l['rule']} {l['severity']} {'ok' if l['ok'] else 'FAIL'} {l['detail']}")
    assert r["unsupported"] == [], r["unsupported"]
    return r

def fails(r, rule):
    return [l for l in r["lint"] if l["rule"] == rule and not l["ok"]]

# axis: same side passes, crossing fails, declared cross / neutral pass
r = run("axis same side", BASE + """
shot s1(scale=wide, cam_x=0, cam_y=2, cam_z=-10, subject=knight, screen_side=left, start=clean, end=clean, purpose=tension, dur=2)
shot s2(scale=close, cam_x=-3, cam_y=2, cam_z=-8, subject=knight, screen_side=left, start=clean, end=dirty, purpose=strike, dur=1)
""")
assert r["passed"] and not fails(r, "axis") and not fails(r, "continuity")
assert r["directing"]["shots"][1]["scale_ratio_vs_prev"] > 1.3

r = run("axis crossing", BASE + """
shot s1(scale=wide, cam_x=0, cam_y=2, cam_z=-10, subject=knight, screen_side=left, start=clean, end=clean, dur=2)
shot s2(scale=close, cam_x=0, cam_y=2, cam_z=10, subject=knight, screen_side=right, start=clean, end=clean, dur=1)
""")
assert fails(r, "axis") and fails(r, "composition")  # screen flip too

r = run("axis declared cross", BASE + """
shot s1(scale=wide, cam_x=0, cam_y=2, cam_z=-10, subject=knight, screen_side=left, start=clean, end=clean, dur=2)
shot s2(scale=close, cam_x=0, cam_y=2, cam_z=10, subject=knight, screen_side=right, start=clean, end=clean, axis_cross=true, dur=1)
shot s3(scale=medium, cam_x=1, cam_y=2, cam_z=9, subject=knight, screen_side=right, start=clean, end=clean, dur=1)
""")
assert not fails(r, "axis"), r["lint"]

r = run("axis neutral", BASE + """
shot s1(scale=wide, cam_x=0, cam_y=2, cam_z=-10, subject=knight, start=clean, end=clean, dur=2)
shot s2(scale=close, cam_x=0, cam_y=2, cam_z=0, subject=knight, start=clean, end=clean, neutral=true, dur=1)
""")
assert not fails(r, "axis")

# continuity state jump + weak scale change
r = run("continuity mismatch", BASE + """
shot s1(scale=medium, cam_x=0, cam_y=2, cam_z=-10, subject=knight, start=clean, end=dirty, dur=2)
shot s2(scale=medium, cam_x=0, cam_y=2, cam_z=-10, subject=knight, start=clean, end=clean, dur=1)
""")
assert fails(r, "continuity") and fails(r, "composition")

# palette deviation: small drift passes, large drift = regenerate candidate
r = run("palette", BASE + """
shot s1(scale=wide, cam_x=0, cam_y=2, cam_z=-10, subject=knight, start=clean, end=clean, dur=2)
shot s2(scale=close, cam_x=0, cam_y=2, cam_z=-8, subject=knight, start=clean, end=clean, dur=1)
palette knight(colors=red:0.5|black:0.3|silver:0.2, tolerance=0.15)
observed knight(shot=s1, colors=red:0.45|black:0.35|silver:0.20)
observed knight(shot=s2, colors=blue:0.6|black:0.3|silver:0.1)
""")
pals = r["directing"]["palettes"]
print(" palettes", pals)
assert pals[0]["ok"] and abs(pals[0]["deviation"] - 0.05) < 1e-9
assert not pals[1]["ok"] and pals[1]["regenerate"] and fails(r, "palette")

# timing schedule + retime plan
r = run("timing", BASE + """
shot s1(scale=close, cam_x=0, cam_y=2, cam_z=-8, subject=knight, start=clean, end=clean, dur=1)
timing(shot=s1, cadence=3s, fps=24, anticipation_ms=160, strike_frames=2, recovery_ms=120, impact_hold_frames=10)
""")
tm = r["directing"]["timings"][0]
print(" timing", tm)
assert tm["unique_fps"] == 8.0 and tm["anticipation_frames"] == 4
assert tm["recovery_frames"] == 3 and tm["impact_hold_frames"] == 10
assert engine.retime_frames(12, cadence=3, impact_frames=[7], impact_hold=2) == [0, 3, 6, 7, 7, 7, 9]
assert engine.retime_frames(8, cadence=2) == [0, 2, 4, 6]
try:
    engine.retime_frames(8, cadence=4); raise AssertionError("cadence 4 accepted")
except ValueError:
    pass

# check(): semantic errors with line numbers, no physics
bad = engine.check(BASE + """
shot s1(scale=huge, subject=ghost, dur=-1)
shot s1(scale=wide)
palette ghost(colors=red)
observed knight(shot=nope, colors=red:1)
timing(cadence=4s, shot=nope)
""")
print(" check errors", [(e["line"], e["reason"]) for e in bad["errors"]])
assert not bad["ok"] and len(bad["errors"]) >= 6
assert bad["vocabulary"]["directing"]["declarations"] == ["axis", "shot", "palette", "observed", "timing"]
good = engine.check(BASE + "shot s1(scale=wide, subject=knight, dur=2)\n")
assert good["ok"], good["errors"]

# no directing declarations -> result unchanged (no directing key)
r = engine.evaluate(engine.parse("actor a = biped(mass=60)\n"))
assert "directing" not in r and r["passed"]

print("ALL PASS")
