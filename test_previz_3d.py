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


def evaluate_bvh(parsed):
    """파싱한 BVH → 프레임별 월드 위치 {joint_index: (x,y,z)} 목록."""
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
            rot = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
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
        out.append(wpos)
    return out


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


if __name__ == "__main__":
    unittest.main(verbosity=2)
