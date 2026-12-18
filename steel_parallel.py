"""Steel-style parallel structure applied to Choreo judgement.

Design source (user-supplied summary, 2026-12-18): Steel parallelises
thousands of independent simulation worlds in batches, each world with a
fixed-capacity constraint/response allocation; inside a mechanism it
traverses independent joint-tree branches level by level (up to 32
threads), coalesces large mechanisms into sparse supernodes, and packs
several small worlds into one warp with a register-based tiny kernel.
Length divergence is mitigated by grouping similar DOF.

Mapping to Choreo (this module, standard library only, deterministic):

- Vector-sum skeleton: a joint world position is the root plus the sum of
  bone offset vectors along its chain. Independent branches share only
  their ancestors, so joints at the same tree depth form one parallel
  level (``level_batches`` / ``forward_kinematics``).
- Vector-sum deformation: displacement at a point is the weighted sum of
  deformation field vectors (squash/stretch/bend are field choices, not
  separate code paths) (``deform_points``).
- Faces from vectors: a quad face is origin + u, origin + u + v,
  origin + v; normal and area come from cross(u, v)
  (``face_from_vectors`` / ``grid_faces``).
- World batch: independent scene variants (seed/dial sweeps, A/B takes)
  run as isolated worlds with fixed capacity; results keep input order
  regardless of worker count (``run_worlds``).
- Similar-DOF grouping + kernel choice: worlds are bucketed by DOF
  magnitude, small worlds pack into warp lanes (tiny kernel), large
  entity sets split into sparse supernode chunks
  (``group_by_dof`` / ``choose_kernel`` / ``pack_tiny`` /
  ``supernode_chunks``).
- Crowd/collision judgement: near-tier spacing and collision broadphase
  use a uniform grid (supernode cells) instead of all pairs; close-pair
  results are exact, only candidate enumeration shrinks
  (``close_pairs_grid`` / ``collision_candidates``).
- Sync judgement: members with identical (strength, tolerance, jitter)
  form one parameter group processed as a batch; the update math is the
  same ring model as engine._evaluate_sync (``sync_step_batch``).

Limits, stated plainly: this is a Python judgement layer, not a GPU
kernel. "Warp"/"tiny kernel"/"supernode" here are scheduling and
grouping decisions with exact-result guarantees, not hardware claims.
Threading only helps when the step function releases the GIL or waits;
for pure-Python math the win is candidate reduction (grid) and grouping,
not threads. Thresholds below are assumptions, not measurements.
"""

import copy
import math
from concurrent.futures import ThreadPoolExecutor

# Assumption thresholds (not measured): a world at or below TINY_DOF_MAX
# packs into warp lanes; above SUPERNODE_MIN entities, split into chunks.
TINY_DOF_MAX = 64
SUPERNODE_MIN = 512
WARP_SIZE = 32  # mirrors the 32-thread level width in the source summary


# ---------------------------------------------------------------- vectors

def vadd(a, b):
    return tuple(x + y for x, y in zip(a, b))


def vsub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def vscale(a, s):
    return tuple(x * s for x in a)


def vdot(a, b):
    return sum(x * y for x, y in zip(a, b))


def vcross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def vnorm(a):
    return math.sqrt(vdot(a, a))


def vsum(vectors):
    """Vector sum; the one operation skeleton, deformation and faces share."""
    out = (0.0, 0.0, 0.0)
    for v in vectors:
        out = vadd(out, v)
    return out


# ------------------------------------------------------- skeleton (FK levels)

def level_batches(joints):
    """Group joint names by tree depth. Same-depth joints are independent
    branches (they share ancestors only), so one depth = one parallel
    level. joints: {name: {"parent": name|None, "offset": (x,y,z)}}.
    Raises ValueError on unknown parent or cycle."""
    depth = {}

    def depth_of(name, seen):
        if name in depth:
            return depth[name]
        if name in seen:
            raise ValueError(f"joint cycle at {name}")
        parent = joints[name].get("parent")
        if parent is None:
            depth[name] = 0
        elif parent not in joints:
            raise ValueError(f"joint {name} unknown parent {parent}")
        else:
            depth[name] = depth_of(parent, seen | {name}) + 1
        return depth[name]

    for name in joints:
        depth_of(name, set())
    levels = {}
    for name in joints:  # declaration order inside a level: deterministic
        levels.setdefault(depth[name], []).append(name)
    return [levels[d] for d in sorted(levels)]


def forward_kinematics(joints, root=(0.0, 0.0, 0.0)):
    """World position per joint = root + sum of offsets along the chain.
    Computed level by level; a level reads only finished ancestor levels,
    which is exactly the branch-parallel traversal. Returns
    (positions, levels)."""
    levels = level_batches(joints)
    positions = {}
    for level in levels:
        for name in level:
            parent = joints[name].get("parent")
            base = root if parent is None else positions[parent]
            positions[name] = vadd(base, tuple(joints[name]["offset"]))
    return positions, levels


def chain_vector_sum(joints, name, root=(0.0, 0.0, 0.0)):
    """Reference form: walk one chain and sum its offset vectors.
    forward_kinematics must agree with this for every joint."""
    offsets = []
    cur = name
    while cur is not None:
        offsets.append(tuple(joints[cur]["offset"]))
        cur = joints[cur].get("parent")
    return vadd(root, vsum(offsets))


# ------------------------------------------------------------ deformation

def deform_points(points, fields):
    """Displacement = weighted sum of field vectors. Each field:
    {center, vector, radius, falloff?} with weight
    max(0, 1 - dist/radius) ** falloff (falloff default 1, linear).
    Squash, stretch and bend differ only in the declared vectors.
    Returns (deformed_points, displacements)."""
    deformed, displacements = [], []
    for p in points:
        terms = []
        for f in fields:
            radius = float(f["radius"])
            if radius <= 0:
                raise ValueError("deformation field radius must be > 0")
            d = vnorm(vsub(p, tuple(f["center"])))
            w = max(0.0, 1.0 - d / radius) ** float(f.get("falloff", 1.0))
            if w > 0:
                terms.append(vscale(tuple(f["vector"]), w))
        disp = vsum(terms)
        displacements.append(disp)
        deformed.append(vadd(p, disp))
    return deformed, displacements


# ------------------------------------------------------------------- faces

def face_from_vectors(origin, u, v):
    """Quad face spanned by vectors u and v from origin. Normal/area from
    cross(u, v); degenerate (parallel u, v) faces are reported, not hidden."""
    origin, u, v = tuple(origin), tuple(u), tuple(v)
    normal = vcross(u, v)
    area = vnorm(normal)
    return dict(
        corners=[origin, vadd(origin, u), vadd(origin, vadd(u, v)),
                 vadd(origin, v)],
        normal=normal,
        area=area,
        degenerate=area < 1e-12,
    )


def grid_faces(origin, u, v, nu, nv):
    """nu x nv quad patch; cell (i, j) origin is origin + i*u + j*v
    (vector sum again). Returns list of face dicts with cell indices."""
    faces = []
    for j in range(nv):
        for i in range(nu):
            cell_origin = vsum([tuple(origin), vscale(tuple(u), i),
                                vscale(tuple(v), j)])
            face = face_from_vectors(cell_origin, u, v)
            face["cell"] = (i, j)
            faces.append(face)
    return faces


# ------------------------------------------------------------- world batch

def group_by_dof(worlds):
    """Bucket worlds by DOF magnitude (power-of-two bucket) so similar
    lengths run together and divergence stays bounded. Order inside a
    bucket is input order; buckets returned sorted by size class."""
    buckets = {}
    for w in worlds:
        dof = max(1, int(w.get("dof", 1)))
        bucket = dof.bit_length()  # 1-2, 3-4, 5-8, ... same class
        buckets.setdefault(bucket, []).append(w)
    return [buckets[b] for b in sorted(buckets)]


def choose_kernel(dof):
    """tiny: pack into warp lanes. supernode: sparse chunking.
    standard: one world per lane. Thresholds are assumptions."""
    if dof <= TINY_DOF_MAX:
        return "tiny"
    if dof >= SUPERNODE_MIN:
        return "supernode"
    return "standard"


def pack_tiny(worlds, warp_size=WARP_SIZE):
    """Pack small worlds into warp-sized lane groups. Returns list of
    packs; each pack is a list of world ids, at most warp_size long."""
    ids = [w["id"] for w in worlds]
    return [ids[i:i + warp_size] for i in range(0, len(ids), warp_size)]


def supernode_chunks(n_entities, chunk=SUPERNODE_MIN):
    """Split a large entity set into sparse supernode index ranges.
    Only ranges are materialised; empty space between entities costs
    nothing, which is the point of the sparse form."""
    if chunk <= 0:
        raise ValueError("chunk must be > 0")
    return [(s, min(s + chunk, n_entities))
            for s in range(0, n_entities, chunk)]


def run_worlds(worlds, step_fn, workers=1):
    """Run independent worlds in batch. Each world is deep-copied before
    step_fn sees it, so worlds cannot interfere through shared mutable
    state; fixed capacity is enforced when declared
    (world["capacity"] = max constraint/response rows step_fn may emit
    as result["rows"]). Results return in input order for any worker
    count. step_fn(world) -> dict."""
    def run_one(world):
        result = step_fn(copy.deepcopy(world))
        capacity = world.get("capacity")
        if capacity is not None and len(result.get("rows", [])) > capacity:
            raise ValueError(
                f"world {world.get('id')} emitted "
                f"{len(result['rows'])} rows over capacity {capacity}")
        return result

    if workers and workers > 1 and len(worlds) > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(run_one, worlds))
    return [run_one(w) for w in worlds]


# ------------------------------------------- grid judgement (crowd/collision)

def _grid_cells(points, cell_size):
    cells = {}
    for i, p in enumerate(points):
        key = (math.floor(p[0] / cell_size), math.floor(p[1] / cell_size))
        cells.setdefault(key, []).append(i)
    return cells


def close_pairs_grid(points, min_dist):
    """Exact close pairs (distance < min_dist) via uniform grid cells of
    size min_dist: any close pair must sit in the same or a neighbouring
    cell, so candidate enumeration shrinks while the result is identical
    to all-pairs. points are (x, z) ground-plane pairs (crowd near tier).
    Returns (pairs, candidate_count); pairs are (i, j, dist), i < j,
    sorted. This replaces the O(n^2) near-tier scan when near_cap grows;
    at the current cap of 60 (1,770 pairs) either form is fine."""
    if min_dist <= 0:
        raise ValueError("min_dist must be > 0")
    cells = _grid_cells(points, min_dist)
    pairs, candidates = [], 0
    for (cx, cz), idxs in cells.items():
        neighbours = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                neighbours.extend(cells.get((cx + dx, cz + dz), []))
        for i in idxs:
            for j in neighbours:
                if j <= i:
                    continue
                candidates += 1
                d = math.hypot(points[i][0] - points[j][0],
                               points[i][1] - points[j][1])
                if d < min_dist:
                    pairs.append((i, j, d))
    pairs.sort()
    return pairs, candidates


def collision_candidates(entities):
    """Broadphase for circle entities [{x, z, radius}]: grid cell = twice
    the largest radius, candidate pairs from neighbouring cells, then an
    exact narrowphase distance check. Returns (hits, candidate_count)
    where hits are (i, j, dist) with dist < r_i + r_j. Exact result,
    fewer distance checks than all pairs when entities are spread out;
    worst case (all in one cell) degrades to all pairs, stated openly."""
    if len(entities) < 2:
        return [], 0
    cell = 2.0 * max(float(e["radius"]) for e in entities)
    if cell <= 0:
        raise ValueError("entity radius must be > 0")
    points = [(float(e["x"]), float(e["z"])) for e in entities]
    cells = _grid_cells(points, cell)
    hits, candidates = [], 0
    for (cx, cz), idxs in cells.items():
        neighbours = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                neighbours.extend(cells.get((cx + dx, cz + dz), []))
        for i in idxs:
            for j in neighbours:
                if j <= i:
                    continue
                candidates += 1
                d = math.hypot(points[i][0] - points[j][0],
                               points[i][1] - points[j][1])
                if d < entities[i]["radius"] + entities[j]["radius"]:
                    hits.append((i, j, d))
    hits.sort()
    return hits, candidates


# ------------------------------------------------------------ sync batching

def sync_param_groups(members):
    """Group sync members by identical (strength, tolerance, jitter):
    one parameter group = one batch with no per-member divergence.
    Returns {params_tuple: [member indices]}."""
    groups = {}
    for i, m in enumerate(members):
        key = (float(m["strength"]), float(m["tolerance"]),
               float(m["jitter"]))
        groups.setdefault(key, []).append(i)
    return groups


def sync_step_batch(deviations, members, coupling, noise):
    """One beat of the engine sync model, computed group by group.
    deviations/noise are per-member (x, y) vectors; members carry
    strength/tolerance/jitter. Math is identical to
    engine._evaluate_sync: restore -strength*e, ring-neighbour coupling,
    plus declared noise (noise is an input so the step stays pure and
    reproducible; the engine draws it from per-member seeded RNGs).
    Returns (new_deviations, groups)."""
    n = len(members)
    groups = sync_param_groups(members)
    new = [None] * n
    for (strength, _tol, _jit), idxs in groups.items():
        for i in idxs:
            if n > 2:
                nb = [deviations[(i - 1) % n], deviations[(i + 1) % n]]
            elif n == 2:
                nb = [deviations[(i + 1) % n]]
            else:
                nb = []
            out = []
            for ax in range(2):
                pull = -strength * deviations[i][ax]
                if nb:
                    pull += coupling * (
                        sum(x[ax] for x in nb) / len(nb) - deviations[i][ax])
                out.append(deviations[i][ax] + pull + noise[i][ax])
            new[i] = (out[0], out[1])
    return new, groups
