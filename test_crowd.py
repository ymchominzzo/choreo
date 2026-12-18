#!/usr/bin/env python3
"""Crowd LOD + non-uniform variant tests: one template sampled from
truncated-normal height/speed, weighted colour/prop choice and clustered
positions; judgement tiered near(<=60 individual)/mid(cluster aggregate)/
far(density+flow). Distribution defaults are assumptions. Seed must
reproduce the identical crowd (checksum)."""
import time

import engine


def run(name, dsl):
    t0 = time.time()
    r = engine.evaluate(engine.parse(dsl))
    dt = time.time() - t0
    c = list(r["crowds"].values())[0]
    print(f"== {name} {dt:.3f}s passed={r['passed']} unsupported={r['unsupported']}")
    print(f" tiers={c['tiers']} near_pairs={c['near_pairs_checked']} "
          f"near_min={c['near_min_spacing_before_m']}->{c['near_min_spacing_m']}m "
          f"close={c['near_close_pairs']}->{c['near_close_pairs_after']} "
          f"disp={c['near_mean_displacement_m']}m mid_cells={c['mid_cells']} "
          f"density={c['density_per_m2']}/m2 far_flow={c['far_mean_flow_mps']}m/s")
    print(f" height mean={c['height']['mean']} sd={c['height']['sd']} "
          f"range={c['height']['min']}..{c['height']['max']} | "
          f"speed mean={c['speed']['mean']} sd={c['speed']['sd']} "
          f"range={c['speed']['min']}..{c['speed']['max']} "
          f"clamped={c['clamped_samples']}")
    print(f" colors={c['colors']} props={c['props']} clusters={c['clusters']} "
          f"checksum={c['checksum']}")
    assert r["unsupported"] == []
    return r, c, dt


if __name__ == "__main__":
    # Zombie horde: 3000 from one biped template. Only the nearest 60
    # get individual judgement; the rest is aggregate/density.
    r, c, dt = run("zombie 3000인",
                   "crowd zombies(members=3000, template=biped, seed=1)\n")
    assert c["tiers"] == {"near": 60, "mid": 540, "far": 2400}, c["tiers"]
    assert c["near_pairs_checked"] == 1770
    assert c["near_close_pairs_after"] == 0
    assert c["near_min_spacing_m"] >= 0.5 - 1e-9
    assert r["passed"], r["errors"]
    assert dt < 2.0, dt
    # non-uniform variants actually spread around the template means
    assert abs(c["height"]["mean"] - 1.70) < 0.02
    assert 0.06 < c["height"]["sd"] < 0.10
    assert abs(c["speed"]["mean"] - 1.1) < 0.05
    assert 0.28 < c["speed"]["sd"] < 0.42
    # weighted choice follows the weights (gray 5/11, none 7/10)
    assert 0.40 < c["colors"]["gray"] / 3000 < 0.51
    assert 0.64 < c["props"]["none"] / 3000 < 0.76
    assert c["clusters"]["size_min"] < 125 < c["clusters"]["size_max"]

    # Seed reproducibility: same seed identical checksum, other seed differs.
    _, c2, _ = run("zombie 3000인 seed=1 재현",
                   "crowd zombies(members=3000, template=biped, seed=1)\n")
    _, c3, _ = run("zombie 3000인 seed=2",
                   "crowd zombies(members=3000, template=biped, seed=2)\n")
    assert c2["checksum"] == c["checksum"]
    assert c3["checksum"] != c["checksum"]

    # Scaling: tier sizes stay capped while headcount grows; cost is
    # sampling O(n) + fixed near-tier pairs, not all-pairs.
    for n, tiers in ((60, {"near": 60, "mid": 0, "far": 0}),
                     (600, {"near": 60, "mid": 540, "far": 0}),
                     (10000, {"near": 60, "mid": 540, "far": 9400})):
        _, cn, dtn = run(f"scaling {n}인",
                         f"crowd z(members={n}, seed=7, width=160, depth=100, "
                         f"clusters=48, cluster_spread=5)\n")
        assert cn["tiers"] == tiers, cn["tiers"]
        assert cn["near_pairs_checked"] == 1770
        assert dtn < 2.0, dtn

    # Small crowd: everyone is near/individual. Custom caps respected.
    _, cs, _ = run("small 30인", "crowd z(members=30, seed=1)\n")
    assert cs["tiers"] == {"near": 30, "mid": 0, "far": 0}
    _, cc, _ = run("custom caps", "crowd z(members=500, seed=1, near_cap=20, mid_cap=100)\n")
    assert cc["tiers"] == {"near": 20, "mid": 100, "far": 380}

    # Custom distributions: tighter height, faster speed, own weights.
    _, cd, _ = run("custom dist",
                   "crowd z(members=2000, seed=5, height_mean=1.85, height_sd=0.03, "
                   "speed_mean=2.0, speed_sd=0.2, colors=red:9|blue:1, props=hat:1)\n")
    assert abs(cd["height"]["mean"] - 1.85) < 0.02 and cd["height"]["sd"] < 0.05
    assert abs(cd["speed"]["mean"] - 2.0) < 0.05
    assert cd["colors"]["red"] / 2000 > 0.8 and cd["props"] == {"hat": 2000}

    # No crowd declaration: result unchanged.
    plain = engine.evaluate(engine.parse("actor A = biped(mass=60)\n"))
    assert "crowds" not in plain and plain["unsupported"] == []

    # check(): vocabulary + semantic errors with line numbers.
    chk = engine.check("crowd z(members=3000, seed=1)\n")
    assert chk["ok"] and chk["vocabulary"]["crowd_tiers"] == ["near", "mid", "far"]
    bad = engine.check("crowd z(members=0, template=nope, width=-1, colors=gray:-2)\n")
    assert not bad["ok"] and len(bad["errors"]) == 4, bad["errors"]
    print("ALL PASS")
