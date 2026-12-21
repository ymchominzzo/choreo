#!/usr/bin/env python3
"""Tests for motion_chain (운동 사슬·동작 분해·프리비즈→키프레임 역추출 루프,
2026-12-21) and its compile_prompt wiring.

Run: python3 test_motion_chain.py   (vendor 불필요)
"""
import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import motion_chain as mc  # noqa: E402
from prompt_compile import compile_prompt  # noqa: E402


def good_chain_action():
    return {
        "name": "diagonal slash",
        "t_start": 0.0,
        "t_end": 0.45,
        "decompose": ["foot", "pelvis", "arm"],
        "chain": {"pelvis": 0.10, "shoulders": 0.18,
                  "arm": 0.26, "blade_tip": 0.34},
    }


def good_chain_decl():
    return {"actions": [good_chain_action()]}


def good_loop_decl():
    return {
        "source": "previz",
        "steps": list(mc.LOOP_STEPS),
        "clip_duration_s": 8.0,
        "keyframes": [{"t": 0.4 + 0.9 * i, "pose": f"pose {i}"}
                      for i in range(8)],
        "fix_windows": [{"t_start": 3.2, "t_end": 3.6,
                         "instruction": "다리를 더 쭉 펴고 더 빠르게 달려"}],
    }


def rules(result):
    return {c["rule"] for c in result["lint"]}


def failing(result, severity="error"):
    return {c["rule"] for c in result["lint"]
            if not c["ok"] and c["severity"] == severity}


class TestMotionChainValidate(unittest.TestCase):
    def test_good_declaration_passes_clean(self):
        r = mc.validate_motion_chain(good_chain_decl())
        self.assertTrue(r["passed"])
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["warnings"], [])
        self.assertEqual(r["schema"], "verdict/1")
        self.assertEqual(r["tool"], "motion_chain")
        self.assertEqual(r["action_count"], 1)
        self.assertIn("motion_chain_order", rules(r))

    def test_single_action_dict_accepted(self):
        r = mc.validate_motion_chain(good_chain_action())
        self.assertTrue(r["passed"])
        self.assertEqual(r["warnings"], [])

    def test_not_a_dict_fails(self):
        r = mc.validate_motion_chain(["pelvis", "arm"])
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_format", failing(r))

    def test_empty_actions_fails(self):
        r = mc.validate_motion_chain({"actions": []})
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_format", failing(r))

    def test_arm_leading_is_wrist_driven(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": 0.20, "shoulders": 0.10,
                      "arm": 0.05, "blade_tip": 0.30}
        r = mc.validate_motion_chain({"actions": [a]})
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_wrist_driven", failing(r))

    def test_blade_tip_first_is_wrist_driven(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": 0.10, "shoulders": 0.20,
                      "arm": 0.30, "blade_tip": 0.05}
        r = mc.validate_motion_chain(a)
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_wrist_driven", failing(r))

    def test_equal_peak_times_not_sequential(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": 0.10, "shoulders": 0.10,
                      "arm": 0.20, "blade_tip": 0.30}
        r = mc.validate_motion_chain(a)
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_wrist_driven", failing(r))

    def test_missing_link_is_error(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": 0.10, "shoulders": 0.18, "arm": 0.26}
        r = mc.validate_motion_chain(a)
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_incomplete", failing(r))

    def test_missing_chain_is_warning_only(self):
        a = good_chain_action()
        a.pop("chain")
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertIn("motion_chain_missing", failing(r, "warning"))

    def test_chain_bounds_warns(self):
        a = good_chain_action()
        a["chain"]["blade_tip"] = 0.60   # window ends at 0.45
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertIn("motion_chain_bounds", failing(r, "warning"))

    def test_chain_list_and_korean_keys_accepted(self):
        a = good_chain_action()
        a["chain"] = [{"part": "골반", "t": 0.10},
                      {"part": "어깨", "t": 0.18},
                      {"part": "팔", "t": 0.26},
                      {"part": "칼끝", "t": 0.34}]
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertEqual(r["warnings"], [])

    def test_chain_korean_dict_keys_accepted(self):
        a = good_chain_action()
        a["chain"] = {"골반": 0.10, "어깨": 0.18, "팔": 0.26, "칼끝": 0.34}
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertEqual(r["warnings"], [])

    def test_unknown_link_warns(self):
        a = good_chain_action()
        a["chain"]["left_elbow"] = 0.15
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertIn("motion_chain_unknown_link", failing(r, "warning"))

    def test_chain_format_error(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": "early", "shoulders": 0.18,
                      "arm": 0.26, "blade_tip": 0.34}
        r = mc.validate_motion_chain(a)
        self.assertFalse(r["passed"])
        self.assertIn("motion_chain_format", failing(r))
        a["chain"] = 3.5
        r = mc.validate_motion_chain(a)
        self.assertIn("motion_chain_format", failing(r))


class TestDecompose(unittest.TestCase):
    def test_decompose_missing_warns(self):
        a = good_chain_action()
        a.pop("decompose")
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertIn("motion_decompose_missing", failing(r, "warning"))

    def test_distal_only_decomposition_fails(self):
        a = good_chain_action()
        a["decompose"] = ["wrist", "blade_tip"]
        r = mc.validate_motion_chain(a)
        self.assertFalse(r["passed"])
        self.assertIn("motion_decompose_distal_only", failing(r))

    def test_base_without_center_warns(self):
        a = good_chain_action()
        a["decompose"] = ["foot", "arm"]
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertIn("motion_decompose_center_missing",
                      failing(r, "warning"))

    def test_unknown_element_warns(self):
        a = good_chain_action()
        a["decompose"] = ["foot", "pelvis", "arm", "tail"]
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertIn("motion_decompose_unknown", failing(r, "warning"))

    def test_decompose_format_error(self):
        a = good_chain_action()
        a["decompose"] = "foot,pelvis,arm"
        r = mc.validate_motion_chain(a)
        self.assertFalse(r["passed"])
        self.assertIn("motion_decompose_format", failing(r))

    def test_korean_decompose_terms(self):
        a = good_chain_action()
        a["decompose"] = ["발", "골반", "팔"]
        r = mc.validate_motion_chain(a)
        self.assertTrue(r["passed"])
        self.assertEqual(r["warnings"], [])

    def test_multi_action_validates_each(self):
        bad = good_chain_action()
        bad["chain"] = {"pelvis": 0.30, "shoulders": 0.20,
                        "arm": 0.10, "blade_tip": 0.40}
        r = mc.validate_motion_chain({"actions": [good_chain_action(), bad]})
        self.assertFalse(r["passed"])
        self.assertEqual(r["action_count"], 2)
        self.assertIn("motion_chain_wrist_driven", failing(r))
        detail = [c["detail"] for c in r["errors"]
                  if c["rule"] == "motion_chain_wrist_driven"][0]
        self.assertIn("actions[1]", detail)


class TestMotionChainCompile(unittest.TestCase):
    def test_compile_emits_canonical_fragments(self):
        r = mc.compile_motion_chain(good_chain_decl())
        self.assertEqual(r["schema"], "motion-chain-compile/1")
        text = "\n".join(r["prompt_fragments"])
        self.assertIn("동작 분해: 발 → 골반 → 팔", text)
        self.assertIn("발이 먼저 자리를 잡고", text)
        self.assertIn("골반 → 어깨 → 팔 → 칼끝", text)
        self.assertIn("손목이 아니라 골반에서 시작됨", text)
        # peak times quantized to window bands, 4 losses
        q = [u for u in r["unsupported"] if u["loss"] == "quantized"]
        self.assertEqual(len(q), 4)
        self.assertEqual(q[0]["value"], 0.10)
        self.assertIn("0–25%", q[0]["reason"])
        self.assertTrue(any(u["source"].endswith("chain.blade_tip")
                            and "75–100%" in u["reason"] for u in q))

    def test_compile_without_window_records_partial(self):
        a = good_chain_action()
        a.pop("t_start")
        a.pop("t_end")
        r = mc.compile_motion_chain({"actions": [a]})
        text = "\n".join(r["prompt_fragments"])
        self.assertIn("골반 → 어깨 → 팔 → 칼끝", text)
        p = [u for u in r["unsupported"] if u["loss"] == "partial"]
        self.assertEqual(len(p), 4)

    def test_compile_drops_wrist_driven_chain_fragment(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": 0.10, "shoulders": 0.05,
                      "arm": 0.02, "blade_tip": 0.30}
        r = mc.compile_motion_chain({"actions": [a]})
        text = "\n".join(r["prompt_fragments"])
        self.assertNotIn("손목이 아니라 골반", text)
        self.assertTrue(any(u["source"].endswith("chain")
                            and u["loss"] == "dropped"
                            for u in r["unsupported"]))

    def test_compile_drops_incomplete_chain(self):
        a = good_chain_action()
        a["chain"] = {"pelvis": 0.10, "arm": 0.26, "blade_tip": 0.34}
        r = mc.compile_motion_chain({"actions": [a]})
        self.assertFalse(any("골반 → 어깨" in f
                             for f in r["prompt_fragments"]))
        self.assertTrue(any(u["source"].endswith("chain")
                            and u["loss"] == "dropped"
                            for u in r["unsupported"]))

    def test_compile_drops_distal_only_decompose(self):
        a = good_chain_action()
        a["decompose"] = ["wrist", "blade"]
        r = mc.compile_motion_chain({"actions": [a]})
        text = "\n".join(r["prompt_fragments"])
        self.assertNotIn("동작 분해", text)
        self.assertTrue(any(u["source"].endswith("decompose")
                            and u["loss"] == "dropped"
                            for u in r["unsupported"]))

    def test_compile_records_unknown_keys_and_elements(self):
        a = good_chain_action()
        a["mood"] = "fierce"
        a["decompose"] = ["foot", "pelvis", "arm", "tail"]
        r = mc.compile_motion_chain({"actions": [a]})
        dropped = [u for u in r["unsupported"] if u["loss"] == "dropped"]
        self.assertTrue(any(u["source"].endswith(".mood") for u in dropped))
        self.assertTrue(any(u["value"] == "tail" for u in dropped))

    def test_compile_not_dict_raises(self):
        with self.assertRaises(TypeError):
            mc.compile_motion_chain("nope")


class TestKeyframeLoopValidate(unittest.TestCase):
    def test_good_loop_passes_clean(self):
        r = mc.validate_keyframe_loop(good_loop_decl())
        self.assertTrue(r["passed"])
        self.assertEqual(r["errors"], [])
        self.assertEqual(r["warnings"], [])
        self.assertEqual(r["tool"], "keyframe_loop")
        self.assertEqual(r["step_count"], 7)
        self.assertEqual(r["keyframe_count"], 8)
        self.assertEqual(r["fix_window_count"], 1)

    def test_count_form_accepted(self):
        d = good_loop_decl()
        d["keyframes"] = 8
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertEqual(r["warnings"], [])

    def test_not_a_dict_fails(self):
        r = mc.validate_keyframe_loop("loop")
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_format", failing(r))

    def test_oneshot_source_fails(self):
        d = good_loop_decl()
        d["source"] = "one_shot"
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_oneshot", failing(r))

    def test_unknown_source_warns(self):
        d = good_loop_decl()
        d["source"] = "dream"
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_source_unknown", failing(r, "warning"))

    def test_steps_missing_warns(self):
        d = good_loop_decl()
        d.pop("steps")
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_steps_missing", failing(r, "warning"))

    def test_missing_regenerate_step_fails(self):
        d = good_loop_decl()
        d["steps"] = ["decompose", "rough_motion", "previz",
                      "keyframe_extract", "timestamp_fix", "apply"]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_step_missing", failing(r))

    def test_out_of_order_step_fails(self):
        d = good_loop_decl()
        d["steps"] = ["previz", "decompose", "rough_motion",
                      "keyframe_extract", "regenerate", "timestamp_fix",
                      "apply"]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_step_order", failing(r))

    def test_extract_without_source_step_fails(self):
        d = good_loop_decl()
        d["steps"] = ["keyframe_extract", "regenerate", "apply"]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_source_missing", failing(r))

    def test_unknown_step_warns(self):
        d = good_loop_decl()
        d["steps"] = list(mc.LOOP_STEPS) + ["vibe_check"]
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_step_unknown", failing(r, "warning"))

    def test_keyframes_missing_warns(self):
        d = good_loop_decl()
        d.pop("keyframes")
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_keyframes_missing",
                      failing(r, "warning"))

    def test_keyframe_count_under_two_fails(self):
        d = good_loop_decl()
        d["keyframes"] = [{"t": 0.4, "pose": "a"}]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_keyframe_count", failing(r))

    def test_keyframe_count_outside_band_warns(self):
        d = good_loop_decl()
        d["keyframes"] = 20
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_keyframe_count", failing(r, "warning"))

    def test_keyframe_count_non_integer_fails(self):
        d = good_loop_decl()
        d["keyframes"] = 7.5
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_keyframe_format", failing(r))

    def test_keyframe_times_must_increase(self):
        d = good_loop_decl()
        d["keyframes"][3]["t"] = d["keyframes"][2]["t"]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_keyframe_time", failing(r))

    def test_keyframe_time_needs_number(self):
        d = good_loop_decl()
        d["keyframes"][0] = {"t": "start", "pose": "x"}
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_keyframe_time", failing(r))

    def test_keyframe_time_outside_clip_fails(self):
        d = good_loop_decl()
        d["keyframes"][-1]["t"] = 9.5   # clip 8.0s
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_keyframe_bounds", failing(r))

    def test_fix_window_format_and_bounds(self):
        d = good_loop_decl()
        d["fix_windows"] = [{"t_start": 3.6, "t_end": 3.2,
                             "instruction": "x"}]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_fix_window_format", failing(r))
        d["fix_windows"] = [{"t_start": 7.5, "t_end": 8.5,
                             "instruction": "x"}]
        r = mc.validate_keyframe_loop(d)
        self.assertIn("keyframe_loop_fix_window_bounds", failing(r))

    def test_fix_window_wide_warns(self):
        d = good_loop_decl()
        d["fix_windows"] = [{"t_start": 1.0, "t_end": 3.0,
                             "instruction": "fix posture"}]
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_fix_window_wide", failing(r, "warning"))

    def test_fix_instruction_missing_fails(self):
        d = good_loop_decl()
        d["fix_windows"] = [{"t_start": 3.2, "t_end": 3.6}]
        r = mc.validate_keyframe_loop(d)
        self.assertFalse(r["passed"])
        self.assertIn("keyframe_loop_fix_instruction_missing",
                      failing(r))

    def test_fix_window_overlap_warns(self):
        d = good_loop_decl()
        d["fix_windows"] = [
            {"t_start": 3.2, "t_end": 3.8, "instruction": "a"},
            {"t_start": 3.5, "t_end": 4.0, "instruction": "b"}]
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_fix_window_overlap",
                      failing(r, "warning"))

    def test_timestamp_step_without_windows_warns(self):
        d = good_loop_decl()
        d.pop("fix_windows")
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_fix_missing", failing(r, "warning"))

    def test_fix_windows_without_timestamp_step_warns(self):
        d = good_loop_decl()
        d["steps"] = ["decompose", "rough_motion", "previz",
                      "keyframe_extract", "regenerate", "apply"]
        r = mc.validate_keyframe_loop(d)
        self.assertTrue(r["passed"])
        self.assertIn("keyframe_loop_timestamp_step_missing",
                      failing(r, "warning"))


class TestKeyframeLoopCompile(unittest.TestCase):
    def test_compile_emits_loop_fragments(self):
        r = mc.compile_keyframe_loop(good_loop_decl())
        self.assertEqual(r["schema"], "keyframe-loop-compile/1")
        text = "\n".join(r["prompt_fragments"])
        self.assertIn("러프한 프리비즈에서 역동적인 중간 포즈 키프레임 이미지 "
                      "8장을 뽑아 레퍼런스로 다시 투입", text)
        self.assertIn("루프 순서: 동작 분해 → 러프 모션 → 프리비즈 → "
                      "키프레임 추출·교정 → 재생성·스무딩 → 타임스탬프 수정 → "
                      "적용", text)
        self.assertIn("[0.40–0.45초 구간] 역동적인 중간 포즈: pose 0", text)
        self.assertIn("[3.20–3.60초 구간만 수정] 다리를 더 쭉 펴고 더 빠르게 "
                      "달려 — 이 구간 밖의 동작과 타이밍은 그대로 유지함.",
                      text)
        # 8 keyframe times quantized, 2 fix-window times partial
        q = [u for u in r["unsupported"] if u["loss"] == "quantized"]
        p = [u for u in r["unsupported"] if u["loss"] == "partial"]
        self.assertEqual(len(q), 8)
        self.assertEqual(len(p), 2)
        self.assertTrue(all("keyframes[" in u["source"] for u in q))
        self.assertTrue(any(u["source"].endswith("fix_windows[0].t_start")
                            for u in p))

    def test_compile_first_clip_and_smoothing(self):
        d = good_loop_decl()
        d["source"] = "first_clip"
        d["keyframes"] = 8
        d["smoothing"] = "interpolate"
        r = mc.compile_keyframe_loop(d)
        text = "\n".join(r["prompt_fragments"])
        self.assertIn("1차 생성 클립에서 역동적인 중간 포즈 키프레임 이미지 "
                      "8장", text)
        self.assertIn("키프레임 8장 사이를 보간해", text)

    def test_compile_oneshot_source_drops_loop_sentence(self):
        d = good_loop_decl()
        d["source"] = "one_shot"
        r = mc.compile_keyframe_loop(d)
        self.assertFalse(any("키프레임 이미지" in f
                             for f in r["prompt_fragments"]))
        self.assertTrue(any(u["source"] == "keyframe_loop.source"
                            and u["loss"] == "dropped"
                            for u in r["unsupported"]))

    def test_compile_out_of_order_steps_dropped(self):
        d = good_loop_decl()
        d["steps"] = ["previz", "decompose", "keyframe_extract",
                      "regenerate", "apply"]
        r = mc.compile_keyframe_loop(d)
        self.assertFalse(any(f.startswith("루프 순서") for f in
                             r["prompt_fragments"]))
        self.assertTrue(any(u["source"] == "keyframe_loop.steps"
                            and u["loss"] == "dropped"
                            for u in r["unsupported"]))

    def test_compile_unknown_step_and_key_dropped(self):
        d = good_loop_decl()
        d["steps"] = list(mc.LOOP_STEPS) + ["vibe_check"]
        d["magic"] = True
        r = mc.compile_keyframe_loop(d)
        dropped = [u for u in r["unsupported"] if u["loss"] == "dropped"]
        self.assertTrue(any(u["value"] == "vibe_check" for u in dropped))
        self.assertTrue(any(u["source"].endswith(".magic")
                            for u in dropped))

    def test_compile_bad_fix_window_dropped(self):
        d = good_loop_decl()
        d["fix_windows"] = [{"t_start": 3.6, "t_end": 3.2,
                             "instruction": "x"},
                            {"t_start": 3.2, "t_end": 3.6}]
        r = mc.compile_keyframe_loop(d)
        self.assertFalse(any("구간만 수정" in f
                             for f in r["prompt_fragments"]))
        self.assertEqual(len([u for u in r["unsupported"]
                              if u["loss"] == "dropped"]), 2)

    def test_compile_missing_keyframes_dropped(self):
        d = good_loop_decl()
        d.pop("keyframes")
        r = mc.compile_keyframe_loop(d)
        self.assertTrue(any(u["loss"] == "dropped"
                            and u["source"] == "keyframe_loop.keyframes"
                            for u in r["unsupported"]))

    def test_compile_not_dict_raises(self):
        with self.assertRaises(TypeError):
            mc.compile_keyframe_loop(None)


class TestPromptCompileWiring(unittest.TestCase):
    def test_compile_prompt_motion_chain_and_keyframe_loop(self):
        out = compile_prompt({"subject": "검객",
                              "motion_chain": good_chain_decl(),
                              "keyframe_loop": good_loop_decl()})
        text = "\n".join(out["prompt_fragments"])
        self.assertTrue(text.startswith("검객"))
        self.assertIn("골반 → 어깨 → 팔 → 칼끝", text)
        self.assertIn("키프레임 이미지 8장", text)
        self.assertIn("motion_chain_compile", out)
        self.assertIn("keyframe_loop_compile", out)
        self.assertTrue(out["motion_chain_compile"]["validate"]["passed"])
        self.assertTrue(out["keyframe_loop_compile"]["validate"]["passed"])
        # no unknown-key loss for the two new keys
        self.assertFalse(any(u["source"] in ("motion_chain", "keyframe_loop")
                             for u in out["unsupported"]))

    def test_compile_prompt_non_dict_recorded_dropped(self):
        out = compile_prompt({"motion_chain": "slash",
                              "keyframe_loop": ["previz"]})
        self.assertTrue(any(u["source"] == "motion_chain"
                            and u["loss"] == "dropped"
                            for u in out["unsupported"]))
        self.assertTrue(any(u["source"] == "keyframe_loop"
                            and u["loss"] == "dropped"
                            for u in out["unsupported"]))

    def test_determinism(self):
        a = mc.validate_motion_chain(good_chain_decl())
        b = mc.validate_motion_chain(copy.deepcopy(good_chain_decl()))
        self.assertEqual(a, b)
        c = mc.validate_keyframe_loop(good_loop_decl())
        d = mc.validate_keyframe_loop(copy.deepcopy(good_loop_decl()))
        self.assertEqual(c, d)
        e = mc.compile_keyframe_loop(good_loop_decl())
        f = mc.compile_keyframe_loop(copy.deepcopy(good_loop_decl()))
        self.assertEqual(e, f)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(
        sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if result.wasSuccessful():
        print(f"ALL PASS ({result.testsRun} tests)")
        sys.exit(0)
    sys.exit(1)
