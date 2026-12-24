#!/usr/bin/env python3
"""Tests for the optional GNM bridge (gnm_bridge.py, pose_sheet.py,
motion_chain.link_peaks, 2026-12-22) and its stdlib-only contract.

Run:
    python3 test_gnm_bridge.py          # stdlib tests; GNM integration skipped
                                        # unless numpy+google-gnm+model are present
    CHOREO_GNM_PYTHON=/path/venv/bin/python python3 test_gnm_bridge.py
                                        # delegates the GNM integration to that
                                        # interpreter (one subprocess)
    /path/venv/bin/python test_gnm_bridge.py
                                        # runs stdlib + GNM integration in-process

GNM integration needs: numpy + google-gnm (from the google/GNM repo) + the
gnm_body.npz weights (HF google/gnm-v4, Apache-2.0) found via CHOREO_GNM_MODEL,
GNM_CACHE_DIR or ~/.cache/gnm/models/v4_0/gnm_body.npz.

The stdlib tests never import numpy/PIL at module import and work without them.
"""
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engine  # noqa: E402
import gnm_bridge as gb  # noqa: E402
import motion_chain as mc  # noqa: E402
import pose_sheet as ps  # noqa: E402

HAS_NUMPY = importlib.util.find_spec("numpy") is not None
HAS_PIL = importlib.util.find_spec("PIL") is not None
CHOREO_GNM_PYTHON = os.environ.get("CHOREO_GNM_PYTHON")


def _has_gnm():
    try:
        from gnm.shape import gnm_common  # noqa: F401
        return True
    except Exception:  # ImportError or a broken optional install
        return False


HAS_GNM = HAS_NUMPY and _has_gnm()


# ------------------------------------------------------------ synthetic track
# A stdlib-only gnm-pose-track/1 that copies the measured GNM traps:
#   - hips (root) world position speed is 0 (root rotation is about its own
#     origin) -> a position-velocity peak lands on frame 0;
#   - the elbow world position moves early (frame 7, 0.1167s) because it rides
#     on its parents, while its own local channel peaks at frame 17 (0.2833s);
#   - own-channel local angular speeds peak pelvis 6 < shoulders 11 <
#     arm 17 < blade_tip 19  -> 0.100 < 0.183 < 0.283 < 0.317s.

SYN_JOINTS = [
    "hips", "spine_1", "spine_2", "spine_3",
    "left_shoulder", "right_shoulder", "left_arm", "left_elbow",
    "left_hand", "left_hand_middle_1", "right_arm", "right_hand",
]
SYN_PARENTS = [-1, 0, 1, 2, 3, 3, 4, 6, 7, 8, 5, 10]
SYN_FPS = 60.0
SYN_FRAMES = 31


def _bump(n, center, width):
    return [math.exp(-((k - center) / width) ** 2) for k in range(n)]


def _position_profile(n, center, width, amp):
    """A monotone position trace whose central-difference speed peaks at `center`."""
    v = _bump(n, center, width)
    cum = [0.0]
    for i in range(1, n):
        cum.append(cum[-1] + 0.5 * (v[i] + v[i - 1]))
    total = cum[-1] or 1.0
    return [amp * c / total for c in cum]


def make_synthetic_track():
    n = SYN_FRAMES
    names = SYN_JOINTS
    idx = {name: i for i, name in enumerate(names)}
    speeds = [[0.0] * len(names) for _ in range(n)]

    def put_speed(joint, center, width=2.2, amp=1.0):
        for k, v in enumerate(_bump(n, center, width)):
            speeds[k][idx[joint]] = amp * v

    put_speed("hips", 6)            # 0.100s
    put_speed("left_shoulder", 11)  # 0.183333s
    put_speed("left_arm", 17)       # 0.283333s
    put_speed("left_elbow", 17)     # same time -> quadrature peak stays 17
    put_speed("left_hand", 19)      # 0.316667s
    put_speed("right_arm", 8)

    sh_prof = _position_profile(n, 11, 2.2, 0.2)   # shoulders move at frame 11
    el_prof = _position_profile(n, 7, 2.2, 0.4)    # elbow world moves early (frame 7)
    tip_prof = _position_profile(n, 18, 2.2, 0.4)  # blade tip moves at frame 18

    world = []
    for k in range(n):
        pts = {}
        pts["hips"] = (0.0, 1.0, 0.0)                      # root: constant
        pts["spine_1"] = (0.0, 1.1, 0.0)
        pts["spine_2"] = (0.0, 1.2, 0.0)
        pts["spine_3"] = (0.0, 1.3, 0.0)
        pts["left_shoulder"] = (0.17, 1.4 + sh_prof[k], 0.0)
        pts["right_shoulder"] = (-0.17, 1.4 + sh_prof[k], 0.0)
        pts["left_arm"] = (0.2, 1.4, 0.0)
        pts["left_elbow"] = (0.4, 1.0 + el_prof[k], 0.05)
        pts["left_hand"] = (0.5, 0.9, 0.1)
        pts["left_hand_middle_1"] = (0.55, 0.88, 0.12)
        pts["right_arm"] = (-0.2, 1.4, 0.0)
        pts["right_hand"] = (-0.5, 0.9, 0.1)
        world.append([list(pts[name]) for name in names])

    pelvis_pts = [list(w[idx["hips"]]) for w in world]
    shoulder_pts = [
        [(w[idx["left_shoulder"]][c] + w[idx["right_shoulder"]][c]) / 2.0
         for c in range(3)] for w in world]
    elbow_pts = [list(w[idx["left_elbow"]]) for w in world]
    tip_pts = [[0.7, 1.0 + tip_prof[k], 0.15] for k in range(n)]

    links = {
        "pelvis": {"channels": ["hips"],
                   "point": {"kind": "joint", "joint": "hips"},
                   "points": pelvis_pts},
        "shoulders": {"channels": ["left_shoulder", "right_shoulder"],
                      "point": {"kind": "midpoint",
                                "joints": ["left_shoulder", "right_shoulder"]},
                      "points": shoulder_pts},
        "arm": {"channels": ["left_arm", "left_elbow"],
                "point": {"kind": "joint", "joint": "left_elbow"},
                "points": elbow_pts},
        "blade_tip": {"channels": ["left_hand"],
                      "point": {"kind": "blade_tip", "hand": "left_hand",
                                "aim": "left_hand_middle_1", "length_m": 0.9},
                      "points": tip_pts},
    }
    return {
        "schema": "gnm-pose-track/1",
        "coordinate_frame": "gnm_world",
        "rotation_frame": "bone_aligned",
        "fps": SYN_FPS,
        "frames": n,
        "joint_names": list(names),
        "joint_parents": list(SYN_PARENTS),
        "world_joints": world,
        "local_angular_speeds": speeds,
        "links": links,
    }


def naive_world_peaks(track):
    """The WRONG signal: link peak from world-space position speed (m/s)."""
    fps = float(track["fps"])
    out = {}
    for link in mc.CHAIN_LINKS:
        p = track["links"][link]["points"]
        n = len(p)
        best_k, best = 0, -1.0
        for k in range(n):
            k0, k1 = max(0, k - 1), min(n - 1, k + 1)
            dt = (k1 - k0) / fps
            if dt <= 0:
                continue
            speed = math.dist(p[k1], p[k0]) / dt
            if speed > best:
                best, best_k = speed, k
        out[link] = round(best_k / fps, 6)
    return out


def chain_decl(chain, t_end=0.5):
    return {"actions": [{"name": "diagonal slash", "t_start": 0.0, "t_end": t_end,
                         "decompose": ["foot", "pelvis", "arm"], "chain": chain}]}


def failing_rules(verdict, severity="error"):
    return {c["rule"] for c in verdict["lint"]
            if not c["ok"] and c["severity"] == severity}


class TestLinkPeaks(unittest.TestCase):
    def setUp(self):
        self.track = make_synthetic_track()

    def test_link_peaks_feed_validate_motion_chain(self):
        peaks = mc.link_peaks(self.track)
        self.assertEqual(list(peaks), list(mc.CHAIN_LINKS))
        for link, expected in zip(mc.CHAIN_LINKS,
                                  (0.100, 0.183, 0.283, 0.317)):
            self.assertAlmostEqual(peaks[link], expected, places=3,
                                   msg=f"{link} peak {peaks[link]}")
        self.assertTrue(peaks["pelvis"] < peaks["shoulders"]
                        < peaks["arm"] < peaks["blade_tip"])
        verdict = mc.validate_motion_chain(chain_decl(peaks))
        self.assertTrue(verdict["passed"], verdict["errors"])
        self.assertEqual(verdict["errors"], [])
        self.assertEqual(verdict["warnings"], [])
        self.assertIn("motion_chain_order",
                      {c["rule"] for c in verdict["lint"] if c["ok"]})
        comp = mc.compile_motion_chain(chain_decl(peaks))
        self.assertTrue(any("베기는 손목이 아니라 골반에서 시작됨" in f
                            for f in comp["prompt_fragments"]))
        quantized = [u for u in comp["unsupported"] if u["loss"] == "quantized"]
        self.assertEqual(len(quantized), 4)

    def test_wrist_driven_false_positive_guard(self):
        # 월드 위치 속도(잘못된 신호) — 루트는 0, 엘보는 부모 기여로 당겨진다.
        naive = naive_world_peaks(self.track)
        self.assertEqual(naive["pelvis"], 0.0)
        self.assertLess(naive["arm"], 0.15)
        self.assertLess(naive["arm"], naive["shoulders"])
        v_naive = mc.validate_motion_chain(chain_decl(naive))
        self.assertFalse(v_naive["passed"])
        self.assertIn("motion_chain_wrist_driven", failing_rules(v_naive))
        # 자기 채널 각속도를 쓰는 link_peaks 는 오탐 없이 통과한다.
        peaks = mc.link_peaks(self.track)
        v_good = mc.validate_motion_chain(chain_decl(peaks))
        self.assertTrue(v_good["passed"])
        self.assertNotIn("motion_chain_wrist_driven", failing_rules(v_good))
        # 하나만 월드 속도로 바꿔도(어깨 로컬 유지 + 엘보 월드) 순서가 깨진다.
        mixed = {**peaks, "arm": naive["arm"]}
        v_mixed = mc.validate_motion_chain(chain_decl(mixed))
        self.assertIn("motion_chain_wrist_driven", failing_rules(v_mixed))

    def test_quadrature_combination_and_earliest_tie(self):
        track = make_synthetic_track()
        idx = {n: i for i, n in enumerate(track["joint_names"])}
        n = track["frames"]
        # left_arm(17, amp 1.0) + left_elbow(5, amp 0.2): dominant channel wins.
        for k in range(n):
            track["local_angular_speeds"][k][idx["left_elbow"]] = (
                0.2 * math.exp(-((k - 5) / 2.2) ** 2))
        self.assertEqual(mc.link_peaks(track)["arm"], round(17 / SYN_FPS, 6))
        # equal bumps at frames 5 and 17 -> tie -> earliest frame wins.
        for k in range(n):
            track["local_angular_speeds"][k][idx["left_elbow"]] = (
                1.0 * math.exp(-((k - 5) / 1.2) ** 2))
        self.assertEqual(mc.link_peaks(track)["arm"], round(5 / SYN_FPS, 6))

    def test_mapping_override_names_and_indexes(self):
        idx = {n: i for i, n in enumerate(SYN_JOINTS)}
        mapping = {
            "pelvis": ["hips"],
            "shoulders": [idx["left_shoulder"]],
            "arm": [idx["left_arm"]],
            "blade_tip": ["left_hand"],
        }
        peaks = mc.link_peaks(self.track, mapping=mapping)
        self.assertEqual(peaks, mc.link_peaks(self.track))
        # 링크별 dict 형식 {"channels": [...]} 도 받는다.
        wrapped = {k: {"channels": v} for k, v in mapping.items()}
        self.assertEqual(mc.link_peaks(self.track, mapping=wrapped), peaks)
        # 부분 mapping → 없는 링크는 빠지고 validate 는 incomplete.
        partial = mc.link_peaks(self.track, mapping={"arm": ["left_arm"]})
        self.assertEqual(partial, {"arm": round(17 / SYN_FPS, 6)})
        verdict = mc.validate_motion_chain(chain_decl(partial))
        self.assertIn("motion_chain_incomplete", failing_rules(verdict))
        # links 가 없는 트랙도 mapping 이 있으면 된다.
        no_links = {k: v for k, v in self.track.items() if k != "links"}
        self.assertEqual(mc.link_peaks(no_links, mapping=mapping), peaks)
        with self.assertRaises(ValueError):
            mc.link_peaks(no_links)

    def test_link_peaks_errors(self):
        with self.assertRaises(TypeError):
            mc.link_peaks(["not", "a", "track"])
        with self.assertRaises(ValueError):
            mc.link_peaks({**self.track, "local_angular_speeds": []})
        with self.assertRaises(ValueError):
            mc.link_peaks({**self.track, "fps": 0})
        with self.assertRaises(ValueError):
            mc.link_peaks({**self.track, "fps": "60"})
        with self.assertRaises(ValueError):
            mc.link_peaks({**self.track, "joint_names": []})
        with self.assertRaises(ValueError):
            mc.link_peaks(self.track, mapping={"arm": ["no_such_joint"]})
        with self.assertRaises(ValueError):
            mc.link_peaks(self.track, mapping={"arm": []})
        with self.assertRaises(ValueError):
            mc.link_peaks(self.track, mapping={"arm": [999]})
        with self.assertRaises(ValueError):
            mc.link_peaks(self.track, mapping={"arm": [True]})
        with self.assertRaises(ValueError):
            mc.link_peaks(self.track, mapping=["arm"])
        bad_row = make_synthetic_track()
        bad_row["local_angular_speeds"][3] = bad_row["local_angular_speeds"][3][:-1]
        with self.assertRaises(ValueError):
            mc.link_peaks(bad_row)
        bad_value = make_synthetic_track()
        bad_value["local_angular_speeds"][4][0] = "fast"
        with self.assertRaises(ValueError):
            mc.link_peaks(bad_value)


class TestCoordinateTransform(unittest.TestCase):
    def test_gnm_to_choreo_mapping(self):
        self.assertEqual(gb.gnm_to_choreo_point((0.5, 1.2, -0.3)), (-0.5, 1.2, 0.3))
        self.assertEqual(gb.gnm_to_choreo_points([(1.0, 0.0, 0.0), (0.0, 2.0, 1.0)]),
                         [(-1.0, 0.0, 0.0), (0.0, 2.0, -1.0)])
        p = (0.3, 1.5, 0.2)
        self.assertEqual(gb.choreo_to_gnm_point(gb.gnm_to_choreo_point(p)), p)
        self.assertEqual(gb.choreo_to_gnm_points([gb.gnm_to_choreo_point(p)]), [p])

    def test_gnm_front_faces_the_choreo_camera(self):
        lens = engine.resolve_lens(None)
        cam = {"pos": (0.0, 1.2, -4.0)}
        # choreo engine.project() puts +x on screen right, so GNM +x (person's
        # left) maps to -x_choreo -> screen LEFT (the same left/right that
        # choreo's own world convention gives a camera-facing figure).
        left = engine.project(gb.gnm_to_choreo_point((0.5, 1.2, 0.0)), lens, cam)
        right = engine.project(gb.gnm_to_choreo_point((-0.5, 1.2, 0.0)), lens, cam)
        self.assertLess(left["screen"][0], 960.0)
        self.assertGreater(right["screen"][0], 960.0)
        # GNM front (+z) turns toward the camera (-z) -> closer -> smaller depth.
        origin = engine.project(gb.gnm_to_choreo_point((0.0, 1.2, 0.0)), lens, cam)
        front = engine.project(gb.gnm_to_choreo_point((0.0, 1.2, 0.5)), lens, cam)
        self.assertLess(front["depth_m"], origin["depth_m"])

    @unittest.skipUnless(HAS_NUMPY, "numpy not installed")
    def test_gnm_to_choreo_array(self):
        import numpy as np
        arr = np.array([[[0.5, 1.2, -0.3], [0.0, 0.0, 1.0]]])
        out = gb.gnm_to_choreo_array(arr)
        self.assertEqual(out.shape, (1, 2, 3))
        np.testing.assert_allclose(out[0, 0], [-0.5, 1.2, 0.3])
        np.testing.assert_allclose(out[0, 1], [0.0, 0.0, -1.0])
        with self.assertRaises(ValueError):
            gb.gnm_to_choreo_array(np.zeros((4, 2)))


class TestPoseSheetProjection(unittest.TestCase):
    def setUp(self):
        self.track = make_synthetic_track()
        self.lens = engine.resolve_lens("standard35")
        self.cam = {"pos": (0.0, 1.2, -4.0), "focus_m": None}

    def test_project_track_nodes_edges_engine_parity(self):
        sheet = ps.project_track(self.track, lens_spec="standard35", camera=self.cam)
        self.assertEqual(sheet["schema"], "gnm-pose-sheet/1")
        self.assertEqual(sheet["fps"], SYN_FPS)
        self.assertEqual(sheet["lens"]["sensor_mm"], list(engine.SENSOR_MM))
        self.assertEqual(sheet["lens"]["image_px"], list(engine.IMAGE_PX))
        self.assertEqual(sheet["camera"]["pos"], [0.0, 1.2, -4.0])
        self.assertEqual(len(sheet["frames"]), SYN_FRAMES)
        f0 = sheet["frames"][0]
        self.assertEqual(f0["frame"], 0)
        self.assertEqual(f0["t"], 0.0)
        nodes = f0["skeleton"]["nodes"]
        self.assertEqual(len(nodes), len(SYN_JOINTS))
        by_joint = {n["joint"]: n for n in nodes}
        for j, name in enumerate(SYN_JOINTS):
            node = by_joint[name]
            self.assertEqual(node["id"], f"gnm.{name}")
            self.assertEqual(node["entity"], "gnm")
            self.assertEqual(set(node),
                             {"id", "entity", "joint", "screen", "depth_m", "in_frame"})
            expect = engine.project(
                gb.gnm_to_choreo_point(self.track["world_joints"][0][j]),
                self.lens, {**engine.DEFAULT_CAMERA, **self.cam})
            self.assertEqual(node["screen"], expect["screen"])
            self.assertEqual(node["depth_m"], expect["depth_m"])
            self.assertEqual(node["in_frame"], expect["in_frame"])
        expected_edges = [
            [f"gnm.{SYN_JOINTS[p]}", f"gnm.{SYN_JOINTS[c]}"]
            for c, p in enumerate(SYN_PARENTS) if p >= 0]
        self.assertEqual(f0["skeleton"]["edges"], expected_edges)
        self.assertEqual(len(expected_edges), len(SYN_JOINTS) - 1)
        # 링크 대표점(가상 칼끝)도 투영된다.
        tip = engine.project(
            gb.gnm_to_choreo_point(self.track["links"]["blade_tip"]["points"][0]),
            self.lens, {**engine.DEFAULT_CAMERA, **self.cam})["screen"]
        self.assertEqual(f0["links"]["blade_tip"], tip)
        # 프레임 선택
        sel = ps.project_track(self.track, lens_spec="standard35", camera=self.cam,
                               frames=[0, 10], entity="hero")
        self.assertEqual([f["frame"] for f in sel["frames"]], [0, 10])
        self.assertEqual(sel["frames"][1]["t"], round(10 / SYN_FPS, 6))
        self.assertEqual(sel["frames"][0]["skeleton"]["nodes"][0]["id"], "hero.hips")
        self.assertEqual(sel["frames"][0]["skeleton"]["edges"][0][0], "hero.hips")
        with self.assertRaises(IndexError):
            ps.project_track(self.track, frames=[999])

    def test_project_track_rejects_bad_track(self):
        with self.assertRaises(TypeError):
            ps.project_track([])
        with self.assertRaises(ValueError):
            ps.project_track({**self.track, "schema": "other/1"})
        with self.assertRaises(ValueError):
            ps.project_track({**self.track, "coordinate_frame": "choreo_world"})
        with self.assertRaises(ValueError):
            ps.project_track({**self.track, "joint_parents": [-1]})
        with self.assertRaises(ValueError):
            ps.project_track({**self.track, "fps": -1})

    def test_behind_camera_node_has_no_screen(self):
        track = make_synthetic_track()
        # GNM z=+10 -> choreo z=-10, camera at z=-4 looking +z -> behind camera.
        j = SYN_JOINTS.index("left_hand")
        for k in range(track["frames"]):
            track["world_joints"][k][j] = [0.5, 1.0, 10.0]
        sheet = ps.project_track(track, camera=self.cam, frames=[0])
        node = {n["joint"]: n for n in sheet["frames"][0]["skeleton"]["nodes"]}["left_hand"]
        self.assertIsNone(node["screen"])
        self.assertFalse(node["in_frame"])
        self.assertLess(node["depth_m"], 0.0)

    def test_auto_camera_frames_the_subject(self):
        cam = ps.auto_camera(self.track)
        sheet = ps.project_track(self.track, camera=cam)
        ys = [n["screen"][1] for f in sheet["frames"]
              for n in f["skeleton"]["nodes"]]
        self.assertTrue(all(n["in_frame"] for f in sheet["frames"]
                            for n in f["skeleton"]["nodes"]))
        span = max(ys) - min(ys)
        self.assertGreater(span, 0.4 * engine.IMAGE_PX[1])
        self.assertLess(span, engine.IMAGE_PX[1])
        # 중심 정렬: 화면 중앙 부근에 몸이 온다.
        self.assertAlmostEqual((max(ys) + min(ys)) / 2, engine.IMAGE_PX[1] / 2,
                               delta=engine.IMAGE_PX[1] * 0.1)
        with self.assertRaises(ValueError):
            ps.auto_camera(self.track, fill=0)

    def test_pick_frames(self):
        self.assertEqual(ps.pick_frames(31, 4), [0, 10, 20, 30])
        self.assertEqual(ps.pick_frames(31, 2), [0, 30])
        self.assertEqual(ps.pick_frames(31, 1), [0])
        self.assertEqual(ps.pick_frames(3, 8), [0, 1, 2])
        with self.assertRaises(ValueError):
            ps.pick_frames(0, 4)
        with self.assertRaises(ValueError):
            ps.pick_frames(10, 0)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_render_stickman_pngs(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            single = ps.render_frame_png(self.track, 17, os.path.join(td, "f17.png"))
            with Image.open(single) as im:
                self.assertEqual(im.size, (960, 540))
                self.assertEqual(im.mode, "RGB")
                colors = im.getcolors(maxcolors=1 << 20)
                bg_count = max(c for c, _rgb in colors)
                self.assertLess(bg_count, 960 * 540 - 500)   # something was drawn
            grid = ps.render_pose_sheet(self.track, os.path.join(td, "sheet.png"),
                                        frames=[0, 6, 11, 17])
            with Image.open(grid) as im2:
                self.assertEqual(im2.size, (960, 540))       # 2 cols x 2 rows
            self.assertNotEqual(hashlib.md5(Path(single).read_bytes()).hexdigest(),
                                hashlib.md5(Path(grid).read_bytes()).hexdigest())
            # 점찍기 실루엣(삼각형 없이) 경로
            verts = [[0.0, 1.0 + 0.1 * (i % 5), 0.0] for i in range(50)]
            dot = ps.render_frame_png(self.track, 0, os.path.join(td, "dots.png"),
                                      silhouette=verts)
            with Image.open(dot) as im_dot:
                self.assertEqual(im_dot.size, (960, 540))
        with unittest.mock.patch.dict(sys.modules, {"PIL": None}):
            with self.assertRaises(ImportError) as ctx:
                ps.render_frame_png(self.track, 0, "unused.png")
            self.assertIn("Pillow", str(ctx.exception))


class TestMissingDependencies(unittest.TestCase):
    def test_numpy_missing_gives_clear_import_error_and_core_still_runs(self):
        track = make_synthetic_track()
        with unittest.mock.patch.dict(sys.modules, {"numpy": None}):
            with self.assertRaises(ImportError) as ctx:
                gb.load_skeleton()
            self.assertIn("NumPy", str(ctx.exception))
            self.assertIn("pip install numpy", str(ctx.exception))
            with self.assertRaises(ImportError):
                gb.gnm_to_choreo_array([(0.0, 0.0, 0.0)])
            with self.assertRaises(ImportError):
                gb.local_angular_speeds([[[0.0, 0.0, 0.0]]], 30.0)
            # stdlib layers keep working while numpy is unavailable
            self.assertEqual(ps.project_track(track, frames=[0])["schema"],
                             "gnm-pose-sheet/1")
            self.assertEqual(list(mc.link_peaks(track)), list(mc.CHAIN_LINKS))
            self.assertEqual(gb.gnm_to_choreo_point((1.0, 2.0, 3.0)),
                             (-1.0, 2.0, -3.0))

    def test_google_gnm_missing_gives_clear_import_error(self):
        blocked = {"gnm": None, "gnm.shape": None, "gnm.shape.gnm_common": None,
                   "gnm.shape.gnm_numpy": None}
        with unittest.mock.patch.dict(sys.modules, blocked):
            with self.assertRaises(ImportError) as ctx:
                gb.load_full_model(path="/nonexistent/gnm_body.npz")
            self.assertIn("google-gnm", str(ctx.exception))
            self.assertIn("--no-deps", str(ctx.exception))
        if HAS_NUMPY:
            with unittest.mock.patch.dict(sys.modules, blocked):
                with self.assertRaises(ImportError) as ctx:
                    gb.local_angular_speeds([[[0.0, 0.0, 0.0]]], 30.0)
                self.assertIn("google-gnm", str(ctx.exception))

    def test_save_load_track_roundtrip_is_json(self):
        track = make_synthetic_track()
        json.dumps(track)  # pure JSON values
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "track.json")
            self.assertEqual(gb.save_track(track, path), path)
            loaded = gb.load_track(path)
            self.assertEqual(loaded, track)
            self.assertEqual(mc.link_peaks(loaded), mc.link_peaks(track))


# ------------------------------------------------------------ GNM integration
@unittest.skipUnless(HAS_NUMPY, "requires numpy")
class TestQuaternionHelpers(unittest.TestCase):
    def test_rotation_matrix_quaternion_roundtrip(self):
        import numpy as np

        def axis_angle_matrix(axis, rad):
            a = np.asarray(axis, dtype=np.float64)
            a = a / np.linalg.norm(a)
            k = np.array([[0.0, -a[2], a[1]], [a[2], 0.0, -a[0]], [-a[1], a[0], 0.0]])
            return np.eye(3) + math.sin(rad) * k + (1.0 - math.cos(rad)) * (k @ k)

        mats = np.stack([axis_angle_matrix(ax, math.radians(deg))
                         for ax in ([0, 1, 0], [1, 0, 0], [0, 0, 1], [1, 2, 3],
                                    [-2, 1, 0.5], [0.3, -0.7, 0.2])
                         for deg in (0.0, 30.0, 90.0, 179.0, -60.0)])
        q = gb.rotation_matrices_to_quaternions(mats)
        self.assertEqual(q.shape, (30, 4))
        np.testing.assert_allclose(np.linalg.norm(q, axis=-1), 1.0, atol=1e-12)
        np.testing.assert_allclose(gb.quaternions_to_rotation_matrices(q), mats, atol=1e-12)
        np.testing.assert_allclose(gb.rotation_matrices_to_quaternions(np.eye(3)),
                                   [0.0, 0.0, 0.0, 1.0], atol=1e-15)
        # q 와 −q 는 같은 회전
        np.testing.assert_allclose(gb.quaternions_to_rotation_matrices(-q), mats, atol=1e-12)
        with self.assertRaises(ValueError):
            gb.rotation_matrices_to_quaternions(np.zeros((2, 2)))
        with self.assertRaises(ValueError):
            gb.quaternions_to_rotation_matrices(np.zeros(3))
        with self.assertRaises(ValueError):
            gb.quaternions_to_rotation_matrices(np.zeros(4))
        with self.assertRaises(ValueError):
            gb.quaternions_to_rotation_matrices(np.array([float("nan"), 0.0, 0.0, 1.0]))


# Runs only with numpy + google-gnm (+ the gnm_body.npz weights). Verified
# values (2026-12-22 feasibility report, 60fps 0.50s left diagonal slash):
#   pelvis 0.100 < shoulders 0.183 < arm 0.283 < blade_tip 0.317 s

SLASH_FPS = 60.0
SLASH_DURATION_S = 0.50


def _integration_model_path():
    model = os.environ.get("CHOREO_GNM_MODEL")
    if model:
        return model if Path(model).is_file() else None
    try:
        return gb.resolve_model_path(None, os.environ.get("GNM_CACHE_DIR"))
    except FileNotFoundError:
        return None


def _slash_rotations(sk):
    """60fps 0.50s left-arm diagonal slash (T=31, 64 joints, bone-aligned).

    Torso twist is authored around the WORLD up axis (0,1,0) through
    world_axis_to_bone_aligned(); limb channels use their local bone axes
    (local_axis_world_direction -> world axis -> back to bone-aligned).
    """
    import numpy as np
    fps = SLASH_FPS
    n = int(round(SLASH_DURATION_S * fps)) + 1
    ts = np.arange(n) / fps
    dt = 1.0 / fps
    idx = {name: i for i, name in enumerate(sk.joint_names)}

    def profile(peak, sigma, total_deg):
        v = np.exp(-((ts - peak) / sigma) ** 2)
        integ = np.concatenate([[0.0], np.cumsum((v[1:] + v[:-1]) / 2 * dt)])
        return np.deg2rad(total_deg) * integ / integ[-1]

    R = np.zeros((n, sk.num_joints, 3), dtype=np.float64)

    def add(joint, axis, peak, sigma, deg):
        unit_bone = gb.world_axis_to_bone_aligned(sk, joint, axis, 1.0)
        R[:, idx[joint], :] += profile(peak, sigma, deg)[:, None] * unit_bone[None, :]

    def add_world(joint, axis, peak, sigma, deg):
        add(joint, axis, peak, sigma, deg)

    def add_local(joint, local_axis, peak, sigma, deg):
        add(joint, gb.local_axis_world_direction(sk, joint, local_axis),
            peak, sigma, deg)

    P = {"pelvis": 0.100, "shoulders": 0.183, "arm": 0.280, "blade_tip": 0.317}
    up = (0.0, 1.0, 0.0)
    add_world("hips", up, P["pelvis"], 0.05, -45)
    add_world("spine_1", up, P["pelvis"] + 0.03, 0.05, -10)
    add_world("spine_2", up, P["pelvis"] + 0.05, 0.05, -10)
    add_world("spine_3", up, P["shoulders"], 0.05, -10)
    add_local("left_shoulder", 1, P["shoulders"], 0.05, 25)
    add_local("left_arm", 1, P["arm"], 0.05, 70)
    add_local("left_arm", 0, P["arm"], 0.05, 20)
    add_local("left_elbow", 0, P["arm"] + 0.02, 0.045, -55)
    add_local("left_elbow", 1, P["arm"] + 0.02, 0.045, -25)
    add_local("left_hand", 0, P["blade_tip"], 0.04, -30)
    add_local("right_arm", 1, P["pelvis"] + 0.04, 0.05, -15)
    return R.astype(np.float32)


@unittest.skipUnless(HAS_GNM, "requires numpy + google-gnm (run with the GNM venv python)")
class TestGNMIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model_path = _integration_model_path()
        if cls.model_path is None:
            raise unittest.SkipTest(
                "gnm_body.npz not found — set GNM_CACHE_DIR or CHOREO_GNM_MODEL")
        cls.sk = gb.load_skeleton(cls.model_path)
        cls.R = _slash_rotations(cls.sk)

    def test_01_partial_skeleton_load_axes_and_fk_parity(self):
        import numpy as np
        sk = self.sk
        self.assertEqual(sk.num_joints, 64)
        self.assertEqual(sk.joint_names[0], "hips")
        self.assertEqual(sk.joint_parents[0], -1)
        self.assertEqual(sk.rotation_frame, "bone_aligned")
        self.assertEqual(sk.version, "4.0")
        self.assertEqual(sk.variant, "body")
        self.assertEqual(tuple(sk.bone_orientations.shape), (64, 3, 3))
        # partial load is ~0.74MB of arrays, not the 372MB expanded mesh model
        nbytes = int(sk.template_joint_positions.nbytes + sk.joint_identity_basis.nbytes
                     + sk.bone_orientations.nbytes + sk.skeletal_pca_mapping.nbytes
                     + sk.template_vertex_positions.nbytes)
        self.assertGreater(nbytes, 700_000)
        self.assertLess(nbytes, 1_000_000)

        # world axis <-> bone-aligned axis: B_j^T (theta * B_j[:,k]) == theta e_k
        a2 = gb.local_axis_world_direction(sk, "left_elbow", 2)
        self.assertAlmostEqual(float(np.linalg.norm(a2)), 1.0, places=5)
        r_bone = gb.world_axis_to_bone_aligned(sk, "left_elbow", a2, 0.7)
        np.testing.assert_allclose(r_bone, [0.0, 0.0, 0.7], atol=1e-5)
        r_world = sk.bone_axis_to_world_aligned("left_elbow", r_bone)
        np.testing.assert_allclose(r_world, 0.7 * a2, atol=1e-5)
        np.testing.assert_allclose(
            gb.world_axis_to_bone_aligned(sk, "left_elbow", r_world,
                                          float(np.linalg.norm(r_world))),
            r_bone, atol=1e-5)
        # world up axis on the torso lands on the twist channel for hips
        r_hips = gb.world_axis_to_bone_aligned(sk, "hips", (0.0, 1.0, 0.0), 1.0)
        self.assertGreater(float(r_hips[2]), 0.9)
        self.assertAlmostEqual(float(np.linalg.norm(r_hips)), 1.0, places=5)

        # FK parity against the full google-gnm model
        model = gb.load_full_model(self.model_path)
        idn = np.zeros(model.identity_dim, dtype=np.float32)
        bind = model.joint_positions_bind_pose(idn)
        n = self.R.shape[0]
        tw = model.joint_transforms_world(
            np.broadcast_to(bind, (n, 64, 3)), self.R,
            np.zeros((n, 3), dtype=np.float32))
        w_model = np.asarray(tw[..., :3, 3])
        w_sk = sk.fk_world_joints(self.R)
        self.assertEqual(tuple(w_sk.shape), (n, 64, 3))
        np.testing.assert_allclose(w_sk, w_model, atol=1e-5)
        # rotation frame conversion parity (batch, 31 x 64 x 3)
        rw_model = np.asarray(model.bone_aligned_to_world_aligned_rotations(self.R))
        rw_sk = gb.bone_aligned_to_world_aligned(sk, self.R)
        np.testing.assert_allclose(rw_sk, rw_model, atol=1e-5)
        np.testing.assert_allclose(gb.world_aligned_to_bone_aligned(sk, rw_sk),
                                   self.R, atol=1e-5)

    def test_02_slash_track_chain_peaks_and_trap(self):
        import numpy as np
        sk = self.sk
        track = gb.fk_track(sk, self.R, fps=SLASH_FPS,
                            links=gb.default_links("left"))
        self.assertEqual(track["schema"], gb.TRACK_SCHEMA)
        self.assertEqual(track["coordinate_frame"], "gnm_world")
        self.assertEqual(track["frames"], 31)
        self.assertEqual(len(track["joint_names"]), 64)
        self.assertEqual(len(track["joint_parents"]), 64)
        self.assertEqual(np.asarray(track["world_joints"]).shape, (31, 64, 3))
        self.assertEqual(np.asarray(track["local_angular_speeds"]).shape, (31, 64))
        for link in mc.CHAIN_LINKS:
            self.assertIn(link, track["links"])
            self.assertEqual(len(track["links"][link]["points"]), 31)
        json.dumps(track)  # JSON-ready

        peaks = mc.link_peaks(track)
        self.assertEqual(list(peaks), list(mc.CHAIN_LINKS))
        for link, expected in zip(mc.CHAIN_LINKS,
                                  (0.100, 0.183, 0.283, 0.317)):
            self.assertAlmostEqual(peaks[link], expected, places=3,
                                   msg=f"{link} peak {peaks[link]}")
        self.assertTrue(peaks["pelvis"] < peaks["shoulders"]
                        < peaks["arm"] < peaks["blade_tip"])
        decl = chain_decl(peaks, t_end=SLASH_DURATION_S)
        verdict = mc.validate_motion_chain(decl)
        self.assertTrue(verdict["passed"], verdict["errors"])
        self.assertEqual(verdict["errors"], [])
        self.assertEqual(verdict["warnings"], [])
        self.assertIn("motion_chain_order",
                      {c["rule"] for c in verdict["lint"] if c["ok"]})
        comp = mc.compile_motion_chain(decl)
        self.assertTrue(any("베기는 손목이 아니라 골반에서 시작됨" in f
                            for f in comp["prompt_fragments"]))
        self.assertEqual(len([u for u in comp["unsupported"]
                              if u["loss"] == "quantized"]), 4)

        # The measured trap: world-position speed is the wrong signal.
        fps = track["fps"]
        dt = 1.0 / fps
        naive = {}
        for link in mc.CHAIN_LINKS:
            p = np.asarray(track["links"][link]["points"])
            v = np.linalg.norm(np.gradient(p, dt, axis=0), axis=1)
            naive[link] = round(int(np.argmax(v)) / fps, 6)
        self.assertEqual(naive["pelvis"], 0.0)            # root position speed = 0
        self.assertLess(naive["arm"], 0.15)               # elbow world speed pulls early
        self.assertLess(naive["arm"], peaks["shoulders"])  # before shoulder local peak
        v_mixed = mc.validate_motion_chain(chain_decl({**peaks, "arm": naive["arm"]},
                                                       t_end=SLASH_DURATION_S))
        self.assertFalse(v_mixed["passed"])
        self.assertIn("motion_chain_wrist_driven", failing_rules(v_mixed))

    def test_03_pose_sheet_projection_and_pngs(self):
        import numpy as np
        track = gb.fk_track(self.sk, self.R, fps=SLASH_FPS)
        cam = ps.auto_camera(track)
        sheet = ps.project_track(track, camera=cam)
        self.assertEqual(sheet["schema"], ps.SHEET_SCHEMA)
        self.assertEqual(len(sheet["frames"]), 31)
        f17 = sheet["frames"][17]
        self.assertEqual(f17["t"], 0.283333)
        self.assertEqual(len(f17["skeleton"]["nodes"]), 64)
        self.assertEqual(len(f17["skeleton"]["edges"]), 63)
        by_joint = {n["joint"]: n for n in f17["skeleton"]["nodes"]}
        lens = engine.resolve_lens(None)
        cam_full = {**engine.DEFAULT_CAMERA, **cam}
        j = track["joint_names"].index("left_hand")
        expect = engine.project(
            gb.gnm_to_choreo_point(track["world_joints"][17][j]),
            lens, cam_full)["screen"]
        self.assertEqual(by_joint["left_hand"]["screen"], expect)
        self.assertTrue(by_joint["left_hand"]["in_frame"])
        names = track["joint_names"]
        parents = track["joint_parents"]
        self.assertEqual(
            f17["skeleton"]["edges"],
            [[f"gnm.{names[p]}", f"gnm.{names[c]}"]
             for c, p in enumerate(parents) if p >= 0])
        self.assertIsNotNone(f17["links"]["blade_tip"])

        if not HAS_PIL:
            self.skipTest("Pillow not installed — PNG render skipped")
        from PIL import Image
        shares = track["links"]["blade_tip"]["channels"]
        self.assertEqual(shares, ["left_hand"])

        model = gb.load_full_model(self.model_path)
        idn = np.zeros(model.identity_dim, dtype=np.float32)
        with tempfile.TemporaryDirectory() as td:
            stick = ps.render_frame_png(track, 17, os.path.join(td, "f17_stick.png"))
            with Image.open(stick) as im:
                self.assertEqual(im.size, (960, 540))
            verts = gb.posed_vertices(model, self.R[17], identity=idn)
            self.assertEqual(tuple(verts.shape), (37105, 3))
            sil = ps.render_frame_png(track, 17, os.path.join(td, "f17_sil.png"),
                                      silhouette=verts, triangles=model.triangles)
            with Image.open(sil) as im:
                self.assertEqual(im.size, (960, 540))
            self.assertNotEqual(hashlib.md5(Path(stick).read_bytes()).hexdigest(),
                                hashlib.md5(Path(sil).read_bytes()).hexdigest())
            kfs = [0, 11, 17, 19]
            silhouettes = {k: gb.posed_vertices(model, self.R[k], identity=idn)
                           for k in kfs}
            grid = ps.render_pose_sheet(
                track, os.path.join(td, "sheet4_sil.png"), frames=kfs,
                silhouette=silhouettes, triangles=model.triangles)
            with Image.open(grid) as grid_im:
                self.assertEqual(grid_im.size, (960, 540))   # 2 cols x 2 rows
                self.assertEqual(grid_im.mode, "RGB")
                colors = grid_im.getcolors(maxcolors=1 << 20)
                self.assertLess(max(c for c, _rgb in colors), 960 * 540 - 1000)
                px = np.asarray(grid_im)
            bg = px[2, 2].tolist()
            for r in range(2):
                for c in range(2):
                    cell = px[r * 270:(r + 1) * 270, c * 480:(c + 1) * 480]
                    self.assertGreater(int(np.any(cell != np.array(bg), axis=-1).sum()),
                                       1000)


    def test_04_rotation_channels_and_bone_axis_twist(self):
        import numpy as np
        import previz_3d as p3
        import test_previz_3d as tp3
        sk = self.sk
        idx = {name: i for i, name in enumerate(sk.joint_names)}
        parents = np.asarray(sk.joint_parents)

        # 1) 베기 트랙: 모든 프레임·관절에 단위 쿼터니언 로컬/월드 회전 채널
        track = gb.fk_track(sk, self.R, fps=SLASH_FPS)
        for field in ("local_rotations_xyzw", "world_rotations_xyzw"):
            self.assertEqual(np.asarray(track[field]).shape, (31, 64, 4))
        self.assertEqual(track["rotation_channels"],
                         {"local": "local_rotations_xyzw",
                          "world": "world_rotations_xyzw",
                          "quaternion_order": "xyzw",
                          "convention": "world_aligned_local"})
        self.assertEqual(gb.ROTATION_CHANNEL_CONVENTION, "world_aligned_local")
        loc = np.asarray(track["local_rotations_xyzw"], dtype=np.float64)
        wor = np.asarray(track["world_rotations_xyzw"], dtype=np.float64)
        np.testing.assert_allclose(np.linalg.norm(loc, axis=-1), 1.0, atol=1e-6)
        np.testing.assert_allclose(np.linalg.norm(wor, axis=-1), 1.0, atol=1e-6)
        lm = gb.quaternions_to_rotation_matrices(loc)
        wm = gb.quaternions_to_rotation_matrices(wor)
        eye = np.broadcast_to(np.eye(3), lm.shape)
        np.testing.assert_allclose(lm @ np.swapaxes(lm, -1, -2), eye, atol=1e-6)
        np.testing.assert_allclose(wm @ np.swapaxes(wm, -1, -2), eye, atol=1e-6)
        np.testing.assert_allclose(np.linalg.det(lm), 1.0, atol=1e-6)
        np.testing.assert_allclose(np.linalg.det(wm), 1.0, atol=1e-6)
        # W_j = W_parent · L_j (루트는 L_root) · FK 변환행렬의 3×3 회전과 일치
        for j in range(1, sk.num_joints):
            p = int(parents[j])
            np.testing.assert_allclose(wm[:, j], wm[:, p] @ lm[:, j], atol=1e-6)
        tf = sk.fk_transforms(self.R)
        np.testing.assert_allclose(wm, np.asarray(tf[..., :3, :3], dtype=np.float64),
                                   atol=1e-5)
        # 기존 필드는 그대로 (하위 호환)
        for field in ("world_joints", "local_angular_speeds", "links", "joint_names",
                      "joint_parents", "rotation_frame", "fps", "frames"):
            self.assertIn(field, track)
        json.dumps(track)                      # 순수 JSON
        with tempfile.TemporaryDirectory() as td:
            gb.save_track(track, os.path.join(td, "rot_track.json"))

        # 2) 뼈축 롤: 왼팔꿈치(left_elbow)를 뼈축(로컬 축 2) 둘레로 0 → 30 → 60° 비튼다
        elbow = idx["left_elbow"]
        hand = idx["left_hand"]
        bone_axis = np.asarray(gb.local_axis_world_direction(sk, "left_elbow", 2),
                               dtype=np.float64)
        bone_axis = bone_axis / np.linalg.norm(bone_axis)
        bind = np.asarray(sk.bind_joints(None), dtype=np.float64)
        bone_dir = bind[hand] - bind[elbow]
        bone_dir = bone_dir / np.linalg.norm(bone_dir)
        self.assertGreater(abs(float(np.dot(bone_axis, bone_dir))), 0.999)  # 축 = 뼈 방향
        rolls = (0.0, 30.0, 60.0)
        R = np.zeros((len(rolls), sk.num_joints, 3), dtype=np.float32)
        for k, deg in enumerate(rolls):
            R[k, elbow] = gb.world_axis_to_bone_aligned(
                sk, "left_elbow", bone_axis, np.deg2rad(deg))
        base = gb.fk_track(sk, np.zeros_like(R), fps=30.0)
        twist = gb.fk_track(sk, R, fps=30.0)

        # 뼈 끝(자식 손) 위치는 비틀어도 그대로 — 위치만으로는 롤이 안 보인다
        w0 = np.asarray(base["world_joints"], dtype=np.float64)
        wt = np.asarray(twist["world_joints"], dtype=np.float64)
        np.testing.assert_allclose(wt[:, hand], w0[:, hand], atol=2e-5)
        children = {}
        for j, p in enumerate(parents):
            if p >= 0:
                children.setdefault(int(p), []).append(j)
        moved, stack = set(), [hand]
        while stack:
            for c in children.get(stack.pop(), []):
                moved.add(c)
                stack.append(c)
        unchanged = [j for j in range(sk.num_joints) if j not in moved]
        np.testing.assert_allclose(wt[:, unchanged], w0[:, unchanged], atol=2e-5)
        # 손 자손(손가락)은 실제로 돌아간다 — 회전은 일어났다
        self.assertGreater(float(np.abs(wt[2, sorted(moved)] - w0[2, sorted(moved)]).max()),
                           0.005)

        # 로컬 쿼터니언이 정확히 60° 뼈축 트위스트다 (swing-twist twist 성분)
        q_elbow = np.asarray(twist["local_rotations_xyzw"], dtype=np.float64)[:, elbow]
        q_hand = np.asarray(twist["local_rotations_xyzw"], dtype=np.float64)[:, hand]
        for k, deg in enumerate(rolls):
            tw = 2.0 * math.atan2(float(np.dot(q_elbow[k, :3], bone_axis)),
                                  float(q_elbow[k, 3]))
            self.assertAlmostEqual(math.degrees(tw), deg, places=3)
        np.testing.assert_allclose(q_hand[:, :3], 0.0, atol=1e-7)   # 손 로컬은 단위
        wq = np.asarray(twist["world_rotations_xyzw"], dtype=np.float64)
        tw_hand = 2.0 * math.atan2(float(np.dot(wq[2, hand, :3], bone_axis)),
                                   float(wq[2, hand, 3]))
        self.assertAlmostEqual(math.degrees(tw_hand), 60.0, places=3)
        # 자기 채널 각속도도 이 비틀림을 본다: 30°(π/6 rad) / (1/30 s) = 15.708 rad/s
        self.assertAlmostEqual(twist["local_angular_speeds"][1][elbow],
                               math.radians(30.0) * 30.0, places=2)

        # 3) BVH 로 옮기면 롤이 살아 있다 vs 위치 복원 폴백은 팔꿈치 롤 0
        pos_only = {k: v for k, v in twist.items()
                    if k not in ("local_rotations_xyzw", "world_rotations_xyzw",
                                 "rotation_channels")}
        info_native = p3.export_bvh_info(twist, camera_convention="physical")
        info_fallback = p3.export_bvh_info(pos_only, camera_convention="physical")
        self.assertEqual(info_native["rotation_source"], "native_local_rotations")
        self.assertEqual(info_fallback["rotation_source"], "reconstructed_from_positions")

        def elbow_twist_deg(bvh_text):
            parsed = tp3.parse_bvh(bvh_text)
            world = tp3.evaluate_bvh_world(parsed)
            bidx = {j["name"]: i for i, j in enumerate(parsed["joints"])}
            # physical 월드에서 뼈 방향은 M·bone_axis (M = diag(1,1,-1))
            phys_axis = (bone_axis[0], bone_axis[1], -bone_axis[2])
            return tp3._twist_deg(world[2][1][bidx["left_elbow"]], phys_axis)

        native_tw = elbow_twist_deg(info_native["bvh"])
        fallback_tw = elbow_twist_deg(info_fallback["bvh"])
        self.assertAlmostEqual(native_tw, -60.0, delta=0.05)   # 반사(physical)로 각 부호 반전
        self.assertAlmostEqual(fallback_tw, 0.0, delta=0.05)   # 폴백은 트위스트 상실


@unittest.skipIf(HAS_GNM or not CHOREO_GNM_PYTHON,
                 "delegates GNM integration to CHOREO_GNM_PYTHON "
                 "(an interpreter with numpy + google-gnm)")
class TestGNMIntegrationDelegated(unittest.TestCase):
    def test_gnm_integration_in_external_python(self):
        env = dict(os.environ)
        res = subprocess.run(
            [CHOREO_GNM_PYTHON, str(Path(__file__).resolve()), "--gnm-integration"],
            capture_output=True, text=True, env=env)
        self.assertEqual(
            res.returncode, 0,
            msg="GNM integration failed in CHOREO_GNM_PYTHON:\n"
                + res.stdout[-6000:] + "\n" + res.stderr[-6000:])


if __name__ == "__main__":
    if "--gnm-integration" in sys.argv:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestGNMIntegration)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        ok = (result.wasSuccessful() and not result.skipped
              and result.testsRun == 4)
        sys.exit(0 if ok else 1)
    unittest.main(verbosity=2)
