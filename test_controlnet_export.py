#!/usr/bin/env python3
"""Tests for controlnet_export.py (Stage 1: OpenPose + Silhouette) and the
camera_convention flag added to pose_sheet.py (2026-12-24).

Run:
    python3 test_controlnet_export.py       # stdlib tests + PNG tests if Pillow
    python3 -S test_controlnet_export.py    # site-packages 없이: stdlib 경로만,
                                            # Pillow 테스트는 clean skip

The module-level imports never touch numpy/PIL; PNG tests import Pillow lazily
and skip when it is absent (`HAS_PIL`).
"""
import hashlib
import importlib.util
import json
import math
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
import unittest.mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engine  # noqa: E402
import gnm_bridge as gb  # noqa: E402
import pose_sheet as ps  # noqa: E402
import controlnet_export as ce  # noqa: E402

HAS_PIL = importlib.util.find_spec("PIL") is not None
HAS_NUMPY = importlib.util.find_spec("numpy") is not None

COCO18_NAMES = [
    "nose", "neck", "right_shoulder", "right_elbow", "right_wrist",
    "left_shoulder", "left_elbow", "left_wrist",
    "right_hip", "right_knee", "right_ankle",
    "left_hip", "left_knee", "left_ankle",
    "right_eye", "left_eye", "right_ear", "left_ear",
]
BODY25_NAMES = [
    "nose", "neck", "right_shoulder", "right_elbow", "right_wrist",
    "left_shoulder", "left_elbow", "left_wrist",
    "mid_hip", "right_hip", "right_knee", "right_ankle",
    "left_hip", "left_knee", "left_ankle",
    "right_eye", "left_eye", "right_ear", "left_ear",
    "left_big_toe", "left_small_toe", "left_heel",
    "right_big_toe", "right_small_toe", "right_heel",
]

# GNM 실측 관절 이름(npz joint_names 64개 중 몸통·팔다리) — test fixture 용
FIXTURE_JOINTS = [
    "hips", "spine_1", "spine_2", "spine_3", "neck", "head",
    "left_eye", "right_eye", "left_shoulder", "right_shoulder",
    "left_arm", "right_arm", "left_elbow", "right_elbow", "left_hand", "right_hand",
    "left_leg", "right_leg", "left_knee", "right_knee",
    "left_foot", "right_foot", "left_toe_base", "right_toe_base",
]
FIXTURE_PARENTS = [
    -1, 0, 1, 2, 3, 4, 5, 5, 3, 3,
    8, 9, 10, 11, 12, 13, 0, 0, 16, 17,
    18, 19, 20, 21,
]
# GNM 월드(+x=인물의 왼쪽, +y 위, +z 정면) 서 있는 자세 — 왼팔을 머리 위로 올렸다.
BASE_POSE = {
    "hips": (0.0, 0.897, 0.013),
    "spine_1": (0.0, 0.995, 0.023),
    "spine_2": (0.0, 1.106, 0.010),
    "spine_3": (0.0, 1.201, 0.010),
    "neck": (0.0, 1.397, -0.005),
    "head": (0.0, 1.533, 0.030),
    "left_eye": (0.031, 1.604, 0.112),
    "right_eye": (-0.031, 1.604, 0.113),
    "left_shoulder": (0.015, 1.377, 0.005),
    "right_shoulder": (-0.015, 1.376, 0.005),
    "left_arm": (0.176, 1.371, -0.013),
    "right_arm": (-0.176, 1.370, -0.013),
    "left_elbow": (0.360, 1.600, -0.020),    # 왼팔: 팔꿈치 위로
    "right_elbow": (-0.356, 1.186, -0.027),  # 오른팔: 늘어뜨림
    "left_hand": (0.420, 1.850, 0.020),      # 왼손: 머리 위
    "right_hand": (-0.534, 1.015, 0.035),
    "left_leg": (0.096, 0.873, 0.023),
    "right_leg": (-0.097, 0.873, 0.023),
    "left_knee": (0.135, 0.466, -0.008),
    "right_knee": (-0.136, 0.464, -0.008),
    "left_foot": (0.172, 0.080, -0.049),
    "right_foot": (-0.173, 0.078, -0.049),
    "left_toe_base": (0.189, 0.016, 0.084),
    "right_toe_base": (-0.190, 0.014, 0.085),
}
FIXTURE_FPS = 30.0
FIXTURE_FRAMES = 8


def make_fixture_track(frames=FIXTURE_FRAMES, joints=None, with_links=True):
    """stdlib 전용 gnm-pose-track/1 — 왼팔을 큰 각도로 든 서 있는 자세."""
    names = list(joints or FIXTURE_JOINTS)
    parents = list(FIXTURE_PARENTS)[:len(names)] if joints is None else [-1] * len(names)
    world = []
    for k in range(frames):
        phase = 2.0 * math.pi * k / frames
        sway = 0.04 * math.sin(phase)
        frame = []
        for name in names:
            x, y, z = BASE_POSE.get(name, (0.0, 1.0, 0.0))
            if name in ("left_hand", "right_hand", "left_elbow"):
                x += sway
            if name == "left_hand":
                y += 0.05 * math.cos(phase)
            frame.append([round(x, 6), round(y, 6), round(z, 6)])
        world.append(frame)
    links = {}
    if with_links:
        tip = [[world[k][names.index("left_hand")][0],
                world[k][names.index("left_hand")][1] + 0.9,
                world[k][names.index("left_hand")][2] + 0.05]
               for k in range(frames)]
        links = {
            "blade_tip": {
                "channels": ["left_hand"],
                "point": {"kind": "blade_tip", "hand": "left_hand",
                          "aim": "left_hand_middle_1", "length_m": 0.9},
                "points": tip,
            },
        }
    return {
        "schema": "gnm-pose-track/1",
        "coordinate_frame": "gnm_world",
        "rotation_frame": "bone_aligned",
        "fps": FIXTURE_FPS,
        "frames": frames,
        "joint_names": names,
        "joint_parents": parents,
        "world_joints": world,
        "local_angular_speeds": [[0.0] * len(names) for _ in range(frames)],
        "links": links,
    }


CAM0 = {"pos": (0.0, 1.2, -4.5), "focus_m": None}
CAM0_FULL = {**engine.DEFAULT_CAMERA, **CAM0}


def by_joint(sheet, frame=0):
    nodes = sheet["frames"][frame]["skeleton"]["nodes"]
    return {n["joint"]: n for n in nodes}


def non_black_count(img):
    colors = img.getcolors(maxcolors=1 << 24)
    total = 0
    for c, val in colors:
        if isinstance(val, (tuple, list)):
            if any(v != 0 for v in val):
                total += c
        elif val != 0:
            total += c
    return total


def mirror_diff_ratio(a, b):
    """a 를 좌우 반전한 것과 b 의 픽셀 차이 비율 (래스터 반올림 여유용)."""
    from PIL import Image, ImageChops
    flipped = a.transpose(Image.FLIP_LEFT_RIGHT)
    if flipped.mode != b.mode:
        flipped = flipped.convert(b.mode)
    diff = ImageChops.difference(flipped, b)
    bands = diff.split()
    mask = bands[0]
    for band in bands[1:]:
        mask = ImageChops.lighter(mask, band)
    hist = mask.histogram()
    return sum(hist[1:]) / float(max(1, sum(hist)))


# --------------------------------------------------------------- Stage 2 fixtures
def make_quad_gnm(z, cx=0.0, cy=1.3, hw=0.3, hh=0.3):
    """z=const 평면 사각형 (GNM 월드, m) — 카메라를 향하는 평연."""
    verts = [[cx - hw, cy - hh, z], [cx + hw, cy - hh, z],
             [cx + hw, cy + hh, z], [cx - hw, cy + hh, z]]
    return verts, [[0, 1, 2], [0, 2, 3]]


def make_tilted_quad_gnm(cx=0.0, cy=1.3, cz=0.0, yaw_deg=40.0, hw=0.3, hh=0.3):
    """GNM 월드 법선이 (sin yaw, 0, cos yaw) 인 평연 사각형 — 법선이 화면 오른쪽(+x)을 향한다."""
    th = math.radians(yaw_deg)
    u = (math.cos(th), 0.0, -math.sin(th))
    c = (cx, cy, cz)

    def corner(su, sv):
        return [c[0] + su * hw * u[0], c[1] + sv * hh, c[2] + su * hw * u[2]]

    verts = [corner(-1, -1), corner(1, -1), corner(1, 1), corner(-1, 1)]
    return verts, [[0, 1, 2], [0, 2, 3]]


def two_quad_entities():
    """A(앞, z=+0.3 → 깊이 4.2m) / B(뒤, z=−0.3 → 깊이 4.8m, cx=+0.15) — 화면에서 겹친다."""
    va, ta = make_quad_gnm(0.3, cx=0.0)
    vb, tb = make_quad_gnm(-0.3, cx=0.15)
    ent_a = {"name": "A_front", "offset": [0.0, 0.0, 0.0], "vertices": va, "triangles": ta}
    ent_b = {"name": "B_back", "offset": [0.0, 0.0, 0.0], "vertices": vb, "triangles": tb}
    return ent_a, ent_b


def projected_px(point_gnm, cam, camera_convention, width, height, lens_spec="standard35"):
    """GNM 월드 점 → (px_x, px_y, 1920×1080 원좌표) — W×H 이미지의 정수 픽셀 인덱스."""
    lens = engine.resolve_lens(lens_spec)
    p = engine.project(ps.to_choreo_point(point_gnm, camera_convention),
                       lens, {**engine.DEFAULT_CAMERA, **cam})["screen"]
    return (int(p[0] * width / engine.IMAGE_PX[0]),
            int(p[1] * height / engine.IMAGE_PX[1]), p)


def normal_rgb_from_gnm_normal(n_gnm, camera_convention):
    """GNM 월드 단위 법선 → physical/legacy 카메라 공간 매핑 기대 RGB."""
    nx = n_gnm[0] if camera_convention == "physical" else -n_gnm[0]
    ngl = (nx, n_gnm[1], n_gnm[2])
    return tuple(max(0, min(255, int(round((v + 1.0) * 127.5)))) for v in ngl)


# ====================================================================== convention
class TestCameraConvention(unittest.TestCase):
    def setUp(self):
        self.track = make_fixture_track()
        self.lens = engine.resolve_lens("standard35")
        self.idx = {n: i for i, n in enumerate(self.track["joint_names"])}
        self.w0 = self.track["world_joints"][0]

    def test_default_is_legacy_and_matches_existing_gnm_to_choreo_point(self):
        sheet = ps.project_track(self.track, "standard35", CAM0, frames=[0])
        self.assertEqual(sheet["camera_convention"], "legacy")
        nodes = by_joint(sheet)
        for j, name in enumerate(self.track["joint_names"]):
            expect = engine.project(gb.gnm_to_choreo_point(self.w0[j]),
                                    self.lens, CAM0_FULL)["screen"]
            self.assertEqual(nodes[name]["screen"], expect, name)

    def test_physical_projects_negated_x_point(self):
        sheet = ps.project_track(self.track, "standard35", CAM0, frames=[0],
                                 camera_convention="physical")
        self.assertEqual(sheet["camera_convention"], "physical")
        nodes = by_joint(sheet)
        for j, name in enumerate(self.track["joint_names"]):
            x, y, z = self.w0[j]
            expect = engine.project((x, y, -z), self.lens, CAM0_FULL)["screen"]
            self.assertEqual(nodes[name]["screen"], expect, name)

    def test_physical_puts_left_hand_on_viewer_right(self):
        """카메라를 마주 본 인물의 왼손은 물리 카메라에서 화면 오른쪽(px > 960)."""
        leg = by_joint(ps.project_track(self.track, "standard35", CAM0, frames=[0]))
        phy = by_joint(ps.project_track(self.track, "standard35", CAM0, frames=[0],
                                        camera_convention="physical"))
        center = engine.IMAGE_PX[0] / 2.0
        # GNM +x = 인물의 왼쪽
        self.assertGreater(self.w0[self.idx["left_hand"]][0], 0.3)
        self.assertLess(self.w0[self.idx["right_hand"]][0], -0.3)
        # legacy(거울상): 왼손이 화면 왼쪽
        self.assertLess(leg["left_hand"]["screen"][0], center)
        self.assertGreater(leg["right_hand"]["screen"][0], center)
        # physical: 왼손이 화면 오른쪽
        self.assertGreater(phy["left_hand"]["screen"][0], center)
        self.assertLess(phy["right_hand"]["screen"][0], center)
        self.assertGreater(phy["left_eye"]["screen"][0], center)
        self.assertLess(phy["right_eye"]["screen"][0], center)
        # 정확한 좌우 반전: px_phys + px_legacy = 1920, 세로·깊이는 같다.
        for name in self.track["joint_names"]:
            a, b = phy[name]["screen"], leg[name]["screen"]
            self.assertAlmostEqual(a[0] + b[0], engine.IMAGE_PX[0], delta=0.2, msg=name)
            self.assertEqual(a[1], b[1], name)
            self.assertEqual(phy[name]["depth_m"], leg[name]["depth_m"], name)

    def test_auto_camera_convention_mirrors_whole_view(self):
        cam_leg = ps.auto_camera(self.track, "standard35", frames=[0],
                                 camera_convention="legacy")
        cam_phy = ps.auto_camera(self.track, "standard35", frames=[0],
                                 camera_convention="physical")
        # 몸 중심 x 의 부호가 뒤집힌다 (legacy x = −physical x), 높이·거리는 같다.
        self.assertAlmostEqual(cam_phy["pos"][0], -cam_leg["pos"][0], places=4)
        self.assertGreater(abs(cam_phy["pos"][0]), 1e-3)   # 비대칭 자세라 0 이 아니다
        self.assertEqual(cam_phy["pos"][1], cam_leg["pos"][1])
        self.assertEqual(cam_phy["pos"][2], cam_leg["pos"][2])
        leg = by_joint(ps.project_track(self.track, "standard35", cam_leg, frames=[0]))
        phy = by_joint(ps.project_track(self.track, "standard35", cam_phy, frames=[0],
                                        camera_convention="physical"))
        for name in self.track["joint_names"]:
            a, b = phy[name]["screen"], leg[name]["screen"]
            self.assertAlmostEqual(a[0] + b[0], engine.IMAGE_PX[0], delta=0.2, msg=name)
            self.assertEqual(a[1], b[1], name)
        # auto_camera 가 몸을 담는다 (두 규약 모두 in_frame)
        self.assertTrue(all(n["in_frame"] for n in phy.values()))
        self.assertTrue(all(n["in_frame"] for n in leg.values()))

    def test_project_vertices_with_convention(self):
        verts = [[0.42, 1.85, 0.02], [-0.5, 1.0, 0.0], [0.0, 1.0, 10.0]]
        leg = ps.project_vertices(verts, "standard35", CAM0)
        phy = ps.project_vertices(verts, "standard35", CAM0, camera_convention="physical")
        self.assertGreater(phy[0][0], 960.0)
        self.assertLess(leg[0][0], 960.0)
        self.assertGreater(leg[1][0], 960.0)
        self.assertLess(phy[1][0], 960.0)
        self.assertAlmostEqual(leg[0][0] + phy[0][0], 1920.0, delta=0.2)
        self.assertEqual(leg[0][1], phy[0][1])
        self.assertIsNone(leg[2])   # GNM z=+10 → choreo z=−10 → 카메라 뒤
        self.assertIsNone(phy[2])

    def test_invalid_camera_convention_raises(self):
        with self.assertRaises(ValueError):
            ps.project_track(self.track, camera_convention="mirror")
        with self.assertRaises(ValueError):
            ps.auto_camera(self.track, camera_convention="mirror")
        with self.assertRaises(ValueError):
            ps.project_vertices([[0.0, 1.0, 0.0]], camera_convention="mirror")
        with self.assertRaises(ValueError):
            ps.to_choreo_point((1.0, 2.0, 3.0), "mirror")
        with self.assertRaises(ValueError):
            ps.render_frame_png(self.track, 0, "unused.png", camera_convention="mirror")
        with self.assertRaises(ValueError):
            ps.render_pose_sheet(self.track, "unused.png", camera_convention="mirror")

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_render_frame_png_physical_is_exact_horizontal_flip(self):
        from PIL import Image
        with tempfile.TemporaryDirectory() as td:
            leg = ps.render_frame_png(self.track, 0, os.path.join(td, "leg.png"),
                                      camera=CAM0, label=False, colors={"background": (0, 0, 0)})
            phy = ps.render_frame_png(self.track, 0, os.path.join(td, "phy.png"),
                                      camera=CAM0, label=False,
                                      colors={"background": (0, 0, 0)},
                                      camera_convention="physical")
            with Image.open(leg) as a, Image.open(phy) as b:
                self.assertGreater(non_black_count(a), 500)
                # 래스터 반올림으로 1px 안쪽 차이만 허용 (1% 미만)
                self.assertLess(mirror_diff_ratio(a, b), 0.01)
            # auto_camera 경로도 같은 반전 성질 + 기본값은 여전히 legacy
            grid = ps.render_pose_sheet(self.track, os.path.join(td, "grid.png"),
                                        frames=[0, 4], camera_convention="physical")
            with Image.open(grid) as g:
                self.assertEqual(g.size, (960, 270))   # 2 cols x 1 row
            dflt = ps.render_frame_png(self.track, 0, os.path.join(td, "dflt.png"),
                                       camera=CAM0, label=False,
                                       colors={"background": (0, 0, 0)})
            self.assertEqual(Path(leg).read_bytes(), Path(dflt).read_bytes())


# ====================================================================== OpenPose data
class TestOpenPoseData(unittest.TestCase):
    def setUp(self):
        self.track = make_fixture_track()
        self.lens = engine.resolve_lens("standard35")
        self.idx = {n: i for i, n in enumerate(self.track["joint_names"])}
        self.w0 = self.track["world_joints"][0]

    def _proj_phys(self, point):
        return engine.project((point[0], point[1], -point[2]), self.lens, CAM0_FULL)["screen"]

    def test_coco18_schema_indices_and_physical_default(self):
        data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0])
        self.assertEqual(data["schema"], ce.SCHEMA)
        self.assertEqual(data["schema"], "choreo-controlnet-openpose/1")
        self.assertEqual(data["format"], "coco18")
        self.assertEqual(data["camera_convention"], "physical")   # 기본값
        self.assertEqual(data["coordinate_space"], "image_px")
        self.assertEqual(data["image_px"], [1920, 1080])
        self.assertEqual(data["fps"], FIXTURE_FPS)
        self.assertEqual(data["keypoint_names"], COCO18_NAMES)
        self.assertEqual(len(data["keypoint_colors"]), 18)
        self.assertEqual(len(data["limbs"]), 17)
        self.assertEqual(len(data["limb_colors"]), 17)
        self.assertEqual(data["limbs"][0], [1, 2])    # Neck–RShoulder
        self.assertEqual(data["limbs"][12], [1, 0])   # Neck–Nose
        self.assertEqual(len(data["frames"]), 1)
        self.assertEqual(data["frames"][0]["frame"], 0)
        self.assertEqual(data["frames"][0]["t"], 0.0)
        kps = data["frames"][0]["keypoints"]
        self.assertEqual(len(kps), 18)
        json.dumps(data)   # 순수 JSON
        # 좌우: 물리 규약에서 인물의 왼팔(왼손)이 화면 오른쪽
        self.assertGreater(kps[7][0], 960.0)    # left_wrist
        self.assertGreater(kps[5][0], 960.0)    # left_shoulder
        self.assertLess(kps[4][0], 960.0)       # right_wrist
        self.assertLess(kps[2][0], 960.0)       # right_shoulder

    def test_coco18_mapping_matches_projection(self):
        data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0])
        kps = data["frames"][0]["keypoints"]

        def w(name):
            return self.w0[self.idx[name]]

        self.assertEqual(kps[0], self._proj_phys(tuple(
            (w("left_eye")[c] + w("right_eye")[c]) / 2 for c in range(3))))   # nose 파생
        self.assertEqual(kps[1], self._proj_phys(tuple(
            (w("left_arm")[c] + w("right_arm")[c]) / 2 for c in range(3))))   # neck 파생
        self.assertEqual(kps[2], self._proj_phys(w("right_arm")))
        self.assertEqual(kps[3], self._proj_phys(w("right_elbow")))
        self.assertEqual(kps[4], self._proj_phys(w("right_hand")))
        self.assertEqual(kps[5], self._proj_phys(w("left_arm")))
        self.assertEqual(kps[6], self._proj_phys(w("left_elbow")))
        self.assertEqual(kps[7], self._proj_phys(w("left_hand")))
        self.assertEqual(kps[8], self._proj_phys(w("right_leg")))
        self.assertEqual(kps[9], self._proj_phys(w("right_knee")))
        self.assertEqual(kps[10], self._proj_phys(w("right_foot")))
        self.assertEqual(kps[11], self._proj_phys(w("left_leg")))
        self.assertEqual(kps[12], self._proj_phys(w("left_knee")))
        self.assertEqual(kps[13], self._proj_phys(w("left_foot")))
        self.assertEqual(kps[14], self._proj_phys(w("right_eye")))
        self.assertEqual(kps[15], self._proj_phys(w("left_eye")))
        self.assertIsNone(kps[16])   # right_ear — GNM 에 없음
        self.assertIsNone(kps[17])   # left_ear

        src = data["keypoint_sources"]
        self.assertEqual(len(src), 18)
        self.assertEqual(src[0], {"keypoint": "nose", "kind": "midpoint",
                                  "joints": ["left_eye", "right_eye"]})
        self.assertEqual(src[1], {"keypoint": "neck", "kind": "midpoint",
                                  "joints": ["left_arm", "right_arm"]})
        self.assertEqual(src[7], {"keypoint": "left_wrist", "kind": "joint",
                                  "joints": ["left_hand"]})
        self.assertEqual(src[16]["kind"], "missing")
        self.assertEqual(src[17]["kind"], "missing")

    def test_body25_mapping_and_missing(self):
        data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0], format="body25")
        self.assertEqual(data["format"], "body25")
        self.assertEqual(data["keypoint_names"], BODY25_NAMES)
        self.assertEqual(len(data["keypoint_colors"]), 25)
        self.assertEqual(len(data["limbs"]), 24)
        self.assertEqual(len(data["limb_colors"]), 24)
        self.assertEqual(data["limbs"][0], [1, 8])     # Neck–MidHip
        self.assertEqual(data["limbs"][-1], [11, 24])  # RAnkle–RHeel
        kps = data["frames"][0]["keypoints"]
        self.assertEqual(len(kps), 25)

        def w(name):
            return self.w0[self.idx[name]]

        self.assertEqual(kps[8], self._proj_phys(tuple(     # MidHip 파생
            (w("left_leg")[c] + w("right_leg")[c]) / 2 for c in range(3))))
        self.assertEqual(kps[9], self._proj_phys(w("right_leg")))
        self.assertEqual(kps[12], self._proj_phys(w("left_leg")))
        self.assertEqual(kps[19], self._proj_phys(w("left_toe_base")))
        self.assertEqual(kps[22], self._proj_phys(w("right_toe_base")))
        for missing in (17, 18, 20, 21, 23, 24):   # 귀·작은발가락·뒤꿈치
            self.assertIsNone(kps[missing], missing)
        src = data["keypoint_sources"]
        self.assertEqual(src[8]["kind"], "midpoint")
        self.assertEqual(src[20]["kind"], "missing")
        self.assertEqual(src[21]["kind"], "missing")

    def test_missing_joints_tolerated_without_crash(self):
        # 관절이 hips 하나뿐인 트랙 → 모든 키포인트 None, 예외 없음
        minimal = {
            "schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
            "fps": 30.0, "joint_names": ["hips"], "joint_parents": [-1],
            "world_joints": [[[0.0, 0.9, 0.0]]],
        }
        for fmt in ("coco18", "body25"):
            data = ce.export_openpose_data(minimal, camera=CAM0, format=fmt)
            kps = data["frames"][0]["keypoints"]
            self.assertTrue(all(k is None for k in kps))
            self.assertTrue(all(s["kind"] == "missing" for s in data["keypoint_sources"]))
        # 파생(눈 중점=코)은 두 관절이 다 있어야 한다 — 하나만 있으면 None
        one_eye = make_fixture_track(frames=1, joints=["hips", "left_eye", "left_arm",
                                                       "right_arm"], with_links=False)
        data = ce.export_openpose_data(one_eye, camera=CAM0, frames=[0])
        kps = data["frames"][0]["keypoints"]
        self.assertIsNone(kps[0])             # nose: right_eye 없음
        self.assertIsNotNone(kps[1])          # neck: 두 어깨 있음
        self.assertIsNotNone(kps[5])          # left_shoulder
        src = data["keypoint_sources"]
        self.assertEqual(src[0]["kind"], "missing")
        self.assertEqual(src[0]["missing_joints"], ["right_eye"])

    def test_legacy_vs_physical_mirror_in_data(self):
        leg = ce.export_openpose_data(self.track, camera=CAM0, frames=[0, 3],
                                      camera_convention="legacy")
        phy = ce.export_openpose_data(self.track, camera=CAM0, frames=[0, 3],
                                      camera_convention="physical")
        self.assertEqual(leg["camera_convention"], "legacy")
        for fl, fp in zip(leg["frames"], phy["frames"]):
            for kl, kp in zip(fl["keypoints"], fp["keypoints"]):
                if kl is None or kp is None:
                    self.assertIsNone(kl)
                    self.assertIsNone(kp)
                    continue
                self.assertAlmostEqual(kl[0] + kp[0], 1920.0, delta=0.2)
                self.assertEqual(kl[1], kp[1])
        # 왼손은 legacy 에서 왼쪽, physical 에서 오른쪽
        self.assertLess(leg["frames"][0]["keypoints"][7][0], 960.0)
        self.assertGreater(phy["frames"][0]["keypoints"][7][0], 960.0)

    def test_frames_selection_and_argument_errors(self):
        data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0, 3, 7])
        self.assertEqual([f["frame"] for f in data["frames"]], [0, 3, 7])
        self.assertEqual(data["frames"][1]["t"], round(3 / FIXTURE_FPS, 6))
        with self.assertRaises(IndexError):
            ce.export_openpose_data(self.track, camera=CAM0, frames=[FIXTURE_FRAMES])
        with self.assertRaises(ValueError):
            ce.export_openpose_data(self.track, camera=CAM0, format="mpi")
        with self.assertRaises(ValueError):
            ce.export_openpose_data(self.track, camera=CAM0, camera_convention="mirror")
        self.assertEqual(ce.normalize_format("COCO-18"), "coco18")
        self.assertEqual(ce.normalize_format("body_25"), "body25")

    def test_default_camera_is_auto_camera_with_same_convention(self):
        data = ce.export_openpose_data(self.track, frames=[0])
        cam_auto = ps.auto_camera(self.track, None, frames=[0],
                                  camera_convention="physical")
        self.assertEqual(data["camera"]["pos"], list(cam_auto["pos"]))
        cam_legacy = ps.auto_camera(self.track, None, frames=[0],
                                    camera_convention="legacy")
        self.assertAlmostEqual(data["camera"]["pos"][0], -cam_legacy["pos"][0], places=4)
        self.assertGreater(data["frames"][0]["keypoints"][7][0], 960.0)

    def test_stdlib_only_import_under_python_dash_S(self):
        code = (
            "import sys, json\n"
            "import engine, pose_sheet, gnm_bridge, controlnet_export as ce\n"
            "assert 'PIL' not in sys.modules and 'numpy' not in sys.modules\n"
            "track = {'schema': 'gnm-pose-track/1', 'coordinate_frame': 'gnm_world',\n"
            "         'fps': 30.0, 'joint_names': ['hips', 'left_arm', 'right_arm'],\n"
            "         'joint_parents': [-1, 0, 0],\n"
            "         'world_joints': [[[0.0, 0.9, 0.0], [0.2, 1.4, 0.0], [-0.2, 1.4, 0.0]]]}\n"
            "d = ce.export_openpose_data(track, frames=[0])\n"
            "assert d['camera_convention'] == 'physical'\n"
            "assert d['frames'][0]['keypoints'][1] is not None\n"
            "print(json.dumps({'schema': d['schema'], 'n': len(d['keypoint_names'])}))\n"
        )
        res = subprocess.run([sys.executable, "-S", "-c", code], cwd=str(HERE),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)
        self.assertIn('"n": 18', res.stdout)

    def test_pil_missing_gives_clear_error_and_data_still_works(self):
        with unittest.mock.patch.dict(sys.modules, {"PIL": None}):
            for fn in (lambda: ce.render_openpose_png(self.track, 0, "unused.png"),
                       lambda: ce.render_silhouette_png(self.track, 0, "unused.png"),
                       lambda: ce.render_blade_line_png(self.track, 0, "unused.png")):
                with self.assertRaises(ImportError) as ctx:
                    fn()
                self.assertIn("Pillow", str(ctx.exception))
            data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0])
            self.assertEqual(len(data["frames"][0]["keypoints"]), 18)


# ====================================================================== PNG (Pillow)
@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class TestOpenPoseAndSilhouettePng(unittest.TestCase):
    def setUp(self):
        self.track = make_fixture_track()
        self.idx = {n: i for i, n in enumerate(self.track["joint_names"])}
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def path(self, name):
        return os.path.join(self.td.name, name)

    def test_render_openpose_png_black_bg_and_joint_pixels(self):
        from PIL import Image
        out = ce.render_openpose_png(self.track, 0, self.path("op.png"), camera=CAM0)
        data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0])
        with Image.open(out) as im:
            self.assertEqual(im.size, (960, 540))
            self.assertEqual(im.mode, "RGB")
            self.assertEqual(im.getpixel((0, 0)), (0, 0, 0))
            self.assertEqual(im.getpixel((959, 539)), (0, 0, 0))
            self.assertGreater(non_black_count(im), 500)
            # 데이터 좌표(1920×1080) → PNG(960×540): 왼손 관절 점이 검정이 아니다
            lw = data["frames"][0]["keypoints"][7]
            self.assertGreater(lw[0], 960.0)
            px = im.getpixel((min(959, int(lw[0] * 0.5)), min(539, int(lw[1] * 0.5))))
            self.assertNotEqual(px, (0, 0, 0))
            # 반대쪽(legacy 위치)은 왼손이 없어야 한다 — 비대칭 자세라 왼쪽은 검정
            mirrored_x = int((1920.0 - lw[0]) * 0.5)
            self.assertEqual(im.getpixel((mirrored_x, int(lw[1] * 0.5))), (0, 0, 0))

    def test_openpose_png_physical_is_mirror_of_legacy(self):
        from PIL import Image
        leg = ce.render_openpose_png(self.track, 0, self.path("leg.png"), camera=CAM0,
                                     camera_convention="legacy", supersample=1)
        phy = ce.render_openpose_png(self.track, 0, self.path("phy.png"), camera=CAM0,
                                     camera_convention="physical", supersample=1)
        with Image.open(leg) as a, Image.open(phy) as b:
            self.assertGreater(non_black_count(a), 500)
            self.assertLess(mirror_diff_ratio(a, b), 0.01)

    def test_weapon_line_is_not_mixed_into_openpose(self):
        from PIL import Image
        with_links = ce.render_openpose_png(self.track, 0, self.path("a.png"), camera=CAM0)
        no_links_track = {**self.track, "links": {}}
        without = ce.render_openpose_png(no_links_track, 0, self.path("b.png"), camera=CAM0)
        self.assertEqual(Path(with_links).read_bytes(), Path(without).read_bytes())
        # 별도 무기 레이어는 무기가 있을 때만 내용이 있다
        blade = ce.render_blade_line_png(self.track, 0, self.path("blade.png"), camera=CAM0)
        empty = ce.render_blade_line_png(no_links_track, 0, self.path("blade_empty.png"),
                                         camera=CAM0)
        with Image.open(blade) as b, Image.open(empty) as e:
            self.assertGreater(non_black_count(b), 50)
            self.assertEqual(non_black_count(e), 0)
        # weapon_out_path 로 같이 저장해도 OpenPose 본체는 변하지 않는다
        both = ce.render_openpose_png(self.track, 0, self.path("c.png"), camera=CAM0,
                                      weapon_out_path=self.path("weapon_side.png"))
        self.assertEqual(Path(both).read_bytes(), Path(with_links).read_bytes())
        with Image.open(self.path("weapon_side.png")) as w:
            self.assertGreater(non_black_count(w), 50)
        self.assertNotEqual(hashlib.md5(Path(blade).read_bytes()).hexdigest(),
                            hashlib.md5(Path(with_links).read_bytes()).hexdigest())

    def test_body25_and_custom_size(self):
        from PIL import Image
        out = ce.render_openpose_png(self.track, 0, self.path("b25.png"), camera=CAM0,
                                     format="body25", width=640, height=360)
        with Image.open(out) as im:
            self.assertEqual(im.size, (640, 360))
            self.assertGreater(non_black_count(im), 200)
        with self.assertRaises(ValueError):
            ce.render_openpose_png(self.track, 0, self.path("x.png"), format="nope")
        with self.assertRaises(IndexError):
            ce.render_openpose_png(self.track, 99, self.path("x.png"), camera=CAM0)

    def test_silhouette_capsule_fallback_binary_and_mirror(self):
        from PIL import Image
        phy = ce.render_silhouette_png(self.track, 0, self.path("sil_phy.png"), camera=CAM0)
        leg = ce.render_silhouette_png(self.track, 0, self.path("sil_leg.png"), camera=CAM0,
                                       camera_convention="legacy")
        data = ce.export_openpose_data(self.track, camera=CAM0, frames=[0])
        lw = data["frames"][0]["keypoints"][7]
        with Image.open(phy) as a, Image.open(leg) as b:
            self.assertEqual(a.size, (960, 540))
            self.assertEqual(a.mode, "L")
            values = {v for _, v in a.getcolors(maxcolors=1 << 20)}
            self.assertTrue(values <= {0, 255}, values)       # 이진
            self.assertGreater(non_black_count(a), 1000)
            self.assertEqual(a.getpixel((0, 0)), 0)
            # 왼손(물리: 화면 오른쪽, y≈0.35H) 위에 흰 전경
            hx, hy = int(lw[0] * 0.5), int(lw[1] * 0.5)
            self.assertEqual(a.getpixel((hx, hy)), 255)
            # legacy 는 좌우 반전 (래스터 1px 반올림 여유)
            self.assertLess(mirror_diff_ratio(a, b), 0.01)
            self.assertEqual(b.getpixel((int((1920.0 - lw[0]) * 0.5), hy)), 255)

    def test_silhouette_mesh_triangles_and_points(self):
        from PIL import Image
        # 몸통을 덮는 사각형 두 삼각형 (GNM 월드; z=−0.15 는 카메라 쪽 면)
        verts = [[-0.30, 1.00, -0.15], [0.30, 1.00, -0.15],
                 [0.30, 1.60, -0.15], [-0.30, 1.60, -0.15]]
        tris = [[0, 1, 2], [0, 2, 3]]
        out = ce.render_silhouette_png(self.track, 0, self.path("sil_mesh.png"),
                                       camera=CAM0, silhouette=verts, triangles=tris)
        lens = engine.resolve_lens("standard35")
        center = engine.project((0.0, 1.30, -0.15), lens, CAM0_FULL)["screen"]
        with Image.open(out) as im:
            self.assertEqual(im.mode, "L")
            self.assertTrue({v for _, v in im.getcolors(maxcolors=1 << 20)} <= {0, 255})
            # 몸통 중앙은 흰색 — physical 에서 GNM x∈[−0.3,0.3] → x 는 그대로, z 만 부정
            self.assertEqual(im.getpixel((int(center[0] * 0.5), int(center[1] * 0.5))), 255)
            self.assertEqual(im.getpixel((0, 0)), 0)
        # 삼각형 없이 정점 점찍기 + {frame: 정점} dict 형태
        dots = ce.render_silhouette_png(self.track, 0, self.path("sil_dots.png"),
                                        camera=CAM0, silhouette={0: verts})
        with Image.open(dots) as im2:
            self.assertGreater(non_black_count(im2), 10)

    def test_render_functions_do_not_mutate_track(self):
        before = json.dumps(self.track, sort_keys=True)
        ce.render_openpose_png(self.track, 0, self.path("m1.png"), camera=CAM0,
                               weapon_out_path=self.path("m2.png"))
        ce.render_silhouette_png(self.track, 0, self.path("m3.png"), camera=CAM0)
        self.assertEqual(json.dumps(self.track, sort_keys=True), before)


# ====================================================================== Stage 2
class TestStage2MeshZBuffer(unittest.TestCase):
    """멀티캐릭터 공유 Z-버퍼 — 메시 삼각형 래스터화 (NumPy 필요)."""

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_multi_character_zbuffer_occlusion_mesh(self):
        import numpy as np
        ent_a, ent_b = two_quad_entities()
        W, H = 320, 180
        r = ce.rasterize_scene(None, 0, entities=[ent_a, ent_b], camera=CAM0,
                               camera_convention="physical", width=W, height=H)
        self.assertEqual(r["schema"], ce.SCENE_SCHEMA)
        self.assertEqual(r["backend"], "numpy")
        self.assertEqual(r["camera_convention"], "physical")
        self.assertEqual(r["entity_names"], ["A_front", "B_back"])
        self.assertEqual(r["entity_ids"], [1, 2])
        ids = r["entity_id"]
        depth = r["depth_m"]
        normal = r["normal_rgb"]
        self.assertEqual(ids.shape, (H, W))
        self.assertEqual(depth.shape, (H, W))
        self.assertEqual(normal.shape, (H, W, 3))

        # B 단독 래스터로 B 화면 영역/R·겹침 영역을 정의
        rb = ce.rasterize_scene(None, 0, entities=[ent_b], camera=CAM0,
                                camera_convention="physical", width=W, height=H)
        b_region = rb["entity_id"] > 0
        a_region = ids == 1
        overlap = b_region & a_region
        b_only = b_region & (ids == 2)
        a_only = a_region & ~b_region
        self.assertGreater(int(a_only.sum()), 50)
        self.assertGreater(int(b_only.sum()), 50)
        self.assertGreater(int(overlap.sum()), 50)

        # 겹침 영역은 앞(A)의 깊이 4.2m — 뒤(B)의 4.8m 가 아니다
        self.assertTrue(np.allclose(depth[overlap], 4.2, atol=1e-6))
        self.assertTrue(np.allclose(depth[a_only], 4.2, atol=1e-6))
        self.assertTrue(np.allclose(depth[b_only], 4.8, atol=1e-6))
        self.assertTrue((ids[overlap] == 1).all())
        self.assertTrue((ids[b_only] == 2).all())
        # 겹침 영역 법선도 앞 A 의 정면 법선 — 뒤 B 픽션이 아니라
        self.assertTrue((normal[overlap] == np.array([128, 128, 255], dtype=np.uint8)).all())
        self.assertTrue((normal[a_only] == np.array([128, 128, 255], dtype=np.uint8)).all())
        # 배경: id 0 · depth inf · normal 검정
        bg = ids == 0
        self.assertTrue(np.all(np.isinf(depth[bg])))
        self.assertTrue((normal[bg] == 0).all())
        self.assertEqual(r["foreground_pixels"], int((ids > 0).sum()))
        self.assertLess(r["near_m"], r["depth_min_m"])
        self.assertLess(r["depth_max_m"], r["far_m"])

        # 나열 순서를 뒤집어도(B 먼저, A 나중) 깊이·가림은 그대로 — 순서 무관 공유 Z-버퍼
        r2 = ce.rasterize_scene(None, 0, entities=[ent_b, ent_a], camera=CAM0,
                                camera_convention="physical", width=W, height=H)
        ids2 = r2["entity_id"]
        depth2 = r2["depth_m"]
        self.assertTrue((ids2[overlap] == 2).all())     # A 가 이제 2번
        self.assertTrue((ids2[b_only] == 1).all())
        self.assertTrue(np.allclose(depth2[ids2 > 0], depth[ids > 0]))

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_normal_occlusion_uses_front_character_normal(self):
        import numpy as np
        va, ta = make_quad_gnm(0.3, cx=0.0)          # A 앞: 정면 평면 → (128,128,255)
        vb, tb = make_tilted_quad_gnm(cx=0.15, cy=1.3, cz=-0.3, yaw_deg=40.0)   # B 뒤: 기운 평면
        ent_a = {"name": "A_front", "vertices": va, "triangles": ta}
        ent_b = {"name": "B_back", "vertices": vb, "triangles": tb}
        W, H = 320, 180
        r = ce.rasterize_scene(None, 0, entities=[ent_a, ent_b], camera=CAM0,
                               camera_convention="physical", width=W, height=H)
        ids = r["entity_id"]
        normal = r["normal_rgb"]
        rb = ce.rasterize_scene(None, 0, entities=[ent_b], camera=CAM0,
                                camera_convention="physical", width=W, height=H)
        b_region = rb["entity_id"] > 0
        overlap = b_region & (ids == 1)
        b_only = b_region & (ids == 2)
        self.assertGreater(int(overlap.sum()), 50)
        self.assertGreater(int(b_only.sum()), 50)
        # 겹침 영역: 앞 A 의 정면 법선 — 뒤 B 의 기울어진 법선이 아니다
        self.assertTrue((normal[overlap] == np.array([128, 128, 255], dtype=np.uint8)).all())
        # B 단독 영역: B 의 카메라 공간 법선 = GNM (sin40, 0, cos40) → physical (nx, ny, nz)
        n_gnm = (math.sin(math.radians(40.0)), 0.0, math.cos(math.radians(40.0)))
        exp_b = normal_rgb_from_gnm_normal(n_gnm, "physical")
        self.assertGreater(exp_b[0], 180)             # +x 쪽으로 기운 → 붉은 쪽
        self.assertGreater(exp_b[2], 200)             # 카메라 쪽 → 파랑 우세
        got_b = np.unique(normal[b_only].reshape(-1, 3), axis=0)
        self.assertGreaterEqual(got_b.shape[0], 1)
        for row in got_b:
            for a_, b_ in zip(row, exp_b):
                self.assertLessEqual(abs(int(a_) - int(b_)), 2, (row, exp_b))

    def test_mesh_requires_numpy_raises_import_error_without_numpy(self):
        va, ta = make_quad_gnm(0.3)
        with unittest.mock.patch.object(ce, "_try_import_numpy", return_value=None):
            with self.assertRaises(ImportError) as ctx:
                ce.rasterize_scene(None, 0, entities=[{"vertices": va, "triangles": ta}],
                                   camera=CAM0)
            self.assertIn("NumPy", str(ctx.exception))

    def test_scene_argument_errors(self):
        va, ta = make_quad_gnm(0.3)
        self.track = make_fixture_track()
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, camera=CAM0)            # track 도 entities 도 없음
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"name": "naked"}], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"name": "x", "triangles": ta}], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"vertices": va, "offset": [1, 2]}], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"vertices": va, "triangles": ta}],
                               camera=CAM0, camera_convention="mirror")
        with self.assertRaises(IndexError):
            ce.rasterize_scene(None, 0, entities=[{"name": "f", "vertices": va, "track": self.track,
                                                   "frame_index": FIXTURE_FRAMES}], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"vertices": va, "triangles": ta,
                                                   "offset": [float("nan"), 0, 0]}], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"vertices": va, "triangles": ta}],
                               camera=CAM0, normal_background=(0, 0, 300))

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_scene_auto_camera_and_offsets(self):
        import numpy as np
        W, H = 320, 180
        va, ta = make_quad_gnm(0.3, cx=0.0)
        ent = {"name": "Q", "vertices": va, "triangles": ta}
        # camera=None → 장면 전체 자동 프레이밍(테두리 픽셀은 배경)
        r = ce.rasterize_scene(None, 0, entities=[ent], width=W, height=H)
        ids = r["entity_id"]
        self.assertGreater(r["foreground_pixels"], 200)
        self.assertEqual(int(ids[0].sum() + ids[-1].sum() + ids[:, 0].sum() + ids[:, -1].sum()), 0)
        # offset x: physical 에서 GNM +x = 화면 오른쪽
        r_pos = ce.rasterize_scene(None, 0, entities=[{**ent, "offset": [0.4, 0, 0]}],
                                   camera=CAM0, width=W, height=H)
        r_neg = ce.rasterize_scene(None, 0, entities=[{**ent, "offset": [-0.4, 0, 0]}],
                                   camera=CAM0, width=W, height=H)
        xs_pos = float(np.nonzero(r_pos["entity_id"])[1].mean())
        xs_neg = float(np.nonzero(r_neg["entity_id"])[1].mean())
        self.assertGreater(xs_pos, xs_neg + 5)
        # offset z: GNM +z = 카메라 쪽 → 깊이 정확히 0.6m 감소
        r0 = ce.rasterize_scene(None, 0, entities=[ent], camera=CAM0, width=W, height=H)
        r_near = ce.rasterize_scene(None, 0, entities=[{**ent, "offset": [0, 0, 0.6]}],
                                    camera=CAM0, width=W, height=H)
        d0 = float(np.median(r0["depth_m"][r0["entity_id"] > 0]))
        d1 = float(np.median(r_near["depth_m"][r_near["entity_id"] > 0]))
        self.assertAlmostEqual(d0 - d1, 0.6, delta=0.01)
        # 렌즈 인자 전달(lens_spec)과 camera_convention 기본값 physical
        r_wide = ce.rasterize_scene(None, 0, entities=[ent], camera=CAM0, lens_spec="wide24",
                                    width=W, height=H)
        self.assertEqual(r_wide["lens"]["preset"], "wide24")
        self.assertEqual(r_wide["camera_convention"], "physical")

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_stage2_does_not_mutate_inputs(self):
        ent_a, ent_b = two_quad_entities()
        entities = [ent_a, ent_b]
        before = json.dumps(entities, sort_keys=True)
        W, H = 160, 90
        ce.rasterize_scene(None, 0, entities=entities, camera=CAM0, width=W, height=H)
        self.assertEqual(json.dumps(entities, sort_keys=True), before)
        if HAS_PIL:
            with tempfile.TemporaryDirectory() as td:
                ce.render_depth_png(None, 0, os.path.join(td, "m_d.png"), entities=entities,
                                    camera=CAM0, width=W, height=H)
                ce.render_normal_png(None, 0, os.path.join(td, "m_n.png"), entities=entities,
                                     camera=CAM0, width=W, height=H)
                ce.render_id_mask_png(None, 0, os.path.join(td, "m_i.png"), entities=entities,
                                      camera=CAM0, width=W, height=H)
            self.assertEqual(json.dumps(entities, sort_keys=True), before)


@unittest.skipUnless(HAS_PIL and HAS_NUMPY, "Pillow + NumPy required")
class TestStage2DepthNormalPng(unittest.TestCase):
    def setUp(self):
        self.ent_a, self.ent_b = two_quad_entities()
        self.entities = [self.ent_a, self.ent_b]
        self.track = make_fixture_track()
        self.W, self.H = 320, 180
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def path(self, name):
        return os.path.join(self.td.name, name)

    def _regions(self):
        r = ce.rasterize_scene(None, 0, entities=self.entities, camera=CAM0,
                               camera_convention="physical", width=self.W, height=self.H)
        ids = r["entity_id"]
        rb = ce.rasterize_scene(None, 0, entities=[self.ent_b], camera=CAM0,
                                camera_convention="physical", width=self.W, height=self.H)
        b_region = rb["entity_id"] > 0
        return ids, b_region, {"a_only": (ids == 1) & ~b_region, "b_only": ids == 2,
                               "overlap": (ids == 1) & b_region}

    def test_depth_ordering_8bit_16bit_and_errors(self):
        from PIL import Image
        import numpy as np
        ids, b_region, reg = self._regions()
        a_only, b_only, overlap = reg["a_only"], reg["b_only"], reg["overlap"]
        self.assertGreater(int(a_only.sum()), 50)
        self.assertGreater(int(b_only.sum()), 50)
        self.assertGreater(int(overlap.sum()), 50)

        # ---- 8-bit, near_m/far_m 명시: A(4.2m)=204, B(4.8m)=51, 배경=0
        out8 = ce.render_depth_png(None, 0, self.path("d8.png"), entities=self.entities,
                                   camera=CAM0, camera_convention="physical",
                                   width=self.W, height=self.H, near_m=4.0, far_m=5.0)
        with Image.open(out8) as im:
            self.assertEqual(im.size, (self.W, self.H))
            self.assertEqual(im.mode, "L")
            a = np.asarray(im, dtype=np.int32)
        self.assertEqual(int(a[a_only][0]), 204)
        self.assertTrue((a[a_only] == 204).all())
        self.assertTrue((a[b_only] == 51).all())
        self.assertTrue((a[overlap] == 204).all())      # 겹침은 앞 A 의 밝기
        self.assertEqual(int(a[0, 0]), 0)
        self.assertGreater(int(a[a_only][0]), int(a[b_only][0]))
        self.assertGreater(int(a[b_only][0]), 0)

        # near 가 정확히 흰색: 깊이 4.2m 평면이 near_m=4.2 면 255
        out_n = ce.render_depth_png(None, 0, self.path("dn.png"), entities=[self.ent_a],
                                    camera=CAM0, width=self.W, height=self.H,
                                    near_m=4.2, far_m=5.2)
        with Image.open(out_n) as im:
            an = np.asarray(im, dtype=np.int32)
        self.assertTrue((an[a_only] == 255).all())

        # 자동 맞춤(전경 min/max ± 여유): 앞 > 뒤 > 배경 0, 전경은 1..254 안
        out_auto = ce.render_depth_png(None, 0, self.path("da.png"), entities=self.entities,
                                       camera=CAM0, width=self.W, height=self.H)
        with Image.open(out_auto) as im:
            aa = np.asarray(im, dtype=np.int32)
        self.assertGreater(int(aa[a_only][0]), int(aa[b_only][0]))
        self.assertGreater(int(aa[b_only][0]), 0)
        self.assertEqual(int(aa[0, 0]), 0)
        self.assertLessEqual(int(aa.max()), 254)
        self.assertGreaterEqual(int(aa.min()), 0)

        # ---- 16-bit PNG (I;16, IHDR bit depth 16)
        out16 = ce.render_depth_png(None, 0, self.path("d16.png"), entities=self.entities,
                                    camera=CAM0, width=self.W, height=self.H,
                                    near_m=4.0, far_m=5.0, bit_depth=16)
        raw = Path(out16).read_bytes()
        self.assertEqual(raw[24], 16)                   # PNG IHDR bit depth
        self.assertEqual(raw[25], 0)                    # grayscale colour type
        with Image.open(out16) as im:
            self.assertEqual(im.mode, "I;16")
            a16 = np.asarray(im, dtype=np.int32)
        self.assertEqual(int(a16[a_only][0]), 52428)    # round(0.8 * 65535)
        self.assertEqual(int(a16[b_only][0]), 13107)    # round(0.2 * 65535)
        self.assertEqual(int(a16[overlap][0]), 52428)
        self.assertEqual(int(a16[0, 0]), 0)
        self.assertGreater(int(a16[a_only][0]), int(a16[b_only][0]))
        self.assertGreater(int(a16.max()), 255)

        # ---- 인자 오류
        with self.assertRaises(ValueError):
            ce.render_depth_png(None, 0, self.path("x.png"), entities=self.entities,
                                camera=CAM0, bit_depth=12)
        with self.assertRaises(ValueError):
            ce.render_depth_png(None, 0, self.path("x.png"), entities=self.entities,
                                camera=CAM0, near_m=5.0, far_m=4.0)
        with self.assertRaises(ValueError):
            ce.render_depth_png(None, 0, self.path("x.png"), entities=self.entities,
                                camera=CAM0, near_m=4.5, far_m=4.5)

        # ---- 단일 캐릭터 인터페이스: track + silhouette + triangles
        va, ta = make_quad_gnm(0.3, cx=0.0)
        single = ce.render_depth_png(self.track, 0, self.path("single.png"), camera=CAM0,
                                     width=self.W, height=self.H, silhouette=va, triangles=ta)
        with Image.open(single) as im:
            sa = np.asarray(im, dtype=np.int32)
        self.assertEqual(int((sa > 0).sum()), int((ids == 1).sum()))
        self.assertEqual(int(sa[0, 0]), 0)
        # depth physical vs legacy: 같은 깊이의 좌우 반전
        p_out = ce.render_depth_png(None, 0, self.path("d_phy.png"), entities=[self.ent_b],
                                    camera=CAM0, camera_convention="physical",
                                    width=self.W, height=self.H)
        l_out = ce.render_depth_png(None, 0, self.path("d_leg.png"), entities=[self.ent_b],
                                    camera=CAM0, camera_convention="legacy",
                                    width=self.W, height=self.H)
        with Image.open(p_out) as a_, Image.open(l_out) as b_:
            self.assertLess(mirror_diff_ratio(a_, b_), 0.01)

    def test_normal_map_range_front_plane_and_conventions(self):
        from PIL import Image
        import numpy as np
        # 1) 정면 평면: physical → (128, 128, 255), 배경 (0, 0, 0)
        va, ta = make_quad_gnm(0.3, cx=0.0)
        out = ce.render_normal_png(self.track, 0, self.path("n_front.png"), camera=CAM0,
                                   width=self.W, height=self.H, silhouette=va, triangles=ta)
        with Image.open(out) as im:
            self.assertEqual(im.size, (self.W, self.H))
            self.assertEqual(im.mode, "RGB")
            arr = np.asarray(im, dtype=np.int32)
        self.assertTrue((arr >= 0).all() and (arr <= 255).all())
        fg = arr.sum(axis=2) > 0
        self.assertGreater(int(fg.sum()), 500)
        self.assertTrue((arr[fg] == np.array([128, 128, 255])).all())
        self.assertEqual(tuple(int(v) for v in arr[0, 0]), (0, 0, 0))
        self.assertTrue((arr[fg, 2] > arr[fg, 0]).all())
        self.assertTrue((arr[fg, 2] > arr[fg, 1]).all())

        # 2) 기운 평면 (GNM 법선 = (sin40, 0, cos40), 화면 오른쪽 +x) — physical vs legacy
        vt, tt = make_tilted_quad_gnm(cx=0.2, cy=1.3, cz=0.0, yaw_deg=40.0)
        ent = [{"name": "T", "vertices": vt, "triangles": tt}]
        p_out = ce.render_normal_png(None, 0, self.path("n_phy.png"), entities=ent,
                                     camera=CAM0, camera_convention="physical",
                                     width=self.W, height=self.H)
        l_out = ce.render_normal_png(None, 0, self.path("n_leg.png"), entities=ent,
                                     camera=CAM0, camera_convention="legacy",
                                     width=self.W, height=self.H)
        with Image.open(p_out) as im:
            p_arr = np.asarray(im, dtype=np.int32)
        with Image.open(l_out) as im:
            l_arr = np.asarray(im, dtype=np.int32)
        n_gnm = (math.sin(math.radians(40.0)), 0.0, math.cos(math.radians(40.0)))
        exp_p = normal_rgb_from_gnm_normal(n_gnm, "physical")
        exp_l = normal_rgb_from_gnm_normal(n_gnm, "legacy")
        cx, cy, _ = projected_px((0.2, 1.3, 0.0), CAM0, "physical", self.W, self.H)
        px_p = tuple(int(v) for v in p_arr[cy, cx])
        self.assertTrue(all(abs(a_ - b_) <= 2 for a_, b_ in zip(px_p, exp_p)), (px_p, exp_p))
        self.assertGreater(px_p[0], 128)     # physical: 인물 왼쪽(+x) 법선 = 화면 오른쪽 = 붉은 쪽
        self.assertGreater(px_p[2], 200)     # 카메라 쪽 → 파랑 우세
        self.assertEqual(px_p[1], exp_p[1])
        lx, ly, _ = projected_px((0.2, 1.3, 0.0), CAM0, "legacy", self.W, self.H)
        px_l = tuple(int(v) for v in l_arr[ly, lx])
        self.assertTrue(all(abs(a_ - b_) <= 2 for a_, b_ in zip(px_l, exp_l)), (px_l, exp_l))
        self.assertLess(px_l[0], 128)        # legacy: 거울상이라 R 이 128 미만
        self.assertAlmostEqual(px_p[0] + px_l[0], 255, delta=4)
        self.assertEqual(px_p[2], px_l[2])
        # physical 이미지를 좌우 반전하면 legacy 이미지에서 G·B 는 같고 R 은 보수(255−R)
        flipped_l = l_arr[:, ::-1, :]
        fg_both = (p_arr.sum(axis=2) > 0) & (flipped_l.sum(axis=2) > 0)
        self.assertGreater(int(fg_both.sum()), 500)
        self.assertLessEqual(int(np.abs(p_arr[fg_both, 1] - flipped_l[fg_both, 1]).max()), 2)
        self.assertLessEqual(int(np.abs(p_arr[fg_both, 2] - flipped_l[fg_both, 2]).max()), 2)
        self.assertLessEqual(int(np.abs(p_arr[fg_both, 0] + flipped_l[fg_both, 0] - 255).max()), 4)

        # 3) 배경 파라미터: 기본 (0,0,0), 변경 가능
        out_bg = ce.render_normal_png(None, 0, self.path("n_bg.png"), entities=ent,
                                      camera=CAM0, width=self.W, height=self.H,
                                      background=(128, 128, 255))
        with Image.open(out_bg) as im:
            bg_arr = np.asarray(im, dtype=np.int32)
        self.assertEqual(tuple(int(v) for v in bg_arr[0, 0]), (128, 128, 255))
        with self.assertRaises(ValueError):
            ce.render_normal_png(None, 0, self.path("x.png"), entities=ent, camera=CAM0,
                                 background=(300, 0, 0))

    def test_id_mask_multi_occlusion(self):
        from PIL import Image
        import numpy as np
        ids, b_region, reg = self._regions()
        a_only, b_only, overlap = reg["a_only"], reg["b_only"], reg["overlap"]
        out = ce.render_id_mask_png(None, 0, self.path("id.png"), entities=self.entities,
                                    camera=CAM0, width=self.W, height=self.H)
        with Image.open(out) as im:
            self.assertEqual(im.size, (self.W, self.H))
            self.assertEqual(im.mode, "L")
            arr = np.asarray(im, dtype=np.int32)
        self.assertEqual(sorted(set(np.unique(arr).tolist())), [0, 128, 255])
        self.assertTrue((arr[a_only] == 255).all())
        self.assertTrue((arr[overlap] == 255).all())    # 앞 A(255)가 뒤 B(128)를 잘라낸다
        self.assertTrue((arr[b_only] == 128).all())
        self.assertEqual(int(arr[0, 0]), 0)
        # 순서를 뒤집으면 팔레트도 나열 순서: A(2번)=128, B(1번)=255
        out_rev = ce.render_id_mask_png(None, 0, self.path("id_rev.png"),
                                        entities=[self.ent_b, self.ent_a],
                                        camera=CAM0, width=self.W, height=self.H)
        with Image.open(out_rev) as im:
            rev = np.asarray(im, dtype=np.int32)
        self.assertTrue((rev[overlap] == 128).all())
        self.assertTrue((rev[b_only] == 255).all())
        # 사용자 팔레트 / 오류
        out_pal = ce.render_id_mask_png(None, 0, self.path("id_pal.png"), entities=self.entities,
                                        camera=CAM0, width=self.W, height=self.H,
                                        palette=[200, 50])
        with Image.open(out_pal) as im:
            pal = np.asarray(im, dtype=np.int32)
        self.assertTrue((pal[overlap] == 200).all())
        self.assertTrue((pal[b_only] == 50).all())
        with self.assertRaises(ValueError):
            ce.render_id_mask_png(None, 0, self.path("x.png"), entities=self.entities,
                                  camera=CAM0, palette=[255])
        with self.assertRaises(ValueError):
            ce.render_id_mask_png(None, 0, self.path("x.png"), entities=self.entities,
                                  camera=CAM0, palette=[0, 128])

    def test_render_silhouette_png_with_entities_union(self):
        from PIL import Image
        import numpy as np
        out = ce.render_silhouette_png(None, 0, self.path("sil_ent.png"),
                                       entities=self.entities, camera=CAM0,
                                       width=self.W, height=self.H)
        r = ce.rasterize_scene(None, 0, entities=self.entities, camera=CAM0,
                               width=self.W, height=self.H)
        rb = ce.rasterize_scene(None, 0, entities=[self.ent_b], camera=CAM0,
                                width=self.W, height=self.H)
        with Image.open(out) as im:
            self.assertEqual(im.mode, "L")
            arr = np.asarray(im, dtype=np.int32)
        self.assertTrue(set(np.unique(arr).tolist()) <= {0, 255})
        self.assertEqual(int((arr == 255).sum()), r["foreground_pixels"])
        self.assertGreater(int((arr == 255).sum()), rb["foreground_pixels"])
        self.assertEqual(int(arr[0, 0]), 0)


class TestStage2CapsuleFallback(unittest.TestCase):
    """메시 없음 → 관절 캡슐(구 광선교차) 폴백. NumPy·Pillow 없이도 동작(순수 stdlib 경로)."""

    def setUp(self):
        self.track = make_fixture_track()
        self.app = {"pos": (0.0, 1.2, -4.5), "focus_m": None}
        self.W, self.H = 160, 90

    def test_capsule_fallback_without_mesh(self):
        r = ce.rasterize_scene(self.track, 0, camera=self.app, width=self.W, height=self.H)
        self.assertEqual(r["schema"], ce.SCENE_SCHEMA)
        self.assertIn(r["backend"], ("numpy", "stdlib"))
        self.assertEqual(r["entity_names"], ["gnm"])
        self.assertEqual(r["entity_ids"], [1])
        self.assertEqual(r["camera_convention"], "physical")
        self.assertGreater(r["foreground_pixels"], 100)
        self.assertIsNotNone(r["depth_min_m"])
        self.assertLess(r["near_m"], r["depth_min_m"])
        self.assertLess(r["depth_max_m"], r["far_m"])
        ids = r["entity_id"]
        depth = r["depth_m"]
        normal = r["normal_rgb"]
        # 배경: id 0 · depth inf · normal (0,0,0)
        self.assertEqual(int(ids[0][0]), 0)
        self.assertEqual(float(depth[0][0]), float("inf"))
        self.assertEqual([int(v) for v in normal[0][0]], [0, 0, 0])
        # 가슴(spine_3) 화면 위치: 전경, 깊이 ≈ 카메라 거리 4.5m 앞표면, 법선은 파랑 우세
        w0 = self.track["world_joints"][0]
        j = self.track["joint_names"].index("spine_3")
        cx, cy, _ = projected_px(w0[j], self.app, "physical", self.W, self.H)
        self.assertEqual(int(ids[cy][cx]), 1)
        self.assertAlmostEqual(float(depth[cy][cx]), 4.5 - 0.01, delta=0.25)
        rgb = [int(v) for v in normal[cy][cx]]
        self.assertGreater(rgb[2], 200)
        self.assertGreater(rgb[2], rgb[0])
        self.assertGreater(rgb[2], rgb[1])
        # 전경 픽셀: 깊이 유한(>0), normal 은 0..255
        fg = 0
        for y in range(self.H):
            for x in range(self.W):
                if int(ids[y][x]) == 1:
                    fg += 1
                    z = float(depth[y][x])
                    self.assertTrue(math.isfinite(z) and z > 0.02, (y, x, z))
                    for v in normal[y][x]:
                        self.assertTrue(0 <= int(v) <= 255)
        self.assertEqual(fg, r["foreground_pixels"])

    def test_capsule_multi_entity_shared_zbuffer_occlusion(self):
        ent_front = {"name": "F", "track": self.track, "frame_index": 0,
                     "offset": [0.0, 0.0, 0.8]}
        ent_back = {"name": "B", "track": self.track, "frame_index": 0,
                    "offset": [0.20, 0.0, -0.8]}
        r = ce.rasterize_scene(None, 0, entities=[ent_front, ent_back], camera=self.app,
                               camera_convention="physical", width=self.W, height=self.H)
        ids = [[int(v) for v in row] for row in r["entity_id"]]
        depth = r["depth_m"]
        rb = ce.rasterize_scene(None, 0, entities=[ent_back], camera=self.app,
                                camera_convention="physical", width=self.W, height=self.H)
        b_region = [[int(v) > 0 for v in row] for row in rb["entity_id"]]
        self.assertGreater(rb["foreground_pixels"], 50)
        overlap = [(y, x) for y in range(self.H) for x in range(self.W)
                   if b_region[y][x] and ids[y][x] == 1]
        b_only = [(y, x) for y in range(self.H) for x in range(self.W)
                  if b_region[y][x] and ids[y][x] == 2]
        self.assertGreater(len(overlap), 20)
        self.assertGreater(len(b_only), 10)
        for y, x in overlap:
            self.assertEqual(ids[y][x], 1)              # 앞 F 가 겹침부를 차지
        b_depths = sorted(float(depth[y][x]) for y, x in b_only)
        ov_depths = sorted(float(depth[y][x]) for y, x in overlap)
        self.assertLess(ov_depths[len(ov_depths) // 2], b_depths[len(b_depths) // 2] - 0.5)
        # 순서를 뒤집어도 깊이는 같고 id 만 엔티티 번호를 따른다
        r2 = ce.rasterize_scene(None, 0, entities=[ent_back, ent_front], camera=self.app,
                                camera_convention="physical", width=self.W, height=self.H)
        ids2 = [[int(v) for v in row] for row in r2["entity_id"]]
        for y, x in overlap:
            self.assertEqual(ids2[y][x], 2)             # F 가 이제 2번
            self.assertAlmostEqual(float(r2["depth_m"][y][x]), float(depth[y][x]), places=6)
        for y, x in b_only:
            self.assertEqual(ids2[y][x], 1)

    def test_capsule_entity_without_track_errors_and_frame_range(self):
        with self.assertRaises(IndexError):
            ce.rasterize_scene(None, 0, entities=[{"name": "f", "track": self.track,
                                                   "frame_index": 99}], camera=self.app,
                               width=32, height=18)
        with self.assertRaises(IndexError):
            ce.rasterize_scene(self.track, 99, camera=self.app, width=32, height=18)

    @unittest.skipUnless(HAS_PIL, "Pillow not installed")
    def test_stdlib_nested_list_buffers_write_pngs_without_numpy(self):
        from PIL import Image
        import numpy as np
        with unittest.mock.patch.object(ce, "_try_import_numpy", return_value=None):
            r = ce.rasterize_scene(self.track, 0, camera=self.app, width=64, height=36)
            self.assertEqual(r["backend"], "stdlib")
            self.assertIsInstance(r["depth_m"][0][0], float)
            self.assertIsInstance(r["normal_rgb"][0][0], list)
            self.assertIsInstance(r["entity_id"][0], list)
            with tempfile.TemporaryDirectory() as td:
                p8 = ce.render_depth_png(self.track, 0, os.path.join(td, "d8.png"),
                                         camera=self.app, width=64, height=36)
                p16 = ce.render_depth_png(self.track, 0, os.path.join(td, "d16.png"),
                                          camera=self.app, width=64, height=36, bit_depth=16)
                pn = ce.render_normal_png(self.track, 0, os.path.join(td, "n.png"),
                                          camera=self.app, width=64, height=36)
                pi = ce.render_id_mask_png(self.track, 0, os.path.join(td, "i.png"),
                                           camera=self.app, width=64, height=36)
                with Image.open(p8) as im:
                    self.assertEqual(im.mode, "L")
                    a8 = np.asarray(im, dtype=np.int32)
                self.assertGreater(int((a8 > 0).sum()), 10)
                self.assertEqual(Path(p16).read_bytes()[24], 16)
                with Image.open(p16) as im:
                    self.assertEqual(im.mode, "I;16")
                    a16 = np.asarray(im, dtype=np.int32)
                self.assertGreater(int(a16.max()), 255)
                with Image.open(pn) as im:
                    self.assertEqual(im.mode, "RGB")
                    an = np.asarray(im, dtype=np.int32)
                self.assertEqual(tuple(int(v) for v in an[0, 0]), (0, 0, 0))
                with Image.open(pi) as im:
                    ai = np.asarray(im, dtype=np.int32)
                self.assertEqual(sorted(set(np.unique(ai).tolist())), [0, 255])

    def test_stdlib_only_dash_S_capsule_fallback_and_errors(self):
        code = textwrap.dedent('''
            import sys, math
            import engine, pose_sheet, gnm_bridge, controlnet_export as ce
            assert "PIL" not in sys.modules and "numpy" not in sys.modules, "lazy import broken"
            J = ["hips","spine_1","spine_2","spine_3","neck","head","left_arm","right_arm",
                 "left_elbow","right_elbow","left_hand","right_hand","left_leg","right_leg",
                 "left_knee","right_knee","left_foot","right_foot"]
            P = [0.0,0.9,0.0, 0.0,1.0,0.0, 0.0,1.15,0.0, 0.0,1.35,0.0, 0.0,1.45,0.0, 0.0,1.55,0.02,
                 0.18,1.4,0.0, -0.18,1.4,0.0, 0.3,1.2,0.0, -0.3,1.2,0.0, 0.35,1.0,0.0, -0.35,1.0,0.0,
                 0.1,0.9,0.0, -0.1,0.9,0.0, 0.12,0.45,0.0, -0.12,0.45,0.0, 0.13,0.05,0.0, -0.13,0.05,0.0]
            world = [[[P[3*i], P[3*i+1], P[3*i+2]] for i in range(len(J))]]
            track = {"schema": "gnm-pose-track/1", "coordinate_frame": "gnm_world",
                     "fps": 30.0, "joint_names": J, "joint_parents": [-1] + [0]*(len(J)-1),
                     "world_joints": world}
            cam = {"pos": [0.0, 1.2, -4.5], "focus_m": None}
            r = ce.rasterize_scene(track, 0, camera=cam, width=64, height=36)
            assert r["backend"] == "stdlib", r["backend"]
            assert isinstance(r["depth_m"], list) and isinstance(r["depth_m"][0], list)
            assert isinstance(r["entity_id"][0], list) and isinstance(r["normal_rgb"][0][0], list)
            assert r["foreground_pixels"] > 10, r["foreground_pixels"]
            assert r["entity_id"][0][0] == 0 and r["depth_m"][0][0] == math.inf
            assert list(r["normal_rgb"][0][0]) == [0, 0, 0]
            assert r["entity_id"][16][32] == 1 and math.isfinite(r["depth_m"][16][32])
            front = {"name": "F", "track": track, "offset": [0.0, 0.0, 0.8]}
            back = {"name": "B", "track": track, "offset": [0.2, 0.0, -0.8]}
            for ents, front_id in (([front, back], 1), ([back, front], 2)):
                rr = ce.rasterize_scene(None, 0, entities=ents, camera=cam, width=64, height=36)
                assert rr["entity_id"][16][32] == front_id, (ents[0]["name"], rr["entity_id"][16][32])
            try:
                ce.rasterize_scene(None, 0, entities=[{"vertices": [[0,1,0],[0.2,1,0],[0,1.2,0]],
                                                       "triangles": [[0,1,2]]}], camera=cam,
                                   width=32, height=18)
                raise SystemExit("expected ImportError for mesh without NumPy")
            except ImportError as exc:
                assert "NumPy" in str(exc)
            for fn in (lambda: ce.render_depth_png(track, 0, "unused.png"),
                       lambda: ce.render_normal_png(track, 0, "unused.png"),
                       lambda: ce.render_id_mask_png(track, 0, "unused.png"),
                       lambda: ce.render_silhouette_png(None, 0, "unused.png", entities=[front])):
                try:
                    fn()
                    raise SystemExit("expected ImportError for Pillow")
                except ImportError as exc:
                    assert "Pillow" in str(exc)
            print("ok", r["foreground_pixels"])
        ''')
        res = subprocess.run([sys.executable, "-S", "-c", code], cwd=str(HERE),
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)
        self.assertIn("ok ", res.stdout)


# ====================================================================== Stage 3
def two_track_entities():
    """같은 합성 포즈 2명: A 앞(z +0.6m) · B 뒤(z −0.8m, x+0.2·y+0.15 오프셋).
    B 의 몸통/머리 쪽 키포인트들이 A 몸 뒤로 들어간다."""
    track = make_fixture_track()
    ent_a = {"name": "A_front", "track": track, "offset": [0.0, 0.0, 0.6], "frame_index": 0}
    ent_b = {"name": "B_back", "track": track, "offset": [0.2, 0.15, -0.8], "frame_index": 0}
    return ent_a, ent_b


def blade_scene(z_local=-0.3, radius_m=0.06, blade=True):
    """A(앞 평면 몸통 quad: x∈[-0.3,0.3], y∈[1.0,1.6], GNM z=+0.3 → 깊이 4.2m)
    + B(뒤, 화면 밖 트랙). B 의 명시적 수평 블레이드가 y=1.3 에서 A 몸통을 가로지른다.
    z_local<0 = 몸통 뒤(GNM z=-0.3, 깊이 4.8m), z_local>0 = 앞. 로컬 x [-4.8,-3.2]
    + B offset x=+4 → 월드 x∈[-0.8,0.8].
    """
    va, ta = make_quad_gnm(0.3, cx=0.0, cy=1.3, hw=0.30, hh=0.30)
    ent_a = {"name": "A_front", "vertices": va, "triangles": ta}
    track = make_fixture_track(frames=1, with_links=False)
    ent_b = {"name": "B_back", "track": track, "offset": [4.0, 0.0, 0.0], "frame_index": 0}
    if blade:
        ent_b["blade"] = {"start": [-4.8, 1.3, z_local], "end": [-3.2, 1.3, z_local],
                          "radius_m": radius_m}
    return [ent_a, ent_b]


class TestStage3OpenPoseSceneData(unittest.TestCase):
    """멀티캐릭터 OpenPose 공유 Z-버퍼 가림 — 데이터(stdlib 경로 포함)."""

    def setUp(self):
        self.ent_a, self.ent_b = two_track_entities()
        self.ents = [self.ent_a, self.ent_b]
        self.W, self.H = 160, 90

    def test_occluded_back_keypoints_marked_and_masked(self):
        d = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W, height=self.H)
        self.assertEqual(d["schema"], ce.OPENPOSE_SCENE_SCHEMA)
        self.assertEqual(d["schema"], "choreo-controlnet-openpose-scene/1")
        self.assertEqual(d["format"], "coco18")
        self.assertEqual(d["camera_convention"], "physical")
        self.assertEqual(d["coordinate_space"], "image_px")
        self.assertEqual(d["image_px"], [1920, 1080])
        self.assertEqual(d["raster_px"], [self.W, self.H])
        self.assertEqual(d["occlusion_margin_m"], 0.12)
        self.assertTrue(d["mask_occluded"])
        self.assertEqual(d["occlusion_test"], "shared_z_buffer")
        self.assertEqual(d["entity_names"], ["A_front", "B_back"])
        self.assertEqual(d["entity_ids"], [1, 2])
        self.assertEqual(d["entity_frames"], [0, 0])
        self.assertEqual(d["keypoint_names"], COCO18_NAMES)
        self.assertEqual(d["limbs"][0], [1, 2])
        self.assertEqual(len(d["entities"]), 2)
        json.dumps(d)   # 순수 JSON 직렬화 가능

        a, b = d["entities"]
        self.assertEqual(a["id"], 1)
        self.assertEqual(b["id"], 2)
        self.assertEqual(a["occluded_count"], 0)      # 앞사람은 가리지 않는다
        self.assertGreater(b["occluded_count"], 0)    # 뒷사람 일부 키포인트는 가림
        self.assertEqual(len(b["keypoints"]), 18)
        self.assertEqual(len(b["occluded"]), 18)
        for i, occ in enumerate(b["occluded"]):
            if occ:
                self.assertIsNone(b["keypoints"][i], COCO18_NAMES[i])   # 마스킹 → 그리지 않음
                self.assertIsNotNone(b["keypoints_raw"][i])
                self.assertIsNotNone(b["depths_m"][i])
            else:
                self.assertEqual(b["keypoints"][i], b["keypoints_raw"][i])
        occ = d["occlusion"]
        self.assertEqual(occ["test"], "shared_z_buffer")
        self.assertEqual(occ["keypoints_occluded"], b["occluded_count"])
        self.assertEqual(occ["by_entity"][0]["name"], "A_front")
        self.assertEqual(occ["by_entity"][0]["occluded"], 0)
        self.assertEqual(occ["by_entity"][1]["occluded"], b["occluded_count"])
        # eyes/keypoints 총계: COCO18 중 파생 포함 16개(귀 2개 없음) × 2명 = 32
        self.assertEqual(occ["keypoints_total"], 32)

    def test_xray_mode_keeps_coordinates_but_flags_occluded(self):
        masked = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                               height=self.H)
        xray = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                             height=self.H, mask_occluded=False)
        self.assertFalse(xray["mask_occluded"])
        a_m, b_m = masked["entities"]
        a_x, b_x = xray["entities"]
        self.assertEqual(b_x["occluded"], b_m["occluded"])
        self.assertEqual(b_x["keypoints"], b_x["keypoints_raw"])
        self.assertEqual(b_m["keypoints_raw"], b_x["keypoints_raw"])
        self.assertNotEqual(b_m["keypoints"], b_x["keypoints"])
        self.assertEqual(a_x["keypoints"], a_x["keypoints_raw"])

    def test_occlusion_rule_matches_shared_zbuffer_directly(self):
        d = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                          height=self.H)
        r = ce.rasterize_scene(None, 0, entities=self.ents, camera=CAM0,
                               camera_convention="physical", width=self.W, height=self.H)
        margin = d["occlusion_margin_m"]
        for eid, ent in enumerate(d["entities"], start=1):
            for kp, flag, kd in zip(ent["keypoints_raw"], ent["occluded"], ent["depths_m"]):
                if kp is None:
                    self.assertFalse(flag)
                    continue
                ix = min(self.W - 1, int(kp[0] * self.W / 1920.0))
                iy = min(self.H - 1, int(kp[1] * self.H / 1080.0))
                depth_buf = r["depth_m"]
                ids_buf = r["entity_id"]
                if isinstance(depth_buf, list):       # stdlib 백엔드(중첩 list)
                    z_buf = float(depth_buf[iy][ix])
                    id_buf = int(ids_buf[iy][ix])
                else:
                    z_buf = float(depth_buf[iy, ix])
                    id_buf = int(ids_buf[iy, ix])
                expect = (id_buf != 0 and id_buf != eid and math.isfinite(z_buf)
                          and z_buf < kd - margin)
                self.assertEqual(bool(flag), expect, (ent["name"], kp, z_buf, id_buf, kd))
        # margin 을 크게 하면 아무도 가리지 않는다 / 0 이면 여전히 가리다
        wide = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                             height=self.H, occlusion_margin_m=50.0)
        self.assertEqual(wide["occlusion"]["keypoints_occluded"], 0)
        tight = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                              height=self.H, occlusion_margin_m=0.0)
        self.assertGreaterEqual(tight["occlusion"]["keypoints_occluded"], 1)

    def test_scene_openpose_errors(self):
        with self.assertRaises(ValueError):
            ce.export_openpose_scene_data([], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.export_openpose_scene_data(None, camera=CAM0)
        va, ta = make_quad_gnm(0.3)
        with self.assertRaises(ValueError):          # track 없는 메시 엔티티 → OpenPose 불가
            ce.export_openpose_scene_data([{"name": "mesh_only", "vertices": va,
                                            "triangles": ta}], camera=CAM0)
        with self.assertRaises(ValueError):
            ce.export_openpose_scene_data(self.ents, camera=CAM0, format="mpi")
        with self.assertRaises(ValueError):
            ce.export_openpose_scene_data(self.ents, camera=CAM0, camera_convention="mirror")
        with self.assertRaises(ValueError):
            ce.export_openpose_scene_data(self.ents, camera=CAM0, occlusion_margin_m=-0.1)
        with self.assertRaises(ValueError):
            ce.export_openpose_scene_data(self.ents, camera=CAM0, width=0)
        with self.assertRaises(IndexError):
            ce.export_openpose_scene_data([{**self.ent_b, "frame_index": FIXTURE_FRAMES}],
                                          camera=CAM0)

    def test_scene_data_stdlib_dash_S(self):
        code = textwrap.dedent('''
            import sys, json
            import controlnet_export as ce, test_controlnet_export as T
            assert "PIL" not in sys.modules and "numpy" not in sys.modules, "lazy import broken"
            track = T.make_fixture_track()
            cam = T.CAM0
            ents = [
              {"name": "A_front", "track": track, "offset": [0.0, 0.0, 0.6], "frame_index": 0,
               "blade": {"start": [-0.8, 1.4, 0.0], "end": [0.8, 1.4, 0.0], "radius_m": 0.05}},
              {"name": "B_back", "track": track, "offset": [0.2, 0.15, -0.8], "frame_index": 0},
            ]
            d = ce.export_openpose_scene_data(ents, camera=cam, width=64, height=36)
            assert d["schema"] == "choreo-controlnet-openpose-scene/1"
            assert d["entities"][0]["occluded_count"] == 0
            assert d["entities"][1]["occluded_count"] > 0
            occ = d["entities"][1]["occluded"]
            i = occ.index(True)
            assert d["entities"][1]["keypoints"][i] is None
            assert d["entities"][1]["keypoints_raw"][i] is not None
            d2 = ce.export_openpose_scene_data(ents, camera=cam, width=64, height=36,
                                               mask_occluded=False)
            assert d2["entities"][1]["keypoints"][i] == d2["entities"][1]["keypoints_raw"][i]
            r = ce.rasterize_scene(None, 0, entities=ents, camera=cam, width=64, height=36)
            assert r["backend"] == "stdlib"
            assert isinstance(r["blade_mask"][0], list) and isinstance(r["blade_mask"][0][0], bool)
            assert r["blade_pixels"] > 0 and r["entity_has_blade"] == [True, True]
            for fn in (lambda: ce.render_openpose_scene_png(ents, "unused.png"),
                       lambda: ce.render_blade_layer_occluded_png(None, 0, "unused.png", entities=ents)):
                try:
                    fn()
                    raise SystemExit("expected ImportError")
                except ImportError as exc:
                    assert "Pillow" in str(exc)
            print("ok", d["entities"][1]["occluded_count"], r["blade_pixels"])
        ''')
        res = subprocess.run([sys.executable, "-S", "-c", code], cwd=str(HERE),
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, msg=res.stdout + "\n" + res.stderr)
        self.assertIn("ok ", res.stdout)


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class TestStage3OpenPoseScenePng(unittest.TestCase):
    def setUp(self):
        self.ent_a, self.ent_b = two_track_entities()
        self.ents = [self.ent_a, self.ent_b]
        self.W, self.H = 480, 270
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def path(self, name):
        return os.path.join(self.td.name, name)

    def test_occluded_keypoint_not_drawn_over_front_character(self):
        from PIL import Image
        data = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                             height=self.H)
        back = data["entities"][1]
        idx = back["occluded"].index(True)
        kp = back["keypoints_raw"][idx]
        kp_col = tuple(data["keypoint_colors"][idx])
        masked = ce.render_openpose_scene_png(self.ents, self.path("masked.png"), camera=CAM0,
                                              width=self.W, height=self.H)
        xray = ce.render_openpose_scene_png(self.ents, self.path("xray.png"), camera=CAM0,
                                            width=self.W, height=self.H, mask_occluded=False)
        px = (min(self.W - 1, int(kp[0] * self.W / 1920.0)),
              min(self.H - 1, int(kp[1] * self.H / 1080.0)))
        with Image.open(masked) as a, Image.open(xray) as b:
            self.assertEqual(a.size, (self.W, self.H))
            self.assertEqual(a.mode, "RGB")
            self.assertEqual(a.getpixel((0, 0)), (0, 0, 0))
            m_px = a.getpixel(px)
            x_px = b.getpixel(px)
            self.assertLessEqual(max(abs(x_px[c] - kp_col[c]) for c in range(3)), 8,
                                 (x_px, kp_col))        # 엑스레이: 가려진 관절이 그려진다
            self.assertGreater(max(abs(m_px[c] - kp_col[c]) for c in range(3)), 40,
                               (m_px, kp_col))          # 마스킹: 그 관절은 그려지지 않는다
            self.assertLess(non_black_count(a), non_black_count(b))
            # 가려진 키포인트 화소는 실제로 앞 엔티티 몸통 영역이다
            r = ce.rasterize_scene(None, 0, entities=self.ents, camera=CAM0,
                                   width=self.W, height=self.H)
            self.assertEqual(int(r["entity_id"][px[1], px[0]]), 1)

    def test_single_entity_scene_has_no_occlusion(self):
        from PIL import Image
        data = ce.export_openpose_scene_data([self.ent_b], camera=CAM0, width=self.W,
                                             height=self.H)
        self.assertEqual(data["occlusion"]["keypoints_occluded"], 0)
        self.assertTrue(all(not f for f in data["entities"][0]["occluded"]))
        out = ce.render_openpose_scene_png([self.ent_b], self.path("single.png"),
                                           camera=CAM0, width=self.W, height=self.H)
        with Image.open(out) as im:
            self.assertGreater(non_black_count(im), 500)

    def test_scene_render_stdlib_backend_without_numpy(self):
        from PIL import Image
        with unittest.mock.patch.object(ce, "_try_import_numpy", return_value=None):
            out = ce.render_openpose_scene_png(self.ents, self.path("m_stdlib.png"),
                                               camera=CAM0, width=self.W, height=self.H)
            d = ce.export_openpose_scene_data(self.ents, camera=CAM0, width=self.W,
                                             height=self.H)
            self.assertGreater(d["entities"][1]["occluded_count"], 0)
        with Image.open(out) as im:
            self.assertEqual(im.size, (self.W, self.H))
            self.assertGreater(non_black_count(im), 500)

    def test_openpose_scene_png_blade_out_path_and_errors(self):
        from PIL import Image
        b_with_blade = dict(self.ent_b, blade={"start": [-0.8, 1.3, 0.0], "end": [0.8, 1.3, 0.0],
                                               "radius_m": 0.08})
        with_blade = [dict(self.ent_a), b_with_blade]
        op = self.path("op_blade.png")
        bp = self.path("blade_side.png")
        out = ce.render_openpose_scene_png(with_blade, op, camera=CAM0, width=self.W,
                                           height=self.H, blade_out_path=bp)
        self.assertEqual(out, op)
        self.assertTrue(os.path.isfile(bp))
        with Image.open(op) as im:
            self.assertEqual(im.size, (self.W, self.H))
            self.assertGreater(non_black_count(im), 200)
        with Image.open(bp) as im:
            self.assertGreater(non_black_count(im), 50)
        self.assertEqual(Path(bp).read_bytes(),
                         Path(ce.render_blade_layer_occluded_png(
                             None, 0, self.path("blade_direct.png"), entities=with_blade,
                             camera=CAM0, width=self.W, height=self.H)).read_bytes())
        with self.assertRaises(ValueError):
            ce.render_openpose_scene_png(self.ents, self.path("x.png"), camera=CAM0,
                                         format="nope")
        with self.assertRaises(ValueError):
            ce.render_openpose_scene_png(self.ents, self.path("x.png"), camera=CAM0,
                                         camera_convention="mirror")
        with self.assertRaises(ValueError):
            ce.render_openpose_scene_png(self.ents, self.path("x.png"), camera=CAM0,
                                         occlusion_margin_m=-1)

    def test_scene_render_does_not_mutate_entities(self):
        before = json.dumps(self.ents, sort_keys=True)
        ce.render_openpose_scene_png(self.ents, self.path("mut.png"), camera=CAM0,
                                     width=160, height=90)
        self.assertEqual(json.dumps(self.ents, sort_keys=True), before)


class TestStage3BladeZBuffer(unittest.TestCase):
    """무기/칼날을 공유 Z-버퍼에 래스터화 — 앞 몸통이 자르는 픽셀 검증."""

    def setUp(self):
        self.W, self.H = 320, 180

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_blade_behind_torso_cut_by_front_zbuffer(self):
        import numpy as np
        ents = blade_scene(z_local=-0.3, radius_m=0.06)
        r = ce.rasterize_scene(None, 0, entities=ents, camera=CAM0,
                               camera_convention="physical", width=self.W, height=self.H)
        self.assertEqual(r["entity_has_blade"], [False, True])
        self.assertEqual(r["blade_entity_ids"], [2] if r["blade_pixels"] else [])
        self.assertGreater(r["blade_pixels"], 100)
        bm = r["blade_mask"]
        self.assertEqual(bm.shape, (self.H, self.W))
        self.assertEqual(bm.dtype, np.bool_)
        ids = r["entity_id"]
        depth = r["depth_m"]
        # 블레이드 캡슐 단독 래스터(B 만, 트랙 몸통은 화면 밖이라 무관) → 전체 블레이드 형상
        rb = ce.rasterize_scene(None, 0, entities=[ents[1]], camera=CAM0,
                                camera_convention="physical", width=self.W, height=self.H)
        blade_all = rb["blade_mask"]
        self.assertGreater(int(blade_all.sum()), r["blade_pixels"] + 100)
        occluded_blade = blade_all & ~bm
        self.assertGreater(int(occluded_blade.sum()), 100)
        # 가려진 블레이드 픽셀 = 앞 몸통(A, id=1)이 차지, 깊이는 A 표면(4.2m), 블레이드(≈4.8m)보다 가깝다
        self.assertTrue((ids[occluded_blade] == 1).all())
        self.assertTrue(np.allclose(depth[occluded_blade], 4.2, atol=1e-6))
        self.assertLess(float(depth[occluded_blade].max()), 4.8 - 0.05)
        # 가시 블레이드 픽셀 = 뒤 엔티티(B, id=2) 소유이고 깊이는 블레이드(4.8 − 반지름 부근)
        vis = bm
        self.assertTrue((ids[vis] == 2).all())
        self.assertTrue(((depth[vis] > 4.6) & (depth[vis] < 4.8)).all(),
                        (float(depth[vis].min()), float(depth[vis].max())))
        self.assertGreater(float(depth[vis].min()), float(depth[occluded_blade].max()))
        # 앞 몸통 영역 안에서는 가시 블레이드 픽셀이 하나도 없다(몸통이 깊이에서 이김)
        a_region = ce.rasterize_scene(None, 0, entities=[ents[0]], camera=CAM0,
                                      width=self.W, height=self.H)["entity_id"] > 0
        self.assertEqual(int((bm & a_region).sum()), 0)
        self.assertEqual(int((occluded_blade & a_region).sum()), int(occluded_blade.sum()))
        # 몸통이 없는 좌우 바깥(x≈±0.6m)에는 블레이드가 보인다 — 중간만 고운 빈자리
        # (physical: GNM (x, y, z) → choreo (x, y, −z); 블레이드는 GNM z=−0.3 → choreo z=+0.3)
        lens = engine.resolve_lens("standard35")
        for world_x in (-0.6, 0.6):
            p = engine.project((world_x, 1.3, 0.3), lens, CAM0_FULL)["screen"]
            px = (int(p[0] * self.W / 1920.0), int(p[1] * self.H / 1080.0))
            self.assertTrue(bool(bm[px[1], px[0]]), px)
        # 중앙(몸통 GNM z=+0.3 → choreo z=−0.3, x=0,y=1.3)은 몸통이다 → 가시 블레이드 없음
        mid = engine.project((0.0, 1.3, -0.3), lens, CAM0_FULL)["screen"]
        self.assertFalse(bool(bm[int(mid[1] * self.H / 1080.0), int(mid[0] * self.W / 1920.0)]))

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_blade_in_front_occludes_front_torso(self):
        import numpy as np
        ents = blade_scene(z_local=0.6, radius_m=0.06)    # 블레이드 z=+0.6 → 깊이 3.9m (몸통 4.2m보다 앞)
        r = ce.rasterize_scene(None, 0, entities=ents, camera=CAM0,
                               camera_convention="physical", width=self.W, height=self.H)
        bm = r["blade_mask"]
        self.assertGreater(int(bm.sum()), 200)
        ids = r["entity_id"]
        depth = r["depth_m"]
        self.assertTrue((ids[bm] == 2).all())            # 앞 블레이드는 소유 엔티티(B) id 로 몸통을 덮는다
        self.assertTrue((depth[bm] < 4.2).all())
        # 같은 화소가 블레이드 없으면 A 몸통(id=1) 또는 배경(0)이다 — 몸통 영역 안에는 A 가 있어야
        r0 = ce.rasterize_scene(None, 0, entities=blade_scene(blade=False), camera=CAM0,
                                width=self.W, height=self.H)
        a_region0 = r0["entity_id"] > 0
        self.assertGreater(int((bm & a_region0).sum()), 100)       # 블레이드가 몸통을 실제로 덮는다
        self.assertTrue((r0["entity_id"][bm & a_region0] == 1).all())
        self.assertTrue((r0["entity_id"][bm & ~a_region0] == 0).all())
        # 몸통 밖 바깥 부분만 블레이드가 보이는 뒤(z=-0.3) 경우보다 가시 픽셀이 훨씬 많다
        r_back = ce.rasterize_scene(None, 0, entities=blade_scene(z_local=-0.3),
                                    camera=CAM0, width=self.W, height=self.H)
        self.assertGreater(int(bm.sum()), r_back["blade_pixels"] + 100)

    def test_blade_from_track_links_and_explicit_validation(self):
        track = make_fixture_track(with_links=True)
        r = ce.rasterize_scene(None, 0, entities=[{"name": "gnm", "track": track,
                                                   "frame_index": 0}], camera=CAM0,
                               width=160, height=90)
        # entities 장면에서는 트랙 links.blade_tip 으로 블레이드 자동 생성 (손 위로 0.9m)
        self.assertEqual(r["entity_has_blade"], [True])
        self.assertGreater(r["blade_pixels"], 0)
        self.assertEqual(r["blade_entity_ids"], [1])
        # 단일 track= 레거시 인터페이스는 기존 출력 보존 — 블레이드를 자동으로 넣지 않는다
        single = ce.rasterize_scene(track, 0, camera=CAM0, width=160, height=90)
        self.assertEqual(single["entity_has_blade"], [False])
        self.assertEqual(single["blade_pixels"], 0)
        # 명시 blade 가 링크보다 우선한다
        explicit = ce.rasterize_scene(None, 0, entities=[{
            "name": "gnm", "track": track, "frame_index": 0,
            "blade": {"start": [-0.5, 1.2, 0.0], "end": [0.5, 1.2, 0.0], "radius_m": 0.08}}],
            camera=CAM0, width=160, height=90)
        self.assertGreater(explicit["blade_pixels"], r["blade_pixels"])
        # blade_radius_m 로 링크 자동 블레이드 굵기를 바꿀 수 있다
        thick = ce.rasterize_scene(None, 0, entities=[{"name": "gnm", "track": track,
                                                      "frame_index": 0,
                                                      "blade_radius_m": 0.04}],
                                   camera=CAM0, width=160, height=90)
        self.assertGreater(thick["blade_pixels"], r["blade_pixels"])
        # 잘못된 blade → ValueError
        for bad in ({"start": [0, 1], "end": [1, 1, 1]},
                    {"start": [0, 1, 0], "end": [1, 1, 0], "radius_m": 0},
                    {"start": [0, 1, 0], "end": [1, 1, 0], "radius_m": -0.02},
                    {"start": [0, "x", 0], "end": [1, 1, 0]},
                    "blade"):
            with self.assertRaises(ValueError):
                ce.rasterize_scene(None, 0, entities=[{"name": "g", "track": track,
                                                       "blade": bad}], camera=CAM0,
                                   width=64, height=36)
        with self.assertRaises(ValueError):
            ce.rasterize_scene(None, 0, entities=[{"name": "g", "track": track,
                                                   "blade_radius_m": -1}], camera=CAM0)

    @unittest.skipUnless(HAS_NUMPY, "NumPy not installed")
    def test_blade_z_buffer_does_not_mutate_inputs(self):
        ents = blade_scene(z_local=-0.3)
        before = json.dumps(ents, sort_keys=True)
        ce.rasterize_scene(None, 0, entities=ents, camera=CAM0, width=160, height=90)
        self.assertEqual(json.dumps(ents, sort_keys=True), before)

    def test_blade_stdlib_nested_list_path(self):
        track = make_fixture_track(frames=1, with_links=False)
        ents = [{"name": "A_front", "track": track, "offset": [0.0, 0.0, 0.6],
                 "frame_index": 0},
                {"name": "B_back", "track": track, "offset": [0.2, 0.15, -0.8],
                 "frame_index": 0, "blade": {"start": [-0.8, 1.4, 0.0],
                                              "end": [0.8, 1.4, 0.0], "radius_m": 0.05}}]
        with unittest.mock.patch.object(ce, "_try_import_numpy", return_value=None):
            r = ce.rasterize_scene(None, 0, entities=ents, camera=CAM0,
                                   camera_convention="physical", width=96, height=54)
        self.assertEqual(r["backend"], "stdlib")
        self.assertIsInstance(r["blade_mask"][0][0], bool)
        self.assertGreater(r["blade_pixels"], 10)
        self.assertEqual(r["blade_entity_ids"], [2])
        self.assertEqual(r["entity_has_blade"], [False, True])
        # 뒤 블레이드는 앞 몸통(id=1) 영역에서 잘린다
        ids = r["entity_id"]
        for y in range(54):
            for x in range(96):
                if r["blade_mask"][y][x]:
                    self.assertEqual(ids[y][x], 2)


@unittest.skipUnless(HAS_PIL, "Pillow not installed")
class TestStage3BladePng(unittest.TestCase):
    def setUp(self):
        self.W, self.H = 320, 180
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def path(self, name):
        return os.path.join(self.td.name, name)

    def test_blade_layer_occluded_png_gap_in_middle(self):
        from PIL import Image
        ents = blade_scene(z_local=-0.3, radius_m=0.06)
        out = ce.render_blade_layer_occluded_png(None, 0, self.path("blade_occ.png"),
                                                 entities=ents, camera=CAM0,
                                                 width=self.W, height=self.H)
        r = ce.rasterize_scene(None, 0, entities=ents, camera=CAM0,
                               width=self.W, height=self.H)
        with Image.open(out) as im:
            self.assertEqual(im.size, (self.W, self.H))
            self.assertEqual(im.mode, "RGB")
            arr = im.convert("L")
            hist = arr.histogram()
            # 흰 픽셀 수 == 가시 블레이드 픽셀 수 (래스터와 같은 해상도 → 정확히 일치)
            self.assertEqual(hist[0], self.W * self.H - r["blade_pixels"])
            self.assertEqual(hist[255], r["blade_pixels"])
        arr2 = Image.open(out).convert("L")
        lens = engine.resolve_lens("standard35")
        def px_of(wx, wy, wz):
            p = engine.project((wx, wy, wz), lens, CAM0_FULL)["screen"]
            return int(p[0] * self.W / 1920.0), int(p[1] * self.H / 1080.0)
        # 몸통 뒤 중앙(깊이 4.8m, x=0) — 몸통이 자른 빈자리 → 검정
        mid = px_of(0.0, 1.3, 0.3)
        self.assertEqual(arr2.getpixel(mid), 0)
        # 몸통 바깥 좌우(x=±0.6) — 블레이드가 보인다 → 흰색
        for wx in (-0.6, 0.6):
            p = px_of(wx, 1.3, 0.3)
            self.assertEqual(arr2.getpixel(p), 255, (wx, p))
        # 색 지정 + 블레이드 없는 장면 → 전부 검정
        empty = ce.render_blade_layer_occluded_png(None, 0, self.path("blade_empty.png"),
                                                   entities=blade_scene(blade=False),
                                                   camera=CAM0, width=self.W, height=self.H)
        with Image.open(empty) as im:
            self.assertEqual(non_black_count(im), 0)
        colored = ce.render_blade_layer_occluded_png(None, 0, self.path("blade_col.png"),
                                                     entities=ents, camera=CAM0,
                                                     width=self.W, height=self.H,
                                                     color=(255, 80, 0))
        with Image.open(colored) as im:
            p = px_of(0.6, 1.3, 0.3)
            self.assertEqual(im.getpixel(p), (255, 80, 0))
        with self.assertRaises(ValueError):
            ce.render_blade_layer_occluded_png(None, 0, self.path("x.png"), entities=ents,
                                               camera=CAM0, color=(300, 0, 0))

    def test_blade_layer_single_track_auto_link(self):
        from PIL import Image
        track = make_fixture_track(with_links=True)
        out = ce.render_blade_layer_occluded_png(track, 0, self.path("blade_trk.png"),
                                                 camera=CAM0, width=self.W, height=self.H)
        with Image.open(out) as im:
            self.assertGreater(non_black_count(im), 50)
        no_links = ce.render_blade_layer_occluded_png({**track, "links": {}}, 0,
                                                      self.path("blade_nolink.png"),
                                                      camera=CAM0, width=self.W, height=self.H)
        with Image.open(no_links) as im:
            self.assertEqual(non_black_count(im), 0)

    def test_depth_normal_id_mask_include_blade(self):
        from PIL import Image
        import numpy as np
        ents = blade_scene(z_local=-0.3, radius_m=0.06)
        d_out = ce.render_depth_png(None, 0, self.path("d_blade.png"), entities=ents,
                                    camera=CAM0, camera_convention="physical",
                                    width=self.W, height=self.H, near_m=4.0, far_m=5.0)
        d_no = ce.render_depth_png(None, 0, self.path("d_noblade.png"),
                                   entities=blade_scene(blade=False), camera=CAM0,
                                   camera_convention="physical", width=self.W,
                                   height=self.H, near_m=4.0, far_m=5.0)
        with Image.open(d_out) as a, Image.open(d_no) as b:
            da = np.asarray(a.convert("L"), dtype=np.int32)
            db = np.asarray(b.convert("L"), dtype=np.int32)
        r = ce.rasterize_scene(None, 0, entities=ents, camera=CAM0,
                               width=self.W, height=self.H)
        bm = r["blade_mask"]
        # 가시 블레이드 픽셀은 블레이드 없을 때 배경(0)이던 곳, 블레이드 깊이(4.74m→어둡다)
        self.assertTrue((db[bm] == 0).all())
        self.assertTrue(((da[bm] > 0) & (da[bm] < 204)).all(),
                        (int(da[bm].min()), int(da[bm].max())))
        # 몸통 영역(가려진 블레이드 부분)은 블레이드 없을 때와 똑같다 — 깊이 버퍼를 건드리지 않음
        a_region = ce.rasterize_scene(None, 0, entities=[ents[0]], camera=CAM0,
                                      width=self.W, height=self.H)["entity_id"] > 0
        self.assertTrue((da[a_region] == db[a_region]).all())
        # NULL 마스크: 가시 블레이드 픽셀은 B(2번) 색(128), 몸통은 A(1번) 색(255)
        id_out = ce.render_id_mask_png(None, 0, self.path("id_blade.png"), entities=ents,
                                       camera=CAM0, width=self.W, height=self.H)
        with Image.open(id_out) as im:
            ai = np.asarray(im.convert("L"), dtype=np.int32)
        self.assertTrue((ai[bm] == 128).all())
        self.assertTrue((ai[a_region & ~bm] == 255).all())
        # NORMAL: 블레이드 픽셀은 법선 색(비검정) — 블레이드 없는 그림에서 검정이던 곳
        n_out = ce.render_normal_png(None, 0, self.path("n_blade.png"), entities=ents,
                                     camera=CAM0, width=self.W, height=self.H)
        with Image.open(n_out) as im:
            an = np.asarray(im.convert("RGB"), dtype=np.int32)
        self.assertGreater(int((an[bm].sum(axis=1) > 0).sum()), 50)
        self.assertTrue((an[bm, 2] > 0).all())      # 카메라 쪽 면 → B 채널 > 0


if __name__ == "__main__":
    unittest.main(verbosity=2)

