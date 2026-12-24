#!/usr/bin/env python3
"""Tests for deformation_guide.py — 재질별 변형 정도 · 운동 중첩(충격 접지) 지점 변형.

Run:
    python3 test_deformation_guide.py
    python3 -S test_deformation_guide.py     # pure stdlib path (no site-packages)

Covers: MATERIAL_PROFILES (plastic 3 / elastic 3, 2–6 frame recovery), genre
exaggeration caps (realistic < stylized < cel, cel volume-preserving squash),
1–3 frame impact-overlap sequence (local compression along -normal → tangential
volume-preserving bulge → follow-through wave / residual plastic scar),
no-clipping & no-instant-bounce invariants, volume preservation, permanent
cumulative_damage decal suggestion wired into surface_decals.DecalSystem.
"""
import copy
import json
import math
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import deformation_guide as dg  # noqa: E402
import surface_decals as sd  # noqa: E402


SHUTTER_N = (0.0, 0.0, -1.0)
FLOOR_N = (0.0, 1.0, 0.0)


def _run(material="metal_shutter", **kw):
    args = dict(normal=SHUTTER_N, impact_speed=6.0, contact_point=(0.2, 1.3, 2.0))
    args.update(kw)
    return dg.compute_impact_overlap(material, **args)


def _close(a, b, tol=1e-5):
    return abs(a - b) <= tol


class MaterialProfileTests(unittest.TestCase):
    def test_six_materials_exact_partition(self):
        self.assertEqual(len(dg.MATERIAL_PROFILES), 6)
        self.assertEqual(set(dg.PLASTIC_MATERIALS),
                         {"metal_shutter", "concrete", "wood"})
        self.assertEqual(set(dg.ELASTIC_MATERIALS),
                         {"skin_muscle", "shoe_sole", "cloth_garment"})
        self.assertEqual(set(dg.PLASTIC_MATERIALS) | set(dg.ELASTIC_MATERIALS),
                         set(dg.MATERIAL_PROFILES))
        self.assertFalse(set(dg.PLASTIC_MATERIALS) & set(dg.ELASTIC_MATERIALS))

    def test_plastic_profiles_are_permanent_cumulative_damage(self):
        for m in dg.PLASTIC_MATERIALS:
            p = dg.material_profile(m)
            self.assertEqual(p["compliance"], "plastic", m)
            self.assertEqual(tuple(p["recovery_frames"]), (0, 0), m)
            self.assertTrue(p["emits_decal"], m)
            self.assertTrue(p["cumulative_damage"], m)
            self.assertIn(p["decal_pattern"], sd.DECAL_PATTERNS, m)
            self.assertIn(p["surface_type"], sd.SURFACE_TYPES, m)
            self.assertGreater(p["base_strain"], 0.0, m)

    def test_elastic_profiles_recover_2_to_6_frames_no_decal(self):
        for m in dg.ELASTIC_MATERIALS:
            p = dg.material_profile(m)
            self.assertEqual(p["compliance"], "elastic", m)
            self.assertEqual(tuple(p["recovery_frames"]), (2, 6), m)
            self.assertFalse(p["emits_decal"], m)
            self.assertFalse(p["cumulative_damage"], m)
            self.assertIsNone(p["decal_pattern"], m)
            self.assertGreater(p["base_strain"], 0.0, m)

    def test_profile_returns_deep_copy(self):
        p = dg.material_profile("metal_shutter")
        p["base_strain"] = 999.0
        p["recovery_frames"] = (99, 99)
        self.assertNotEqual(dg.MATERIAL_PROFILES["metal_shutter"]["base_strain"], 999.0)
        self.assertEqual(tuple(dg.MATERIAL_PROFILES["metal_shutter"]["recovery_frames"]), (0, 0))

    def test_unknown_material_raises(self):
        for bad in ("steel", "SKIN_MUSCLE", "", None, 3, True):
            with self.assertRaises(ValueError):
                dg.material_profile(bad)
            with self.assertRaises(ValueError):
                _run(bad)


class GenreCapTests(unittest.TestCase):
    def test_three_genres_and_ordering(self):
        self.assertEqual(set(dg.DEFORMATION_GENRE_CAPS),
                         {"realistic", "stylized", "cel"})
        r, s, c = (dg.genre_cap(g) for g in ("realistic", "stylized", "cel"))
        for key in ("max_compression", "max_bulge_ratio", "max_wave_ratio"):
            self.assertLess(r[key], s[key], key)
            self.assertLess(s[key], c[key], key)
        self.assertFalse(r["volume_preserving_squash"])
        self.assertFalse(s["volume_preserving_squash"])
        self.assertTrue(c["volume_preserving_squash"])
        for g in ("realistic", "stylized", "cel"):
            cap = dg.genre_cap(g)
            self.assertGreater(cap["max_compression"], 0.0)
            self.assertLess(cap["max_compression"], 1.0)  # 절대 관통하지 않는다

    def test_unknown_genre_raises(self):
        for bad in ("anime", "CEL", "", None, 1):
            with self.assertRaises(ValueError):
                dg.genre_cap(bad)
            with self.assertRaises(ValueError):
                _run(genre=bad)

    def test_genre_caps_clamp_strain(self):
        # cloth_garment base_strain 0.18 → realistic 0.06 · stylized 0.15 에서 잘린다.
        res_r = _run("cloth_garment", genre="realistic")
        res_s = _run("cloth_garment", genre="stylized")
        res_c = _run("cloth_garment", genre="cel")
        self.assertTrue(res_r["capped"])
        self.assertAlmostEqual(res_r["effective_strain"], 0.06)
        self.assertTrue(res_s["capped"])
        self.assertAlmostEqual(res_s["effective_strain"], 0.15)
        self.assertFalse(res_c["capped"])
        self.assertAlmostEqual(res_c["effective_strain"], 0.18)
        self.assertGreater(res_c["peak_compression_m"], res_s["peak_compression_m"])
        self.assertGreater(res_s["peak_compression_m"], res_r["peak_compression_m"])

    def test_all_materials_respect_genre_caps(self):
        for g in ("realistic", "stylized", "cel"):
            cap = dg.genre_cap(g)
            for m in dg.MATERIAL_PROFILES:
                for scale in (0.25, 1.0, 3.0):
                    res = _run(m, genre=g, deformation_scale=scale, impact_speed=20.0)
                    self.assertLessEqual(res["effective_strain"], cap["max_compression"] + 1e-9)
                    self.assertLessEqual(res["peak_bulge_m"],
                                         cap["max_bulge_ratio"] * res["contact_radius_m"] + 1e-5)


class ImpactOverlapSequenceTests(unittest.TestCase):
    def test_default_three_frames_in_order(self):
        res = _run()
        self.assertEqual(res["schema"], dg.SCHEMA)
        self.assertEqual(res["overlap_frame_count"], 3)
        self.assertEqual([f["frame"] for f in res["overlap_frames"]], [0, 1, 2])
        self.assertEqual(res["steps"],
                         ["local_compression", "tangential_bulge", "follow_through"])
        self.assertEqual([f["phase"] for f in res["overlap_frames"]],
                         ["local_compression", "tangential_bulge", "follow_through"])

    def test_local_compression_is_along_minus_normal(self):
        res = _run("metal_shutter", normal=SHUTTER_N)
        f0 = res["overlap_frames"][0]
        depth = res["peak_compression_m"]
        self.assertGreater(depth, 0.0)
        self.assertAlmostEqual(f0["compression_m"], depth)
        # compression_vector = -normal * depth = (0,0,+depth) for shutter normal (0,0,-1)
        self.assertAlmostEqual(f0["compression_vector"][0], 0.0)
        self.assertAlmostEqual(f0["compression_vector"][1], 0.0)
        self.assertAlmostEqual(f0["compression_vector"][2], depth, places=5)
        self.assertEqual(f0["bulge_m"], 0.0)
        self.assertEqual(f0["wave_amplitude_m"], 0.0)
        # 다른 법선(바닥)에서도 -normal 방향
        res_floor = _run("wood", normal=FLOOR_N)
        f0_floor = res_floor["overlap_frames"][0]
        self.assertAlmostEqual(f0_floor["compression_vector"][1],
                               -res_floor["peak_compression_m"], places=5)

    def test_tangential_bulge_is_perpendicular_and_volume_preserving(self):
        res = _run("skin_muscle", genre="cel")
        f1 = res["overlap_frames"][1]
        self.assertEqual(f1["phase"], "tangential_bulge")
        self.assertGreater(f1["bulge_m"], 0.0)
        self.assertEqual(len(f1["bulge_vectors"]), 2)
        n = res["normal"]
        for vec in f1["bulge_vectors"]:
            self.assertAlmostEqual(sum(a * b for a, b in zip(vec, n)), 0.0, places=5)
            self.assertAlmostEqual(math.sqrt(sum(c * c for c in vec)), f1["bulge_m"], places=5)
        # 두 팽창 벡터는 서로 직교
        v0, v1 = f1["bulge_vectors"]
        self.assertAlmostEqual(sum(a * b for a, b in zip(v0, v1)), 0.0, places=5)
        # 압축은 여전히 눌린 상태(0 < compression < peak)
        self.assertGreater(f1["compression_m"], 0.0)
        self.assertLess(f1["compression_m"], res["peak_compression_m"])
        # 부피 보존: (1+b)^2 (1-c) = 1
        c = res["effective_strain"]
        b = res["peak_bulge_m"] / res["contact_radius_m"]
        self.assertAlmostEqual((1 + b) ** 2 * (1 - c), 1.0, places=5)

    def test_follow_through_wave_and_residual(self):
        res = _run("metal_shutter")
        f2 = res["overlap_frames"][2]
        self.assertEqual(f2["phase"], "follow_through")
        self.assertGreater(f2["wave_amplitude_m"], 0.0)
        self.assertAlmostEqual(f2["wave_amplitude_m"], res["wave_amplitude_m"])
        self.assertAlmostEqual(f2["residual_m"], res["residual_compression_m"])
        self.assertAlmostEqual(res["residual_compression_m"],
                               res["peak_compression_m"] * dg.RESIDUAL_FRACTION, places=5)
        # 소성: 후폭풍 프레임에도 잔류 압축이 남고 팽창은 풀렸다
        self.assertAlmostEqual(f2["compression_m"], res["residual_compression_m"])
        self.assertEqual(f2["bulge_m"], 0.0)

    def test_elastic_follow_through_has_no_residual(self):
        for m in dg.ELASTIC_MATERIALS:
            res = _run(m, genre="cel")
            f2 = res["overlap_frames"][2]
            self.assertEqual(f2["residual_m"], 0.0, m)
            self.assertEqual(f2["compression_m"], 0.0, m)
            self.assertEqual(res["residual_compression_m"], 0.0, m)
            self.assertIsNone(res["persistent_scar"], m)
            self.assertFalse(res["emits_persistent_scar"], m)

    def test_frame_counts_one_two_three(self):
        r1 = _run(frames=1)
        self.assertEqual(len(r1["overlap_frames"]), 1)
        self.assertEqual(r1["overlap_frames"][0]["phase"], "local_compression")
        self.assertEqual(r1["steps"], ["local_compression"])
        r2 = _run(frames=2)
        self.assertEqual([f["phase"] for f in r2["overlap_frames"]],
                         ["local_compression", "tangential_bulge"])
        self.assertGreater(r2["overlap_frames"][1]["bulge_m"], 0.0)
        self.assertGreater(r2["overlap_frames"][1]["wave_amplitude_m"], 0.0)
        r3 = _run(frames=3)
        self.assertEqual(len(r3["overlap_frames"]), 3)
        # 프레임 수와 무관하게 피크 압축·잔류·흉터 플래그는 같다
        self.assertAlmostEqual(r1["peak_compression_m"], r3["peak_compression_m"])
        self.assertAlmostEqual(r2["residual_compression_m"], r3["residual_compression_m"])
        self.assertEqual(r1["emits_persistent_scar"], r3["emits_persistent_scar"])

    def test_invalid_frames_raise(self):
        for bad in (0, 4, -1, 2.0, "3", True):
            with self.assertRaises(ValueError):
                _run(frames=bad)

    def test_no_clipping_and_no_instant_bounce(self):
        for m in dg.MATERIAL_PROFILES:
            for g in ("realistic", "stylized", "cel"):
                for speed in (0.5, 6.0, 40.0):
                    res = _run(m, genre=g, impact_speed=speed, deformation_scale=2.0)
                    self.assertTrue(res["no_clipping"], (m, g, speed))
                    self.assertTrue(res["no_instant_bounce"], (m, g, speed))
                    self.assertLess(res["effective_strain"], 1.0)
                    self.assertLess(res["peak_compression_m"], res["patch_thickness_m"])

    def test_volume_preserved_everywhere(self):
        for m in dg.MATERIAL_PROFILES:
            for g in ("realistic", "stylized", "cel"):
                res = _run(m, genre=g, impact_speed=12.0)
                self.assertLess(res["volume_preservation_error"], 1e-5, (m, g))


class MaterialBehaviorTests(unittest.TestCase):
    def test_plastic_emits_cumulative_damage_scar(self):
        for m in dg.PLASTIC_MATERIALS:
            res = _run(m, contact_point=(0.4, 1.1, 2.0))
            self.assertTrue(res["emits_persistent_scar"], m)
            scar = res["persistent_scar"]
            self.assertIsNotNone(scar, m)
            self.assertEqual(scar["mode"], "cumulative_damage", m)
            self.assertTrue(scar["persistent"], m)
            self.assertTrue(scar["carry_to_next_shot"], m)
            self.assertEqual(scar["host_material"], m)
            self.assertIn(scar["pattern"], sd.DECAL_PATTERNS, m)
            self.assertIn(scar["surface_type"], sd.SURFACE_TYPES, m)
            self.assertEqual(scar["position"], [0.4, 1.1, 2.0], m)
            self.assertEqual(scar["normal"], list(SHUTTER_N), m)
            self.assertGreater(scar["residual_depth_m"], 0.0, m)
            self.assertAlmostEqual(scar["residual_depth_m"], res["residual_compression_m"])
            self.assertGreater(scar["size_m"], 0.0, m)

    def test_elastic_emits_no_scar(self):
        for m in dg.ELASTIC_MATERIALS:
            res = _run(m)
            self.assertFalse(res["emits_persistent_scar"], m)
            self.assertIsNone(res["persistent_scar"], m)

    def test_elastic_recovery_within_2_to_6_frames(self):
        lo, hi = dg.RECOVERY_FRAME_RANGE
        for m in dg.ELASTIC_MATERIALS:
            for g in ("realistic", "stylized", "cel"):
                for speed in (0.1, 3.0, 12.0):
                    res = _run(m, genre=g, impact_speed=speed)
                    self.assertEqual(res["recovery_frames"], [lo, hi], m)
                    rf = res["recovery_frame"]
                    self.assertEqual(res["recovers_by_frame"], rf, m)
                    self.assertIsInstance(rf, int, m)
                    self.assertGreaterEqual(rf, lo, (m, g, speed))
                    self.assertLessEqual(rf, hi, (m, g, speed))
                    self.assertGreaterEqual(rf, res["overlap_frame_count"], (m, g, speed))

    def test_plastic_never_recovers(self):
        for m in dg.PLASTIC_MATERIALS:
            res = _run(m)
            self.assertEqual(res["recovery_frames"], [0, 0])
            self.assertIsNone(res["recovery_frame"])
            self.assertIsNone(res["recovers_by_frame"])

    def test_higher_speed_deeper_deformation_monotonic(self):
        prev = -1.0
        for speed in (1.0, 3.0, 6.0, 12.0, 30.0):
            res = _run("concrete", genre="cel", impact_speed=speed, deformation_scale=3.0)
            self.assertGreaterEqual(res["peak_compression_m"], prev)
            prev = res["peak_compression_m"]
        self.assertGreater(prev, 0.0)

    def test_deformation_scale_zero_means_no_deformation(self):
        for m in dg.MATERIAL_PROFILES:
            res = _run(m, deformation_scale=0.0)
            self.assertEqual(res["effective_strain"], 0.0)
            self.assertEqual(res["peak_compression_m"], 0.0)
            self.assertEqual(res["peak_bulge_m"], 0.0)
            self.assertFalse(res["emits_persistent_scar"], m)
            self.assertIsNone(res["persistent_scar"], m)

    def test_impact_speed_zero_means_no_deformation(self):
        for m in dg.MATERIAL_PROFILES:
            res = _run(m, impact_speed=0.0)
            self.assertEqual(res["speed_factor"], 0.0)
            self.assertEqual(res["peak_compression_m"], 0.0)
            self.assertFalse(res["emits_persistent_scar"], m)

    def test_deformation_scale_scales_linearly_until_cap(self):
        a = _run("skin_muscle", genre="cel", deformation_scale=0.5)
        b = _run("skin_muscle", genre="cel", deformation_scale=1.0)
        self.assertAlmostEqual(a["effective_strain"] * 2, b["effective_strain"], places=5)

    def test_speed_factor_capped(self):
        res = _run(impact_speed=6.0)
        self.assertAlmostEqual(res["speed_factor"], 1.0)
        res_fast = _run(impact_speed=100.0)
        self.assertAlmostEqual(res_fast["speed_factor"], dg.MAX_SPEED_FACTOR)

    def test_geometry_scales_with_radius_and_thickness(self):
        base = _run("concrete", genre="cel", contact_radius_m=0.2)
        wider = _run("concrete", genre="cel", contact_radius_m=0.4)
        self.assertAlmostEqual(wider["peak_bulge_m"], base["peak_bulge_m"] * 2, places=5)
        self.assertAlmostEqual(wider["peak_compression_m"], base["peak_compression_m"] * 2, places=5)
        thin = _run("concrete", genre="cel", contact_radius_m=0.2, patch_thickness_m=0.1)
        self.assertAlmostEqual(thin["peak_compression_m"], base["peak_compression_m"] * 0.5, places=5)
        self.assertAlmostEqual(thin["peak_bulge_m"], base["peak_bulge_m"], places=5)

    def test_explicit_tangent_is_orthogonalized(self):
        res = _run(tangent=(1.0, 0.0, 0.5))
        t = res["tangent"]
        self.assertAlmostEqual(t[0] ** 2 + t[1] ** 2 + t[2] ** 2, 1.0, places=5)
        self.assertAlmostEqual(sum(a * b for a, b in zip(t, res["normal"])), 0.0, places=5)
        with self.assertRaises(ValueError):
            _run(tangent=(0.0, 0.0, -2.0))  # normal 과 평행

    def test_normal_is_normalized(self):
        res = _run(normal=(0.0, 0.0, -5.0))
        self.assertEqual(res["normal"], [0.0, 0.0, -1.0])
        self.assertEqual(res["overlap_frames"][0]["compression_vector"], [0.0, 0.0, res["peak_compression_m"]])

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValueError):
            _run(normal=(0.0, 0.0, 0.0))
        with self.assertRaises(ValueError):
            _run(normal=(0.0, 1.0))
        with self.assertRaises(ValueError):
            _run(contact_point=(1.0, 2.0))
        with self.assertRaises(ValueError):
            _run(impact_speed=-1.0)
        with self.assertRaises(ValueError):
            _run(deformation_scale=-0.1)
        with self.assertRaises(ValueError):
            _run(contact_radius_m=0.0)
        with self.assertRaises(ValueError):
            _run(patch_thickness_m=-0.1)
        with self.assertRaises(ValueError):
            _run(scar_size_m=0.0)
        for bad in (float("nan"), float("inf"), True, "6.0"):
            with self.assertRaises(ValueError):
                _run(impact_speed=bad)

    def test_deterministic_and_json_safe(self):
        a = _run("wood", genre="cel")
        b = _run("wood", genre="cel")
        self.assertEqual(a, b)
        text = json.dumps(a, ensure_ascii=False, sort_keys=True)
        self.assertEqual(json.loads(text), a)


class GuideTableTests(unittest.TestCase):
    def test_guide_table_json_safe_and_complete(self):
        table = dg.guide_table()
        json.dumps(table)
        self.assertEqual(table["schema"], dg.SCHEMA)
        self.assertEqual(set(table["materials"]), set(dg.MATERIAL_PROFILES))
        self.assertEqual(set(table["genre_caps"]), set(dg.DEFORMATION_GENRE_CAPS))
        self.assertIn("metal_shutter", table["plastic_materials"])
        self.assertIn("skin_muscle", table["elastic_materials"])
        self.assertEqual([s["phase"] for s in table["overlap_steps"]],
                         ["local_compression", "tangential_bulge", "follow_through"])
        self.assertEqual(len(table["overlap_steps"]), 3)

    def test_guide_table_is_a_copy(self):
        t = dg.guide_table()
        t["materials"]["metal_shutter"]["base_strain"] = 123.0
        t["genre_caps"]["cel"]["max_compression"] = 0.99
        self.assertNotEqual(dg.MATERIAL_PROFILES["metal_shutter"]["base_strain"], 123.0)
        self.assertNotEqual(dg.DEFORMATION_GENRE_CAPS["cel"]["max_compression"], 0.99)


class DecalIntegrationTests(unittest.TestCase):
    def _shutter_system(self):
        surf = sd.Surface("alley_shutter", "shutter", (0.2, 1.3, 2.0), SHUTTER_N)
        return sd.DecalSystem(surfaces=[surf])

    def test_plastic_scar_becomes_persistent_bound_decal(self):
        res = _run("metal_shutter", contact_point=(0.2, 1.3, 2.0))
        opts = dg.suggest_decal(res, "alley_shutter", shot_id="s01")
        self.assertIsNotNone(opts)
        self.assertTrue(opts["persistent"])
        self.assertEqual(opts["host_id"], "alley_shutter")
        self.assertEqual(opts["surface_type"], "shutter")
        self.assertEqual(opts["shot_id"], "s01")
        self.assertIn(opts["pattern"], sd.DECAL_PATTERNS)
        system = self._shutter_system()
        decal = system.add(opts)
        self.assertFalse(decal.unbound)
        self.assertTrue(decal.persistent)
        self.assertEqual(len(system.pinned), 1)
        self.assertEqual(system.unbound, [])
        # 영구 데칼은 시간이 지나도 남는다
        system.update(100.0)
        self.assertEqual(len(system.pinned), 1)

    def test_elastic_has_no_decal_options(self):
        res = _run("skin_muscle", normal=FLOOR_N, contact_point=(0.0, 0.0, 1.0))
        self.assertIsNone(dg.suggest_decal(res, "alley_floor"))

    def test_suggest_decal_overrides_and_validation(self):
        res = _run("concrete", contact_point=(0.2, 1.3, 2.0))
        opts = dg.suggest_decal(res, "alley_shutter", size_m=0.4, opacity=0.8)
        self.assertEqual(opts["size"], 0.4)
        self.assertAlmostEqual(opts["opacity"], 0.8)
        self.assertEqual(opts["surface_type"], "wall")
        with self.assertRaises(ValueError):
            dg.suggest_decal(res, "")
        with self.assertRaises(ValueError):
            dg.suggest_decal(res, None)
        with self.assertRaises(ValueError):
            dg.suggest_decal(res, "alley_shutter", size_m=0.0)
        with self.assertRaises(ValueError):
            dg.suggest_decal({"schema": "other"}, "alley_shutter")
        with self.assertRaises(ValueError):
            dg.suggest_decal(None, "alley_shutter")

    def test_off_surface_scar_is_unbound_not_faked(self):
        # 접촉점이 등록된 셔터 평면에서 벗어나면 DecalSystem 이 물리 바인딩을 거부한다.
        res = _run("metal_shutter", contact_point=(0.2, 1.3, 0.5))
        opts = dg.suggest_decal(res, "alley_shutter")
        system = self._shutter_system()
        with self.assertRaises(sd.UnboundDecalError):
            system.add(opts)
        self.assertEqual(len(system.pinned), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
