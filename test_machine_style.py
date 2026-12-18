#!/usr/bin/env python3
"""Machine morphology + style packs + previz passes + check command tests.
All constants are engine assumptions, not measurements."""
import engine

MACHINE = """style machine-chase
actor train1 = train(mass=40000)
actor car1 = vehicle(mass=1500, break_at=80000)
actor mecha = machine(variant=mecha, mass=9000, scale=3.0, locomotion=legs, joints=18)
actor arm = robot_arm(mass=300)
prop sword = rigid(mass=40)
attach(sword, mecha.hand_r)
train1 at(-10, 0)
car1 at(5, 0)
mecha at(0, 0, 5)
arm at(3, 0, -2)
over(0..2) train1 | move(dir=+x, speed=12)
over(0..2) car1 | move(dir=-x, speed=8)
on collide(train1, car1) ->
"""

DUEL_STYLE = """style cinematic-duel
actor A = biped(mass=70)
actor B = machine(variant=mecha, mass=9000, scale=3.0)
A at(-0.95, 0)
B at(0.95, 0, 4)
A | stance(chudan) | strike(target=head, arc=vertical, fumikomi=true, blade=1.15, dur=0.32)
B | parry(contact=mid_blade, delay=0.10)
"""

BAD = """style no-such-pack
actor x = hovercraft(mass=10, locomotion=teleport)
actor x = biped(mass=-1)
actor arm = robot_arm(mass=10)
over(0..1) arm | move(dir=+x, speed=1)
bogus statement here
"""

def main():
    # 1. machine variants normalize to preset=machine with locomotion/joints
    r = engine.evaluate(engine.parse(MACHINE))
    m = r["morphology"]
    assert m["train1"] == dict(preset="machine", variant="train",
                               locomotion="rail", joints=1, scale=1.0, tools=[]), m
    assert m["car1"]["locomotion"] == "wheels" and m["car1"]["variant"] == "vehicle"
    assert m["mecha"]["locomotion"] == "legs" and m["mecha"]["joints"] == 18
    assert m["mecha"]["tools"] == ["sword"]  # attached tool
    assert m["arm"]["locomotion"] == "fixed" and m["arm"]["joints"] == 6
    assert r["style"]["preset"] == "machine-chase"
    assert r["preset"] == "realistic"  # style physics applied (no explicit)
    assert any(e["type"] == "collide" for e in r["events"])
    print("machine variants OK, collide impulse",
          [e["impulse"] for e in r["events"] if e["type"] == "collide"])

    # fixed machine moving -> machine lint error, scene fails
    r2 = engine.evaluate(engine.parse(
        "actor arm = robot_arm(mass=10)\nover(0..1) arm | move(dir=+x, speed=1)\n"))
    assert not r2["passed"] and r2["errors"][0]["rule"] == "machine", r2
    print("fixed machine move lint OK")

    # 2. style pack: physics dial + lens + camera move at export
    r3 = engine.evaluate(engine.parse(DUEL_STYLE))
    assert r3["preset"] == "cinematic" and r3["style"]["lens"] == "tele85"
    frames = engine.build_frames(r3)
    assert frames["lens"]["preset"] == "tele85"  # style lens, none declared
    # explicit physics wins over style
    r4 = engine.evaluate(engine.parse("physics preset=realistic\n" + DUEL_STYLE))
    assert r4["preset"] == "realistic"
    # style override at export changes lens/camera, not physics events
    f_wide = engine.build_frames(r3, style_spec="ballroom-wide")
    assert f_wide["lens"]["preset"] == "wide24"
    assert f_wide["style"]["camera_move"] == "dolly"
    # camera move actually moves across trajectory frames
    traj = engine.evaluate(engine.parse(MACHINE.replace(
        "style machine-chase", "style ballroom-wide") +
        "actor fish = aquatic(mass=0.3, exaggerate=3.0)\n"
        "prop bowl = rigid(mass=2)\nattach(bowl, train1)\nattach(fish, bowl)\n"
        "fish | jump_out(vy=2.2, vx_rel=-0.7, height=4.4)\n"))
    fr = engine.build_frames(traj)["frames"]
    assert len(fr) > 2 and fr[0]["camera_pos"] != fr[-1]["camera_pos"], fr[0]
    assert fr[0]["eased_u"] == 0.0 and abs(fr[-1]["eased_u"] - 1.0) < 1e-9
    print("style packs OK (physics/lens/camera/easing)")

    # 3. previz passes: skeleton/depth/pose/clay per frame
    pv = engine.build_previz(r3)
    assert pv["passes"] == ["skeleton", "depth", "pose", "clay"]
    f0 = pv["frames"][-1]
    node_ids = {n["id"] for n in f0["skeleton"]["nodes"]}
    assert {"A", "B", "B.j0", "B.j17"} <= node_ids  # mecha joint chain proxy
    assert f0["depth"]["order_far_to_near"][0] == "B"  # z=4 farther than A z=0
    assert f0["pose"]["A"] in ("strike", "stance")
    assert f0["clay"]["B"]["bbox"] is not None
    print("previz passes OK, frames", len(pv["frames"]),
          "depth order", f0["depth"]["order_far_to_near"], "pose", f0["pose"])

    # 4. check: line-numbered errors, no evaluation
    c = engine.check(BAD)
    assert not c["ok"]
    reasons = " | ".join(e["reason"] for e in c["errors"])
    for needle in ("unknown style pack", "unknown morphology preset",
                   "unknown locomotion", "duplicate entity", "mass must be > 0",
                   "fixed-locomotion", "unrecognized statement"):
        assert needle in reasons, (needle, reasons)
    assert any(e["line"] == 6 for e in c["errors"])  # bogus line located
    good = engine.check(DUEL_STYLE)
    assert good["ok"] and good["style"]["preset"] == "cinematic-duel", good
    assert "machine" in good["vocabulary"]["morphology"]
    print("check OK, bad errors", len(c["errors"]))

    print("ALL PASS")

if __name__ == "__main__":
    main()
