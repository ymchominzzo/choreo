#!/usr/bin/env python3
"""Synchronization/divergence tests: intentional sync vs emergent
divergence as entity count grows (5/24/60), ensemble vs battle
presets, per-entity tolerance/strength overrides, threshold lint
warning. All preset constants are engine assumptions, not
measurements; jitter streams are seeded per entity so the N
comparison keeps the first entities comparable."""
import engine


def actors(n, extra=""):
    lines = [f"actor D{i} = biped(mass=60, scale=1.0)" for i in range(n)]
    return "\n".join(lines) + "\n" + extra


def run(name, dsl):
    r = engine.evaluate(engine.parse(dsl))
    sy = r["sync"]
    print(f"== {name} passed={r['passed']} unsupported={r['unsupported']}")
    print(f" preset={sy['preset']} members={sy['members']} beats={sy['beats']} "
          f"rms={sy['rms_m']}m max={sy['max_m']}m peak={sy['peak_m']}m"
          f"@{sy['peak_beat']} peak_ratio={sy['peak_ratio']} "
          f"first_exceed_beat={sy['first_exceed_beat']} "
          f"over_beats={sy['over_beats']}/{sy['beats']} "
          f"rms_growth={sy['rms_growth_m_per_beat']}m/beat")
    print(f" series={[(s['beat'], s['rms_m'], s['max_m'], s['over']) for s in sy['series']]}")
    for l in r["lint"]:
        if not l["ok"]:
            print(f" lint {l['rule']} {l['severity']} FAIL {l['detail']}")
    assert r["unsupported"] == []
    return r


if __name__ == "__main__":
    # Entity-count scaling, ensemble (group dance) preset, 64 beats.
    ens = {}
    for n in (5, 24, 60):
        ens[n] = run(f"ensemble {n}인",
                     actors(n, "sync preset=ensemble beats=64\n"))
        assert ens[n]["passed"], ens[n]["errors"]
    peaks = [ens[n]["sync"]["peak_m"] for n in (5, 24, 60)]
    assert peaks[0] < peaks[1] < peaks[2], peaks  # worst member worsens with N

    # Same scene, tighter tolerance: threshold crossing arrives
    # earlier and lasts longer as N grows; lint is a warning, so the
    # scene still passes (divergence is reported, not blocking).
    tight = {}
    for n in (5, 24, 60):
        tight[n] = run(f"ensemble {n}인 tolerance=0.10",
                       actors(n, "sync preset=ensemble beats=64 tolerance=0.10\n"))
        assert tight[n]["passed"], tight[n]["errors"]
        assert any(l["rule"] == "divergence" and not l["ok"]
                   and l["severity"] == "warning" for l in tight[n]["lint"])
    firsts = [tight[n]["sync"]["first_exceed_beat"] for n in (5, 24, 60)]
    overs = [tight[n]["sync"]["over_beats"] for n in (5, 24, 60)]
    assert firsts[0] > firsts[1] > firsts[2], firsts
    assert overs[0] < overs[1] < overs[2], overs

    # Battle preset via squads: weak anchor, loose tolerance.
    # Absolute divergence is far larger than ensemble at same N,
    # but inside the battle tolerance.
    bat = run("battle squad 60인",
              "squad red(members=30, rows=3, spacing=1.0, depth=1.0, x=-1.0, weapon=spear, shield=true)\n"
              "squad blue(members=30, rows=3, spacing=1.0, depth=1.0, x=1.0, weapon=axe, facing=-1)\n"
              "sync preset=battle beats=64\n")
    assert bat["sync"]["members"] == 60
    assert bat["sync"]["peak_m"] > 3 * ens[60]["sync"]["peak_m"]
    assert bat["passed"], bat["errors"]

    # Per-entity override: one dancer with no sync strength and a
    # tight tolerance is the worst member; the rest stay ensemble.
    solo = run("per-entity override",
               actors(4) +
               "actor Solo = biped(mass=60, sync_strength=0.0, tolerance=0.05)\n"
               "sync preset=ensemble beats=64\n")
    assert solo["sync"]["worst"][0]["name"] == "Solo", solo["sync"]["worst"]
    assert solo["sync"]["peak_ratio"] > 1.0

    # No sync declaration and no per-entity params: model stays off,
    # existing scenes are unchanged.
    plain = engine.evaluate(engine.parse(actors(3)))
    assert "sync" not in plain and plain["unsupported"] == []
    # verdict/1 shape; severity vocabulary is SARIF level, never "warn".
    assert plain["schema"] == "verdict/1" and plain["tool"] == "choreo"
    assert all(l["severity"] in ("error", "warning", "note", "none")
               for l in tight[60]["lint"])
    assert tight[60]["warnings"] and all(
        l["severity"] == "warning" for l in tight[60]["warnings"])

    # check(): vocabulary + range/preset errors with line numbers.
    chk = engine.check(actors(2, "sync preset=ensemble beats=64\n"))
    assert chk["ok"] and chk["vocabulary"]["sync_presets"] == ["battle", "ensemble"]
    bad = engine.check("actor A = biped(mass=60, sync_strength=1.5)\n"
                       "sync preset=nope beats=0\n")
    assert not bad["ok"] and len(bad["errors"]) == 3, bad["errors"]
    print("ALL PASS")
