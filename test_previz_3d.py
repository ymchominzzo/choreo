#!/usr/bin/env python3
"""Tests for previz_3d.py — BVH export syntax / hierarchy / frames / FK round-trip.

Pure stdlib (runs under `python3 -S test_previz_3d.py`). The test file carries its
own independent minimal BVH parser + FK evaluator so the exported text is checked
the way an external consumer (Blender/Unity/Cascadeier) would read it:
  CHANNELS Zrotation Xrotation Yrotation → R_local = Rz(rz)·Rx(rx)·Ry(ry),
  root world position = OFFSET + position channels,
  child world position = parent_world_pos + parent_world_R · child_offset.
"""
import copy
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import pose_sheet as ps  # noqa: E402
import previz_3d as p3  # noqa: E402

FIXTURE_JOINTS = [
    "hips", "spine_1", "spine_2", "spine_3", "neck", "head",
    "left_arm", "right_arm", "left_elbow", "right_elbow", "left_hand", "right_hand",
    "left_leg", "right_leg", "left_knee", "right_knee", "left_foot", "right_foot",
]
FIXTURE_PARENTS = [-1, 0, 1, 2, 3, 4, 3, 3, 6, 7, 8, 9, 0, 0, 12, 13, 14, 15]
BASE_POSE = {
    "hips": (0.0, 0.90, 0.0), "spine_1": (0.0, 1.02, 0.01), "spine_2": (0.0, 1.15, 0.0),
    "spine_3": (0.0, 1.30, 0.0), "neck": (0.0, 1.46, 0.0), "head": (0.0, 1.60, 0.02),
    "left_arm": (0.18, 1.42, 0.0), "right_arm": (-0.18, 1.42, 0.0),
    "left_elbow": (0.34, 1.16, -0.02), "right_elbow": (-0.34, 1.16, -0.02),
    "left_hand": (0.45, 0.92, 0.04), "right_hand": (-0.45, 0.92, 0.04),
    "left_leg": (0.10, 0.88, 0.0), "right_leg": (-0.10, 0.88, 0.0),
    "left_knee": (0.12, 0.47, -0.01), "right_knee": (-0.12, 0.47, -0.01),
    "left_foot": (0.14, 0.07, -0.04), "right_foot": (-0.14, 0.07, -0.04),
}


def make_sway_track(frames=6, fps=30.0):
    """비강체 합성 트랙(관절 위치 직접 지정) — 문법·프레임 수 검증용."""
    world = []
    for k in range(frames):
        ph = 2.0 * math.pi * k / frames
        row = []
        for name in FIXTURE_JOINTS:
            x, y, z = BASE_POSE[name]
            if name in ("left_hand", "left_elbow"):
                x += 0.08 * math.sin(ph)
                y += 0.05 * math.cos(ph)
            row.append([round(x, 6), round(y, 6), round(z, 6)])
        world.append(row)
    return {
        "schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
        "rotation_frame": "bone_aligned", "fps": fps, "frames": frames,
        "joint_names": list(FIXTURE_JOINTS), "joint_parents": list(FIXTURE_PARENTS),
        "world_joints": world,
    }


# ------------------------------------------------------------- independent BVH parser
def _rot_axis(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == "X":
        return ((1.0, 0.0, 0.0), (0.0, c, -s), (0.0, s, c))
    if axis == "Y":
        return ((c, 0.0, s), (0.0, 1.0, 0.0), (-s, 0.0, c))
    return ((c, -s, 0.0), (s, c, 0.0), (0.0, 0.0, 1.0))


def _mmul(a, b):
    return tuple(tuple(sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3))
                 for i in range(3))


def _mvec(a, v):
    return tuple(a[i][0] * v[0] + a[i][1] * v[1] + a[i][2] * v[2] for i in range(3))


def euler_matrix(channels, values):
    """CHANNELS 순서대로 행렬을 왼쪽부터 곱한다 (BVH 표준)."""
    r = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    for name, val in zip(channels, values):
        if name.endswith("rotation"):
            r = _mmul(r, _rot_axis(name[0].upper(), val))
    return r


def parse_bvh(text):
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if lines[0] != "HIERARCHY":
        raise ValueError("missing HIERARCHY header")
    joints = []
    stack = []
    cur_idx = None
    i = 1
    while i < len(lines) and lines[i] != "MOTION":
        line = lines[i]
        if line.startswith("ROOT ") or line.startswith("JOINT "):
            kind, name = line.split(None, 1)
            parent = stack[-1] if stack else None
            cur_idx = len(joints)
            joints.append({"name": name, "kind": kind, "parent": parent,
                           "offset": None, "channels": []})
            i += 1
        elif line == "{":
            stack.append(cur_idx)
            i += 1
        elif line == "}":
            stack.pop()
            cur_idx = stack[-1] if stack else None
            i += 1
        elif line.startswith("End Site"):
            parent = stack[-1] if stack else None
            cur_idx = len(joints)
            joints.append({"name": "End Site", "kind": "End Site",
                           "parent": parent, "offset": None, "channels": []})
            i += 1
        elif line.startswith("OFFSET"):
            joints[cur_idx]["offset"] = [float(v) for v in line.split()[1:4]]
            i += 1
        elif line.startswith("CHANNELS"):
            parts = line.split()
            count = int(parts[1])
            joints[cur_idx]["channels"] = parts[2:2 + count]
            i += 1
        else:
            raise ValueError(f"unexpected BVH line: {line!r}")
    if lines[i] != "MOTION":
        raise ValueError("missing MOTION section")
    i += 1
    if not lines[i].startswith("Frames:"):
        raise ValueError("missing Frames:")
    n_frames = int(lines[i].split(":", 1)[1])
    i += 1
    if not lines[i].startswith("Frame Time:"):
        raise ValueError("missing Frame Time:")
    frame_time = float(lines[i].split(":", 1)[1])
    i += 1
    rows = []
    for ln in lines[i:]:
        rows.append([float(v) for v in ln.split()])
    return {"joints": joints, "frames": n_frames, "frame_time": frame_time, "rows": rows}


def evaluate_bvh_world(parsed):
    """파싱한 BVH → 프레임별 (월드 위치 {joint_index: (x,y,z)}, 월드 회전 {joint_index: 3×3}) 목록.

    월드 회전은 로컬 오일러 회전행렬의 부모→자식 누적 곱이다: wrot[c] = wrot[p] · R_local(c).
    """
    joints = parsed["joints"]
    out = []
    for row in parsed["rows"]:
        cursor = 0
        wpos = {}
        wrot = {}
        for idx, j in enumerate(joints):
            ch = j["channels"]
            vals = row[cursor:cursor + len(ch)]
            cursor += len(ch)
            trans = [0.0, 0.0, 0.0]
            for name, val in zip(ch, vals):
                if name == "Xposition":
                    trans[0] = val
                elif name == "Yposition":
                    trans[1] = val
                elif name == "Zposition":
                    trans[2] = val
            rot = euler_matrix(ch, vals)
            local = [j["offset"][k] + trans[k] for k in range(3)]
            p = j["parent"]
            if p is None:
                wpos[idx] = tuple(local)
                wrot[idx] = rot
            else:
                off_w = _mvec(wrot[p], tuple(local))
                wpos[idx] = tuple(wpos[p][k] + off_w[k] for k in range(3))
                wrot[idx] = _mmul(wrot[p], rot)
        if cursor != len(row):
            raise ValueError(f"row has {len(row)} values, channels expect {cursor}")
        out.append((wpos, wrot))
    return out


def evaluate_bvh(parsed):
    """파싱한 BVH → 프레임별 월드 위치 {joint_index: (x,y,z)} 목록."""
    return [wpos for wpos, _wrot in evaluate_bvh_world(parsed)]


def rigid_fk_track(frames=5, fps=24.0):
    """알려진 ZXY 오일러 회전으로 강체 FK 한 합성 트랙 (정확한 왕복 검증용)."""
    names = list(FIXTURE_JOINTS)
    parents = list(FIXTURE_PARENTS)
    offsets = {}
    rest = {}
    for j, name in enumerate(names):
        p = parents[j]
        if p == -1:
            rest[j] = (0.0, 0.9, 0.0)
            offsets[j] = (0.0, 0.0, 0.0)
        else:
            d = tuple(BASE_POSE[name][c] - BASE_POSE[names[p]][c] for c in range(3))
            offsets[j] = d
            rest[j] = tuple(BASE_POSE[names[p]][c] + d[c] for c in range(3))
    # frame-independent random-ish euler per joint (ZXY degrees), root position drift
    eul = {}
    for j in range(len(names)):
        eul[j] = ((10.0 * (j % 7) - 30.0), (7.5 * (j % 5) - 15.0), (12.0 * (j % 3) - 12.0))
    world_frames = []
    for k in range(frames):
        wpos = {0: (0.05 * k, 0.90 + 0.01 * k, -0.02 * k)}
        wrot = {0: _IDENTITY3}
        for j in range(1, len(names)):
            p = parents[j]
            rz, rx, ry = eul[j]
            r_local = euler_matrix(["Zrotation", "Xrotation", "Yrotation"], [rz, rx, ry])
            # vary a little per frame
            r_local = _mmul(r_local, _rot_axis("Y", 15.0 * math.sin(2 * math.pi * k / frames)))
            wrot[j] = _mmul(wrot[p], r_local)
            off_w = _mvec(wrot[p], offsets[j])
            wpos[j] = tuple(wpos[p][c] + off_w[c] for c in range(3))
        world_frames.append([[round(v, 6) for v in wpos[j]] for j in range(len(names))])
    return {
        "schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
        "rotation_frame": "bone_aligned", "fps": fps, "frames": frames,
        "joint_names": names, "joint_parents": parents,
        "world_joints": world_frames,
    }


_IDENTITY3 = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


# ----------------------------------------- native rotation-channel helpers
def _rot_axis_angle_quat(axis, deg):
    """단위 축·각(°) → 쿼터니언 [x, y, z, w]."""
    n = math.sqrt(sum(v * v for v in axis))
    a = [v / n for v in axis]
    h = math.radians(deg) / 2.0
    s = math.sin(h)
    return (a[0] * s, a[1] * s, a[2] * s, math.cos(h))


def _quat_to_mat(q):
    """쿼터니언 [x, y, z, w] → 회전행렬 (테스트 독립 구현)."""
    x, y, z, w = q
    return ((1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - z * w), 2.0 * (x * z + y * w)),
            (2.0 * (x * y + z * w), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - x * w)),
            (2.0 * (x * z - y * w), 2.0 * (y * z + x * w), 1.0 - 2.0 * (x * x + y * y)))


def _matrix_to_quat(m):
    """회전행렬 → 쿼터니언 [x, y, z, w] (Shepperd, 테스트 독립 구현)."""
    t = m[0][0] + m[1][1] + m[2][2]
    if t > 0.0:
        s = math.sqrt(t + 1.0) * 2.0
        w = 0.25 * s
        x = (m[2][1] - m[1][2]) / s
        y = (m[0][2] - m[2][0]) / s
        z = (m[1][0] - m[0][1]) / s
    elif m[0][0] >= m[1][1] and m[0][0] >= m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2.0
        w = (m[2][1] - m[1][2]) / s
        x = 0.25 * s
        y = (m[0][1] + m[1][0]) / s
        z = (m[0][2] + m[2][0]) / s
    elif m[1][1] >= m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2.0
        w = (m[0][2] - m[2][0]) / s
        x = (m[0][1] + m[1][0]) / s
        y = 0.25 * s
        z = (m[1][2] + m[2][1]) / s
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2.0
        w = (m[1][0] - m[0][1]) / s
        x = (m[0][2] + m[2][0]) / s
        y = (m[1][2] + m[2][1]) / s
        z = 0.25 * s
    n = math.sqrt(x * x + y * y + z * z + w * w)
    return (x / n, y / n, z / n, w / n)


def _transpose(m):
    return tuple(tuple(m[j][i] for j in range(3)) for i in range(3))


def _mat_det(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def _orthonormality_error(m):
    p = _mmul(_transpose(m), m)
    return max(abs(p[i][j] - _IDENTITY3[i][j]) for i in range(3) for j in range(3))


def _rotation_angle_deg(m):
    """회전행렬 m 의 회전각(°) — atan2(|vee(m−m^T)|/2, (tr−1)/2) 로 소각에서도 정밀."""
    tr = m[0][0] + m[1][1] + m[2][2]
    vee = (0.5 * (m[2][1] - m[1][2]), 0.5 * (m[0][2] - m[2][0]), 0.5 * (m[1][0] - m[0][1]))
    return math.degrees(math.atan2(math.sqrt(sum(v * v for v in vee)), 0.5 * (tr - 1.0)))


def _twist_deg(m, axis):
    """회전행렬 m 의 단위 축 axis 둘레 성분(swing-twist 분해 twist)의 각도(°) """
    n = math.sqrt(sum(v * v for v in axis))
    a = [v / n for v in axis]
    q = _matrix_to_quat(m)
    return math.degrees(2.0 * math.atan2(q[0] * a[0] + q[1] * a[1] + q[2] * a[2], q[3]))


def _geodesic_deg(a, b):
    """두 회전행렬 사이 측지 각(°) = angle(a^T b)."""
    return _rotation_angle_deg(_mmul(_transpose(a), b))


def make_native_track(names, parents, rest, local_quats, *, fps=24.0, root_track=None):
    """로컬 회전(xyzw, world_aligned_local) + 레스트 관절 위치 → gnm-pose-track/1.

    레스트 포즈(모든 로컬 회전 0)의 관절 위치가 rest 이고, 프레임별 로컬 회전
    local_quats[k][j] 로 FK 한 world_joints · local_rotations_xyzw ·
    world_rotations_xyzw 를 담는다 (parents[j] < j 인 단일 루트 가정).
    """
    n = len(names)
    root = parents.index(-1)
    rest_off = [None] * n
    for j in range(n):
        if j == root:
            rest_off[j] = (0.0, 0.0, 0.0)
        else:
            p = parents[j]
            rest_off[j] = tuple(rest[j][c] - rest[p][c] for c in range(3))
    local_out, world_out, world_pos = [], [], []
    for k, lq in enumerate(local_quats):
        local_m = [_quat_to_mat(q) for q in lq]
        wrot = [None] * n
        pos = [None] * n
        for j in range(n):
            if j == root:
                wrot[j] = local_m[j]
                pos[j] = tuple(root_track[k]) if root_track is not None else tuple(rest[j])
            else:
                p = parents[j]
                wrot[j] = _mmul(wrot[p], local_m[j])
                off = _mvec(wrot[p], rest_off[j])
                pos[j] = tuple(pos[p][c] + off[c] for c in range(3))
        local_out.append([[round(v, 8) for v in q] for q in lq])
        world_out.append([[round(v, 8) for v in _matrix_to_quat(wrot[j])] for j in range(n)])
        world_pos.append([[round(v, 6) for v in pos[j]] for j in range(n)])
    return {
        "schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
        "rotation_frame": "bone_aligned", "fps": float(fps), "frames": len(local_quats),
        "joint_names": list(names), "joint_parents": list(parents),
        "world_joints": world_pos,
        "rotation_channels": {"local": "local_rotations_xyzw",
                              "world": "world_rotations_xyzw",
                              "quaternion_order": "xyzw",
                              "convention": "world_aligned_local"},
        "local_rotations_xyzw": local_out,
        "world_rotations_xyzw": world_out,
    }


TWIST_JOINTS = ["hips", "spine_1", "forearm", "hand", "fingertip"]
TWIST_PARENTS = [-1, 0, 1, 2, 3]
TWIST_REST = {"hips": (0.0, 0.90, 0.0), "spine_1": (0.0, 1.05, 0.0),
              "forearm": (0.0, 1.35, 0.0), "hand": (0.0, 1.60, 0.0),
              "fingertip": (0.0, 1.70, 0.0)}
TWIST_BONE_AXIS = (0.0, 1.0, 0.0)     # 뼈 전체가 +y 로 나란한 합성 스켈레톤


def make_twist_track(rolls=(0.0, 30.0, 60.0), fps=30.0):
    """forearm 관절이 뼈축(+y) 둘레로 rolls[k]° 만큼 도는 순수 트위스트 트랙.

    모든 뼈가 같은 축 위에 있으므로 아무리 비틀어도 world_joints 는 전 프레임 같은
    자리다 — 위치만 보면 트위스트가 0 으로 보인다(폴백이 roll 을 잃는 이유).
    """
    names = TWIST_JOINTS
    rest = [TWIST_REST[nm] for nm in names]
    f_idx = names.index("forearm")
    frames = []
    for deg in rolls:
        lq = [(0.0, 0.0, 0.0, 1.0)] * len(names)
        lq = list(lq)
        lq[f_idx] = _rot_axis_angle_quat(TWIST_BONE_AXIS, deg)
        frames.append(lq)
    return make_native_track(names, TWIST_PARENTS, rest, frames, fps=fps)


def make_general_rotation_track(frames=4, fps=24.0):
    """FIXTURE 18관절 — 프레임·관절마다 다른 로컬 회전(프레임 0 도 단위행렬이 아님)."""
    names = list(FIXTURE_JOINTS)
    parents = list(FIXTURE_PARENTS)
    rest = [BASE_POSE[nm] for nm in names]
    local_quats = []
    for k in range(frames):
        row = []
        for j in range(len(names)):
            rz = 12.0 * math.sin(2.0 * math.pi * k / frames + 0.7 * j) + 5.0 * (j % 3)
            rx = 9.0 * math.cos(2.0 * math.pi * k / frames + 0.3 * j) - 4.0
            ry = 25.0 * math.sin(math.pi * k / frames + 0.5 * j) + 30.0 * ((j % 4) - 1.5)
            r = _mmul(_mmul(_rot_axis("Z", rz), _rot_axis("X", rx)), _rot_axis("Y", ry))
            row.append(_matrix_to_quat(r))
        local_quats.append(row)
    root_track = [(0.03 * k, 0.90 + 0.01 * k, -0.02 * k) for k in range(frames)]
    return make_native_track(names, parents, rest, local_quats, fps=fps, root_track=root_track)


# ====================================================================== tests
class TestEulerAndMath(unittest.TestCase):
    def _check_matrix(self, rz, rx, ry):
        r_ref = _mmul(_mmul(_rot_axis("Z", rz), _rot_axis("X", rx)), _rot_axis("Y", ry))
        got = p3._euler_zxy_deg(r_ref)
        r_got = _mmul(_mmul(_rot_axis("Z", got[0]), _rot_axis("X", got[1])),
                      _rot_axis("Y", got[2]))
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(r_ref[i][j], r_got[i][j], places=9,
                                       msg=(rz, rx, ry, got))

    def test_euler_zxy_roundtrip_many_angles(self):
        for rz in (-170.0, -95.0, -30.0, 0.0, 25.0, 110.0, 179.0):
            for rx in (-85.0, -45.0, -10.0, 0.0, 30.0, 70.0):
                for ry in (-150.0, -60.0, 0.0, 40.0, 125.0):
                    self._check_matrix(rz, rx, ry)

    def test_euler_gimbal_lock_finite(self):
        for rx in (90.0, -90.0):
            for rz, ry in ((30.0, 40.0), (-70.0, 15.0)):
                r_ref = _mmul(_mmul(_rot_axis("Z", rz), _rot_axis("X", rx)),
                              _rot_axis("Y", ry))
                got = p3._euler_zxy_deg(r_ref)
                self.assertTrue(all(math.isfinite(v) for v in got))
                self.assertAlmostEqual(got[1], rx, places=4)
                r_got = _mmul(_mmul(_rot_axis("Z", got[0]), _rot_axis("X", got[1])),
                              _rot_axis("Y", got[2]))
                for i in range(3):
                    for j in range(3):
                        self.assertAlmostEqual(r_ref[i][j], r_got[i][j], places=7)

    def test_shortest_arc_basic_and_opposite(self):
        a = (0.0, 1.0, 0.0)
        r = p3._shortest_arc(a, (1.0, 0.0, 0.0))
        v = p3._mat_vec(r, a)
        for i in range(3):
            self.assertAlmostEqual(v[i], (1.0, 0.0, 0.0)[i], places=9)
        r180 = p3._shortest_arc(a, (0.0, -1.0, 0.0))
        v2 = p3._mat_vec(r180, a)
        for i in range(3):
            self.assertAlmostEqual(v2[i], (0.0, -1.0, 0.0)[i], places=9)
        ident = p3._shortest_arc(a, a)
        self.assertEqual(ident, p3._IDENTITY)


class TestBvhSyntaxAndRoundtrip(unittest.TestCase):
    def test_syntax_hierarchy_and_frames(self):
        track = make_sway_track(frames=6, fps=30.0)
        text = p3.export_bvh(track)
        self.assertTrue(text.endswith("\n"))
        self.assertTrue(text.startswith("HIERARCHY\n"))
        self.assertIn("ROOT hips\n", text)
        self.assertEqual(text.count("CHANNELS 6 Xposition Yposition Zposition Zrotation Xrotation Yrotation"), 1)
        self.assertEqual(text.count("CHANNELS 3 Zrotation Xrotation Yrotation"), len(FIXTURE_JOINTS) - 1)
        parsed = parse_bvh(text)
        bvh_names = [j["name"] for j in parsed["joints"]]
        self.assertEqual(sorted(bvh_names), sorted(FIXTURE_JOINTS))   # 전 관절, 중복 없음
        self.assertEqual(bvh_names[0], "hips")
        self.assertEqual(len(parsed["rows"]), 6)
        self.assertEqual(parsed["frames"], 6)
        self.assertAlmostEqual(parsed["frame_time"], 1.0 / 30.0, places=6)
        self.assertEqual(len(parsed["rows"][0]), 6 + 3 * (len(FIXTURE_JOINTS) - 1))
        # BVH 는 부모가 자식보다 먼저(pre-order) — 부모 이름이 joint_parents 와 같다
        for j, joint in enumerate(parsed["joints"]):
            parent = joint["parent"]
            want_parent = FIXTURE_PARENTS[FIXTURE_JOINTS.index(joint["name"])]
            if want_parent == -1:
                self.assertIsNone(parent)
                self.assertEqual(joint["kind"], "ROOT")
            else:
                self.assertIsNotNone(parent)
                self.assertLess(parent, j)
                self.assertEqual(parsed["joints"][parent]["name"],
                                 FIXTURE_JOINTS[want_parent])
            self.assertIsNotNone(joint["offset"])
        # 루트 OFFSET 은 0, 모든 값 유한
        self.assertEqual(parsed["joints"][0]["offset"], [0.0, 0.0, 0.0])
        for row in parsed["rows"]:
            self.assertTrue(all(math.isfinite(v) for v in row))
        for token in text.split():
            self.assertNotIn(token, ("-0.0000", "-0.000000"))

    def test_rigid_fk_roundtrip_exact_positions(self):
        track = rigid_fk_track(frames=5, fps=24.0)
        text = p3.export_bvh(track, scale=100.0)
        parsed = parse_bvh(text)
        world = evaluate_bvh(parsed)
        self.assertEqual(len(world), 5)
        names = track["joint_names"]
        bvh_index = {j["name"]: i for i, j in enumerate(parsed["joints"])}
        for k in range(5):
            for j, name in enumerate(names):
                x, y, z = track["world_joints"][k][j]
                # physical: (x, y, -z) m → cm
                want = (x * 100.0, y * 100.0, -z * 100.0)
                got = world[k][bvh_index[name]]
                for c in range(3):
                    self.assertAlmostEqual(got[c], want[c], delta=0.05,
                                           msg=(k, name, got, want))

    def test_scale_one_and_root_offset_and_convention(self):
        track = rigid_fk_track(frames=2, fps=24.0)
        p_px = parse_bvh(p3.export_bvh(track, scale=1.0))
        w_px = evaluate_bvh(p_px)
        root0 = track["world_joints"][0][0]
        self.assertAlmostEqual(w_px[0][0][0], root0[0], places=4)
        self.assertAlmostEqual(w_px[0][0][1], root0[1], places=4)
        self.assertAlmostEqual(w_px[0][0][2], -root0[2], places=4)   # physical z = -z_gnm
        # root_offset: 전 프레임 루트 이동, 자식도 따라 이동(강체)
        p_off = parse_bvh(p3.export_bvh(track, scale=1.0, root_offset=[1.5, 0.25, -2.0]))
        w_off = evaluate_bvh(p_off)
        for k in range(2):
            for c, d in enumerate((1.5, 0.25, -2.0)):
                self.assertAlmostEqual(w_off[k][0][c], w_px[k][0][c] + d, places=4)
            for j in range(len(track["joint_names"])):
                for c in range(3):
                    self.assertAlmostEqual(w_off[k][j][c], w_px[k][j][c] + (1.5, 0.25, -2.0)[c],
                                           places=3)
        # legacy: x 반전 (physical 의 정확한 거울)
        p_leg = parse_bvh(p3.export_bvh(track, scale=1.0, camera_convention="legacy"))
        w_leg = evaluate_bvh(p_leg)
        for k in range(2):
            for j in range(len(track["joint_names"])):
                self.assertAlmostEqual(w_leg[k][j][0], -w_px[k][j][0], places=4)
                self.assertAlmostEqual(w_leg[k][j][1], w_px[k][j][1], places=4)
                self.assertAlmostEqual(w_leg[k][j][2], w_px[k][j][2], places=4)

    def test_nonrigid_track_preserves_bone_directions(self):
        """길이가 변하는 합성 트랙에서도 뼈 '방향'은 정확히 보존된다(위치는 레스트 길이로 clamp)."""
        track = make_sway_track(frames=6)
        parsed = parse_bvh(p3.export_bvh(track, scale=1.0))
        world = evaluate_bvh(parsed)
        names = track["joint_names"]
        bvh_index = {j["name"]: i for i, j in enumerate(parsed["joints"])}
        for k in range(6):
            for j in range(1, len(names)):
                p = FIXTURE_PARENTS[j]
                a, b = track["world_joints"][k][p], track["world_joints"][k][j]
                d_want = (b[0] - a[0], b[1] - a[1], -(b[2] - a[2]))
                n_want = math.sqrt(sum(v * v for v in d_want))
                d_want = tuple(v / n_want for v in d_want)
                g = world[k][bvh_index[names[j]]]
                gp = world[k][bvh_index[names[p]]]
                d_got = tuple(g[c] - gp[c] for c in range(3))
                n_got = math.sqrt(sum(v * v for v in d_got))
                d_got = tuple(v / n_got for v in d_got)
                for c in range(3):
                    self.assertAlmostEqual(d_got[c], d_want[c], delta=0.02,
                                           msg=(k, names[j]))

    def test_multi_root_and_errors(self):
        track = {
            "schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
            "fps": 30.0, "joint_names": ["root", "a", "b"],
            "joint_parents": [-1, 0, -1],
            "world_joints": [[[0, 1, 0], [0.2, 1.2, 0], [-0.2, 1.1, 0]],
                             [[0.1, 1, 0], [0.3, 1.2, 0], [-0.1, 1.1, 0]]],
        }
        parsed = parse_bvh(p3.export_bvh(track, scale=1.0))
        self.assertEqual([j["name"] for j in parsed["joints"]], ["root", "a", "b"])
        self.assertEqual(parsed["joints"][2]["parent"], 0)   # 두 번째 루트는 ROOT 밑으로
        w = evaluate_bvh(parsed)
        self.assertAlmostEqual(w[0][2][0], -0.2, places=4)
        self.assertAlmostEqual(w[0][2][1], 1.1, places=4)

        bad = copy.deepcopy(track)
        bad["joint_parents"] = [-1, 0, 2]                     # 자기 자신 부모
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)
        cycle = copy.deepcopy(track)
        cycle["joint_parents"] = [-1, 2, 1]                   # 순환(루트 없음)
        with self.assertRaises(ValueError):
            p3.export_bvh(cycle)
        with self.assertRaises(ValueError):
            p3.export_bvh(track, scale=0)
        with self.assertRaises(ValueError):
            p3.export_bvh(track, scale=-100)
        with self.assertRaises(ValueError):
            p3.export_bvh(track, root_offset=[1, 2])
        with self.assertRaises(ValueError):
            p3.export_bvh(track, root_offset=[1, float("nan"), 0])
        with self.assertRaises(ValueError):
            p3.export_bvh(track, camera_convention="mirror")
        with self.assertRaises(IndexError):
            p3.export_bvh(track, rest_frame=5)
        with self.assertRaises(ValueError):
            p3.export_bvh({"schema": "gnm-pose-track/1", "joint_names": [],
                           "joint_parents": [], "world_joints": [], "fps": 30.0})

    def test_rest_frame_zero_rotations_and_rest_offsets(self):
        track = rigid_fk_track(frames=3)
        parsed = parse_bvh(p3.export_bvh(track, rest_frame=1, scale=100.0))
        row0 = parsed["rows"][1]          # rest frame → 모든 회전 0
        rot_vals = row0[3:]
        self.assertTrue(all(abs(v) < 1e-9 for v in rot_vals), rot_vals[:10])
        # rest_frame=0 과 프레임 0 위치는 같다(같은 FK 재현)
        w1 = evaluate_bvh(parse_bvh(p3.export_bvh(track, rest_frame=1, scale=100.0)))
        w0 = evaluate_bvh(parse_bvh(p3.export_bvh(track, rest_frame=0, scale=100.0)))
        for k in range(3):
            for j in range(len(FIXTURE_JOINTS)):
                for c in range(3):
                    self.assertAlmostEqual(w1[k][j][c], w0[k][j][c], delta=0.05)

    def test_write_bvh_and_no_mutation(self):
        track = make_sway_track(frames=3)
        before = json.dumps(track, sort_keys=True)
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "sub", "pose.bvh")
            ret = p3.write_bvh(track, out, scale=100.0)
            self.assertEqual(ret, out)
            self.assertTrue(os.path.isfile(out))
            text = Path(out).read_text(encoding="utf-8")
            self.assertEqual(text, p3.export_bvh(track, scale=100.0))
            parsed = parse_bvh(text)
            self.assertEqual(parsed["frames"], 3)
        self.assertEqual(json.dumps(track, sort_keys=True), before)

    def test_single_frame_track(self):
        track = make_sway_track(frames=1)
        parsed = parse_bvh(p3.export_bvh(track))
        self.assertEqual(parsed["frames"], 1)
        self.assertEqual(len(parsed["rows"]), 1)
        w = evaluate_bvh(parsed)
        self.assertEqual(len(w), 1)


# ============================================== native rotation channels
M_PHYS = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0))     # physical: (x, y, −z)
M_LEG = ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, -1.0))    # legacy: (−x, y, −z)
S_X = ((-1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))       # 좌우 반전


def _strip_rotation_channels(track):
    out = copy.deepcopy(track)
    for field in ("local_rotations_xyzw", "world_rotations_xyzw", "rotation_channels"):
        out.pop(field, None)
    return out


class TestNativeRotationChannels(unittest.TestCase):
    def _joint_channel_values(self, parsed, frame, joint_name):
        """BVH 한 행에서 관절 하나의 채널값 목록(루트는 [Xpos, Ypos, Zpos, Zrot, Xrot, Yrot])."""
        cursor = 0
        row = parsed["rows"][frame]
        for j in parsed["joints"]:
            ch = j["channels"]
            vals = row[cursor:cursor + len(ch)]
            cursor += len(ch)
            if j["name"] == joint_name:
                return vals
        raise KeyError(joint_name)

    def test_pure_bone_axis_roll_survives_into_bvh(self):
        track = make_twist_track(rolls=(0.0, 30.0, 60.0))
        info = p3.export_bvh_info(track, camera_convention="physical")
        self.assertEqual(info["rotation_source"], p3.ROTATION_SOURCE_NATIVE)
        self.assertEqual(info["rotation_source"], "native_local_rotations")
        self.assertEqual(p3.track_rotation_source(track), "native_local_rotations")
        self.assertEqual(p3.export_bvh(track), info["bvh"])
        self.assertEqual((info["frames"], info["joints"], info["rest_frame"]), (3, 5, 0))

        parsed = parse_bvh(info["bvh"])
        # physical: GNM +y 축 +60° 롤 → physical 월드 +y 축 −60° (반사로 각 부호만 반전)
        f_vals = self._joint_channel_values(parsed, 2, "forearm")
        rz, rx, ry = f_vals[-3:]
        self.assertAlmostEqual(rz, 0.0, places=3)
        self.assertAlmostEqual(rx, 0.0, places=3)
        self.assertAlmostEqual(ry, -60.0, places=3)
        r_local = euler_matrix(["Zrotation", "Xrotation", "Yrotation"], [rz, rx, ry])
        self.assertAlmostEqual(_twist_deg(r_local, TWIST_BONE_AXIS), -60.0, places=3)
        self.assertAlmostEqual(_rotation_angle_deg(r_local), 60.0, places=3)
        # 프레임 1 은 30°
        self.assertAlmostEqual(self._joint_channel_values(parsed, 1, "forearm")[-1], -30.0,
                               places=3)
        # 손(자식)은 forearm 의 롤을 그대로 물려받는다 (hand 로컬 회전은 단위)
        world = evaluate_bvh_world(parsed)
        bidx = {j["name"]: i for i, j in enumerate(parsed["joints"])}
        self.assertAlmostEqual(
            _twist_deg(world[2][1][bidx["forearm"]], TWIST_BONE_AXIS), -60.0, places=3)
        self.assertAlmostEqual(
            _twist_deg(world[2][1][bidx["hand"]], TWIST_BONE_AXIS), -60.0, places=3)
        for joint in parsed["joints"]:
            if joint["name"] != "forearm":
                self.assertTrue(all(abs(v) < 1e-9
                                    for v in self._joint_channel_values(parsed, 2, joint["name"])[-3:]),
                                joint["name"])
        # 레스트 프레임 0 은 모든 회전 채널 0
        for joint in parsed["joints"]:
            self.assertTrue(all(abs(v) < 1e-9
                                for v in self._joint_channel_values(parsed, 0, joint["name"])[-3:]),
                            joint["name"])

        # legacy 규약(물리 180° 요 회전, det +1): 같은 롤이 +60°
        leg = parse_bvh(p3.export_bvh(track, camera_convention="legacy"))
        self.assertAlmostEqual(self._joint_channel_values(leg, 2, "forearm")[-1], 60.0,
                               places=3)

        # rest_frame=1: 그 프레임(30°)이 레스트가 되어 채널 0, 프레임 2 는 남은 30°
        r1 = parse_bvh(p3.export_bvh(track, rest_frame=1))
        self.assertTrue(all(abs(v) < 1e-9
                            for v in self._joint_channel_values(r1, 1, "forearm")[-3:]))
        self.assertAlmostEqual(self._joint_channel_values(r1, 2, "forearm")[-1], -30.0,
                               places=3)
        # 순수 롤은 위치를 바꾸지 않는다 — 어떤 rest_frame 이나 위치는 같다
        w0 = evaluate_bvh(parsed)
        w1 = evaluate_bvh(r1)
        for k in range(3):
            for idx in range(len(parsed["joints"])):
                for c in range(3):
                    self.assertAlmostEqual(w0[k][idx][c], w1[k][idx][c], delta=0.01)

        # 위치만 남긴 예전 트랙(폴백): world_joints 는 똑같은데 모든 회전 채널이 0 → 롤 0
        fallback = _strip_rotation_channels(track)
        fb_info = p3.export_bvh_info(fallback, camera_convention="physical")
        self.assertEqual(fb_info["rotation_source"], "reconstructed_from_positions")
        self.assertEqual(p3.track_rotation_source(fallback), "reconstructed_from_positions")
        fb_parsed = parse_bvh(fb_info["bvh"])
        for k in range(3):
            for joint in fb_parsed["joints"]:
                rot_vals = self._joint_channel_values(fb_parsed, k, joint["name"])[-3:]
                self.assertTrue(all(abs(v) < 1e-9 for v in rot_vals),
                                (k, joint["name"], rot_vals))
        # 폴백도 위치는 같다 (트위스트를 잃었을 뿐)
        w_fb = evaluate_bvh(fb_parsed)
        for k in range(3):
            for idx in range(len(parsed["joints"])):
                for c in range(3):
                    self.assertAlmostEqual(w_fb[k][idx][c], w0[k][idx][c], delta=0.01)

    def test_roundtrip_positions_and_world_orientations(self):
        track = make_general_rotation_track(frames=4, fps=24.0)
        names = track["joint_names"]
        W = [[_quat_to_mat(q) for q in frame] for frame in track["world_rotations_xyzw"]]
        for conv, mirror in (("physical", M_PHYS), ("legacy", M_LEG)):
            mt = _transpose(mirror)
            for rest_frame in (0, 2):
                info = p3.export_bvh_info(track, camera_convention=conv,
                                          rest_frame=rest_frame, scale=100.0)
                self.assertEqual(info["rotation_source"], "native_local_rotations")
                parsed = parse_bvh(info["bvh"])
                world = evaluate_bvh_world(parsed)
                bidx = {j["name"]: i for i, j in enumerate(parsed["joints"])}
                S_t = [_transpose(W[rest_frame][j]) for j in range(len(names))]
                max_pos = 0.0
                max_ang = 0.0
                for k in range(track["frames"]):
                    wpos, wrot = world[k]
                    for j, name in enumerate(names):
                        x, y, z = track["world_joints"][k][j]
                        sign_x = 1.0 if conv == "physical" else -1.0
                        want = (sign_x * x * 100.0, y * 100.0, -z * 100.0)
                        got = wpos[bidx[name]]
                        max_pos = max(max_pos,
                                      max(abs(got[c] - want[c]) for c in range(3)))
                        # B_j(k) = M · W_j(k) · W_j(rest)^T · M^T
                        want_rot = _mmul(_mmul(mirror, _mmul(W[k][j], S_t[j])), mt)
                        max_ang = max(max_ang,
                                      _geodesic_deg(wrot[bidx[name]], want_rot))
                self.assertLess(max_pos, 0.01, (conv, rest_frame, max_pos))   # 0.01 cm
                self.assertLess(max_ang, 0.01, (conv, rest_frame, max_ang))   # 0.01°
                # 레스트 프레임에서는 모든 회전 채널이 0
                for joint in parsed["joints"]:
                    rv = self._joint_channel_values(parsed, rest_frame, joint["name"])[-3:]
                    self.assertTrue(all(abs(v) < 1e-6 for v in rv), (joint["name"], rv))

        # 대조군: 같은 트랙을 위치만으로 복원하면 방향이 어긋난다(트위스트 상실)
        fb = parse_bvh(p3.export_bvh(_strip_rotation_channels(track),
                                     camera_convention="physical"))
        native = parse_bvh(p3.export_bvh(track, camera_convention="physical"))
        w_fb = evaluate_bvh_world(fb)[2][1]
        w_nt = evaluate_bvh_world(native)[2][1]
        worst = max(_geodesic_deg(w_fb[i], w_nt[i]) for i in w_nt)
        self.assertGreater(worst, 1.0)

    def test_convention_reflection_preserves_handedness(self):
        track = make_general_rotation_track(frames=4, fps=24.0)
        phys = parse_bvh(p3.export_bvh(track, camera_convention="physical"))
        leg = parse_bvh(p3.export_bvh(track, camera_convention="legacy"))
        wp = evaluate_bvh_world(phys)
        wl = evaluate_bvh_world(leg)
        self.assertEqual(len(phys["joints"]), len(leg["joints"]))
        for k in range(4):
            for idx, joint in enumerate(phys["joints"]):
                rp = wp[k][1][idx]
                rl = wl[k][1][idx]
                self.assertAlmostEqual(_mat_det(rp), 1.0, places=9)
                self.assertAlmostEqual(_mat_det(rl), 1.0, places=9)
                self.assertLess(_orthonormality_error(rp), 1e-9)
                self.assertLess(_orthonormality_error(rl), 1e-9)
                # legacy = S_x · physical · S_x (physical 은 legacy 의 좌우 거울상)
                want_leg = _mmul(_mmul(S_X, rp), S_X)
                for i in range(3):
                    for j in range(3):
                        self.assertAlmostEqual(rl[i][j], want_leg[i][j], delta=1e-6,
                                               msg=(k, joint["name"], i, j))
                # 위치도 좌우 반전: leg_x = −phys_x, y·z 는 같다
                self.assertAlmostEqual(wl[k][0][idx][0], -wp[k][0][idx][0], delta=0.01)
                self.assertAlmostEqual(wl[k][0][idx][1], wp[k][0][idx][1], delta=0.01)
                self.assertAlmostEqual(wl[k][0][idx][2], wp[k][0][idx][2], delta=0.01)
                # BVH 로컬 오일러 채널 행렬도 det +1·정규직교
                for parsed in (phys, leg):
                    vals = self._joint_channel_values(parsed, k, joint["name"])
                    r_loc = euler_matrix(joint["channels"], vals)
                    self.assertAlmostEqual(_mat_det(r_loc), 1.0, places=9)
                    self.assertLess(_orthonormality_error(r_loc), 1e-9)

    def test_world_only_validation_and_fallback(self):
        track = make_general_rotation_track(frames=3, fps=24.0)
        ref = evaluate_bvh_world(parse_bvh(p3.export_bvh(track)))

        # world_rotations_xyzw 만 있어도 부모 체인으로 로컬을 구해 같은 BVH
        world_only = copy.deepcopy(track)
        world_only.pop("local_rotations_xyzw")
        info = p3.export_bvh_info(world_only)
        self.assertEqual(info["rotation_source"], "native_local_rotations")
        got = evaluate_bvh_world(parse_bvh(info["bvh"]))
        for k in range(3):
            for idx in ref[k][1]:
                self.assertLess(_geodesic_deg(got[k][1][idx], ref[k][1][idx]), 0.01)
                for c in range(3):
                    self.assertAlmostEqual(got[k][0][idx][c], ref[k][0][idx][c], delta=0.01)

        # 형식이 깨진 채널은 ValueError (조용히 폴백하지 않는다)
        bad = copy.deepcopy(track)
        bad["local_rotations_xyzw"] = bad["local_rotations_xyzw"][:-1]
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)
        with self.assertRaises(ValueError):
            p3.track_rotation_source(bad)
        bad = copy.deepcopy(track)
        bad["local_rotations_xyzw"][1][3] = [0.0, 0.0, 0.0, 2.0]      # 비단위
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)
        bad = copy.deepcopy(track)
        bad["local_rotations_xyzw"][0][2] = [0.0, 0.0, 0.0]           # 길이 3
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)
        bad = copy.deepcopy(track)
        bad["local_rotations_xyzw"][0][2] = [float("nan"), 0.0, 0.0, 1.0]
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)
        bad = copy.deepcopy(track)
        bad["world_rotations_xyzw"][0] = bad["world_rotations_xyzw"][0][:-1]
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)
        bad = copy.deepcopy(track)
        bad["local_rotations_xyzw"][0][2] = [0.0, 0.0, 0.0, 0.0]      # 영 쿼터니언
        with self.assertRaises(ValueError):
            p3.export_bvh(bad)

        # 채널 없는 예전 트랙은 폴백
        legacy_track = make_sway_track(frames=3)
        self.assertEqual(p3.track_rotation_source(legacy_track),
                         "reconstructed_from_positions")
        self.assertEqual(p3.export_bvh_info(legacy_track)["rotation_source"],
                         "reconstructed_from_positions")

        # write_bvh(info=dict) 가 메타데이터를 채운다 · 트랙은 변하지 않는다
        before = json.dumps(track, sort_keys=True)
        with tempfile.TemporaryDirectory() as td:
            meta = {}
            out = p3.write_bvh(track, os.path.join(td, "t.bvh"), info=meta)
            self.assertEqual(meta["rotation_source"], "native_local_rotations")
            self.assertEqual((meta["frames"], meta["joints"]), (3, len(track["joint_names"])))
            self.assertNotIn("bvh", meta)
            self.assertEqual(Path(out).read_text(encoding="utf-8"), p3.export_bvh(track))
            with self.assertRaises(TypeError):
                p3.write_bvh(track, out, info=[])
        self.assertEqual(json.dumps(track, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main(verbosity=2)
