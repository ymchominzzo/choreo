#!/usr/bin/env python3
"""Duel vocabulary tests + style matches (kendo/fencing, iaido/hema,
 gladiator/hema, krav-maga/kendo).
All constants are engine assumptions, not measurements."""
import json, engine

MATCH1 = """physics preset=realistic
actor A = biped(mass=70, scale=1.0)
actor B = biped(mass=65, scale=1.0)
prop shinai = rigid(mass=0.5)
prop epee = rigid(mass=0.8)
attach(shinai, A.hand_r)
attach(epee, B.hand_r)
A at(-0.95, 0)
B at(0.95, 0)
A | stance(chudan) | strike(target=head, arc=vertical, fumikomi=true, blade=1.15, dur=0.32)
B | parry(contact=forte, delay=0.10) | riposte(target=torso, lunge=true, blade=0.9, dur=0.28)
A | parry(contact=mid_blade, delay=0.08) | strike(target=wrist, arc=diagonal, blade=1.15, dur=0.25)
B | parry(contact=tip, delay=0.05)
"""

MATCH2 = """physics preset=realistic
actor C = biped(mass=70, scale=1.0)
actor D = biped(mass=80, scale=1.0)
prop katana = rigid(mass=1.0)
prop longsword = rigid(mass=1.5)
attach(katana, C.hip_l)
attach(longsword, D.hand_r)
C at(-0.9, 0)
D at(0.9, 0)
C | draw_cut(target=wrist, arc=horizontal, blade=0.75, dur=0.22, step=0.5)
D | versetzen(contact=mid_blade, delay=0.30) | thrust(target=face, blade=1.1, dur=0.30)
C | parry(contact=mid_blade, delay=0.12) | cut_down(target=head, blade=0.75, dur=0.35, step=0.5)
D | parry(contact=forte, delay=0.10) | strike(target=torso, arc=diagonal, blade=1.1, dur=0.38)
C | parry(contact=mid_blade, delay=0.45)
"""

MATCH3 = """physics preset=realistic
actor G = biped(mass=85, scale=1.0)
actor D = biped(mass=80, scale=1.0)
prop gladius = rigid(mass=0.8)
prop scutum = rigid(mass=6.0)
prop longsword = rigid(mass=1.5)
attach(gladius, G.hand_r)
attach(scutum, G.hand_l)
attach(longsword, D.hand_r)
G at(-0.8, 0)
D at(0.8, 0)
D | guard(vom_tag) | strike(target=torso, arc=diagonal, blade=1.1, dur=0.35)
G | shield_block(contact=shield, delay=0.08) | pommel(target=face, step=0.6, dur=0.25)
D | parry(contact=mid_blade, delay=0.10)
G | shield_bash(target=torso, step=0.7, dur=0.30)
D | parry(contact=tip, delay=0.05) | thrust(target=torso, blade=1.1, dur=0.30)
G | shield_block(contact=shield, delay=0.06) | grapple(target=torso, step=0.8, dur=0.40)
D | parry(contact=mid_blade, delay=0.15)
"""

MATCH4 = """physics preset=realistic
actor K = biped(mass=70, scale=1.0)
actor A = biped(mass=70, scale=1.0)
prop shinai = rigid(mass=0.5)
attach(shinai, A.hand_r)
K at(-0.95, 0)
A at(0.95, 0)
A | stance(chudan) | strike(target=head, arc=vertical, fumikomi=true, blade=1.15, dur=0.32)
K | deflect(contact=forearm, delay=0.12) | elbow(target=torso, dur=0.20)
A | strike(target=wrist, arc=diagonal, blade=1.15, dur=0.25)
K | disarm(contact=wrist, delay=0.10) | knee(target=torso, step=1.3, dur=0.25)
A | parry(contact=mid_blade, delay=0.08)
K | escape(dur=0.50)
"""

def run(name, dsl):
    r = engine.evaluate(engine.parse(dsl))
    print(f"== {name} passed={r['passed']} unsupported={r['unsupported']}")
    for e in r["events"]:
        if e["type"] == "strike":
            print(f" t={e['t']} {e['actor']}->{e['defender']} {e['verb']} target={e['target']} "
                  f"gap={e['gap_m']} reach={e['reach_m']} overshoot={e['overshoot_m']} "
                  f"outcome={e['outcome']} contact={e.get('contact_param')} pen={e.get('penetration_m')}")
    for l in r["lint"]:
        print(f" lint {l['rule']}[{l['severity']}] {'PASS' if l['ok'] else 'FAIL'} {l['detail']}")
    return r

if __name__ == "__main__":
    r1 = run("kendo vs fencing", MATCH1)
    r2 = run("iaido vs hema", MATCH2)
    r3 = run("gladiator vs hema", MATCH3)
    r4 = run("krav-maga vs kendo", MATCH4)
    assert r1["unsupported"] == [] and r2["unsupported"] == []
    assert r3["unsupported"] == [] and r4["unsupported"] == []
    json.dump({"match1": r1, "match2": r2, "match3": r3, "match4": r4},
              open("duel_matches.json", "w"),
              ensure_ascii=False, indent=1)
