#!/usr/bin/env python3
"""Tests for surface_decals.py + debris_sim.py (dream-engine MIT port) and their
minimal, non-breaking carry-over in world_loop.py.

Run:
    python3 test_surface_decals.py
    python3 -S test_surface_decals.py     # pure stdlib path (no site-packages)

Covers: orthonormal basis, depth clamp 0.25–1.2m, ring-buffer cap=1024,
exclude_characters mask, unbound-surface rejection, camera-pan world-lock
stability (decal moves WITH the 3D wall/floor, not glued to the screen),
ballistic landing -> on_land surface-bound decal emission, determinism across
repeated runs, and world_loop shot-to-shot decal carry-over.
"""
import json
import math
import random
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import engine  # noqa: E402
import surface_decals as sd  # noqa: E402
import debris_sim as db  # noqa: E402
import world_loop as wl  # noqa: E402


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _alley_surfaces(wall_z=2.0, width=3.0):
    return db.alley_surfaces(width_m=width, wall_z=wall_z, wall_height=3.0)


def _floor_decal(system, pos=(0.0, 0.0, 1.0), size=0.25, **kw):
    opts = {
        "position": pos, "size": size, "normal": (0.0, 1.0, 0.0),
        "host_id": "alley_floor", "surface_type": "floor",
    }
    opts.update(kw)
    return system.add(opts)


def _wall_decal(system, pos=(0.2, 1.3, 2.0), size=0.3, **kw):
    opts = {
        "position": pos, "size": size, "normal": (0.0, 0.0, -1.0),
        "host_id": "alley_shutter", "surface_type": "shutter",
    }
    opts.update(kw)
    return system.add(opts)


def _v_sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _v_dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _v_len(a):
    return math.sqrt(_v_dot(a, a))


def _v_cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


# ---------------------------------------------------------------------------
# 1. orthonormal basis
# ---------------------------------------------------------------------------


class TestOrthonormalBasis(unittest.TestCase):
    def test_floor_default_basis(self):
        t, n, b = sd.orthonormal_basis((0.0, 1.0, 0.0))
        self.assertEqual(t, (1.0, 0.0, 0.0))
        self.assertEqual(n, (0.0, 1.0, 0.0))
        self.assertEqual(b, (0.0, 0.0, 1.0))  # tangent × normal → +z

    def test_wall_basis_with_direction(self):
        # shutter wall faces −z; direction = impact direction (+x on the wall)
        t, n, b = sd.orthonormal_basis((0.0, 0.0, -1.0), direction=(2.0, 0.0, 0.0))
        self.assertEqual(t, (1.0, 0.0, 0.0))
        self.assertEqual(n, (0.0, 0.0, -1.0))
        self.assertAlmostEqual(b[0], 0.0, places=12)
        self.assertAlmostEqual(b[1], 1.0, places=12)
        self.assertAlmostEqual(b[2], 0.0, places=12)

    def test_normal_normalized_and_orthogonal(self):
        for normal, direction in [
            ((0.0, 2.0, 0.0), None),
            ((1.0, 1.0, 0.0), None),
            ((0.3, 0.8, -0.5), (1.0, 0.2, 0.4)),
            ((0.0, 0.6, 0.8), None),
            ((5.0, 0.0, 0.0), None),
        ]:
            t, n, b = sd.orthonormal_basis(normal, direction)
            for v in (t, n, b):
                self.assertAlmostEqual(_v_len(v), 1.0, places=10)
            self.assertAlmostEqual(_v_dot(t, n), 0.0, places=10)
            self.assertAlmostEqual(_v_dot(t, b), 0.0, places=10)
            self.assertAlmostEqual(_v_dot(n, b), 0.0, places=10)
            # right-handed: t × n == b
            cross = _v_cross(t, n)
            for i in range(3):
                self.assertAlmostEqual(cross[i], b[i], places=10)

    def test_rotation_rotates_tangent_and_bitangent(self):
        t0, n0, b0 = sd.orthonormal_basis((0.0, 1.0, 0.0), rotation=0.0)
        t1, n1, b1 = sd.orthonormal_basis((0.0, 1.0, 0.0), rotation=math.pi / 2)
        # r=+90°: tangent → old bitangent, bitangent → −old tangent
        for i in range(3):
            self.assertAlmostEqual(t1[i], b0[i], places=10)
            self.assertAlmostEqual(b1[i], -t0[i], places=10)
            self.assertAlmostEqual(n1[i], n0[i], places=10)

    def test_direction_parallel_to_normal_is_ignored(self):
        t, n, b = sd.orthonormal_basis((0.0, 1.0, 0.0), direction=(0.0, 5.0, 0.0),
                                       rotation=0.0)
        self.assertEqual(t, (1.0, 0.0, 0.0))
        self.assertEqual(b, (0.0, 0.0, 1.0))

    def test_direction_wins_over_rotation(self):
        # 원본: direction 이 있으면 rotation 은 무시된다
        t1, _, _ = sd.orthonormal_basis((0.0, 1.0, 0.0), direction=(0.0, 0.0, -1.0),
                                        rotation=1.234)
        t2, _, _ = sd.orthonormal_basis((0.0, 1.0, 0.0), direction=(0.0, 0.0, -1.0))
        self.assertEqual(t1, t2)

    def test_zero_normal_raises(self):
        with self.assertRaises(ValueError):
            sd.orthonormal_basis((0.0, 0.0, 0.0))


# ---------------------------------------------------------------------------
# 2. depth clamp 0.25–1.2m + defaults
# ---------------------------------------------------------------------------


class TestDepthClampAndDefaults(unittest.TestCase):
    def test_depth_clamped_to_0_25_1_2(self):
        self.assertEqual(sd.DEPTH_RANGE, (0.25, 1.2))
        cases = [
            (0.05, 0.25),   # tiny explicit → floor
            (0.25, 0.25),
            (0.7, 0.7),
            (1.2, 1.2),
            (9.0, 1.2),     # huge explicit → ceiling
        ]
        for given, expected in cases:
            o = sd.DecalOptions((0, 0, 0), 0.3, depth=given)
            self.assertAlmostEqual(o.depth, expected, places=9, msg=str(given))

    def test_default_depth_is_clamped_size_based(self):
        self.assertAlmostEqual(sd.DecalOptions((0, 0, 0), 0.1).depth, 0.25)
        self.assertAlmostEqual(sd.DecalOptions((0, 0, 0), 0.5).depth, 0.30)
        self.assertAlmostEqual(sd.DecalOptions((0, 0, 0), 5.0).depth, 1.2)
        self.assertAlmostEqual(sd.DecalOptions((0, 0, 0), (0.2, 0.4)).depth, 0.25)

    def test_required_default_values(self):
        o = sd.DecalOptions((0, 0, 0), 0.25)
        self.assertEqual(o.grow, 0.45)
        self.assertEqual(o.grow_from, 0.45)
        self.assertEqual(o.fade_s, 2.0)
        self.assertEqual(o.hard, 0.8)
        self.assertEqual(o.bump, 0.35)
        self.assertEqual(o.roughness, 0.85)
        self.assertEqual(sd.DEFAULT_CAPACITY, 1024)
        self.assertEqual(sd.DEFAULT_WET_DRY_RATIO, 0.25)

    def test_depth_in_decal_half_and_build_layout(self):
        system = sd.DecalSystem(surfaces=_alley_surfaces())
        d = _floor_decal(system, size=0.2, depth=3.0)
        self.assertEqual(d.half, (0.2, 1.2, 0.2))
        built = system.build()
        self.assertEqual(built["count"], 1)
        self.assertEqual(len(built["data"]), sd.INSTANCE_FLOATS)
        self.assertAlmostEqual(built["data"][3], 1.2)      # depth
        self.assertAlmostEqual(built["data"][7], 0.2 * built["instances"][0]["scale"])
        self.assertAlmostEqual(built["data"][27], 0.8)     # hard
        self.assertAlmostEqual(built["data"][22], 0.35)    # bump

    def test_grow_fade_wet_curve(self):
        system = sd.DecalSystem(surfaces=_alley_surfaces())
        d = _floor_decal(system, size=0.25, wet=0.8, dry=2.0, life=1.0)
        self.assertAlmostEqual(d.grow_scale(0.0), 0.45)
        self.assertAlmostEqual(d.grow_scale(0.45), 1.0)
        mid = d.grow_scale(0.225)  # easeOut(0.5) = 0.875 → 0.45 + 0.55*0.875
        self.assertAlmostEqual(mid, 0.45 + 0.55 * 0.875, places=9)
        self.assertAlmostEqual(d.current_wet(0.0), 0.8)
        # dry_to 기본 = wet*0.25 = 0.2; 1초 뒤 절반
        self.assertAlmostEqual(d.current_wet(1.0), 0.8 + (0.2 - 0.8) * 0.5, places=9)
        self.assertAlmostEqual(d.current_wet(2.0), 0.2, places=9)
        # life 1s + fade 2s → 3s 에 사라짐
        self.assertAlmostEqual(d.current_opacity(0.5), 1.0)
        self.assertAlmostEqual(d.current_opacity(1.0), 1.0)
        self.assertAlmostEqual(d.current_opacity(2.0), 0.5)
        system.update(2.99)
        self.assertEqual(system.count, 1)
        system.update(0.02)
        self.assertEqual(system.count, 0)

    def test_explicit_dry_to_overrides_ratio(self):
        o = sd.DecalOptions((0, 0, 0), 0.2, wet=1.0, dry=1.0, dry_to=0.0)
        d = sd.Decal(o)
        self.assertAlmostEqual(d.current_wet(0.5), 0.5)
        self.assertAlmostEqual(d.current_wet(1.0), 0.0)


# ---------------------------------------------------------------------------
# 3. ring buffer cap=1024
# ---------------------------------------------------------------------------


class TestRingBuffer(unittest.TestCase):
    def test_default_capacity_and_eviction_at_1024(self):
        system = sd.DecalSystem(surfaces=_alley_surfaces())
        self.assertEqual(system.capacity, 1024)
        first = _floor_decal(system)
        for i in range(1023):
            _floor_decal(system, pos=(0.0, 0.0, 0.5 + i * 0.001))
        self.assertEqual(system.count, 1024)
        self.assertIs(system.live[0], first)
        last = _floor_decal(system, pos=(0.1, 0.0, 1.5))  # 1025th
        self.assertEqual(system.count, 1024)
        self.assertEqual(system.evicted_count, 1)
        self.assertEqual(system.evicted_ids, [first.decal_id])
        self.assertNotIn(first, system.live)
        self.assertTrue(first.evicted)
        self.assertIs(system.live[-1], last)
        self.assertEqual(system.live[0].decal_id, 2)
        # 15/16 headroom: adding past 1024·15/16 fades the oldest before eviction
        self.assertTrue(any(d.fade < 2.0 and d.fade_at < math.inf for d in system.live[:8]))

    def test_small_ring_fifo_order_and_eviction(self):
        system = sd.DecalSystem(capacity=8, surfaces=_alley_surfaces())
        decals = [_floor_decal(system, pos=(0.0, 0.0, 0.5 + i * 0.01))
                  for i in range(9)]
        self.assertEqual(system.count, 8)
        self.assertEqual(system.evicted_count, 1)
        self.assertEqual(system.evicted_ids, [decals[0].decal_id])
        self.assertEqual([d.decal_id for d in system.live],
                         [decals[i].decal_id for i in range(1, 9)])
        self.assertTrue(decals[0].evicted)
        # oldest surviving ones were pre-faded (0.6s) when the cap was approached
        self.assertLess(system.live[0].fade, 2.0)

    def test_persistent_scars_are_outside_ring_buffer(self):
        system = sd.DecalSystem(capacity=4, surfaces=_alley_surfaces())
        scar = _floor_decal(system, pos=(0.4, 0.0, 0.7), persistent=True,
                            shot_id="s1")
        self.assertTrue(scar.persistent)
        self.assertIn(scar, system.pinned)
        for i in range(10):
            _floor_decal(system, pos=(-0.4, 0.0, 0.5 + i * 0.01))
        self.assertTrue(scar.is_alive())
        self.assertIn(scar, system.pinned)
        self.assertEqual(len(system.live), 4)
        self.assertEqual(system.count, 5)
        built = system.build()
        self.assertEqual(built["count"], 5)
        self.assertEqual(built["instances"][0]["decal_id"], scar.decal_id)
        self.assertTrue(built["instances"][0]["persistent"])

    def test_clear_and_remove(self):
        system = sd.DecalSystem(surfaces=_alley_surfaces())
        d = _floor_decal(system)
        d.remove()
        system.update(0.01)
        self.assertEqual(system.count, 0)
        _floor_decal(system)
        system.clear()
        self.assertEqual(system.count, 0)


# ---------------------------------------------------------------------------
# 4. exclude_characters mask
# ---------------------------------------------------------------------------


class TestCharacterExclusion(unittest.TestCase):
    def test_default_flag_true_and_character_surface_rejected(self):
        surf = _alley_surfaces()
        system = sd.DecalSystem(surfaces=surf)
        self.assertTrue(system.exclude_characters)

        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.add({"position": (0, 0, 1), "size": 0.2,
                        "host_id": "alley_floor", "surface_type": "floor",
                        "on_character": True})
        self.assertEqual(ctx.exception.reason, "character_surface")

        system.char = sd.DecalSystem(surfaces=surf, character_ids={"hero"})
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.char.add({"position": (0, 0, 1), "size": 0.2,
                             "host_id": "hero", "surface_type": "prop"})
        self.assertEqual(ctx.exception.reason, "character_surface")

        char_surface = sd.Surface("hero_body", "prop", (0, 0, 1),
                                  (0, 0, -1), is_character=True)
        system2 = sd.DecalSystem(surfaces=[char_surface])
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system2.add({"position": (0, 0, 1), "size": 0.2,
                         "normal": (0, 0, -1), "host_id": "hero_body",
                         "surface_type": "prop"})
        self.assertEqual(ctx.exception.reason, "character_surface")

    def test_exclude_characters_false_allows_character_host(self):
        char_surface = sd.Surface("hero_body", "prop", (0, 0, 1),
                                  (0, 0, -1), is_character=True)
        system = sd.DecalSystem(surfaces=[char_surface], exclude_characters=False)
        d = system.add({"position": (0, 0, 1), "size": 0.2,
                        "normal": (0, 0, -1), "host_id": "hero_body",
                        "surface_type": "prop"})
        self.assertTrue(d.bound)
        self.assertFalse(d.exclude_characters)

    def test_terrain_decal_conforms_without_stamping_characters(self):
        surf = _alley_surfaces()
        system = sd.DecalSystem(surfaces=surf)
        wall = _wall_decal(system)          # shutter wall
        floor = _floor_decal(system)        # floor
        cam = {"pos": (0.0, 1.6, -3.5)}
        proj = sd.project_decal_world_to_screen(wall, camera=cam, lens_spec="standard35")
        self.assertTrue(proj["exclude_characters"])
        self.assertFalse(proj["character_excluded"])  # no characters passed
        cx, cy = proj["center_px"]
        # a character silhouette standing in front of the wall decal
        char_blob = {"center": [cx, cy], "radius_px": 60.0}
        masked = sd.project_decal_world_to_screen(
            wall, camera=cam, lens_spec="standard35", character_quads=[char_blob])
        self.assertTrue(masked["character_excluded"])
        self.assertEqual(masked["character_overlaps"], 1)
        # flag off → not excluded even when overlapping
        unmasked = sd.project_decal_world_to_screen(
            wall, camera=cam, lens_spec="standard35", character_quads=[char_blob],
            exclude_characters=False)
        self.assertFalse(unmasked["character_excluded"])
        # character far away on screen → not overlapping
        far = sd.project_decal_world_to_screen(
            wall, camera=cam, lens_spec="standard35",
            character_quads=[{"center": [10.0, 10.0], "radius_px": 20.0}])
        self.assertFalse(far["character_excluded"])
        # both terrain decals stay on their own surfaces (floor y=0 / wall z=2)
        self.assertAlmostEqual(floor.position[1], 0.0)
        self.assertAlmostEqual(wall.position[2], 2.0)

    def test_build_instances_carry_exclude_flag(self):
        surf = _alley_surfaces()
        system = sd.DecalSystem(surfaces=surf)
        _floor_decal(system)
        inst = system.build()["instances"][0]
        self.assertTrue(inst["exclude_characters"])
        self.assertEqual(inst["host_id"], "alley_floor")
        # per-decal override
        d = _floor_decal(system, pos=(0.1, 0.0, 1.0), exclude_characters=False)
        self.assertFalse(d.exclude_characters)


# ---------------------------------------------------------------------------
# 5. unbound-surface rejection (no floating decals)
# ---------------------------------------------------------------------------


class TestUnboundSurfaceRejection(unittest.TestCase):
    def test_missing_binding_raises(self):
        system = sd.DecalSystem()
        cases = [
            {"position": (0, 0, 0), "size": 0.2},
            {"position": (0, 0, 0), "size": 0.2, "host_id": "floor"},
            {"position": (0, 0, 0), "size": 0.2, "surface_type": "floor"},
            {"position": (0, 0, 0), "size": 0.2, "host_id": "",
             "surface_type": "floor"},
            {"position": (0, 0, 0), "size": 0.2, "host_id": "floor",
             "surface_type": "ceiling"},   # not in floor|wall|shutter|prop|slope
        ]
        for opts in cases:
            with self.assertRaises(sd.UnboundDecalError) as ctx:
                system.add(opts)
            self.assertIn(ctx.exception.reason,
                          ("missing_host_id", "invalid_surface_type"))
        self.assertEqual(system.count, 0)

    def test_off_surface_normal_and_bounds_rejected(self):
        system = sd.DecalSystem(surfaces=_alley_surfaces())
        # floating 0.5m above the floor → off_surface
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.add({"position": (0.0, 0.5, 1.0), "size": 0.2,
                        "host_id": "alley_floor", "surface_type": "floor"})
        self.assertEqual(ctx.exception.reason, "off_surface")
        # wrong normal (decal lies flat while the host is a wall)
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.add({"position": (0.0, 1.0, 2.0), "size": 0.2,
                        "normal": (0.0, 1.0, 0.0),
                        "host_id": "alley_shutter", "surface_type": "shutter"})
        self.assertEqual(ctx.exception.reason, "normal_mismatch")
        # outside alley width
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.add({"position": (5.0, 0.0, 1.0), "size": 0.2,
                        "host_id": "alley_floor", "surface_type": "floor"})
        self.assertEqual(ctx.exception.reason, "out_of_bounds")
        # surface_type mismatch against the registered surface
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.add({"position": (0.0, 0.0, 1.0), "size": 0.2,
                        "host_id": "alley_floor", "surface_type": "wall"})
        self.assertEqual(ctx.exception.reason, "surface_type_mismatch")
        # unknown host when a surface registry is in use
        with self.assertRaises(sd.UnboundDecalError) as ctx:
            system.add({"position": (0.0, 0.0, 1.0), "size": 0.2,
                        "host_id": "nowhere", "surface_type": "floor"})
        self.assertEqual(ctx.exception.reason, "unknown_host")
        self.assertEqual(system.count, 0)

    def test_allow_unbound_flags_instead_of_raising_and_never_builds(self):
        system = sd.DecalSystem(surfaces=_alley_surfaces(), allow_unbound=True)
        d = system.add({"position": (0.0, 3.0, 1.0), "size": 0.2,
                        "host_id": "alley_floor", "surface_type": "floor"})
        self.assertFalse(d.bound)
        self.assertTrue(d.unbound)
        self.assertEqual(d.unbound_reason, "off_surface")
        self.assertEqual(system.count, 0)
        self.assertEqual(system.unbound_count, 1)
        self.assertEqual(system.unbound[0]["reason"], "off_surface")
        self.assertEqual(system.build()["count"], 0)
        # a valid decal still works alongside the flag log
        ok = _floor_decal(system)
        self.assertTrue(ok.bound)
        self.assertEqual(system.build()["count"], 1)


# ---------------------------------------------------------------------------
# 6. camera-pan world-lock stability
# ---------------------------------------------------------------------------


class TestCameraPanWorldLock(unittest.TestCase):
    def setUp(self):
        self.surf = _alley_surfaces()
        self.system = sd.DecalSystem(surfaces=self.surf)
        self.wall = _wall_decal(self.system)             # (0.2, 1.3, 2.0)
        self.wall2 = _wall_decal(self.system, pos=(-0.5, 0.7, 2.0), size=0.2)
        self.floor = _floor_decal(self.system, pos=(0.3, 0.0, 1.1), size=0.25)

    def test_world_corners_are_camera_independent(self):
        cam_a = {"pos": (0.0, 1.5, -4.0)}
        cam_b = {"pos": (1.2, 1.4, -3.2), "yaw_deg": 18.0, "pitch_deg": -6.0}
        pa = sd.project_decal_world_to_screen(self.wall, camera=cam_a)
        pb = sd.project_decal_world_to_screen(self.wall, camera=cam_b)
        for i in range(4):
            for k in range(3):
                self.assertAlmostEqual(pa["corners_world"][i][k],
                                       pb["corners_world"][i][k], places=12)
            # all corners stay on the shutter plane z=2.0 (3D-locked)
            self.assertAlmostEqual(pa["corners_world"][i][2], 2.0, places=12)
            self.assertAlmostEqual(pb["corners_world"][i][2], 2.0, places=12)
        # projected quad actually moves with the camera (NOT glued to screen)
        self.assertNotEqual(pa["center_px"], pb["center_px"])
        self.assertGreater(math.dist(pa["center_px"], pb["center_px"]), 20.0)

    def test_center_matches_direct_projection_of_world_anchor(self):
        lens = engine.resolve_lens("standard35")
        cam_a = {"pos": (0.0, 1.5, -4.0)}
        cam_b = {"pos": (1.2, 1.4, -3.2)}   # pure lateral pan (no rotation)
        anchor = list(self.wall.position)
        for cam in (cam_a, cam_b):
            proj = sd.project_decal_world_to_screen(self.wall, camera=cam,
                                                    lens_spec="standard35")
            expected = engine.project(anchor, lens, cam)["screen"]
            self.assertAlmostEqual(proj["center_px"][0], expected[0], places=6)
            self.assertAlmostEqual(proj["center_px"][1], expected[1], places=6)
            # every quad corner matches engine.project of its 3D corner
            for corner, px in zip(proj["corners_world"], proj["quad"]):
                exp = engine.project(corner, lens, cam)["screen"]
                self.assertAlmostEqual(px[0], exp[0], places=6)
                self.assertAlmostEqual(px[1], exp[1], places=6)

    def test_pan_moves_decal_opposite_to_camera_and_keeps_wall_spacing_ratio(self):
        cam_a = {"pos": (0.0, 1.5, -4.0)}
        cam_b = {"pos": (1.2, 1.5, -4.0)}   # pan right
        pa1 = sd.project_decal_world_to_screen(self.wall, camera=cam_a)
        pb1 = sd.project_decal_world_to_screen(self.wall, camera=cam_b)
        # camera moves +x → object shifts left on screen
        self.assertLess(pb1["center_px"][0], pa1["center_px"][0])
        # y stays put for a pure lateral pan (engine.project rounds to 0.1 px)
        self.assertAlmostEqual(pa1["center_px"][1], pb1["center_px"][1], delta=0.2)

        pa2 = sd.project_decal_world_to_screen(self.wall2, camera=cam_a)
        pb2 = sd.project_decal_world_to_screen(self.wall2, camera=cam_b)
        lens = engine.resolve_lens("standard35")
        for cam, p1, p2 in ((cam_a, pa1, pa2), (cam_b, pb1, pb2)):
            # screen separation equals projection of the two 3D anchors
            e1 = engine.project(list(self.wall.position), lens, cam)["screen"]
            e2 = engine.project(list(self.wall2.position), lens, cam)["screen"]
            self.assertAlmostEqual(
                math.dist(p1["center_px"], p2["center_px"]),
                math.dist(e1, e2), places=4)
        # wall-plane perspective changes between the two camera positions
        self.assertNotAlmostEqual(
            math.dist(pa1["center_px"], pa2["center_px"]),
            math.dist(pb1["center_px"], pb2["center_px"]), places=2)

    def test_yaw_pitch_camera_matches_helper_projection(self):
        cam = {"pos": (-1.0, 1.4, -3.0), "yaw_deg": 16.0, "pitch_deg": -5.0}
        proj = sd.project_decal_world_to_screen(self.wall, camera=cam,
                                                lens_spec="standard35")
        self.assertIsNotNone(proj["quad"])
        for corner, px in zip(proj["corners_world"], proj["quad"]):
            one = sd.project_world_point_to_screen(
                corner, camera=cam, lens_spec="standard35")
            self.assertAlmostEqual(px[0], one["screen"][0], places=4)
            self.assertAlmostEqual(px[1], one["screen"][1], places=4)
        c = sd.project_world_point_to_screen(self.wall.position, camera=cam,
                                             lens_spec="standard35")
        self.assertAlmostEqual(proj["center_px"][0], c["screen"][0], places=4)
        self.assertAlmostEqual(proj["center_px"][1], c["screen"][1], places=4)
        # rotated camera looks at a different screen spot than the unrotated one
        flat = sd.project_decal_world_to_screen(
            self.wall, camera={"pos": (-1.0, 1.4, -3.0)}, lens_spec="standard35")
        self.assertGreater(math.dist(proj["center_px"], flat["center_px"]), 30.0)

    def test_floor_decal_also_world_locked_between_angles(self):
        cam_a = {"pos": (0.0, 1.8, -3.5), "pitch_deg": -10.0}
        cam_b = {"pos": (1.0, 1.2, -2.5), "yaw_deg": -14.0, "pitch_deg": -16.0}
        pa = sd.project_decal_world_to_screen(self.floor, camera=cam_a)
        pb = sd.project_decal_world_to_screen(self.floor, camera=cam_b)
        self.assertEqual(pa["corners_world"], pb["corners_world"])
        for corner in pa["corners_world"]:
            self.assertAlmostEqual(corner[1], 0.0, places=12)  # floor y=0
        self.assertGreater(math.dist(pa["center_px"], pb["center_px"]), 20.0)
        self.assertTrue(pa["on_screen"])

    def test_legacy_convention_mirrors_x_and_rejects_bad_name(self):
        cam = {"pos": (0.0, 1.5, -4.0)}
        phys = sd.project_decal_world_to_screen(self.wall, camera=cam,
                                                camera_convention="physical")
        leg = sd.project_decal_world_to_screen(self.wall, camera=cam,
                                               camera_convention="legacy")
        self.assertEqual(phys["camera_convention"], "physical")
        self.assertAlmostEqual(phys["center_px"][0] + leg["center_px"][0],
                               engine.IMAGE_PX[0], places=4)
        self.assertAlmostEqual(phys["center_px"][1], leg["center_px"][1], places=6)
        with self.assertRaises(ValueError):
            sd.project_decal_world_to_screen(self.wall, camera=cam,
                                             camera_convention="mirror")

    def test_behind_camera_returns_none(self):
        cam = {"pos": (0.0, 1.5, 3.0)}   # camera in front of the wall, looking +z
        proj = sd.project_decal_world_to_screen(self.wall, camera=cam)
        self.assertTrue(proj["behind_camera"])
        self.assertIsNone(proj["quad"])
        self.assertFalse(proj["on_screen"])

    def test_system_project_to_screen_lists_all_decals(self):
        rows = self.system.project_to_screen(camera={"pos": (0, 1.5, -4.0)})
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["host_id"] for r in rows},
                         {"alley_shutter", "alley_floor"})
        # UV corner order is fixed
        self.assertEqual(rows[0]["corners_uv"],
                         [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]])


# ---------------------------------------------------------------------------
# 7. ballistic landing -> on_land surface-bound decal emission
# ---------------------------------------------------------------------------


class TestDebrisBallisticLanding(unittest.TestCase):
    def _sim(self, **kw):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        sim = db.DebrisSystem(surfaces=surf, decal_system=dsys, **kw)
        return surf, dsys, sim

    def test_default_constants(self):
        self.assertEqual(db.DEFAULT_SPEED, (3.0, 7.0))
        self.assertEqual(db.DEFAULT_SPIN, 14.0)
        self.assertEqual(db.DEFAULT_GRAVITY, 18.0)
        self.assertEqual(db.DEFAULT_BOUNCE, 0.32)
        self.assertEqual(db.DEFAULT_FRICTION, 0.62)
        self.assertEqual(db.DEFAULT_SINK, 1.5)
        o = db.DebrisOptions("stone", (0, 1, 0))
        self.assertEqual(o.speed, (3.0, 7.0))
        self.assertEqual(o.spin, 14.0)
        self.assertEqual(o.gravity, 18.0)
        self.assertEqual(o.bounce, 0.32)
        self.assertEqual(o.friction, 0.62)
        self.assertEqual(o.sink, 1.5)
        self.assertEqual(o.kind, "stone")
        self.assertEqual(set(db.DEBRIS_KINDS), {"stone", "wood", "metal", "bone"})

    def test_no_decal_before_impact_and_emits_only_at_real_contact(self):
        surf, dsys, sim = self._sim()
        sim.seed(20261225)
        released = db.DebrisOptions("stone", (0.0, 2.0, 1.0), count=8,
                                    direction=(0.0, 0.3, 0.0), speed=(1.0, 3.0))
        pieces = sim.burst(released)
        self.assertEqual(len(pieces), 8)
        self.assertEqual(dsys.count, 0)           # nothing floating mid-air
        events = []
        for _ in range(240):
            events.extend(sim.update(1.0 / 60.0))
        self.assertEqual(dsys.count, 8)            # one surface decal per piece
        self.assertEqual(len(events), len(sim.landing_events))
        firsts = [e for e in events if e["hit"] == 1]
        self.assertEqual(len(firsts), 8)

        by_decal = {d.decal_id: d for d in dsys.live}
        for ev in firsts:
            self.assertIsNotNone(ev["decal_id"])
            d = by_decal[ev["decal_id"]]
            # decal sits at the EXACT landing coordinate, on the host plane
            for k in range(3):
                self.assertAlmostEqual(d.position[k], ev["position"][k], places=5)
            host = next(s for s in surf if s.host_id == ev["surface_id"])
            self.assertAlmostEqual(host.signed_distance(d.position), 0.0, places=6)
            self.assertEqual(d.host_id, ev["surface_id"])
            self.assertEqual(d.surface_type, ev["surface_type"])
            self.assertEqual(list(d.normal), ev["normal"])
            self.assertTrue(d.bound and not d.unbound)
        # every emitted decal's position equals some recorded landing coordinate
        event_positions = [tuple(e["position"]) for e in events]
        for d in dsys.live:
            self.assertIn(tuple(round(v, 6) for v in d.position),
                          [tuple(round(v, 6) for v in p) for p in event_positions])
            self.assertEqual(d.position[1], 0.0)   # floor y=0 exactly
        # decals never appear in mid-air (y≈0 floor only in this drop)
        for d in dsys.live:
            self.assertAlmostEqual(d.position[1], 0.0, places=6)

    def test_wall_collision_emits_decal_on_shutter_plane(self):
        surf, dsys, sim = self._sim()
        sim.seed(99)
        # launch straight at the shutter wall from inside the alley at eye height
        sim.burst(db.DebrisOptions("stone", (0.2, 1.5, 1.2), count=10,
                                   direction=(0.0, 0.0, 1.0), speed=(4.0, 6.0),
                                   spread=0.25))
        self.assertEqual(dsys.count, 0)
        events = []
        for _ in range(30):
            events.extend(sim.update(1.0 / 60.0))
        wall_decals = [d for d in dsys.live if d.host_id == "alley_shutter"]
        self.assertGreater(len(wall_decals), 0)
        for d in wall_decals:
            self.assertEqual(d.surface_type, "shutter")
            self.assertAlmostEqual(d.position[2], 2.0, places=6)  # z = wall_z
            self.assertGreaterEqual(d.position[1], 0.0)
            self.assertLessEqual(d.position[1], 3.0)
            self.assertEqual(list(d.normal), [0.0, 0.0, -1.0])
        # first wall-hit events match decals exactly
        wall_events = [e for e in events if e["surface_id"] == "alley_shutter"
                       and e["decal_id"] is not None]
        self.assertEqual(len(wall_events), len(wall_decals))
        for ev in wall_events:
            self.assertAlmostEqual(ev["position"][2], 2.0, places=6)

    def test_slope_surface_normal_is_used(self):
        slope = sd.Surface("alley_slope", "slope", (0.0, 0.0, 0.0),
                           (0.0, 1.0, 1.0), bounds={"x": (-2.0, 2.0)})
        floor = sd.Surface("alley_floor", "floor", (0.0, 0.0, 0.0), (0.0, 1.0, 0.0),
                           bounds={"x": (-2.0, 2.0), "z": (-4.0, 0.0)})
        dsys = sd.DecalSystem(surfaces=[slope, floor])
        sim = db.DebrisSystem(surfaces=[slope, floor], decal_system=dsys)
        sim.seed(5)
        sim.burst(db.DebrisOptions("bone", (0.0, 1.2, 0.6), count=4,
                                   direction=(0.0, -0.2, -0.4), speed=(1.0, 2.0),
                                   spread=0.1))
        events = []
        for _ in range(120):
            events.extend(sim.update(1.0 / 60.0))
        self.assertGreater(len(events), 0)
        n_inv = math.sqrt(0.5)
        for ev in events:
            if ev["surface_id"] == "alley_slope":
                self.assertAlmostEqual(ev["normal"][1], n_inv, places=6)
                self.assertAlmostEqual(ev["normal"][2], n_inv, places=6)
                # point lies on the slope plane (normal (0,1,1)/√2 → y + z = 0)
                self.assertAlmostEqual(ev["position"][1] + ev["position"][2], 0.0,
                                       places=5)
        for d in dsys.live:
            if d.host_id == "alley_slope":
                self.assertAlmostEqual(d.position[1] + d.position[2], 0.0, places=5)
                self.assertAlmostEqual(d.normal[1], n_inv, places=6)

    def test_on_land_callback_receives_position_speed_normal_surface(self):
        calls = []

        def on_land(position, speed, normal, surface):
            calls.append((position, speed, normal, surface))

        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        sim = db.DebrisSystem(surfaces=surf, decal_system=dsys)
        sim.seed(11)
        sim.burst(db.DebrisOptions("metal", (0.0, 1.6, 1.0), count=5,
                                   direction=(0.0, 0.0, 0.0), speed=(1.0, 2.0),
                                   spread=0.2, on_land=on_land))
        events = []
        for _ in range(120):
            events.extend(sim.update(1.0 / 60.0))
        self.assertEqual(len(calls), len(events))
        self.assertGreater(len(calls), 0)
        for (pos, speed, normal, surface), ev in zip(calls, events):
            self.assertIsInstance(surface, sd.Surface)
            self.assertAlmostEqual(speed, ev["speed"], places=5)
            self.assertEqual(list(normal), ev["normal"])
            for k in range(3):
                self.assertAlmostEqual(pos[k], ev["position"][k], places=5)
            self.assertAlmostEqual(surface.signed_distance(pos), 0.0, places=6)

    def test_no_decal_when_disabled_or_unregistered_surface(self):
        surf = _alley_surfaces()
        # decal system has a registry that does NOT include the debris floor
        dsys = sd.DecalSystem(surfaces=[surf[1]])   # only shutter registered
        sim = db.DebrisSystem(surfaces=surf, decal_system=dsys)
        sim.seed(3)
        sim.burst(db.DebrisOptions("stone", (0.0, 1.5, 1.0), count=4,
                                   direction=(0.0, 0.0, 0.0), speed=(1.0, 2.0),
                                   spread=0.1))
        events = []
        for _ in range(120):
            events.extend(sim.update(1.0 / 60.0))
        self.assertGreater(len(events), 0)
        self.assertEqual(dsys.count, 0)   # rejected (unknown_host) → no floating decal
        self.assertTrue(all(e["decal_id"] is None for e in events))

        # emit_decal=False per burst
        dsys2 = sd.DecalSystem(surfaces=surf)
        sim2 = db.DebrisSystem(surfaces=surf, decal_system=dsys2)
        sim2.seed(3)
        sim2.burst(db.DebrisOptions("stone", (0.0, 1.5, 1.0), count=4,
                                    direction=(0.0, 0.0, 0.0), speed=(1.0, 2.0),
                                    spread=0.1, emit_decal=False))
        for _ in range(120):
            sim2.update(1.0 / 60.0)
        self.assertEqual(dsys2.count, 0)

        # no decal system at all → events have no decal_id
        sim3 = db.DebrisSystem(surfaces=surf)
        sim3.seed(3)
        sim3.burst(db.DebrisOptions("stone", (0.0, 1.5, 1.0), count=2,
                                    direction=(0.0, 0.0, 0.0), speed=(1.0, 2.0),
                                    spread=0.1))
        ev3 = []
        for _ in range(120):
            ev3.extend(sim3.update(1.0 / 60.0))
        self.assertGreater(len(ev3), 0)
        self.assertTrue(all(e["decal_id"] is None for e in ev3))

    def test_decal_overrides_from_burst_options(self):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        sim = db.DebrisSystem(surfaces=surf, decal_system=dsys)
        sim.seed(21)
        sim.burst(db.DebrisOptions(
            "bone", (0.1, 1.4, 1.0), count=3, direction=(0, 0, 0),
            speed=(1.0, 2.0), spread=0.05,
            decal={"size": (0.4, 0.25), "pattern": "crack", "persistent": True,
                   "color": (0.02, 0.01, 0.01), "fade_s": 5.0}))
        for _ in range(120):
            sim.update(1.0 / 60.0)
        self.assertEqual(dsys.count, 3)
        self.assertEqual(len(dsys.pinned), 3)
        d = dsys.live[0] if dsys.live else dsys.pinned[0]
        self.assertEqual(d.half[0], 0.4)
        self.assertEqual(d.half[2], 0.25)
        self.assertEqual(d.o.pattern, "crack")
        self.assertEqual(list(d.o.color), [0.02, 0.01, 0.01])
        self.assertEqual(d.o.fade_s, 5.0)
        self.assertTrue(d.persistent)


# ---------------------------------------------------------------------------
# 8. determinism across repeated runs
# ---------------------------------------------------------------------------


class TestDeterminism(unittest.TestCase):
    @staticmethod
    def _run(seed):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        sim = db.DebrisSystem(surfaces=surf, decal_system=dsys)
        sim.seed(seed)
        sim.burst(db.DebrisOptions("wood", (0.2, 1.6, 1.5), count=10,
                                   direction=(0.0, 0.4, 0.6), speed=(3.0, 7.0),
                                   spread=0.9))
        events = []
        for _ in range(180):
            events.extend(sim.update(1.0 / 60.0))
        snap = {
            "pieces": [p.to_dict() for p in sim.pieces],
            "events": events,
            "decals": [d.to_dict() for d in (*dsys.pinned, *dsys.live)],
        }
        return snap

    def test_repeated_runs_identical(self):
        a = self._run(424242)
        b = self._run(424242)
        self.assertEqual(a, b)
        json.dumps(a)
        self.assertGreater(len(a["decals"]), 0)

    def test_different_seed_differs(self):
        a = self._run(424242)
        b = self._run(424243)
        self.assertNotEqual([p["position"] for p in a["pieces"]],
                            [p["position"] for p in b["pieces"]])

    def test_does_not_touch_global_random_state(self):
        # zero global random state: break random.random and still work
        original = random.random
        random.random = lambda: (_ for _ in ()).throw(AssertionError("global random used"))
        try:
            a = self._run(7)
            b = self._run(7)
        finally:
            random.random = original
        self.assertEqual(a, b)

    def test_fixed_step_subdivides_large_dt(self):
        surf = _alley_surfaces()
        sim = db.DebrisSystem(surfaces=surf)
        sim.seed(1)
        sim.burst(db.DebrisOptions("stone", (0.0, 5.0, 1.0), count=1,
                                   direction=(0.0, -1.0, 0.0), speed=(3.0, 3.0),
                                   spread=0.0))
        p = sim.pieces[0]
        y0 = p.p[1]
        sim.update(1.0 / 60.0)
        fall_small = y0 - p.p[1]
        # 3 m/s down + 18 m/s² · 1/60 → ~0.055m (subdivided, no tunneling)
        self.assertGreater(fall_small, 0.04)
        self.assertLess(fall_small, 0.15)

    def test_state_lifecycle_rest_sink_removal_and_max_pieces(self):
        surf = _alley_surfaces()
        sim = db.DebrisSystem(surfaces=surf, max_pieces=4)
        sim.seed(2)
        created = sim.burst(db.DebrisOptions(
            "stone", (0.0, 1.2, 1.0), count=9, direction=(0.0, 0.0, 0.0),
            speed=(1.0, 1.5), spread=0.05, rest=0.05, sink=0.1))
        self.assertEqual(len(created), 4)
        self.assertEqual(sim.count, 4)
        states = set()
        for _ in range(600):
            sim.update(1.0 / 60.0)
            states.update(p.state for p in sim.pieces)
            if sim.count == 0:
                break
        self.assertEqual(sim.count, 0)
        self.assertTrue({1, 2, 3}.issubset(states))

    def test_instance_matrix_is_finite_column_major(self):
        sim = db.DebrisSystem(surfaces=_alley_surfaces())
        sim.seed(13)
        sim.burst(db.DebrisOptions("metal", (0.0, 1.0, 1.0), count=3))
        for p in sim.pieces:
            m = p.instance_matrix()
            self.assertEqual(len(m), 16)
            self.assertEqual(m[15], 1.0)
            self.assertTrue(all(math.isfinite(v) for v in m))


# ---------------------------------------------------------------------------
# 9. world_loop carry-over (non-breaking)
# ---------------------------------------------------------------------------


class TestWorldLoopCarryOver(unittest.TestCase):
    def _state(self):
        return wl.WorldState(
            entities={
                "hero": wl.make_entity([0.0, 0.0, 0.0], role="protagonist"),
                "e01": wl.make_entity([0.0, 0.0, 1.0], role="enemy"),
            })

    def test_default_state_has_empty_decals_and_roundtrips(self):
        st = self._state()
        self.assertEqual(st.decals, [])
        d = st.to_dict()
        self.assertEqual(d["decals"], [])
        st2 = wl.WorldState.from_dict(d)
        self.assertEqual(st2.to_dict(), d)
        json.dumps(d)

    def test_decals_carry_from_shot_end_to_next_shot_start(self):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        _floor_decal(dsys, pos=(0.2, 0.0, 0.9), shot_id="s1")
        loop = wl.WorldLoop(state=self._state(), preset="duel_1v1")
        loop.attach_decal_system(dsys)
        r1 = loop.step(wl.ShotStep("s1", 1.0, [
            {"type": "hit", "attacker": "hero", "target": "e01"}]))
        self.assertEqual(len(r1["end_state"]["decals"]), 1)
        self.assertEqual(len(r1["decals"]), 1)
        self.assertEqual(r1["end_state"]["decals"][0]["options"]["host_id"],
                         "alley_floor")
        r2 = loop.step(wl.ShotStep("s2", 1.0, []))
        # shot 2 starts from the exact end state of shot 1 (incl. decals)
        self.assertEqual(r2["prev_end_state"], r2["start_state"])
        self.assertEqual(len(r2["start_state"]["decals"]), 1)
        self.assertEqual(len(r2["end_state"]["decals"]), 1)
        self.assertEqual(r2["start_state"]["decals"][0]["decal_id"], 1)
        # age advanced by shot duration (1s) on the attached system
        self.assertAlmostEqual(dsys.live[0].age, 2.0, places=6)
        # clip gate cards carry the same decals for continuity
        cards = loop.to_clip_gate_cards()
        self.assertEqual([len(c["decals_carried"]) for c in cards], [1, 1])
        self.assertEqual(cards[1]["start_state"]["decals"],
                         cards[0]["end_state"]["decals"])
        json.dumps(loop.state.to_dict())

    def test_new_decal_between_shots_and_restore_system(self):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        _floor_decal(dsys, pos=(0.2, 0.0, 0.9), shot_id="s1")
        loop = wl.WorldLoop(state=self._state(), preset="duel_1v1")
        loop.attach_decal_system(dsys)
        loop.step(wl.ShotStep("s1", 0.5, []))
        # debris lands between cuts → add decal and sync state for shot 2
        wall = _wall_decal(dsys, pos=(0.1, 1.2, 2.0), shot_id="s2")
        loop.sync_decal_system()
        self.assertEqual(len(loop.decal_state()), 2)
        r2 = loop.step(wl.ShotStep("s2", 0.5, []))
        self.assertEqual(len(r2["start_state"]["decals"]), 2)
        self.assertEqual(r2["end_state"]["decals"][-1]["decal_id"], wall.decal_id)
        # restore a DecalSystem from WorldState.decals
        restored = loop.restore_decal_system(dsys, surfaces=surf)
        self.assertEqual(restored.count, 2)
        self.assertEqual({d.host_id for d in restored.live},
                         {"alley_floor", "alley_shutter"})
        self.assertAlmostEqual(restored.live[0].age, dsys.live[0].age, places=6)
        self.assertTrue(all(d.bound for d in restored.live))

    def test_set_decal_state_accepts_system_state_or_list(self):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        _floor_decal(dsys)
        loop = wl.WorldLoop(state=self._state(), preset="duel_1v1")
        state = dsys.to_state()
        out = loop.set_decal_state(state)
        self.assertEqual(len(out), 1)
        self.assertEqual(len(loop.decal_state()), 1)
        loop.set_decal_state([])
        self.assertEqual(loop.state.decals, [])
        loop.set_decal_state(dsys)
        self.assertEqual(len(loop.decal_state()), 1)
        with self.assertRaises(ValueError):
            loop.set_decal_state([1, 2])
        # spec runner accepts decals in initial_state / spec
        spec = {
            "preset": "duel_1v1",
            "protagonist": {"id": "hero", "pos": [0, 0, 0]},
            "enemies": [{"id": "e01", "pos": [0, 0, 1]}],
            "decals": loop.decal_state(),
            "shots": [{"shot_id": "s1", "duration_s": 1.0, "events": []}],
        }
        res = wl.run_world_loop_spec(spec)
        self.assertEqual(len(res["final_state"]["decals"]), 1)
        json.dumps(res)

    def test_loop_without_decal_system_is_unchanged(self):
        loop = wl.WorldLoop(state=self._state(), preset="duel_1v1")
        r = loop.step(wl.ShotStep("s1", 1.0, []))
        self.assertEqual(r["end_state"]["decals"], [])
        self.assertEqual(r["decals"], [])
        self.assertEqual(r["start_state"]["decals"], [])
        card = loop.to_clip_gate_cards()[0]
        self.assertEqual(card["decals_carried"], [])

    def test_decal_system_state_roundtrip_preserves_fields(self):
        surf = _alley_surfaces()
        dsys = sd.DecalSystem(surfaces=surf)
        d = _floor_decal(dsys, pos=(0.1, 0.0, 1.3), size=0.3, wet=0.6,
                         dry=2.0, pattern="splat", shot_id="s1")
        dsys.add({"position": (0.0, 1.1, 2.0), "size": 0.2,
                  "normal": (0.0, 0.0, -1.0), "host_id": "alley_shutter",
                  "surface_type": "shutter", "persistent": True})
        dsys.update(0.35)
        st = dsys.to_state()
        json.dumps(st)
        back = sd.DecalSystem.from_state(st, surfaces=surf)
        self.assertEqual(back.count, 2)
        self.assertEqual(len(back.pinned), 1)
        self.assertEqual(back.live[0].decal_id, d.decal_id)
        self.assertAlmostEqual(back.live[0].age, d.age, places=9)
        self.assertAlmostEqual(back.live[0].current_wet(), d.current_wet(), places=9)
        self.assertEqual(back.live[0].axes, d.axes)
        self.assertEqual(back.live[0].half, d.half)
        self.assertEqual(back.pinned[0].o.host_id, "alley_shutter")
        # snapshot equality (JSON-safe)
        self.assertEqual(back.to_state()["decals"], st["decals"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
