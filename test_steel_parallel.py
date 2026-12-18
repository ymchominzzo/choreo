"""Steel parallel structure tests. Run: python3 test_steel_parallel.py
Exactness is the claim: grid/grouped/batch forms must return identical
results to the naive forms, only with fewer candidates or bounded
divergence. Timing figures printed are this-machine observations."""
import math
import random
import time

import steel_parallel as sp

fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f" {detail}" if detail else ""))
    if not cond:
        fails.append(name)


# 1. skeleton FK by levels == per-chain vector sum
joints = {
    "hips": dict(parent=None, offset=(0, 1.0, 0)),
    "spine": dict(parent="hips", offset=(0, 0.3, 0)),
    "head": dict(parent="spine", offset=(0, 0.4, 0)),
    "arm_l": dict(parent="spine", offset=(-0.4, 0.2, 0)),
    "hand_l": dict(parent="arm_l", offset=(-0.3, -0.2, 0)),
    "arm_r": dict(parent="spine", offset=(0.4, 0.2, 0)),
    "leg_l": dict(parent="hips", offset=(-0.15, -0.9, 0)),
    "leg_r": dict(parent="hips", offset=(0.15, -0.9, 0)),
}
pos, levels = sp.forward_kinematics(joints)
check("fk levels", levels == [["hips"], ["spine", "leg_l", "leg_r"],
                              ["head", "arm_l", "arm_r"], ["hand_l"]],
      str(levels))
check("fk == chain vector sum",
      all(all(math.isclose(a, b) for a, b in
              zip(pos[n], sp.chain_vector_sum(joints, n))) for n in joints))
check("fk hand_l", pos["hand_l"] == (-0.7, 1.3, 0.0), str(pos["hand_l"]))
try:
    sp.level_batches({"a": dict(parent="b", offset=(0, 0, 0)),
                      "b": dict(parent="a", offset=(0, 0, 0))})
    check("fk cycle rejected", False)
except ValueError:
    check("fk cycle rejected", True)

# 2. deformation = weighted vector sum; squash field only
pts = [(0.0, 1.0, 0.0), (0.0, 0.0, 0.0), (5.0, 0.0, 0.0)]
fields = [dict(center=(0, 0, 0), vector=(0, -0.5, 0), radius=2.0),
          dict(center=(0, 1, 0), vector=(0.2, 0, 0), radius=1.0)]
deformed, disp = sp.deform_points(pts, fields)
check("deform centre full weight", disp[1] == (0.0, -0.5, 0.0), str(disp[1]))
check("deform outside untouched", disp[2] == (0.0, 0.0, 0.0))
check("deform sum of two fields",
      math.isclose(disp[0][0], 0.2) and math.isclose(disp[0][1], -0.25),
      str(disp[0]))

# 3. faces from vectors
face = sp.face_from_vectors((0, 0, 0), (2, 0, 0), (0, 3, 0))
check("face area/normal", face["area"] == 6.0 and face["normal"] == (0, 0, 6)
      and not face["degenerate"])
check("face degenerate reported",
      sp.face_from_vectors((0, 0, 0), (1, 0, 0), (2, 0, 0))["degenerate"])
patch = sp.grid_faces((0, 0, 0), (1, 0, 0), (0, 1, 0), 3, 2)
check("grid faces", len(patch) == 6
      and patch[-1]["corners"][2] == (3.0, 2.0, 0.0))

# 4. DOF grouping / kernel choice / packing / supernodes
worlds = [dict(id=f"w{i}", dof=d) for i, d in
          enumerate([4, 300, 6, 5000, 40, 7, 260])]
groups = sp.group_by_dof(worlds)
check("dof groups similar together",
      [sorted(w["dof"] for w in g) for g in groups]
      == [[4, 6, 7], [40], [260, 300], [5000]], str(groups))
check("kernel choice", sp.choose_kernel(10) == "tiny"
      and sp.choose_kernel(200) == "standard"
      and sp.choose_kernel(3000) == "supernode")
packs = sp.pack_tiny([dict(id=i) for i in range(70)])
check("tiny packs warp-sized", [len(p) for p in packs] == [32, 32, 6])
check("supernode chunks", sp.supernode_chunks(1500, 512)
      == [(0, 512), (512, 1024), (1024, 1500)])

# 5. world batch: isolation, order, capacity
shared = {"count": 0}


def step(world):
    world["count"] += 1  # mutates its copy only
    return dict(id=world["id"], count=world["count"],
                rows=[world["id"]] * world.get("emit", 1))


batch = [dict(id=i, count=shared["count"], capacity=2) for i in range(50)]
r1 = sp.run_worlds(batch, step, workers=1)
r8 = sp.run_worlds(batch, step, workers=8)
check("worlds isolated + ordered", r1 == r8
      and [r["id"] for r in r8] == list(range(50))
      and all(r["count"] == 1 for r in r8) and shared["count"] == 0)
try:
    sp.run_worlds([dict(id="x", count=0, capacity=1, emit=3)], step)
    check("capacity enforced", False)
except ValueError:
    check("capacity enforced", True)

# 6. grid close pairs == all pairs, fewer candidates (crowd near tier)
rng = random.Random(42)
points = [(rng.uniform(-20, 20), rng.uniform(-15, 15)) for _ in range(3000)]
t0 = time.perf_counter()
pairs, cand = sp.close_pairs_grid(points, 0.5)
t_grid = time.perf_counter() - t0
brute = [(i, j, math.hypot(points[i][0] - points[j][0],
                           points[i][1] - points[j][1]))
         for i in range(300) for j in range(i + 1, 300)
         if math.hypot(points[i][0] - points[j][0],
                       points[i][1] - points[j][1]) < 0.5]
sub_pairs, _ = sp.close_pairs_grid(points[:300], 0.5)
check("grid pairs exact vs brute", sub_pairs == brute,
      f"pairs={len(brute)}")
all_pairs = 3000 * 2999 // 2
check("grid candidates << all pairs", cand < all_pairs // 20,
      f"candidates={cand} all={all_pairs} grid_time={t_grid:.3f}s")

# 7. collision broadphase exact vs brute
ents = [dict(x=rng.uniform(-30, 30), z=rng.uniform(-30, 30),
             radius=rng.choice([0.25, 0.5, 1.0])) for _ in range(800)]
hits, ccand = sp.collision_candidates(ents)
brute_hits = [(i, j, math.hypot(ents[i]["x"] - ents[j]["x"],
                                ents[i]["z"] - ents[j]["z"]))
              for i in range(800) for j in range(i + 1, 800)
              if math.hypot(ents[i]["x"] - ents[j]["x"],
                            ents[i]["z"] - ents[j]["z"])
              < ents[i]["radius"] + ents[j]["radius"]]
check("collision hits exact vs brute", hits == brute_hits,
      f"hits={len(hits)} candidates={ccand} all={800 * 799 // 2}")

# 8. sync batch step == naive per-member step, grouped by params
members = [dict(strength=0.3, tolerance=0.2, jitter=0.03)] * 5 + \
          [dict(strength=0.0, tolerance=0.05, jitter=0.03)]
dev = [(rng.uniform(-0.1, 0.1), rng.uniform(-0.1, 0.1)) for _ in members]
noise = [(rng.gauss(0, 0.03), rng.gauss(0, 0.03)) for _ in members]
new, sgroups = sp.sync_step_batch(dev, members, 0.2, noise)
naive = []
for i, m in enumerate(members):
    nb = [dev[(i - 1) % 6], dev[(i + 1) % 6]]
    naive.append(tuple(
        dev[i][ax] - m["strength"] * dev[i][ax]
        + 0.2 * (sum(x[ax] for x in nb) / 2 - dev[i][ax]) + noise[i][ax]
        for ax in range(2)))
check("sync batch == naive",
      all(all(math.isclose(a, b) for a, b in zip(x, y))
          for x, y in zip(new, naive)))
check("sync param groups", sorted(len(v) for v in sgroups.values()) == [1, 5])

print("ALL PASS" if not fails else f"FAILURES: {fails}")
raise SystemExit(1 if fails else 0)
