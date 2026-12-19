#!/usr/bin/env python3
"""Tests for action_blocking (실사 액션 블로킹 린트·컴파일, 2026-12-19) and
its timeline_compile / compile_prompt wiring.

Run: python3 test_action_blocking.py   (vendor 불필요)
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import action_blocking as ab  # noqa: E402
from prompt_compile import compile_prompt, timeline_compile  # noqa: E402


def good_decl():
    return {
        "layout": "diagonal_3q",
        "cast": [
            {"id": "minsu", "faction": "ally", "lane": "left",
             "at": [-1.6, 0.2], "facing": "outward", "weapon": "pistol",
             "off_hand": "off-hand tucked at chest",
             "silhouette": "light gray dress shirt, charcoal slacks",
             "colors": ["#C9C9C9"]},
            {"id": "taeho", "faction": "ally", "lane": "center",
             "facing": "outward", "weapon": "greatsword",
             "silhouette": "faded navy work vest, beige pants",
             "colors": ["#3A4A6B"]},
            {"id": "sujin", "faction": "ally", "lane": "right",
             "facing": "outward", "weapon": "twin_swords",
             "silhouette": "charcoal hoodie, white sneakers",
             "colors": ["#5A5A5A"]},
            {"id": "zombie_fl", "faction": "enemy", "zone": "foreground_left",
             "silhouette": "dark gray ragged silhouette",
             "colors": ["#1E1E1E"]},
            {"id": "zombie_mr", "faction": "enemy", "zone": "midground_right",
             "silhouette": "black tattered silhouette",
             "colors": ["#101010"]},
        ],
        "actions": [
            {"actor": "taeho", "verb": "kick", "target": "zombie_fl",
             "range": "melee",
             "contact": {"part": "sole -> chest", "distance_m": 0.8},
             "causation": {"contact_part": "sole -> chest",
                           "force_dir": "backward",
                           "collapse": "flat on back"}},
            {"actor": "minsu", "verb": "shoot", "target": "zombie_mr",
             "range": "ranged", "off_hand": "off-hand tucked at chest",
             "line": "over sujin's shoulder"},
        ],
        "movements": [
            {"actor": "sujin", "kind": "lane_change", "from": "right",
             "to": "center", "t_start": 2.6, "t_end": 4.0,
             "path": "behind taeho"},
        ],
    }


def failing(result, severity=None):
    return [x for x in result["lint"] if not x["ok"]
            and (severity is None or x["severity"] == severity)]


def rules(result, severity=None):
    return [x["rule"] for x in failing(result, severity)]


def seg(a, b, motion="걸음", **kw):
    s = {"t_start": a, "t_end": b, "subject": "세 주연",
         "scene": "밤 도심", "motion": motion, "spatial": "화면 중앙",
         "camera": {"lens_mm": 35, "move": "고정"}, "transition": "hard_cut"}
    s.update(kw)
    return s


class TestValidateGood(unittest.TestCase):
    def test_good_declaration_passes_clean(self):
        r = ab.validate_blocking(good_decl())
        self.assertTrue(r["passed"], failing(r))
        self.assertEqual(failing(r), [])
        self.assertEqual(r["tool"], "action_blocking")
        self.assertEqual(r["schema"], "verdict/1")
        self.assertEqual(r["cast_count"], 5)
        self.assertEqual(r["action_count"], 2)
        self.assertEqual(r["movement_count"], 1)
        self.assertTrue(r["faction_contrast"]["checked"])
        self.assertTrue(r["faction_contrast"]["ok"])

    def test_not_a_dict_fails(self):
        r = ab.validate_blocking("nope")
        self.assertFalse(r["passed"])
        self.assertIn("blocking_format", rules(r))


class TestFigureLock(unittest.TestCase):
    def test_missing_lane_and_at_fails(self):
        d = good_decl()
        d["cast"][0].pop("lane")
        d["cast"][0].pop("at")
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_figure_lock", rules(r, "error"))

    def test_missing_facing_fails(self):
        d = good_decl()
        d["cast"][1].pop("facing")
        self.assertIn("blocking_figure_lock",
                      rules(ab.validate_blocking(d), "error"))

    def test_enemy_needs_zone_or_at(self):
        d = good_decl()
        d["cast"][3].pop("zone")
        self.assertIn("blocking_figure_lock",
                      rules(ab.validate_blocking(d), "error"))

    def test_lane_collision(self):
        d = good_decl()
        d["cast"][1]["lane"] = "left"   # taeho joins minsu's left lane
        r = ab.validate_blocking(d)
        self.assertIn("blocking_lane_collision", rules(r, "error"))
        # explicit at separation resolves it
        d2 = good_decl()
        d2["cast"][1]["lane"] = "left"
        d2["cast"][1]["at"] = [-2.4, 1.2]
        self.assertNotIn("blocking_lane_collision",
                         rules(ab.validate_blocking(d2), "error"))
        # a declared lane_change resolves it too
        d3 = good_decl()
        d3["cast"][1]["lane"] = "left"
        d3["movements"].append({"actor": "taeho", "kind": "lane_change",
                                "from": "left", "to": "center",
                                "t_start": 0.0, "t_end": 1.0, "path": "arc"})
        self.assertNotIn("blocking_lane_collision",
                         rules(ab.validate_blocking(d3), "error"))


class TestLayout(unittest.TestCase):
    def test_missing_layout_only_warns(self):
        d = good_decl()
        d.pop("layout")
        r = ab.validate_blocking(d)
        self.assertTrue(r["passed"])
        self.assertIn("blocking_layout_missing", rules(r, "warning"))

    def test_plane_split_is_error(self):
        for bad in ("plane_split", "front=ally, back=enemy",
                    "front_back", "front/back split"):
            with self.subTest(layout=bad):
                d = good_decl()
                d["layout"] = bad
                r = ab.validate_blocking(d)
                self.assertFalse(r["passed"])
                self.assertIn("blocking_layout_plane_split", rules(r, "error"))

    def test_diagonal_layout_ok(self):
        for ok in ("diagonal_3q", "three-quarter", "diagonal"):
            d = good_decl()
            d["layout"] = ok
            self.assertTrue(ab.validate_blocking(d)["passed"])


class TestMovement(unittest.TestCase):
    def test_unannounced_weave_action_fails(self):
        d = good_decl()
        d["actions"].append({"actor": "taeho", "verb": "dart_behind",
                             "target": "zombie_fl"})
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_move_unannounced", rules(r, "error"))
        # sujin already has a declared lane_change -> a weave for sujin passes
        d2 = good_decl()
        d2["actions"].append({"actor": "sujin", "verb": "weave",
                              "target": "zombie_fl"})
        self.assertTrue(ab.validate_blocking(d2)["passed"])

    def test_declared_cross_movement_allows_weave(self):
        d = good_decl()
        d["movements"].append({"actor": "taeho", "kind": "weave",
                               "from": "center", "to": "left",
                               "t_start": 4.0, "t_end": 5.5,
                               "path": "front arc"})
        d["actions"].append({"actor": "taeho", "verb": "weave",
                             "target": "zombie_fl"})
        self.assertTrue(ab.validate_blocking(d)["passed"])

    def test_movement_needs_path_and_time(self):
        d = good_decl()
        d["movements"][0].pop("path")
        d["movements"][0]["t_end"] = 1.0   # t_end < t_start
        r = ab.validate_blocking(d)
        self.assertIn("blocking_move_unannounced", rules(r, "error"))

    def test_movement_actor_must_be_in_cast(self):
        d = good_decl()
        d["movements"][0]["actor"] = "ghost"
        self.assertIn("blocking_move_unannounced",
                      rules(ab.validate_blocking(d), "error"))


class TestRangeAndTarget(unittest.TestCase):
    def test_melee_distance_outside_band_fails(self):
        d = good_decl()
        d["actions"][0]["contact"]["distance_m"] = 2.0
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_melee_range", rules(r, "error"))

    def test_melee_without_contact_fails(self):
        d = good_decl()
        d["actions"][0].pop("contact")
        self.assertIn("blocking_melee_range",
                      rules(ab.validate_blocking(d), "error"))

    def test_melee_distance_at_band_edges_ok(self):
        for dist in (0.5, 1.0):
            d = good_decl()
            d["actions"][0]["contact"]["distance_m"] = dist
            self.assertTrue(ab.validate_blocking(d)["passed"], dist)

    def test_unknown_target_fails(self):
        d = good_decl()
        d["actions"][0]["target"] = "zombie_ghost"
        r = ab.validate_blocking(d)
        self.assertIn("blocking_target_unknown", rules(r, "error"))

    def test_ranged_missing_target_fails(self):
        d = good_decl()
        d["actions"][1].pop("target")
        self.assertIn("blocking_friendly_fire",
                      rules(ab.validate_blocking(d), "error"))


class TestFaction(unittest.TestCase):
    def test_ally_targets_ally_fails(self):
        d = good_decl()
        d["actions"][1] = {"actor": "minsu", "verb": "shoot",
                           "target": "taeho", "range": "ranged",
                           "off_hand": "off-hand tucked at chest"}
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_friendly_fire", rules(r, "error"))

    def test_legacy_duel_without_faction_passes(self):
        # faction 미선언 결투(기존 씬)는 깨지지 않는다
        d = {"layout": "diagonal_3q",
             "cast": [{"id": "a", "lane": "left", "facing": "outward"},
                      {"id": "b", "lane": "right", "facing": "outward"}],
             "actions": [{"actor": "a", "verb": "strike", "target": "b",
                          "range": "melee",
                          "contact": {"part": "blade", "distance_m": 0.9}}]}
        r = ab.validate_blocking(d)
        self.assertTrue(r["passed"], failing(r))
        self.assertNotIn("blocking_friendly_fire", rules(r))

    def test_enemy_vs_enemy_duel_passes(self):
        d = {"layout": "diagonal_3q",
             "cast": [{"id": "a", "faction": "enemy", "zone": "foreground_left"},
                      {"id": "b", "faction": "enemy", "zone": "foreground_right"}],
             "actions": [{"actor": "a", "verb": "strike", "target": "b",
                          "range": "melee",
                          "contact": {"part": "blade", "distance_m": 0.9}}]}
        self.assertTrue(ab.validate_blocking(d)["passed"])

    def test_ally_facing_ally_fails(self):
        d = good_decl()
        d["cast"][0]["facing"] = "taeho"
        r = ab.validate_blocking(d)
        self.assertIn("blocking_friendly_fire", rules(r, "error"))
        d2 = good_decl()
        d2["cast"][0]["facing"] = "inward"
        self.assertIn("blocking_friendly_fire",
                      rules(ab.validate_blocking(d2), "error"))

    def test_firing_over_own_back_fails(self):
        d = good_decl()
        d["actions"][1]["line"] = "behind_self"
        self.assertIn("blocking_friendly_fire",
                      rules(ab.validate_blocking(d), "error"))

    def test_faction_contrast_missing_silhouette_warns(self):
        d = good_decl()
        for c in d["cast"]:
            if c["faction"] == "enemy":
                c.pop("silhouette")
        r = ab.validate_blocking(d)
        self.assertTrue(r["passed"])  # warning only
        self.assertIn("blocking_faction_contrast", rules(r, "warning"))

    def test_faction_contrast_shared_silhouette_or_colour_fails(self):
        d = good_decl()
        d["cast"][3]["silhouette"] = d["cast"][0]["silhouette"]
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_faction_contrast", rules(r, "error"))
        d2 = good_decl()
        d2["cast"][3]["colors"] = ["#C9C9C9"]
        r2 = ab.validate_blocking(d2)
        self.assertFalse(r2["passed"])
        self.assertIn("blocking_faction_contrast", rules(r2, "error"))

    def test_single_faction_scene_skips_contrast(self):
        d = good_decl()
        d["cast"] = [c for c in d["cast"] if c["faction"] == "ally"]
        d["actions"] = []
        r = ab.validate_blocking(d)
        self.assertTrue(r["passed"], failing(r))
        self.assertFalse(r["faction_contrast"]["checked"])
        self.assertNotIn("blocking_faction_contrast", rules(r))


class TestCausationAndExaggeration(unittest.TestCase):
    def test_knockdown_without_triad_fails(self):
        d = good_decl()
        d["actions"][0].pop("causation")
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_physics_causation", rules(r, "error"))

    def test_partial_causation_names_missing_beat(self):
        d = good_decl()
        d["actions"][0]["causation"] = {"force_dir": "backward"}
        r = ab.validate_blocking(d)
        issue = next(x for x in failing(r)
                     if x["rule"] == "blocking_physics_causation")
        self.assertIn("without collapse/avoid pose", issue["detail"])
        self.assertNotIn("without contact part", issue["detail"])
        self.assertNotIn("without force direction", issue["detail"])

    def test_exaggeration_trigger_warns(self):
        d = good_decl()
        d["actions"][0]["effect"] = "orange sparks off the asphalt"
        r = ab.validate_blocking(d)
        self.assertTrue(r["passed"])  # warning only
        self.assertIn("blocking_exaggeration_trigger", rules(r, "warning"))


class TestOffHand(unittest.TestCase):
    def test_shoot_without_pin_fails(self):
        d = good_decl()
        d["actions"][1].pop("off_hand")
        d["cast"][0].pop("off_hand")
        r = ab.validate_blocking(d)
        self.assertFalse(r["passed"])
        self.assertIn("blocking_offhand_unpinned", rules(r, "error"))

    def test_two_handed_grip_pins(self):
        d = good_decl()
        d["cast"][0]["off_hand"] = "two-handed pistol grip"
        d["actions"][1].pop("off_hand")   # falls back to cast pin
        self.assertTrue(ab.validate_blocking(d)["passed"])

    def test_firearm_cast_requires_pin(self):
        d = good_decl()
        d["cast"][0].pop("off_hand")
        r = ab.validate_blocking(d)
        self.assertIn("blocking_offhand_unpinned", rules(r, "error"))

    def test_grapple_without_target_distance_fails(self):
        d = good_decl()
        d["actions"].append({"actor": "minsu", "verb": "grapple",
                             "target": "zombie_fl",
                             "contact": {"part": "wrist"}})
        r = ab.validate_blocking(d)
        self.assertIn("blocking_offhand_unpinned", rules(r, "error"))
        # with target contact it passes
        d2 = good_decl()
        d2["actions"].append({"actor": "minsu", "verb": "grapple",
                              "target": "zombie_fl",
                              "contact": {"part": "wrist", "distance_m": 0.7}})
        self.assertTrue(ab.validate_blocking(d2)["passed"], failing(
            ab.validate_blocking(d2)))

    def test_grapple_shoot_mixed_action_fails(self):
        d = good_decl()
        d["actions"].append({"actor": "minsu", "verb": "wrist_twist_shoot",
                             "target": "zombie_fl", "range": "ranged",
                             "off_hand": "off-hand tucked at chest"})
        r = ab.validate_blocking(d)
        self.assertIn("blocking_offhand_unpinned", rules(r, "error"))


class TestTextLint(unittest.TestCase):
    ZOMBIE_TEXT = (
        "taeho sweeps his greatsword in a wide arc that throws orange sparks "
        "off the wet asphalt, sujin ducks under the sweep and darts behind "
        "his back, minsu steps over her low crouch, twists a zombie's wrist "
        "krav maga style, elbows it and fires a point-blank pistol shot with "
        "a bright muzzle flash and a spinning brass casing; centre to "
        "screen-right, trio weaving past each other; taeho cross-guards his "
        "greatsword like a gladiator shield to shove the front rank back")

    CLEAN_TEXT = (
        "taeho drives his boot sole into zombie_fl's chest, force backward — "
        "zombie_fl collapses flat on its back at 0.8 m contact. minsu fires "
        "a compact 9mm pistol at zombie_mr from a clear line, two-handed "
        "pistol grip, brief crisp muzzle pop, black liquid splash")

    def test_zombie_text_catches_all_families(self):
        r = ab.lint_action_text(self.ZOMBIE_TEXT)
        self.assertFalse(r["passed"])
        got = {x["rule"] for x in failing(r)}
        self.assertIn("blocking_prompt_weave", got)
        self.assertIn("blocking_prompt_melee_range", got)
        self.assertIn("blocking_prompt_exaggeration", got)
        self.assertIn("blocking_prompt_physics_causation", got)
        self.assertIn("blocking_prompt_offhand", got)

    def test_clean_text_passes(self):
        r = ab.lint_action_text(self.CLEAN_TEXT)
        self.assertTrue(r["passed"], failing(r))
        self.assertEqual(failing(r), [])

    def test_declared_movement_allows_weave(self):
        decl = {"movements": [{"actor": "sujin", "kind": "weave",
                               "path": "front arc", "t_start": 1.0,
                               "t_end": 2.0}]}
        r = ab.lint_action_text("the trio weaving past each other", declaration=decl)
        weave = [x for x in r["lint"] if x["rule"] == "blocking_prompt_weave"]
        self.assertTrue(weave and all(x["ok"] for x in weave))

    def test_declared_cast_pin_allows_shooting(self):
        decl = {"cast": [{"id": "minsu", "faction": "ally",
                          "off_hand": "off-hand tucked at chest"}]}
        r = ab.lint_action_text("minsu fires a pistol shot at the enemy",
                                declaration=decl)
        self.assertNotIn("blocking_prompt_offhand", rules(r))

    def test_depth_plane_split_warns(self):
        r = ab.lint_action_text("front=three survivors, back=zombie horde")
        self.assertIn("blocking_prompt_depth_plane", rules(r, "warning"))
        self.assertTrue(r["passed"])  # warning only

    def test_cast_name_friendly_fire(self):
        r = ab.lint_action_text("minsu aims at taeho",
                                cast_names=["minsu", "taeho", "sujin"])
        self.assertIn("blocking_prompt_friendly_fire", rules(r))

    def test_grapple_and_shoot_mixed_sentence(self):
        r = ab.lint_action_text(
            "minsu twists the wrist and fires a point-blank shot")
        self.assertIn("blocking_prompt_offhand", rules(r, "error"))

    def test_empty_grab_air(self):
        r = ab.lint_action_text("minsu reaches and grabs at nothing")
        self.assertIn("blocking_prompt_offhand", rules(r, "error"))


class TestCompile(unittest.TestCase):
    def test_compile_emits_canonical_fragments(self):
        out = ab.compile_blocking(good_decl())
        text = "\n".join(out["prompt_fragments"])
        self.assertEqual(out["schema"], "blocking-compile/1")
        self.assertIn("three-quarter diagonal staging", text)
        self.assertIn("blocking cast (ally, locked): minsu", text)
        self.assertIn("facing outward away from the other survivors", text)
        self.assertIn("faction contrast (locked)", text)
        self.assertIn("declared movement (only this move may cross): sujin", text)
        self.assertIn("off-hand locked (off-hand tucked at chest)", text)
        self.assertIn("sole -> chest", text)
        self.assertIn("force backward, then flat on back", text)
        self.assertIn("brief crisp muzzle pop", text)
        self.assertIn("black liquid splash", text)
        self.assertIn("no sparks, no spinning brass casing", text)

    def test_compile_drops_exaggeration_and_unknown_verb(self):
        d = good_decl()
        d["actions"].append({"actor": "sujin", "verb": "backflip",
                             "target": "zombie_fl"})
        d["actions"][0]["effect"] = "orange sparks"
        out = ab.compile_blocking(d)
        losses = out["unsupported"]
        self.assertTrue(any(u["loss"] == "dropped" and "orange sparks" in u["reason"]
                            for u in losses))
        self.assertTrue(any(u["loss"] == "dropped" and u["value"] == "backflip"
                            for u in losses))

    def test_compile_drops_plane_split_layout(self):
        d = good_decl()
        d["layout"] = "front_back"
        out = ab.compile_blocking(d)
        self.assertTrue(any(u["source"] == "blocking.layout"
                            and u["loss"] == "dropped"
                            for u in out["unsupported"]))
        self.assertNotIn("three-quarter diagonal staging",
                         "\n".join(out["prompt_fragments"]))

    def test_compile_not_dict_raises(self):
        with self.assertRaises(TypeError):
            ab.compile_blocking([])


class TestTimelineIntegration(unittest.TestCase):
    def test_timeline_clean_with_blocking_passes(self):
        spec = {"stage": "execute",
                "blocking": good_decl(),
                "segments": [seg(0, 4, motion="minsu fires at zombie_mr, "
                             "two-handed pistol grip, brief crisp muzzle pop")]}
        r = timeline_compile(spec)
        self.assertTrue(r["passed"], r["errors"])
        self.assertIn("blocking", r)
        self.assertTrue(r["blocking"]["validate"]["passed"])
        text = "\n".join(r["prompt_fragments"])
        self.assertIn("three-quarter diagonal staging", text)
        self.assertIn("brief crisp muzzle pop", text)
        self.assertIn("블로킹(레인·방향·접촉 거리·진영)", r["checklist"][0]["check"])

    def test_timeline_weave_text_blocks_execute_warns_explore(self):
        bad = "sujin darts behind taeho's back while the trio weaving past each other"
        r = timeline_compile({"stage": "execute",
                              "segments": [seg(0, 4, motion=bad)]})
        self.assertFalse(r["passed"])
        self.assertIn("blocking_prompt_weave", {e["rule"] for e in r["errors"]})
        r2 = timeline_compile({"stage": "explore",
                               "segments": [seg(0, 4, motion=bad)]})
        self.assertTrue(r2["passed"])
        self.assertIn("blocking_prompt_weave",
                      {w["rule"] for w in r2["warnings"]})

    def test_timeline_bad_blocking_declaration_fails(self):
        d = good_decl()
        d["actions"][1]["target"] = "taeho"   # ally -> ally
        r = timeline_compile({"stage": "execute", "blocking": d,
                              "segments": [seg(0, 4)]})
        self.assertFalse(r["passed"])
        self.assertIn("blocking_friendly_fire",
                      {e["rule"] for e in r["errors"]})
        self.assertFalse(r["blocking"]["validate"]["passed"])

    def test_declared_movement_suppresses_timeline_weave(self):
        d = good_decl()
        d["movements"].append({"actor": "sujin", "kind": "weave",
                               "path": "front arc", "t_start": 1.0,
                               "t_end": 2.0})
        r = timeline_compile({"stage": "execute", "blocking": d,
                              "segments": [seg(0, 4, motion=
                                               "sujin weaving past taeho")]})
        self.assertTrue(r["passed"], r["errors"])

    def test_compile_prompt_blocking_key(self):
        out = compile_prompt({"blocking": good_decl(),
                              "subject": "세 주연"})
        text = "\n".join(out["prompt_fragments"])
        self.assertTrue(text.startswith("세 주연"))
        self.assertIn("three-quarter diagonal staging", text)
        self.assertIn("black liquid splash", text)
        self.assertIn("blocking_compile", out)
        self.assertTrue(out["blocking_compile"]["validate"]["passed"])
        # non-dict blocking recorded as dropped, not silently ignored
        out2 = compile_prompt({"blocking": "nope"})
        self.assertTrue(any(u["source"] == "blocking" and u["loss"] == "dropped"
                            for u in out2["unsupported"]))

    def test_determinism(self):
        a = ab.validate_blocking(good_decl())
        b = ab.validate_blocking(copy.deepcopy(good_decl()))
        self.assertEqual(a, b)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(
        sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.wasSuccessful():
        print(f"ALL PASS ({result.testsRun} tests)")
        sys.exit(0)
    sys.exit(1)
