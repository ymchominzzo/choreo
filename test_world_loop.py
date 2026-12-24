#!/usr/bin/env python3
"""Tests for world_loop.py (multi-shot world-state loop & chokepoint control)
and server.py's `choreo_world_loop_validate` MCP tool.

Run:
    python3 test_world_loop.py
    python3 -S test_world_loop.py      # pure stdlib path (no site-packages)

The server-wrapper tests need the optional `mcp` package and are skipped
cleanly when it is absent. Optional story-integrity interop tests are skipped
unless `story_integrity` is importable.
"""
import copy
import importlib.util
import json
import math
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import world_loop as wl  # noqa: E402

HAS_MCP = importlib.util.find_spec("mcp") is not None
HAS_STORY_INTEGRITY = importlib.util.find_spec("story_integrity") is not None

ALLOWED_BEAT_KEYS = {
    "beat_id", "kind", "escalation", "phase_shift", "plant", "payoff",
    "major_hit", "decisive_clash", "stillness", "ending_hook", "aftermath",
    "consequence",
}
FORBIDDEN_BEAT_TOKENS = ("camera", "lens", "hex", "color", "colour", "db",
                         "hz", "frame", "fps", "resolution", "pixel", "fov")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _enemies(positions, start=1):
    return {
        f"e{start + i:02d}": wl.make_entity(pos, role="enemy", hp_state="ok")
        for i, pos in enumerate(positions)
    }


def _hero_state(enemy_positions, reserve=None, hero_pos=(0.0, 0.0, 0.0)):
    entities = {"hero": wl.make_entity(hero_pos, role="protagonist",
                                       weapon="straight_sword")}
    entities.update(_enemies(enemy_positions))
    return wl.WorldState(entities=entities,
                         reserve_enemy_ids=list(reserve or []))


def build_demo_initial_state():
    """6샷 골목 난투: 적 12명(활성 8 + 예비 4), 폭 3.0m 골목."""
    return wl.WorldState(
        entities={
            "hero": wl.make_entity((0.0, 0.0, 0.0), role="protagonist",
                                   weapon="straight_sword"),
            "e01": wl.make_entity((0.0, 0.0, 0.9), 180.0),
            "e02": wl.make_entity((0.8, 0.0, 0.5), 210.0),
            "e03": wl.make_entity((-0.8, 0.0, 0.5), 150.0),
            "e04": wl.make_entity((1.3, 0.0, 1.7), 210.0),
            "e05": wl.make_entity((-1.3, 0.0, 1.7), 150.0),
            "e06": wl.make_entity((0.0, 0.0, 2.6), 180.0),
            "e07": wl.make_entity((0.9, 0.0, 2.4), 200.0),
            "e08": wl.make_entity((-0.9, 0.0, 2.4), 160.0),
        },
        reserve_enemy_ids=["e09", "e10", "e11", "e12"],
    )


def demo_shots():
    """현실적 6샷 좁은 골목 난투 루프."""
    return [
        wl.ShotStep("s01_alley_wide", 3.0, events=[
            {"type": "mark", "kind": "broken_shutter", "pos": [1.45, 0.0, 1.2],
             "label": "찢어진 셔터"},
            {"type": "plant", "anchor": "shutter_ledge"},
            {"type": "phase_shift", "step": 1},
            {"type": "move", "entity": "e01", "to": [0.0, 0.0, 0.8]},
        ]),
        wl.ShotStep("s02_first_clash", 2.0, events=[
            {"type": "plant", "anchor": "hero_low_guard"},
            {"type": "hit", "attacker": "hero", "target": "e01",
             "knockback_m": 0.5},
            {"type": "hit", "attacker": "hero", "target": "e02",
             "hp_state": "injured"},
        ]),
        wl.ShotStep("s03_surrounded", 2.0, events=[
            {"type": "phase_shift", "step": 2},
            {"type": "hit", "attacker": "hero", "target": "e03",
             "hp_state": "down"},
            {"type": "mark", "kind": "blood_smear", "pos": [-0.7, 0.0, 0.55]},
            {"type": "hit", "attacker": "e02", "target": "hero",
             "hp_state": "winded"},
        ]),
        wl.ShotStep("s04_calm_breath", 1.5, events=[
            {"type": "stillness"},
            {"type": "payoff", "anchor": "hero_low_guard"},
            {"type": "move", "entity": "e04", "to": [1.2, 0.0, 1.6]},
        ]),
        wl.ShotStep("s05_decisive_clash", 2.5, events=[
            {"type": "phase_shift", "step": 3},
            {"type": "hit", "attacker": "hero", "target": "e02",
             "hp_state": "down", "major": True, "decisive": True,
             "knockback_m": 0.4},
            {"type": "payoff", "anchor": "shutter_ledge"},
            {"type": "mark", "kind": "cracked_floor", "pos": [0.4, 0.0, 0.6]},
            {"type": "move", "entity": "e04", "to": [0.5, 0.0, 0.8]},
        ]),
        wl.ShotStep("s06_ending_hook", 2.5, events=[
            {"type": "hit", "attacker": "hero", "target": "e05",
             "hp_state": "down", "major": True, "knockback_m": 0.3},
            {"type": "move", "entity": "e06", "to": [-0.2, 0.0, 0.9]},
            {"type": "ending_hook"},
        ]),
    ]


def build_demo_loop(preset="alley_bottleneck", shots=None, drop_ending_hook=False):
    loop = wl.WorldLoop(state=build_demo_initial_state(), preset=preset,
                        camera_convention="physical")
    use = copy.deepcopy(shots if shots is not None else demo_shots())
    if drop_ending_hook:
        use[-1].events = [e for e in use[-1].events if e.get("type") != "ending_hook"]
    loop.run(use)
    return loop


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [v for v in value if isinstance(v, str) and v.strip()]
    return []


def _contract_codes(beats):
    """Self-contained mirror of story-integrity v0.3 `check_beat_contract` rules."""
    codes = []
    last_step = None
    planted = {}
    paid = set()
    for idx, beat in enumerate(beats):
        bid = beat.get("beat_id") or f"beat_{idx + 1}"
        kind = (beat.get("kind") or beat.get("function") or "").strip().lower()
        step = None
        for key in ("escalation", "stakes_step", "multiplier", "phase_step"):
            if beat.get(key) is not None:
                step = float(beat[key])
                break
        is_phase = bool(beat.get("phase_shift")) or kind == "phase_shift"
        if step is not None:
            if last_step is not None and step < last_step:
                codes.append("ESCALATION_REGRESSION")
            elif is_phase and last_step is not None and step <= last_step:
                codes.append("PHASE_SHIFT_WITHOUT_STEP")
            last_step = step
        elif is_phase:
            codes.append("PHASE_SHIFT_WITHOUT_STEP")
        # real check processes payoffs before plants inside the same beat
        for name in _as_list(beat.get("payoff")):
            if name not in planted:
                codes.append("ANCHOR_PAYOFF_WITHOUT_PLANT")
            else:
                paid.add(name)
        for name in _as_list(beat.get("plant")):
            planted.setdefault(name, bid)

    for idx, beat in enumerate(beats):
        kind = (beat.get("kind") or beat.get("function") or "").strip().lower()
        is_hit = (bool(beat.get("major_hit")) or bool(beat.get("decisive_hit"))
                  or kind in ("major_hit", "decisive_hit", "impact"))
        if is_hit:
            ending = (bool(beat.get("ending_hook")) or bool(beat.get("ending_cut"))
                      or kind in ("ending_hook", "ending"))
            if not ending:
                nxt = beats[idx + 1] if idx + 1 < len(beats) else None
                nxt_ok = False
                if nxt is not None:
                    nkind = (nxt.get("kind") or nxt.get("function") or "").strip().lower()
                    cons = nxt.get("consequence")
                    nxt_ok = (bool(nxt.get("aftermath")) or bool(nxt.get("consequence"))
                              or bool(nxt.get("recoil"))
                              or nkind in ("aftermath", "consequence", "recoil")
                              or (isinstance(cons, str) and bool(cons.strip())))
                if not nxt_ok:
                    codes.append("MISSING_AFTERMATH")
        is_clash = (bool(beat.get("decisive_clash"))
                    or kind in ("decisive_clash", "clash", "final_exchange"))
        if is_clash:
            prev = beats[idx - 1] if idx > 0 else None
            prev_ok = False
            if prev is not None:
                pkind = (prev.get("kind") or prev.get("function") or "").strip().lower()
                prev_ok = (bool(prev.get("stillness")) or bool(prev.get("silence"))
                           or bool(prev.get("intentional_stillness"))
                           or pkind in ("stillness", "silence", "pause"))
            if not prev_ok:
                codes.append("MISSING_STILLNESS_BEFORE_CLASH")

    for name, _bid in planted.items():
        if name not in paid:
            codes.append("ANCHOR_NEVER_PAID_OFF")
    return codes


def _all_keys(obj):
    keys = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k))
            keys |= _all_keys(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            keys |= _all_keys(v)
    return keys


# ---------------------------------------------------------------------------
# 1. presets — selectable directing conditions (not mandatory global rules)
# ---------------------------------------------------------------------------


class TestDirectingPresets(unittest.TestCase):
    def test_registry_has_four_selectable_presets(self):
        self.assertEqual(set(wl.DIRECTING_PRESETS),
                         {"duel_1v1", "alley_bottleneck", "open_brawl", "unrestricted"})
        self.assertIn("custom", wl.VALID_PRESETS)
        self.assertEqual(wl.PRESET_ALIASES.get("none"), "unrestricted")

    def test_bare_chokepoint_spec_is_unrestricted_by_default(self):
        spec = wl.ChokepointSpec()
        self.assertIsNone(spec.width_m)
        self.assertIsNone(spec.x_min)
        self.assertIsNone(spec.x_max)
        self.assertIsNone(spec.max_simultaneous_360)
        self.assertIsNone(spec.max_front_active)
        self.assertFalse(spec.has_walls)
        self.assertEqual(spec.preset, "custom")

    def test_named_presets_fields(self):
        alley = wl.ChokepointSpec.from_preset("alley_bottleneck")
        self.assertEqual(alley.width_m, 3.0)
        self.assertEqual((alley.x_min, alley.x_max), (-1.5, 1.5))
        self.assertEqual(alley.max_simultaneous_360, 8)
        self.assertEqual(alley.max_front_active, 3)
        self.assertEqual(alley.sector_count, 8)   # 360 / 45°
        self.assertEqual(alley.preset, "alley_bottleneck")

        duel = wl.ChokepointSpec.from_preset("duel_1v1")
        self.assertIsNone(duel.width_m)
        self.assertFalse(duel.has_walls)
        self.assertEqual((duel.max_simultaneous_360, duel.max_front_active), (1, 1))

        open_b = wl.ChokepointSpec.from_preset("open_brawl")
        self.assertIsNone(open_b.width_m)
        self.assertFalse(open_b.has_walls)
        self.assertEqual((open_b.max_simultaneous_360, open_b.max_front_active), (8, 5))

        unre = wl.ChokepointSpec.from_preset("unrestricted")
        self.assertIsNone(unre.width_m)
        self.assertIsNone(unre.max_simultaneous_360)
        self.assertIsNone(unre.max_front_active)
        self.assertFalse(unre.has_walls)

    def test_alias_none_and_from_preset_overrides(self):
        self.assertEqual(wl.normalize_preset("none"), "unrestricted")
        self.assertEqual(wl.normalize_preset("NONE"), "unrestricted")
        self.assertEqual(wl.normalize_preset(""), None)
        self.assertEqual(wl.normalize_preset(None), None)
        self.assertEqual(wl.ChokepointSpec.from_preset("none").preset, "unrestricted")

        # direct fields may refine a preset (custom narrowing)
        s = wl.ChokepointSpec.from_preset("alley_bottleneck", width_m=2.5,
                                         max_front_active=2)
        self.assertEqual((s.x_min, s.x_max), (-1.25, 1.25))
        self.assertEqual(s.max_front_active, 2)
        self.assertEqual(s.max_simultaneous_360, 8)
        self.assertEqual(s.preset, "alley_bottleneck")

        # wall overrides replace the preset's derived width cleanly
        w = wl.ChokepointSpec.from_preset("alley_bottleneck", x_min=0.0, x_max=2.0)
        self.assertEqual(w.width_m, 2.0)
        self.assertEqual((w.x_min, w.x_max), (0.0, 2.0))

        c = wl.ChokepointSpec.from_preset("custom", width_m=4.0,
                                         max_simultaneous_360=4,
                                         max_front_active=2)
        self.assertEqual(c.preset, "custom")
        self.assertEqual((c.x_min, c.x_max), (-2.0, 2.0))
        self.assertEqual(c.max_simultaneous_360, 4)

    def test_invalid_spec_and_preset_values(self):
        with self.assertRaises(ValueError):
            wl.ChokepointSpec.from_preset("bogus")
        with self.assertRaises(ValueError):
            wl.ChokepointSpec.from_preset("alley_bottleneck", nope=1)
        with self.assertRaises(ValueError):
            wl.WorldLoop(preset="bogus")
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(width_m=0)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(width_m=3.0, x_min=-1.0, x_max=1.0)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(x_min=-1.0)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(x_min=2.0, x_max=1.0)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(max_simultaneous_360=-1)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(max_front_active=2.5)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(max_front_active=True)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(angular_sector_deg=0)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(angular_sector_deg=400)
        with self.assertRaises(ValueError):
            wl.ChokepointSpec(front_band_m=0)


# ---------------------------------------------------------------------------
# 2. propose -> select
# ---------------------------------------------------------------------------


class TestProposeSelect(unittest.TestCase):
    def test_suggest_rules(self):
        st = wl.suggest_directing_preset(12, terrain_width_m=3.0, stylized=True)
        self.assertEqual(st["suggested"], "unrestricted")

        duel = wl.suggest_directing_preset(1, terrain_width_m=3.0)
        self.assertEqual(duel["suggested"], "duel_1v1")

        alley = wl.suggest_directing_preset(12, terrain_width_m=3.0)
        self.assertEqual(alley["suggested"], "alley_bottleneck")
        self.assertIn("3", alley["reason"])
        self.assertIn("8", alley["reason"])

        open_b = wl.suggest_directing_preset(12)
        self.assertEqual(open_b["suggested"], "open_brawl")
        self.assertIn("12", open_b["reason"])

        wide = wl.suggest_directing_preset(6, terrain_width_m=8.0)
        self.assertEqual(wide["suggested"], "open_brawl")

        zero = wl.suggest_directing_preset(0)
        self.assertEqual(zero["suggested"], "duel_1v1")

        for bad in (-1, 1.5, True, "3"):
            with self.assertRaises(ValueError):
                wl.suggest_directing_preset(bad)
        with self.assertRaises(ValueError):
            wl.suggest_directing_preset(3, terrain_width_m=0)
        with self.assertRaises(ValueError):
            wl.suggest_directing_preset(3, terrain_width_m=True)

    def test_proposal_shape_is_pure_proposal(self):
        prop = wl.suggest_directing_preset(12, terrain_width_m=3.0)
        self.assertEqual(prop["suggested"], "alley_bottleneck")
        self.assertIsInstance(prop["reason"], str)
        self.assertTrue(prop["reason"].strip())
        self.assertFalse(prop["applied"])
        self.assertTrue(prop["awaiting_selection"])
        self.assertEqual(len(prop["options"]), 4)
        names = [o["preset"] for o in prop["options"]]
        self.assertEqual(names, ["duel_1v1", "alley_bottleneck", "open_brawl", "unrestricted"])
        recommended = [o["preset"] for o in prop["options"] if o["recommended"]]
        self.assertEqual(recommended, ["alley_bottleneck"])
        for o in prop["options"]:
            self.assertIn("summary", o)
            self.assertIn("max_simultaneous_360", o)
            self.assertIn("max_front_active", o)
        self.assertIn("width_m", prop["custom_fields"])
        # JSON-safe
        json.dumps(prop, ensure_ascii=False)

    def test_awaiting_selection_then_user_selects_override(self):
        # 9 active enemies inside a 3.0m alley — alley preset would cap at 8,
        # but no preset is chosen yet, so nothing is enforced.
        positions = [
            (0.0, 0.0, 0.9), (0.8, 0.0, 0.5), (-0.8, 0.0, 0.5),
            (1.3, 0.0, 2.0), (-1.3, 0.0, 2.0), (0.0, 0.0, 2.6),
            (0.9, 0.0, 2.4), (-0.9, 0.0, 2.4), (1.0, 0.0, 1.6),
        ]
        state = _hero_state(positions)
        loop = wl.WorldLoop(state=state, terrain_width_m=3.0)

        r1 = loop.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "mark", "kind": "scuff", "pos": [0.0, 0.0, 0.0]}]))
        self.assertEqual(r1["status"], "awaiting_selection")
        self.assertIsNone(r1["selected_preset"])
        self.assertFalse(r1["enforcement"])
        self.assertTrue(r1["passed"])
        self.assertEqual(r1["violations"], [])
        self.assertEqual(r1["active_enemy_count"], 9)  # cap NOT silently applied
        prop = r1["proposal"]
        self.assertIsNotNone(prop)
        self.assertEqual(prop["suggested"], "alley_bottleneck")
        self.assertFalse(prop["applied"])
        self.assertEqual(len(prop["options"]), 4)
        self.assertEqual(len(r1["options"]), 4)

        # user chooses a different option than the suggestion: unrestricted
        spec = loop.select_preset("unrestricted")
        self.assertIsNone(spec.max_simultaneous_360)
        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "move", "entity": "e09", "to": [2.6, 0.0, 1.5]}]))
        self.assertEqual(r2["selected_preset"], "unrestricted")
        self.assertTrue(r2["enforcement"])
        self.assertEqual(r2["status"], "ok")
        self.assertTrue(r2["passed"])
        self.assertEqual(r2["violations"], [])
        self.assertEqual(r2["active_enemy_count"], 9)
        self.assertIsNone(r2["proposal"])
        self.assertIn("scuff", [s["kind"] for s in r2["scars_carried"]])

        # later the user picks alley_bottleneck: now both cap and walls enforce
        loop.select_preset("alley_bottleneck")
        r3 = loop.step(wl.ShotStep("s3", 1.0))
        self.assertEqual(r3["selected_preset"], "alley_bottleneck")
        codes = {v["code"] for v in r3["violations"]}
        self.assertIn("SECTOR_CAP_EXCEEDED", codes)
        self.assertIn("CHOKEPOINT_OUT_OF_BOUNDS", codes)
        self.assertEqual(r3["status"], "violations")
        self.assertFalse(r3["passed"])
        # continuity preserved through the re-selection
        self.assertEqual(r3["start_state"], r2["end_state"])

        # custom explicit fields: wider walls + cap 9 → passes
        custom = loop.select_preset("custom", width_m=6.0, max_simultaneous_360=9,
                                    max_front_active=3)
        self.assertEqual(custom.preset, "custom")
        r4 = loop.step(wl.ShotStep("s4", 1.0))
        self.assertEqual(r4["selected_preset"], "custom")
        self.assertEqual(r4["status"], "ok")
        self.assertEqual(r4["violations"], [])
        self.assertEqual(r4["active_enemy_count"], 9)

    def test_select_custom_and_clear_preset(self):
        state = _hero_state([(0.0, 0.0, 0.9), (0.8, 0.0, 0.5), (-0.8, 0.0, 0.5)])
        loop = wl.WorldLoop(state=state)
        loop.select_preset("custom", max_simultaneous_360=2)
        r1 = loop.step(wl.ShotStep("s1", 1.0))
        self.assertEqual(r1["selected_preset"], "custom")
        self.assertIn("SECTOR_CAP_EXCEEDED", {v["code"] for v in r1["violations"]})

        loop.clear_preset()
        r2 = loop.step(wl.ShotStep("s2", 1.0))
        self.assertEqual(r2["status"], "awaiting_selection")
        self.assertIsNone(r2["selected_preset"])
        self.assertEqual(r2["violations"], [])
        self.assertIsNotNone(r2["proposal"])

        # alias 'none' selects unrestricted
        loop.select_preset("none")
        r3 = loop.step(wl.ShotStep("s3", 1.0))
        self.assertEqual(r3["selected_preset"], "unrestricted")
        self.assertEqual(r3["status"], "ok")
        self.assertEqual(r3["violations"], [])

        with self.assertRaises(ValueError):
            loop.select_preset("bogus")
        with self.assertRaises(ValueError):
            loop.select_preset(None)

    def test_shot_preset_custom_requires_spec(self):
        loop = wl.WorldLoop(state=_hero_state([(0.0, 0.0, 0.9)]))
        with self.assertRaises(ValueError):
            loop.step(wl.ShotStep("s1", 1.0, preset="custom"))
        # explicit chokepoint on the shot is fine
        shot = wl.ShotStep("s2", 1.0, preset="custom",
                           chokepoint=wl.ChokepointSpec(max_simultaneous_360=2))
        r = loop.step(shot)
        self.assertEqual(r["selected_preset"], "custom")
        self.assertEqual(r["status"], "ok")

    def test_run_spec_awaiting_proposal_then_explicit_preset(self):
        positions = [
            [0.0, 0.0, 0.9], [0.8, 0.0, 0.5], [-0.8, 0.0, 0.5],
            [1.3, 0.0, 2.0], [-1.3, 0.0, 2.0], [0.0, 0.0, 2.6],
            [0.9, 0.0, 2.4], [-0.9, 0.0, 2.4], [1.0, 0.0, 1.6],
        ]
        spec = {
            "terrain_width_m": 3.0,
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0]},
            "enemies": [{"id": f"e{i + 1:02d}", "pos": p}
                        for i, p in enumerate(positions)],
            "shots": [{"shot_id": "s1", "duration_s": 1.0,
                       "events": [{"type": "mark", "kind": "scuff",
                                   "pos": [0.0, 0.0, 0.0]}]}],
        }
        out = wl.run_world_loop_spec(spec)
        self.assertEqual(out["schema"], wl.LOOP_SCHEMA)
        self.assertTrue(out["ok"])
        self.assertEqual(out["status"], "awaiting_selection")
        self.assertTrue(out["passed"])
        self.assertIsNone(out["selected_preset"])
        self.assertNotIn("SECTOR_CAP_EXCEEDED",
                         [v["code"] for v in out["violations"]])
        prop = out["proposal"]
        self.assertEqual(prop["suggested"], "alley_bottleneck")
        self.assertFalse(prop["applied"])
        self.assertEqual(len(prop["options"]), 4)
        self.assertEqual(len(out["options"]), 4)
        self.assertEqual(out["shot_count"], 1)
        self.assertEqual(out["shots"][0]["active_enemy_count"], 9)
        self.assertEqual(len(out["beats"]), 1)
        self.assertEqual(len(out["clip_gate_cards"]), 1)
        self.assertEqual(len(out["final_state"]["entities"]), 10)

        # user selects a different option (unrestricted) → no caps/walls
        out2 = wl.run_world_loop_spec(spec, preset="unrestricted")
        self.assertEqual(out2["status"], "ok")
        self.assertTrue(out2["passed"])
        self.assertEqual(out2["selected_preset"], "unrestricted")
        self.assertEqual(out2["presets_used"], ["unrestricted"])
        self.assertIsNone(out2["proposal"])
        self.assertEqual(out2["error_count"], 0)

        # explicit alley_bottleneck enforces the cap
        out3 = wl.run_world_loop_spec(spec, preset="alley_bottleneck")
        self.assertEqual(out3["status"], "violations")
        self.assertFalse(out3["passed"])
        self.assertEqual(out3["error_count"], 1)
        self.assertEqual(out3["violations"][0]["code"], "SECTOR_CAP_EXCEEDED")
        self.assertEqual(out3["presets_used"], ["alley_bottleneck"])

        # preset inside the spec itself is honored
        spec2 = {**spec, "preset": "duel_1v1"}
        out4 = wl.run_world_loop_spec(spec2)
        self.assertEqual(out4["status"], "violations")
        self.assertEqual(out4["selected_preset"], "duel_1v1")
        self.assertEqual(out4["violations"][0]["code"], "SECTOR_CAP_EXCEEDED")

    def test_run_spec_proposal_only_no_shots(self):
        spec = {
            "terrain_width_m": 2.5,
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0]},
            "enemies": [{"id": "e1", "pos": [0.0, 0.0, 0.9]}],
            "shots": [],
        }
        out = wl.run_world_loop_spec(spec)
        self.assertEqual(out["status"], "awaiting_selection")
        self.assertEqual(out["shot_count"], 0)
        self.assertEqual(out["proposal"]["suggested"], "duel_1v1")
        self.assertEqual(len(out["proposal"]["options"]), 4)
        self.assertEqual(out["beats"], [])
        self.assertEqual(out["clip_gate_cards"], [])


# ---------------------------------------------------------------------------
# 3. per-shot preset switching & unrestricted continuity
# ---------------------------------------------------------------------------


class TestPerShotPresetSwitching(unittest.TestCase):
    def _wide_state(self):
        entities = {
            "hero": wl.make_entity((0.0, 0.0, 0.0), role="protagonist"),
            "e1": wl.make_entity((0.0, 0.0, 0.8)),
            "e2": wl.make_entity((0.7, 0.0, 0.5)),
            "e3": wl.make_entity((-0.7, 0.0, 0.5)),
            "e4": wl.make_entity((0.6, 0.0, 0.7)),
            "e5": wl.make_entity((-0.6, 0.0, 0.7)),
            "e6": wl.make_entity((3.0, 0.0, 2.0)),
            "e7": wl.make_entity((3.2, 0.0, 2.2)),
            "e8": wl.make_entity((-3.0, 0.0, 2.0)),
        }
        return wl.WorldState(entities=entities)

    def test_preset_switches_per_shot_and_default_resumes(self):
        loop = wl.WorldLoop(state=self._wide_state(), preset="open_brawl")

        # s1: open_brawl — no walls, 8 active, 5 front → ok
        r1 = loop.step(wl.ShotStep("s1_open", 2.0, events=[
            {"type": "mark", "kind": "cracked_wall", "pos": [0.5, 0.0, 0.9]}]))
        self.assertEqual(r1["selected_preset"], "open_brawl")
        self.assertEqual(r1["status"], "ok")
        self.assertEqual((r1["active_enemy_count"], r1["front_active_count"]), (8, 5))

        # s2: tighten to alley_bottleneck — e6/e7/e8 are outside ±1.5m walls
        r2 = loop.step(wl.ShotStep("s2_alley", 2.0, preset="alley_bottleneck", events=[
            {"type": "move", "entity": "e4", "to": [0.8, 0.0, 2.0]},
            {"type": "move", "entity": "e5", "to": [-0.8, 0.0, 2.0]},
            {"type": "defeat", "entity": "e1"},
        ]))
        self.assertEqual(r2["selected_preset"], "alley_bottleneck")
        self.assertEqual(r2["status"], "violations")
        oob = sorted(v["detail"]["entity"] for v in r2["violations"]
                     if v["code"] == "CHOKEPOINT_OUT_OF_BOUNDS")
        self.assertEqual(oob, ["e6", "e7", "e8"])
        self.assertNotIn("FRONT_ACTIVE_CAP_EXCEEDED",
                         {v["code"] for v in r2["violations"]})
        self.assertEqual(r2["end_state"]["entities"]["e1"]["hp_state"], "down")
        self.assertEqual(r2["active_enemy_count"], 7)

        # s3: unrestricted — 7 front active + wide positions allowed, continuity kept
        r3 = loop.step(wl.ShotStep("s3_free", 2.0, preset="unrestricted", events=[
            {"type": "move", "entity": "e2", "to": [0.0, 0.0, 0.8]},
            {"type": "move", "entity": "e3", "to": [0.6, 0.0, 0.5]},
            {"type": "move", "entity": "e4", "to": [-0.6, 0.0, 0.5]},
            {"type": "move", "entity": "e5", "to": [0.8, 0.0, 0.3]},
            {"type": "move", "entity": "e6", "to": [-0.8, 0.0, 0.3]},
            {"type": "move", "entity": "e7", "to": [0.3, 0.0, 0.8]},
            {"type": "move", "entity": "e8", "to": [-0.3, 0.0, 0.8]},
        ]))
        self.assertEqual(r3["selected_preset"], "unrestricted")
        self.assertEqual(r3["status"], "ok")
        self.assertEqual(r3["violations"], [])
        self.assertEqual(r3["front_active_count"], 7)  # above open_brawl 5, allowed here
        self.assertEqual(r3["end_state"]["entities"]["e1"]["hp_state"], "down")
        self.assertEqual(r3["scars_carried"][0]["kind"], "cracked_wall")
        self.assertEqual(r3["start_state"], r2["end_state"])

        # s4: no shot preset → loop default (open_brawl) resumes; 7 front > 5
        r4 = loop.step(wl.ShotStep("s4_resume", 1.0))
        self.assertEqual(r4["selected_preset"], "open_brawl")
        self.assertEqual(r4["status"], "violations")
        self.assertEqual({v["code"] for v in r4["violations"]},
                         {"FRONT_ACTIVE_CAP_EXCEEDED"})
        self.assertEqual(r4["violations"][0]["detail"]["count"], 7)
        self.assertEqual(r4["violations"][0]["detail"]["cap"], 5)
        # downed enemy and scars persist through all switches
        self.assertEqual(r4["end_state"]["entities"]["e1"]["hp_state"], "down")
        self.assertEqual([s["kind"] for s in r4["scars_carried"]], ["cracked_wall"])

    def test_unrestricted_bypasses_all_caps_but_checks_continuity(self):
        positions = [(0.0, 0.0, 0.6)] * 12
        state = _hero_state(positions)
        loop = wl.WorldLoop(state=state, preset="unrestricted")
        r1 = loop.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "mark", "kind": "shattered_glass", "pos": [3.5, 0.0, 2.0]},
            {"type": "defeat", "entity": "e01"},
            {"type": "move", "entity": "e02", "to": [9.0, 0.0, 9.0],
             "speed_mps": 20.0},
        ]))
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r1["violations"], [])
        self.assertEqual(r1["front_active_count"], 10)
        self.assertEqual(r1["active_enemy_count"], 11)

        # downed stays down and scar persists into next shot's start state
        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "move", "entity": "e02", "to": [9.0, 0.0, 9.0], "delta": [0, 0, 0]}]))
        self.assertEqual(r2["start_state"]["entities"]["e01"]["hp_state"], "down")
        self.assertEqual(r2["end_state"]["entities"]["e01"]["hp_state"], "down")
        self.assertEqual([s["kind"] for s in r2["scars_carried"]],
                         ["shattered_glass"])
        self.assertEqual(r2["violations"], [])

        # continuity is still enforced even in unrestricted:
        # dead entity cannot act, and huge jumps are teleports
        r3 = loop.step(wl.ShotStep("s3", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [0.0, 0.0, 0.5]},
            {"type": "move", "entity": "e03", "to": [-50.0, 0.0, 0.0]},
        ]))
        codes = {v["code"] for v in r3["violations"]}
        self.assertIn("DEAD_ENTITY_ACTED", codes)
        self.assertIn("CONTINUITY_TELEPORT", codes)
        self.assertEqual(r3["status"], "violations")
        self.assertFalse(r3["passed"])
        # unrestricted never emits cap / wall codes
        self.assertNotIn("SECTOR_CAP_EXCEEDED", codes)
        self.assertNotIn("FRONT_ACTIVE_CAP_EXCEEDED", codes)
        self.assertNotIn("CHOKEPOINT_OUT_OF_BOUNDS", codes)


# ---------------------------------------------------------------------------
# 4. invariants
# ---------------------------------------------------------------------------


class TestInvariants(unittest.TestCase):
    def test_sector_cap_exceeded(self):
        positions = [
            (2.0 * math.cos(a), 0.0, 2.0 * math.sin(a))
            for a in [i * 2 * math.pi / 9 for i in range(9)]
        ]
        loop = wl.WorldLoop(state=_hero_state(positions), preset="open_brawl",
                            auto_refill=False)
        r = loop.step(wl.ShotStep("s1", 1.0))
        self.assertEqual(r["status"], "violations")
        self.assertFalse(r["passed"])
        codes = [v["code"] for v in r["violations"]]
        self.assertEqual(codes, ["SECTOR_CAP_EXCEEDED"])
        d = r["violations"][0]["detail"]
        self.assertEqual((d["count"], d["cap"], d["preset"]), (9, 8, "open_brawl"))
        self.assertEqual(r["front_active_count"], 0)
        self.assertIn("reserve", r["violations"][0]["message"])

    def test_duel_preset_cap_of_one(self):
        loop = wl.WorldLoop(state=_hero_state([(0.0, 0.0, 0.9),
                                               (0.0, 0.0, 2.0)]),
                            preset="duel_1v1")
        r = loop.step(wl.ShotStep("s1", 1.0))
        self.assertEqual([v["code"] for v in r["violations"]],
                         ["SECTOR_CAP_EXCEEDED"])
        self.assertEqual(r["violations"][0]["detail"]["cap"], 1)

    def test_front_active_cap_exceeded_and_fix_by_depth_move(self):
        positions = [(0.0, 0.0, 0.9), (0.8, 0.0, 0.5),
                     (-0.8, 0.0, 0.5), (0.5, 0.0, -0.7)]
        loop = wl.WorldLoop(state=_hero_state(positions), preset="alley_bottleneck")
        r1 = loop.step(wl.ShotStep("s1", 1.0))
        self.assertEqual([v["code"] for v in r1["violations"]],
                         ["FRONT_ACTIVE_CAP_EXCEEDED"])
        d = r1["violations"][0]["detail"]
        self.assertEqual((d["count"], d["cap"], d["preset"]), (4, 3, "alley_bottleneck"))
        self.assertEqual(sorted(d["front_ids"]), ["e01", "e02", "e03", "e04"])
        self.assertIn("depth", r1["violations"][0]["message"])
        self.assertEqual(r1["active_enemy_count"], 4)

        # move the excess fighter to depth → passes next shot
        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "move", "entity": "e04", "to": [0.0, 0.0, 2.5]}]))
        self.assertEqual(r2["status"], "ok")
        self.assertEqual(r2["front_active_count"], 3)
        self.assertEqual(r2["active_enemy_count"], 4)
        self.assertEqual(r2["start_state"], r1["end_state"])

    def test_chokepoint_out_of_bounds(self):
        loop = wl.WorldLoop(state=_hero_state([(1.9, 0.0, 1.5)]),
                            preset="alley_bottleneck")
        r = loop.step(wl.ShotStep("s1", 1.0))
        self.assertEqual([v["code"] for v in r["violations"]],
                         ["CHOKEPOINT_OUT_OF_BOUNDS"])
        d = r["violations"][0]["detail"]
        self.assertEqual(d["entity"], "e01")
        self.assertEqual((d["x_min"], d["x_max"]), (-1.5, 1.5))
        self.assertAlmostEqual(d["x"], 1.9)

        # inclusive boundary passes
        loop2 = wl.WorldLoop(state=_hero_state([(1.5, 0.0, 2.0)]),
                             preset="alley_bottleneck")
        r_ok = loop2.step(wl.ShotStep("s1", 1.0))
        self.assertEqual(r_ok["status"], "ok")
        self.assertEqual(r_ok["violations"], [])

        # moving out of bounds via event flags on end state
        r_out = loop2.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [1.6, 0.0, 2.0]}]))
        self.assertEqual([v["code"] for v in r_out["violations"]],
                         ["CHOKEPOINT_OUT_OF_BOUNDS"])

        # explicit custom walls (non-centered) are respected
        loop3 = wl.WorldLoop(
            state=_hero_state([(-0.1, 0.0, 2.0)]),
            spec=wl.ChokepointSpec(x_min=0.0, x_max=2.0, max_simultaneous_360=2))
        r3 = loop3.step(wl.ShotStep("s1", 1.0))
        self.assertEqual([v["code"] for v in r3["violations"]],
                         ["CHOKEPOINT_OUT_OF_BOUNDS"])
        self.assertEqual(r3["violations"][0]["detail"]["x_min"], 0.0)

    def test_continuity_teleport(self):
        loop = wl.WorldLoop(state=_hero_state([(0.5, 0.0, 2.0)]),
                            preset="alley_bottleneck", max_speed_mps=8.0)
        r1 = loop.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [0.5, 0.0, 2.5]}]))
        self.assertEqual(r1["status"], "ok")
        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [-1.0, 0.0, 12.0]}]))
        self.assertEqual(r2["start_state"], r1["end_state"])
        self.assertEqual([v["code"] for v in r2["violations"]],
                         ["CONTINUITY_TELEPORT"])
        d = r2["violations"][0]["detail"]
        self.assertEqual(d["entity"], "e01")
        self.assertAlmostEqual(d["max_distance_m"], 8.0)
        self.assertGreater(d["distance_m"], 9.0)

        # longer shot duration allows the same distance
        loop2 = wl.WorldLoop(state=_hero_state([(0.5, 0.0, 2.0)]),
                             preset="alley_bottleneck", max_speed_mps=8.0)
        r_ok = loop2.step(wl.ShotStep("s1", 2.0, events=[
            {"type": "move", "entity": "e01", "to": [-1.0, 0.0, 12.0]}]))
        self.assertEqual(r_ok["violations"], [])

        # explicit speed_mps overrides the shot limit
        loop3 = wl.WorldLoop(state=_hero_state([(0.5, 0.0, 2.0)]),
                             preset="alley_bottleneck", max_speed_mps=8.0)
        r_fast = loop3.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [-1.0, 0.0, 12.0],
             "speed_mps": 20.0}]))
        self.assertEqual(r_fast["violations"], [])

    def test_dead_entity_acted_and_revive_override(self):
        loop = wl.WorldLoop(state=_hero_state([(0.0, 0.0, 0.9)]),
                            preset="duel_1v1")
        r1 = loop.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "hit", "attacker": "hero", "target": "e01",
             "hp_state": "down"}]))
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r1["end_state"]["entities"]["e01"]["hp_state"], "down")
        self.assertEqual(r1["active_enemy_count"], 0)

        # dead stays down across cuts; acting with it flags DEAD_ENTITY_ACTED
        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [0.0, 0.0, 1.5]}]))
        self.assertEqual(r2["start_state"]["entities"]["e01"]["hp_state"], "down")
        self.assertEqual(r2["end_state"]["entities"]["e01"]["hp_state"], "down")
        self.assertEqual([v["code"] for v in r2["violations"]],
                         ["DEAD_ENTITY_ACTED"])
        # position did not change for the downed entity
        self.assertEqual(r2["end_state"]["entities"]["e01"]["pos"],
                         r1["end_state"]["entities"]["e01"]["pos"])

        # dead attacker cannot hit; hitting a downed target flags too
        r3 = loop.step(wl.ShotStep("s3", 1.0, events=[
            {"type": "hit", "attacker": "e01", "target": "hero"},
            {"type": "hit", "attacker": "hero", "target": "e01"}]))
        self.assertEqual([v["code"] for v in r3["violations"]],
                         ["DEAD_ENTITY_ACTED", "DEAD_ENTITY_ACTED"])
        self.assertEqual(r3["end_state"]["entities"]["hero"]["hp_state"], "ok")

        # revive without explicit override is refused
        r4 = loop.step(wl.ShotStep("s4", 1.0, events=[
            {"type": "revive", "entity": "e01"}]))
        self.assertEqual([v["code"] for v in r4["violations"]],
                         ["DEAD_ENTITY_ACTED"])
        self.assertEqual(r4["end_state"]["entities"]["e01"]["hp_state"], "down")

        # revive with override: true works
        r5 = loop.step(wl.ShotStep("s5", 1.0, events=[
            {"type": "revive", "entity": "e01", "override": True,
             "hp_state": "winded"}]))
        self.assertEqual(r5["status"], "ok")
        self.assertEqual(r5["violations"], [])
        self.assertEqual(r5["end_state"]["entities"]["e01"]["hp_state"], "winded")
        self.assertEqual(r5["active_enemy_count"], 1)

        # healed enemy can move again next shot
        r6 = loop.step(wl.ShotStep("s6", 1.0, events=[
            {"type": "move", "entity": "e01", "to": [0.0, 0.0, 1.4]}]))
        self.assertEqual(r6["status"], "ok")
        self.assertEqual(r6["violations"], [])

    def test_auto_refill_and_opt_out(self):
        positions = [(0.0, 0.0, 2.0), (0.9, 0.0, 2.0), (-0.9, 0.0, 2.0)]
        state = _hero_state(positions)
        # give custom names/ids r1..r2 in reserve
        state = wl.WorldState(entities=state.entities,
                              reserve_enemy_ids=["r1", "r2"])
        spec = wl.ChokepointSpec(max_simultaneous_360=3, max_front_active=3)
        loop = wl.WorldLoop(state=state, spec=spec)

        r1 = loop.step(wl.ShotStep("s1", 1.0))
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r1["auto_entered"], [])
        self.assertEqual(r1["reserve_remaining"], 2)

        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "defeat", "entity": "e01"}]))
        self.assertEqual(r2["auto_entered"], ["r1"])
        self.assertEqual(r2["active_enemy_count"], 3)
        self.assertEqual(r2["reserve_remaining"], 1)
        self.assertEqual(r2["end_state"]["entities"]["r1"]["pos"], [0.0, 0.0, 4.0])
        self.assertFalse(r2["end_state"]["entities"]["e01"]["hp_state"] != "down")

        r3 = loop.step(wl.ShotStep("s3", 1.0, events=[
            {"type": "defeat", "entity": "e02"}]))
        self.assertEqual(r3["auto_entered"], ["r2"])
        self.assertEqual(r3["active_enemy_count"], 3)
        self.assertEqual(r3["reserve_remaining"], 0)

        r4 = loop.step(wl.ShotStep("s4", 1.0, events=[
            {"type": "defeat", "entity": "e03"}]))
        self.assertEqual(r4["auto_entered"], [])
        self.assertEqual(r4["active_enemy_count"], 2)
        self.assertEqual(r4["reserve_remaining"], 0)

        # auto_refill=False keeps reserve untouched
        state2 = wl.WorldState(entities=state.entities, reserve_enemy_ids=["r1"])
        loop2 = wl.WorldLoop(state=state2, spec=spec, auto_refill=False)
        r_off = loop2.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "defeat", "entity": "e01"}]))
        self.assertEqual(r_off["auto_entered"], [])
        self.assertEqual(r_off["active_enemy_count"], 2)
        self.assertEqual(r_off["reserve_remaining"], 1)

        # custom reserve spawn position is honored
        state3 = wl.WorldState(entities=state.entities, reserve_enemy_ids=["r1"],
                               reserve_spawns={"r1": {"pos": [0.5, 0.0, 3.5],
                                                      "facing_deg": 10.0}})
        loop3 = wl.WorldLoop(state=state3, spec=spec)
        r_sp = loop3.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "defeat", "entity": "e01"}]))
        self.assertEqual(r_sp["auto_entered"], ["r1"])
        self.assertEqual(r_sp["end_state"]["entities"]["r1"]["pos"], [0.5, 0.0, 3.5])
        self.assertEqual(r_sp["end_state"]["entities"]["r1"]["facing_deg"], 10.0)

    def test_explicit_enter_event(self):
        state = wl.WorldState(entities=_hero_state([(0.0, 0.0, 0.9)]).entities,
                              reserve_enemy_ids=["r1", "r2"])
        loop = wl.WorldLoop(state=state, preset="open_brawl", auto_refill=False)
        r = loop.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "enter", "entity": "r1", "pos": [0.0, 0.0, 3.0]}]))
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["entered"], ["r1"])
        self.assertEqual(r["active_enemy_count"], 2)
        self.assertEqual(r["reserve_remaining"], 1)
        self.assertIn("r1", r["end_state"]["entities"])

        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "enter", "entity": "ghost", "pos": [0.0, 0.0, 3.0]},
            {"type": "enter", "entity": "r1", "pos": [0.0, 0.0, 3.0]}]))
        codes = [v["code"] for v in r2["violations"]]
        self.assertEqual(codes, ["UNKNOWN_ENTITY", "ENTITY_ALREADY_ACTIVE"])

    def test_escalation_and_malformed_events(self):
        loop = wl.WorldLoop(state=_hero_state([(0.0, 0.0, 0.9)]), preset="duel_1v1")
        r1 = loop.step(wl.ShotStep("s1", 1.0, events=[
            {"type": "phase_shift", "step": 2}]))
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r1["phase_step"], 2.0)

        r2 = loop.step(wl.ShotStep("s2", 1.0, events=[
            {"type": "phase_shift", "step": 2},
            {"type": "escalation", "step": 1},
            {"type": "phase_shift"},
            {"type": "bogus"},
            {"type": "move", "entity": "nobody", "to": [0, 0, 0]},
            {"type": "move", "entity": "e01"},
        ]))
        codes = [v["code"] for v in r2["violations"]]
        self.assertIn("PHASE_SHIFT_WITHOUT_STEP", codes)
        self.assertIn("ESCALATION_REGRESSION", codes)
        self.assertIn("UNKNOWN_EVENT", codes)
        self.assertIn("UNKNOWN_ENTITY", codes)
        self.assertIn("INVALID_EVENT", codes)
        self.assertEqual(r2["phase_step"], 2.0)  # never drops
        self.assertEqual(r2["flags"]["phase_shift"], True)

    def test_state_serialization_roundtrip_and_validation(self):
        st = build_demo_initial_state()
        st.scars_and_debris.append({"kind": "broken_shutter",
                                    "pos": (1.0, 0.0, 1.0), "shot_id": "s1"})
        d = st.to_dict()
        self.assertEqual(d["entities"]["hero"]["pos"], [0.0, 0.0, 0.0])
        st2 = wl.WorldState.from_dict(d)
        self.assertEqual(st2.to_dict(), d)
        clone = st.clone()
        clone.entities["hero"]["hp_state"] = "down"
        self.assertEqual(st.entities["hero"]["hp_state"], "ok")
        json.dumps(d, ensure_ascii=False)

        with self.assertRaises(ValueError):
            wl.WorldState(entities=st.entities,
                          reserve_enemy_ids=["hero"])
        with self.assertRaises(ValueError):
            wl.WorldState(reserve_enemy_ids=["r1", "r1"])
        with self.assertRaises(ValueError):
            wl.WorldState(entities={"e": {"pos": [0, 0]}})
        with self.assertRaises(ValueError):
            wl.WorldState(entities={"e": {"pos": [0, 0, 0], "role": "boss"}})
        with self.assertRaises(ValueError):
            wl.WorldState(entities={"e": {"pos": [0, 0, 0], "hp_state": "dead"}})
        with self.assertRaises(ValueError):
            wl.WorldState(scars_and_debris=[{"kind": "", "pos": [0, 0, 0]}])
        with self.assertRaises(ValueError):
            wl.ShotStep("s1", 0)
        with self.assertRaises(ValueError):
            wl.ShotStep("", 1.0)
        with self.assertRaises(ValueError):
            wl.ShotStep("s1", 1.0, camera_convention="mirror")
        with self.assertRaises(ValueError):
            wl.WorldLoop(state=st, max_speed_mps=0)


# ---------------------------------------------------------------------------
# 5. realistic 6-shot narrow-alley brawl demo
# ---------------------------------------------------------------------------


class TestSixShotAlleyDemo(unittest.TestCase):
    def setUp(self):
        self.loop = build_demo_loop()

    def test_six_shot_loop_end_to_end(self):
        loop = self.loop
        self.assertEqual(len(loop.results), 6)
        self.assertEqual([r["shot_id"] for r in loop.results], [
            "s01_alley_wide", "s02_first_clash", "s03_surrounded",
            "s04_calm_breath", "s05_decisive_clash", "s06_ending_hook"])
        for r in loop.results:
            self.assertEqual(r["status"], "ok", r["shot_id"])
            self.assertTrue(r["passed"], r["shot_id"])
            self.assertEqual(r["violations"], [], r["shot_id"])
            self.assertEqual(r["selected_preset"], "alley_bottleneck")
            self.assertLessEqual(r["active_enemy_count"], 8)
            self.assertLessEqual(r["front_active_count"], 3)
            self.assertIsNone(r["proposal"])

        # 12 total enemies: 8 initial active + 4 reserve; 11 engaged, 1 waiting
        self.assertEqual(loop.results[0]["active_enemy_count"], 8)
        self.assertEqual(loop.results[0]["reserve_remaining"], 4)
        self.assertEqual(loop.results[2]["auto_entered"], ["e09"])
        self.assertEqual(loop.results[4]["auto_entered"], ["e10"])
        self.assertEqual(loop.results[5]["auto_entered"], ["e11"])
        self.assertEqual(loop.results[5]["reserve_remaining"], 1)
        self.assertEqual(loop.state.reserve_enemy_ids, ["e12"])
        self.assertEqual(loop.results[5]["active_enemy_count"], 8)
        self.assertEqual(loop.results[5]["front_active_count"], 2)

        # downed enemies stay down, never revived
        downed = sorted(eid for eid, ent in loop.state.entities.items()
                        if ent["hp_state"] == "down")
        self.assertEqual(downed, ["e02", "e03", "e05"])
        self.assertEqual(loop.results[5]["defeated"], ["e05"])
        self.assertEqual(loop.state.entities["hero"]["hp_state"], "winded")

        # scars / broken shutter persist across cuts
        scars = loop.state.scars_and_debris
        self.assertEqual([s["kind"] for s in scars],
                         ["broken_shutter", "blood_smear", "cracked_floor"])
        self.assertEqual([s["shot_id"] for s in scars],
                         ["s01_alley_wide", "s03_surrounded", "s05_decisive_clash"])
        self.assertEqual(len(loop.results[0]["scars_carried"]), 1)
        self.assertEqual(len(loop.results[5]["scars_carried"]), 3)

        # callbacks planted → paid off
        self.assertEqual(loop.state.callbacks["planted"],
                         ["shutter_ledge", "hero_low_guard"])
        self.assertEqual(set(loop.state.callbacks["paid_off"]),
                         {"shutter_ledge", "hero_low_guard"})
        self.assertEqual(loop.state.phase_step, 3.0)
        self.assertEqual(loop.state.shot_index, 6)
        self.assertEqual(loop.state.current_shot_id, "s06_ending_hook")

        # every end-state bound as next start-state (zero teleporting)
        for prev, cur in zip(loop.results, loop.results[1:]):
            self.assertEqual(cur["start_state"], prev["end_state"])
            self.assertEqual(cur["prev_end_state"], prev["end_state"])

    def test_story_contract_beats_compatible_and_clean(self):
        beats = self.loop.to_story_contract_beats()
        self.assertEqual(len(beats), 6)
        self.assertEqual([b["beat_id"] for b in beats],
                         [s.shot_id for s in demo_shots()])

        # only scenario-layer contract keys; no camera/hex/dB/Hz/frames
        keys = _all_keys(beats)
        self.assertTrue(keys <= ALLOWED_BEAT_KEYS, keys - ALLOWED_BEAT_KEYS)
        for k in keys:
            for bad in FORBIDDEN_BEAT_TOKENS:
                self.assertNotIn(bad, k.lower())

        # self-contained mirror of story-integrity check_beat_contract
        self.assertEqual(_contract_codes(beats), [])

        # specific shape checks
        self.assertTrue(beats[0]["phase_shift"])
        self.assertEqual(beats[0]["plant"], ["shutter_ledge"])
        self.assertEqual(beats[1]["plant"], ["hero_low_guard"])
        self.assertTrue(beats[2]["phase_shift"])
        self.assertTrue(beats[3]["stillness"])
        self.assertEqual(beats[3]["payoff"], ["hero_low_guard"])
        self.assertTrue(beats[4]["phase_shift"])
        self.assertTrue(beats[4]["major_hit"])
        self.assertTrue(beats[4]["decisive_clash"])
        self.assertEqual(beats[4]["payoff"], ["shutter_ledge"])
        self.assertTrue(beats[5]["ending_hook"])
        self.assertTrue(beats[5]["major_hit"])
        self.assertTrue(beats[5].get("aftermath"))
        self.assertTrue(beats[5].get("consequence"))
        self.assertEqual([b["escalation"] for b in beats],
                         [1.0, 1.0, 2.0, 2.0, 3.0, 3.0])

        # validator sanity: removing stillness / ending_hook surfaces codes
        broken = copy.deepcopy(beats)
        broken[3].pop("stillness")
        self.assertIn("MISSING_STILLNESS_BEFORE_CLASH", _contract_codes(broken))
        broken2 = copy.deepcopy(beats)
        broken2[5].pop("ending_hook")
        self.assertIn("MISSING_AFTERMATH", _contract_codes(broken2))

    def test_ending_hook_exemption(self):
        # with ending_hook: clean
        self.assertEqual(_contract_codes(self.loop.to_story_contract_beats()), [])
        # same loop without the ending_hook event: last major hit lacks aftermath
        loop2 = build_demo_loop(drop_ending_hook=True)
        beats2 = loop2.to_story_contract_beats()
        self.assertFalse(beats2[5].get("ending_hook", False))
        self.assertEqual(_contract_codes(beats2), ["MISSING_AFTERMATH"])
        self.assertTrue(beats2[5]["major_hit"])

    def test_clip_gate_cards_continuity(self):
        cards = self.loop.to_clip_gate_cards()
        self.assertEqual(len(cards), 6)
        required = ("prev_end_state", "start_state", "active_enemy_count",
                    "ending_hook", "scars_carried")
        for i, card in enumerate(cards):
            for key in required:
                self.assertIn(key, card)
            self.assertEqual(card["shot_index"], i + 1)
            self.assertEqual(card["ending_hook"],
                             self.loop.results[i]["ending_hook"])
            self.assertEqual(card["scars_carried"],
                             card["end_state"]["scars_and_debris"])
        self.assertIsNone(cards[0]["prev_end_state"])
        self.assertEqual(cards[0]["start_state"],
                         build_demo_initial_state().to_dict())
        for prev, card in zip(cards, cards[1:]):
            self.assertEqual(card["prev_end_state"], prev["end_state"])
            self.assertEqual(card["start_state"], card["prev_end_state"])
            # scars accumulate monotonically across cuts
            prev_kinds = [s["kind"] for s in prev["scars_carried"]]
            cur_kinds = [s["kind"] for s in card["scars_carried"]]
            for k in prev_kinds:
                self.assertIn(k, cur_kinds)
        self.assertTrue(cards[-1]["ending_hook"])
        self.assertEqual([s["kind"] for s in cards[-1]["scars_carried"]],
                         ["broken_shutter", "blood_smear", "cracked_floor"])
        self.assertEqual(cards[-1]["active_enemy_count"], 8)
        # every card is JSON-safe
        json.dumps(cards, ensure_ascii=False)

    def test_run_spec_full_demo(self):
        spec = {
            "preset": "alley_bottleneck",
            "camera_convention": "physical",
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0],
                            "weapon": "straight_sword"},
            "enemies": [
                {"id": eid, "pos": list(ent["pos"]),
                 "facing_deg": ent["facing_deg"]}
                for eid, ent in build_demo_initial_state().entities.items()
                if eid != "hero"
            ],
            "reserve_enemy_ids": ["e09", "e10", "e11", "e12"],
            "shots": [
                {"shot_id": s.shot_id, "duration_s": s.duration_s,
                 "events": s.events}
                for s in demo_shots()
            ],
        }
        out = wl.run_world_loop_spec(spec)
        self.assertEqual(out["status"], "ok")
        self.assertTrue(out["passed"])
        self.assertEqual(out["error_count"], 0)
        self.assertEqual(out["shot_count"], 6)
        self.assertEqual(out["selected_preset"], "alley_bottleneck")
        self.assertEqual(out["presets_used"], ["alley_bottleneck"])
        self.assertEqual([s["active_enemy_count"] for s in out["shots"]],
                         [8, 8, 8, 8, 8, 8])
        self.assertEqual([s["front_active_count"] for s in out["shots"]],
                         [3, 2, 1, 1, 1, 2])
        self.assertEqual([s["auto_entered"] for s in out["shots"]],
                         [[], [], ["e09"], [], ["e10"], ["e11"]])
        self.assertEqual(len(out["beats"]), 6)
        self.assertEqual(_contract_codes(out["beats"]), [])
        self.assertEqual(len(out["clip_gate_cards"]), 6)
        self.assertEqual(out["final_state"]["reserve_enemy_ids"], ["e12"])
        self.assertIsNone(out["proposal"])
        self.assertEqual(out["options"], [])
        json.dumps(out, ensure_ascii=False)


@unittest.skipUnless(HAS_STORY_INTEGRITY, "story_integrity package not installed")
class TestStoryIntegrityInterop(unittest.TestCase):
    def test_real_check_beat_contract_clean(self):
        from story_integrity import check_beat_contract
        loop = build_demo_loop()
        findings = check_beat_contract(loop.to_story_contract_beats())
        self.assertEqual([(f.code, f.message) for f in findings], [])


# ---------------------------------------------------------------------------
# 5b. #0 WORLD_LOCK + #0.5 ACTION_SPEED_NATURAL metadata (pure stdlib)
# ---------------------------------------------------------------------------


class TestWorldLockAndActionSpeedNatural(unittest.TestCase):
    """#0 WORLD_LOCK 메타데이터 + #0.5 ACTION_SPEED_NATURAL(1.0–1.35×, 기본 1.25×)."""

    def test_shot_step_non_breaking_defaults(self):
        shot = wl.ShotStep("s1", 1.0)
        self.assertEqual(shot.playback_speed_x, 1.25)
        self.assertEqual(shot.generation_mode, "i2v_chained")
        self.assertFalse(shot.intentional_slowmo)
        self.assertFalse(shot.intentional_fast_forward)
        self.assertFalse(shot.speed_ramp_effect)
        self.assertFalse(shot.intentional_speed_contrast)
        self.assertIsNone(shot.appearance_prop_flow)
        d = shot.to_dict()
        self.assertEqual(d["playback_speed_x"], 1.25)
        self.assertEqual(d["generation_mode"], "i2v_chained")
        self.assertFalse(d["intentional_slowmo"])
        self.assertFalse(d["intentional_fast_forward"])
        self.assertFalse(d["speed_ramp_effect"])
        self.assertFalse(d["intentional_speed_contrast"])
        self.assertIsNone(d["appearance_prop_flow"])

    def test_speed_floor_rejects_below_1_0_without_slowmo_flag(self):
        for speed in (0.99, 0.9, 0.5, 0.25):
            with self.assertRaises(ValueError) as ctx:
                wl.ShotStep("s1", 1.0, playback_speed_x=speed)
            self.assertIn("action speed floor", str(ctx.exception))
            self.assertIn("intentional_slowmo", str(ctx.exception))

    def test_speed_floor_accepts_natural_1_0_to_1_35(self):
        for speed in (1.0, 1.15, 1.25, 1.3, 1.35):
            shot = wl.ShotStep("s1", 1.0, playback_speed_x=speed)
            self.assertEqual(shot.playback_speed_x, float(speed))

    def test_intentional_slowmo_allows_below_floor(self):
        for speed in (0.99, 0.5, 0.25):
            shot = wl.ShotStep("s1", 1.0, playback_speed_x=speed,
                               intentional_slowmo=True)
            self.assertEqual(shot.playback_speed_x, float(speed))
            self.assertTrue(shot.intentional_slowmo)
        with self.assertRaises(ValueError):
            wl.ShotStep("s1", 1.0, playback_speed_x=0.5,
                        intentional_slowmo="yes")

    def test_invalid_speed_values_raise(self):
        for bad in (0, -2.0, "fast", True, float("nan")):
            with self.assertRaises(ValueError):
                wl.ShotStep("s1", 1.0, playback_speed_x=bad)

    def test_generation_mode_validation_and_from_dict(self):
        shot = wl.ShotStep("s1", 1.0, generation_mode="I2V_CHAINED")
        self.assertEqual(shot.generation_mode, "i2v_chained")
        with self.assertRaises(ValueError):
            wl.ShotStep("s1", 1.0, generation_mode="")
        with self.assertRaises(ValueError):
            wl.ShotStep("s1", 1.0, generation_mode="magic")
        # from_dict defaults + aliases
        d = wl.ShotStep.from_dict({"shot_id": "s1", "duration_s": 1.0})
        self.assertEqual(d.playback_speed_x, 1.25)
        self.assertEqual(d.generation_mode, "i2v_chained")
        self.assertFalse(d.intentional_slowmo)
        d2 = wl.ShotStep.from_dict({
            "shot_id": "s2", "duration_s": 2.0,
            "speed_multiplier": 1.3, "generation_mode": "i2v",
            "intentional_slowmo": True,
            "appearance_prop_flow": "cumulative_damage",
        })
        self.assertEqual(d2.playback_speed_x, 1.3)
        self.assertEqual(d2.generation_mode, "i2v")
        self.assertTrue(d2.intentional_slowmo)
        self.assertEqual(d2.appearance_prop_flow["mode"], "cumulative_damage")
        with self.assertRaises(ValueError):
            wl.ShotStep.from_dict({"shot_id": "s3", "duration_s": 1.0,
                                   "playback_speed_x": 0.5})

    def test_appearance_prop_flow_planned_modes(self):
        for mode in ("cumulative_damage", "intentional_transform"):
            shot = wl.ShotStep("s1", 1.0, appearance_prop_flow={"mode": mode})
            self.assertEqual(shot.appearance_prop_flow["mode"], mode)
            shot2 = wl.ShotStep("s1", 1.0, appearance_prop_flow=mode)
            self.assertEqual(shot2.appearance_prop_flow["mode"], mode)
        for bad in ("unplanned", "", 3, ["cumulative_damage"]):
            with self.assertRaises(ValueError):
                wl.ShotStep("s1", 1.0, appearance_prop_flow=bad)

    def test_clip_gate_cards_carry_world_lock_and_speed_metadata(self):
        loop = wl.WorldLoop(state=_hero_state([(0.0, 0.0, 1.0)]),
                            preset="unrestricted")
        shots = [
            wl.ShotStep("s1", 1.5, playback_speed_x=1.0,
                        appearance_prop_flow={"mode": "cumulative_damage"}),
            wl.ShotStep("s2", 1.5, playback_speed_x=1.25,
                        generation_mode="i2v"),
            wl.ShotStep("s3", 1.5, playback_speed_x=0.5,
                        intentional_slowmo=True),
        ]
        loop.run(shots)
        cards = loop.to_clip_gate_cards()
        self.assertEqual(len(cards), 3)
        for i, card in enumerate(cards):
            self.assertEqual(card["playback_speed_x"],
                             shots[i].playback_speed_x)
            self.assertEqual(card["generation_mode"],
                             shots[i].generation_mode)
            self.assertEqual(card["intentional_slowmo"],
                             shots[i].intentional_slowmo)
            self.assertEqual(card["seq_index"], card["shot_index"])
            lock = card["entity_lock"]
            self.assertEqual(lock["source"], "world_loop")
            self.assertEqual(lock["shot_id"], shots[i].shot_id)
            self.assertEqual(lock["locked_entities"], ["e01", "hero"])
            if i == 0:
                self.assertIsNone(lock["prev_shot_id"])
                self.assertEqual(lock["anchor"], "s1:master_anchor")
            else:
                self.assertEqual(lock["prev_shot_id"], shots[i - 1].shot_id)
                self.assertEqual(lock["anchor"], f"{shots[i - 1].shot_id}:end_frame")
        # default cards keep i2v_chained + 1.25x; planned flow rides along
        default_cards = build_demo_loop().to_clip_gate_cards()
        self.assertEqual(len(default_cards), 6)
        for card in default_cards:
            self.assertEqual(card["generation_mode"], "i2v_chained")
            self.assertEqual(card["playback_speed_x"], 1.25)
            self.assertFalse(card["intentional_slowmo"])
            self.assertFalse(card["intentional_fast_forward"])
            self.assertFalse(card["speed_ramp_effect"])
            self.assertFalse(card["intentional_speed_contrast"])
            self.assertIn("entity_lock", card)
            self.assertIsNone(card["appearance_prop_flow"])
        self.assertEqual(cards[0]["appearance_prop_flow"],
                         {"mode": "cumulative_damage"})
        json.dumps(cards)  # JSON-serialisable

    def test_spec_runner_passes_speed_and_mode_through(self):
        spec = {
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0]},
            "enemies": [{"id": "e1", "pos": [0.0, 0.0, 1.0]}],
            "shots": [
                {"shot_id": "s1", "duration_s": 1.0,
                 "playback_speed_x": 1.3,
                 "appearance_prop_flow": {"mode": "intentional_transform"}},
                {"shot_id": "s2", "duration_s": 1.0,
                 "playback_speed_x": 0.5, "intentional_slowmo": True},
            ],
        }
        out = wl.run_world_loop_spec(spec, preset="unrestricted")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["clip_gate_cards"][0]["playback_speed_x"], 1.3)
        self.assertEqual(
            out["clip_gate_cards"][0]["appearance_prop_flow"],
            {"mode": "intentional_transform"})
        self.assertEqual(out["clip_gate_cards"][1]["playback_speed_x"], 0.5)
        self.assertTrue(out["clip_gate_cards"][1]["intentional_slowmo"])

    # --- #0.5 ACTION_SPEED_NATURAL: global fast-forward + adjacent cliff ---

    def _speed_loop(self, shots):
        loop = wl.WorldLoop(state=_hero_state([(0.0, 0.0, 1.0)]),
                            preset="unrestricted")
        return loop, loop.run(shots)

    def _codes(self, results):
        return [v["code"] for r in results for v in r["violations"]]

    def test_global_fast_forward_warning_above_1_35(self):
        loop, res = self._speed_loop([wl.ShotStep("s1", 1.0, playback_speed_x=2.4)])
        self.assertIn("GLOBAL_FAST_FORWARD", self._codes(res))
        self.assertTrue(res[0]["passed"])  # non-blocking warning
        v = [x for x in res[0]["violations"]
             if x["code"] == "GLOBAL_FAST_FORWARD"][0]
        self.assertEqual(v["severity"], "warning")
        self.assertEqual(v["detail"]["recommended_max"], 1.35)
        # at the boundary 1.35 -> no warning
        _, ok = self._speed_loop([wl.ShotStep("s1", 1.0, playback_speed_x=1.35)])
        self.assertNotIn("GLOBAL_FAST_FORWARD", self._codes(ok))

    def test_global_fast_forward_exempt_when_marked(self):
        for flag in ("intentional_fast_forward", "speed_ramp_effect"):
            shot = wl.ShotStep("s1", 1.0, playback_speed_x=2.4, **{flag: True})
            _, res = self._speed_loop([shot])
            self.assertNotIn("GLOBAL_FAST_FORWARD", self._codes(res), flag)
        with self.assertRaises(ValueError):
            wl.ShotStep("s1", 1.0, playback_speed_x=1.25,
                        intentional_fast_forward="yes")

    def test_adjacent_speed_jump_warning_and_continuity(self):
        # 1.5 -> 2.43 cliff (the H-1 failure) -> both FF + delta warnings
        loop, res = self._speed_loop([
            wl.ShotStep("s1", 1.0, playback_speed_x=1.5),
            wl.ShotStep("s2", 1.0, playback_speed_x=2.43),
        ])
        codes_s2 = [v["code"] for v in res[1]["violations"]]
        self.assertIn("ADJACENT_SPEED_JUMP", codes_s2)
        jump = [v for v in res[1]["violations"]
                if v["code"] == "ADJACENT_SPEED_JUMP"][0]
        self.assertEqual(jump["severity"], "warning")
        self.assertAlmostEqual(jump["detail"]["delta_x"], 0.93, places=2)
        self.assertTrue(res[1]["passed"])
        # uniform 1.30x across shots -> no delta warning
        _, even = self._speed_loop([
            wl.ShotStep("s1", 1.0, playback_speed_x=1.3),
            wl.ShotStep("s2", 1.0, playback_speed_x=1.3),
            wl.ShotStep("s3", 1.0, playback_speed_x=1.3),
        ])
        self.assertFalse(any("ADJACENT_SPEED_JUMP" in [v["code"] for v in r["violations"]]
                             for r in even))
        # delta exactly 0.25 -> allowed; 0.26 -> warning
        _, edge = self._speed_loop([
            wl.ShotStep("s1", 1.0, playback_speed_x=1.05),
            wl.ShotStep("s2", 1.0, playback_speed_x=1.30),
        ])
        self.assertNotIn("ADJACENT_SPEED_JUMP", self._codes(edge))
        _, over = self._speed_loop([
            wl.ShotStep("s1", 1.0, playback_speed_x=1.04),
            wl.ShotStep("s2", 1.0, playback_speed_x=1.30),
        ])
        self.assertIn("ADJACENT_SPEED_JUMP", self._codes(over))

    def test_adjacent_speed_jump_exempt_with_ramp_or_contrast(self):
        for flags in ({"speed_ramp_effect": True}, {"intentional_speed_contrast": True}):
            shot = wl.ShotStep("s2", 1.0, playback_speed_x=1.3, **flags)
            _, res = self._speed_loop([
                wl.ShotStep("s1", 1.0, playback_speed_x=1.0), shot])
            self.assertNotIn("ADJACENT_SPEED_JUMP", self._codes(res))

    def test_spec_runner_reports_speed_warnings(self):
        spec = {
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0]},
            "enemies": [{"id": "e1", "pos": [0.0, 0.0, 1.0]}],
            "shots": [
                {"shot_id": "s1", "duration_s": 1.0, "playback_speed_x": 1.5},
                {"shot_id": "s2", "duration_s": 1.0, "playback_speed_x": 2.43},
            ],
        }
        out = wl.run_world_loop_spec(spec, preset="unrestricted")
        codes = [v["code"] for v in out["violations"]]
        self.assertIn("GLOBAL_FAST_FORWARD", codes)
        self.assertIn("ADJACENT_SPEED_JUMP", codes)
        self.assertEqual(out["error_count"], 0)
        self.assertTrue(out["passed"])


# ---------------------------------------------------------------------------
# 6. MCP server tool wrapper (optional mcp package)
# ---------------------------------------------------------------------------


@unittest.skipUnless(HAS_MCP, "mcp package not installed")
class TestServerWorldLoopTool(unittest.TestCase):
    def setUp(self):
        import server
        self.server = server

    def _spec(self, n_enemies=2):
        enemies = [{"id": f"e{i + 1}", "pos": [0.0, 0.0, 0.9 + i * 0.3]}
                   for i in range(n_enemies)]
        return {
            "terrain_width_m": 3.0,
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0]},
            "enemies": enemies,
            "shots": [{
                "shot_id": "s1", "duration_s": 1.0,
                "events": [
                    {"type": "mark", "kind": "scuff", "pos": [0.0, 0.0, 0.0]},
                    {"type": "hit", "attacker": "hero", "target": "e1"},
                ],
            }],
        }

    def test_tool_registered_and_stateless_awaiting_proposal(self):
        import asyncio
        tools = [t.name for t in asyncio.run(self.server.mcp.list_tools())]
        self.assertIn("choreo_world_loop_validate", tools)
        self.assertEqual(tools.count("choreo_world_loop_validate"), 1)
        self.assertIn("eval", tools)
        self.assertIn("choreo_previz_bundle", tools)

        before = json.dumps(self.server.state, sort_keys=True)
        raw = self.server.choreo_world_loop_validate(json.dumps(self._spec(2)))
        out = json.loads(raw)
        self.assertTrue(out["ok"])
        self.assertEqual(out["schema"], wl.LOOP_SCHEMA)
        self.assertEqual(out["status"], "awaiting_selection")
        self.assertTrue(out["passed"])
        self.assertEqual(out["proposal"]["suggested"], "alley_bottleneck")
        self.assertFalse(out["proposal"]["applied"])
        self.assertEqual(len(out["proposal"]["options"]), 4)
        self.assertEqual(out["shots"][0]["active_enemy_count"], 2)
        self.assertEqual(json.dumps(self.server.state, sort_keys=True), before)
        self.assertEqual(self.server.inspect(),
                         json.dumps({"empty": True}, ensure_ascii=False))

    def test_tool_explicit_preset_enforces_and_stays_stateless(self):
        spec = self._spec(2)
        out = json.loads(self.server.choreo_world_loop_validate(
            json.dumps(spec), preset="alley_bottleneck"))
        self.assertEqual(out["status"], "ok")
        self.assertTrue(out["passed"])
        self.assertEqual(out["selected_preset"], "alley_bottleneck")
        self.assertIsNone(out["proposal"])
        self.assertEqual(len(out["beats"]), 1)
        self.assertEqual(len(out["clip_gate_cards"]), 1)
        self.assertEqual(out["final_state"]["entities"]["e1"]["hp_state"], "winded")

        # 2 enemies exceed duel_1v1 cap of 1
        out2 = json.loads(self.server.choreo_world_loop_validate(
            json.dumps(spec), preset="duel_1v1"))
        self.assertEqual(out2["status"], "violations")
        self.assertFalse(out2["passed"])
        self.assertEqual(out2["violations"][0]["code"], "SECTOR_CAP_EXCEEDED")

        # unrestricted bypasses the cap
        out3 = json.loads(self.server.choreo_world_loop_validate(
            json.dumps(spec), preset="unrestricted"))
        self.assertEqual(out3["status"], "ok")
        self.assertEqual(out3["error_count"], 0)

    def test_tool_proposal_only_and_errors(self):
        spec = {
            "terrain_width_m": 3.0,
            "protagonist": {"id": "hero", "pos": [0.0, 0.0, 0.0]},
            "enemies": [{"id": "e1", "pos": [0.0, 0.0, 0.9]}],
        }
        out = json.loads(self.server.choreo_world_loop_validate(json.dumps(spec)))
        self.assertEqual(out["status"], "awaiting_selection")
        self.assertEqual(out["proposal"]["suggested"], "duel_1v1")
        self.assertEqual(out["shot_count"], 0)

        bad = json.loads(self.server.choreo_world_loop_validate("{not json"))
        self.assertFalse(bad["ok"])
        self.assertIn("error", bad)
        bad2 = json.loads(self.server.choreo_world_loop_validate(""))
        self.assertFalse(bad2["ok"])
        bad3 = json.loads(self.server.choreo_world_loop_validate(
            json.dumps(self._spec()), preset="bogus"))
        self.assertFalse(bad3["ok"])
        self.assertIn("preset", bad3["error"])
        bad4 = json.loads(self.server.choreo_world_loop_validate(json.dumps([])))
        self.assertFalse(bad4["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
