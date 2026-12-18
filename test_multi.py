#!/usr/bin/env python3
"""Multi-entanglement tests: dual-wield, 1v2 chain block, 3-way
target switch, trajectory crossing on one shared time axis.
All constants are engine assumptions, not measurements."""
import engine

HEAD = """physics preset=realistic
actor A = biped(mass=70, scale=1.0)
actor B = biped(mass=80, scale=1.0)
actor C = biped(mass=75, scale=1.0)
A at(-0.9, 0, 0)
B at(0.9, 0, 0)
C at(0, 0, 1.1)
"""

# Dual-wield vs longsword: two simultaneous strikes, defender has one
# blade -> one parried, one unblocked. Same scene, defender parries
# with both hands (dual defense) -> both parried.
DUAL_ONE_PARRY = HEAD + """at(0.0) A | dual_strike(target_actor=B, target=torso, blade=0.75, dur=0.30, step=0.3)
at(0.1) B | parry(contact=mid_blade, hand=right)
"""
DUAL_TWO_PARRY = HEAD + """at(0.0) A | dual_strike(target_actor=B, target=torso, blade=0.75, dur=0.30, step=0.3)
at(0.1) B | parry(contact=mid_blade, hand=right)
at(0.12) B | parry(contact=forte, hand=left)
"""

# 1v2 chain block: A and C strike B. Success: contacts 0.35s apart
# (>= parry recovery 0.18s). Fail: contacts 0.08s apart, same hand.
CHAIN_OK = HEAD + """at(0.0) A | strike(target_actor=B, target=head, blade=1.1, dur=0.35)
at(0.1) B | parry(contact=mid_blade, hand=right, against=A)
at(0.45) C | strike(target_actor=B, target=torso, blade=1.1, dur=0.35)
at(0.55) B | parry(contact=mid_blade, hand=right, against=C)
"""
CHAIN_FAIL = HEAD + """at(0.0) A | strike(target_actor=B, target=head, blade=1.1, dur=0.35)
at(0.1) B | parry(contact=mid_blade, hand=right, against=A)
at(0.08) C | strike(target_actor=B, target=torso, blade=1.1, dur=0.35)
at(0.18) B | parry(contact=mid_blade, hand=right, against=C)
"""
# same tight timing, other hand -> dual defense passes
CHAIN_FAIL_DUAL = CHAIN_FAIL.replace(
    "at(0.18) B | parry(contact=mid_blade, hand=right",
    "at(0.18) B | parry(contact=mid_blade, hand=left")

# 3-way free-for-all: A hits B, switches to C; C hits A; B hits C.
# Crossing trajectories on one time axis + explicit/implicit switch.
THREE_WAY = HEAD + """at(0.0) A | strike(target_actor=B, target=head, blade=1.1, dur=0.35)
at(0.1) B | parry(contact=mid_blade, hand=right, against=A)
at(0.05) C | strike(target_actor=A, target=torso, blade=1.1, dur=0.35)
at(0.15) A | parry(contact=forte, hand=left, against=C)
at(0.6) A | switch_target(from=B, to=C)
at(0.7) A | strike(target_actor=C, target=wrist, blade=1.1, dur=0.30)
at(0.8) C | parry(contact=mid_blade, hand=right, against=A)
at(0.65) B | strike(target_actor=C, target=torso, blade=1.1, dur=0.35)
at(0.75) C | parry(contact=forte, hand=left, against=B)
"""


def run(name, dsl):
    r = engine.evaluate(engine.parse(dsl))
    print(f"== {name} passed={r['passed']} unsupported={r['unsupported']}")
    for e in r["events"]:
        if e["type"] == "strike":
            print(f" t={e['t']} {e['actor']}({e['hand']})->{e['defender']} "
                  f"outcome={e['outcome']} pen={e.get('penetration_m')} "
                  f"chain_gap={e.get('chain_gap_s')}")
        elif e["type"] == "target_switch":
            print(f" t={e['t']} switch {e['actor']} {e['from']}->{e['to']} "
                  f"implicit={e['implicit']}")
    ent = r["entanglement"]
    print(f" trajectories={len(ent['trajectories'])} "
          f"simultaneous_pairs={ent['simultaneous_pairs']} "
          f"crossings={ent['crossings']}")
    for l in r["lint"]:
        if not l["ok"]:
            print(f" lint {l['rule']} FAIL {l['detail']}")
    assert r["unsupported"] == []
    return r


if __name__ == "__main__":
    r1 = run("dual vs longsword, one parry", DUAL_ONE_PARRY)
    outs = sorted(e["outcome"] for e in r1["events"] if e["type"] == "strike")
    assert outs == ["hit_unblocked", "parried"], outs
    assert r1["entanglement"]["simultaneous_pairs"] == 1

    r2 = run("dual vs dual defense", DUAL_TWO_PARRY)
    assert r2["passed"], r2["errors"]

    r3 = run("1v2 chain block ok", CHAIN_OK)
    assert r3["passed"], r3["errors"]
    gaps = [e["chain_gap_s"] for e in r3["events"]
            if e["type"] == "strike" and "chain_gap_s" in e]
    assert gaps and abs(gaps[0] - 0.45) < 1e-6, gaps

    r4 = run("1v2 chain block too tight", CHAIN_FAIL)
    assert not r4["passed"]
    assert any(l["rule"] == "entanglement" and not l["ok"] for l in r4["lint"])

    r5 = run("1v2 tight but dual hand", CHAIN_FAIL_DUAL)
    assert r5["passed"], r5["errors"]

    r6 = run("3-way target switch", THREE_WAY)
    assert r6["passed"], r6["errors"]
    switches = [e for e in r6["events"] if e["type"] == "target_switch"]
    assert len(switches) == 1 and switches[0]["from"] == "B" \
        and switches[0]["to"] == "C", switches
    assert r6["entanglement"]["crossings"], "expected crossing trajectories"

    # check() exposes the new vocabulary
    chk = engine.check(DUAL_TWO_PARRY)
    assert chk["ok"] and "dual_strike" in chk["vocabulary"]["strike_verbs"]
    assert chk["vocabulary"]["hands"] == ["left", "right"]
    print("ALL PASS")
