#!/usr/bin/env python3
"""Battle vocabulary tests: spear/axe/bow/cannon, squad spacing,
30v30 clash (front-rank approximation), volley, bombard.
Constants are assumptions: spear reach 2.5m, axe 1.3m, bow cap 60m
speed 40m/s, cannon cap 300m speed 80m/s impact radius 3m."""
import engine
def run(dsl):
    r=engine.evaluate(engine.parse(dsl)); assert r["unsupported"]==[],r["unsupported"]; return r
def main():
    # 30v30 spear+shield vs axe, front gap 2.0m: spear hits, axe short
    r=run("""squad red(members=30, rows=3, spacing=1.0, depth=1.0, x=-1.0, weapon=spear, shield=true)
squad blue(members=30, rows=3, spacing=1.0, depth=1.0, x=1.0, weapon=axe, facing=-1)
clash(red, blue, dur=5)
""")
    assert r["passed"],r["lint"]
    b=r["battles"][0]
    assert b["front_pairs"]==10 and b["support_a"]==20 and b["min_gap_m"]==2.0
    assert b["hits"]=={"red":10,"blue":0}
    assert r["squads"]["red"]["min_spacing_m"]==1.0
    print("30v30 clash OK",b["hits"],"front",b["front_pairs"])
    # spacing lint failure: spacing 0.5 < floor 0.8
    r=run("squad tight(members=10, rows=2, spacing=0.5, depth=1.0, x=0, weapon=sword)\n")
    assert not r["passed"] and any(l["rule"]=="spacing" and not l["ok"] for l in r["lint"])
    print("spacing lint FAIL as expected")
    # volley vs shield squad: half blocked (deterministic proxy)
    r=run("""squad archers(members=20, rows=2, spacing=1.0, depth=1.0, x=-40, weapon=bow)
squad blue(members=30, rows=3, spacing=1.0, depth=1.0, x=1.0, weapon=axe, facing=-1, shield=true)
volley(archers, blue)
""")
    v=r["battles"][0]
    assert v["arrows"]==20 and v["in_range"]==20 and v["shield_blocked"]==10 and v["landed"]==10,v
    print("volley OK max_range",v["max_range_m"],"blocked",v["shield_blocked"])
    # out of range volley fails ranged lint
    r=run("""squad archers(members=10, rows=1, spacing=1.0, depth=1.0, x=-100, weapon=bow)
squad blue(members=10, rows=1, spacing=1.0, depth=1.0, x=0, weapon=sword, facing=-1)
volley(archers, blue)
""")
    assert not r["passed"]
    print("out-of-range volley FAIL as expected")
    # bombard: impact radius members + fragment momentum
    r=run("""squad guns(members=4, rows=1, spacing=3.0, depth=1.0, x=-120, weapon=cannon)
squad blue(members=30, rows=3, spacing=1.0, depth=1.0, x=1.0, weapon=axe, facing=-1)
bombard(guns, blue)
""")
    b=r["battles"][0]
    assert b["range_m"]==122.0 and b["members_in_radius"]==18 and b["fragments"]==8,b
    assert b["momentum_rel_err"]==0.0
    print("bombard OK",b["members_in_radius"],"/30 in radius, flight",b["flight_s"])
    # duel verbs spear/axe reach
    r=run("""actor A = biped(mass=70)
actor B = biped(mass=70)
A at(-1.0, 0)
B at(1.0, 0)
A | spear(target=torso)
B | shield_block(contact=shield)
""")
    assert r["unsupported"]==[]
    print("duel spear verb OK",r["events"])
    # check vocabulary + errors
    c=engine.check("squad x(members=5, rows=9, weapon=laser)\nclash(x, y)\n")
    assert not c["ok"] and len(c["errors"])>=3,c["errors"]
    assert "spear" in c["vocabulary"]["weapons"]
    print("check OK errors",len(c["errors"]))
    print("ALL PASS")
if __name__=="__main__": main()
