#!/usr/bin/env python3
"""Tests for previz_bundle.py (stateless bundle core) and server.py's
`choreo_previz_bundle` MCP tool.

Run:
    python3 test_previz_bundle.py
    python3 -S test_previz_bundle.py      # stdlib 전용 경로 (Pillow 없이 skip 처리 검증)

The server-wrapper tests need the optional `mcp` package (requirements.txt); they
are skipped cleanly when it is absent. The core bundle tests always run.
"""
import importlib.util
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import previz_bundle as pb  # noqa: E402
import test_previz_3d as t3  # noqa: E402

HAS_PIL = importlib.util.find_spec("PIL") is not None
HAS_MCP = importlib.util.find_spec("mcp") is not None

PNG_PASSES = ("openpose", "depth", "normal")


def make_scene_spec(frames=None):
    track = t3.make_sway_track(frames=3, fps=30.0)
    spec = {
        "entities": [
            {"name": "A_front", "track": track, "offset": [0.0, 0.0, 0.6]},
            {"name": "B_back", "track": track, "offset": [0.2, 0.15, -0.8]},
        ],
        "frames": frames if frames is not None else [0, 2],
    }
    return spec


class TestPrevizBundleCore(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.out = os.path.join(self.td.name, "bundle")

    def test_full_bundle_manifest_and_files(self):
        spec = make_scene_spec([0, 2])
        before = json.dumps(spec, sort_keys=True)
        m = pb.build_previz_bundle(spec, self.out, width=160, height=90)
        self.assertEqual(m["schema"], pb.BUNDLE_SCHEMA)
        self.assertEqual(m["schema"], "choreo-previz-bundle/1")
        self.assertTrue(m["ok"])
        self.assertEqual(m["out_dir"], os.path.abspath(self.out))
        self.assertEqual(m["camera_convention"], "physical")
        self.assertEqual(m["resolution"], [160, 90])
        self.assertEqual(m["format"], "coco18")
        self.assertEqual(m["passes"], ["openpose", "depth", "normal", "bvh"])
        self.assertEqual(m["entity_names"], ["A_front", "B_back"])
        self.assertEqual(m["frames"], [0, 2])
        self.assertEqual(m["frame_count"], 2)
        self.assertIsInstance(m["warnings"], list)
        self.assertIsInstance(m["cameras"], list)
        self.assertEqual(len(m["cameras"]), 2)
        self.assertEqual([c["frame"] for c in m["cameras"]], [0, 2])
        # 가림 통계: 뒤 엔티티 키포인트 일부가 앞 엔티티에 가려진다
        occ = m["occlusion_stats"]["openpose"]
        self.assertEqual(occ["test"], "shared_z_buffer")
        self.assertEqual(occ["margin_m"], 0.12)
        self.assertGreater(occ["occluded_total"], 0)
        self.assertEqual(occ["by_entity"]["A_front"]["occluded"], 0)
        self.assertEqual(occ["by_entity"]["B_back"]["occluded"], occ["occluded_total"])
        self.assertEqual(len(occ["frames"]), 2)
        self.assertEqual(occ["frames"][0]["frame"], 0)
        # BVH: 엔티티별 2개, 실제 파일과 내용
        self.assertEqual(len(m["files"]["bvh"]), 2)
        for item in m["files"]["bvh"]:
            self.assertTrue(os.path.isfile(item["path"]), item)
            text = Path(item["path"]).read_text(encoding="utf-8")
            self.assertTrue(text.startswith("HIERARCHY\n"))
            parsed = t3.parse_bvh(text)
            self.assertEqual(parsed["frames"], 3)
        self.assertEqual([i["entity"] for i in m["files"]["bvh"]], ["A_front", "B_back"])
        # PNG 패스: Pillow 가 있으면 실제 파일, 없으면 skipped 에 사유와 함께
        if HAS_PIL:
            self.assertEqual(m["skipped"], [])
            for pname in PNG_PASSES:
                self.assertEqual(len(m["files"][pname]), 2)
                for path in m["files"][pname]:
                    self.assertTrue(os.path.isfile(path), path)
                    self.assertGreater(os.path.getsize(path), 100)
            self.assertTrue(m["files"]["openpose"][0].endswith("openpose_f0000.png"))
            self.assertTrue(m["files"]["depth"][1].endswith("depth_f0002.png"))
            self.assertTrue(m["files"]["normal"][0].endswith("normal_f0000.png"))
        else:
            skipped = {s["pass"]: s["reason"] for s in m["skipped"]}
            for pname in PNG_PASSES:
                self.assertIn(pname, skipped)
                self.assertIn("Pillow", skipped[pname])
                self.assertEqual(m["files"][pname], [])
        # 입력 스펙은 변하지 않는다
        self.assertEqual(json.dumps(spec, sort_keys=True), before)

    def test_explicit_passes_and_blade_pass(self):
        spec = make_scene_spec([0])
        # id_mask + blade 포함 전부
        b = dict(spec["entities"][1])
        b["blade"] = {"start": [-0.8, 1.3, 0.0], "end": [0.8, 1.3, 0.0], "radius_m": 0.06}
        spec = {"entities": [spec["entities"][0], b], "frames": [0]}
        m = pb.build_previz_bundle(spec, self.out, passes="openpose,id_mask,blade,bvh",
                                   width=160, height=90)
        self.assertEqual(m["passes"], ["openpose", "id_mask", "blade", "bvh"])
        if HAS_PIL:
            self.assertEqual(len(m["files"]["id_mask"]), 1)
            self.assertEqual(len(m["files"]["blade_layer"]), 1)
            self.assertTrue(m["files"]["blade_layer"][0].endswith("blade_layer_f0000.png"))
            self.assertGreater(os.path.getsize(m["files"]["blade_layer"][0]), 100)
        self.assertGreater(m["occlusion_stats"]["blade"]["pixels_total"], 0)

    def test_bvh_rotation_source_native_vs_fallback(self):
        native = t3.make_twist_track(rolls=(0.0, 60.0))
        legacy = t3.make_sway_track(frames=2)
        spec = {"entities": [{"name": "Roll", "track": native},
                             {"name": "Old", "track": legacy}], "frames": [0]}
        m = pb.build_previz_bundle(spec, self.out, passes=["bvh"])
        self.assertEqual(m["frame_count"], 1)
        self.assertEqual([i["entity"] for i in m["files"]["bvh"]], ["Roll", "Old"])
        src = {i["entity"]: i["rotation_source"] for i in m["files"]["bvh"]}
        self.assertEqual(src, {"Roll": "native_local_rotations",
                               "Old": "reconstructed_from_positions"})
        # 네이티브 회전 채널이 있으면 BVH 에 60° 뼈축 롤이 살아 있다 (physical: −60°)
        text = Path(m["files"]["bvh"][0]["path"]).read_text(encoding="utf-8")
        parsed = t3.parse_bvh(text)
        world = t3.evaluate_bvh_world(parsed)
        bidx = {j["name"]: i for i, j in enumerate(parsed["joints"])}
        self.assertAlmostEqual(
            t3._twist_deg(world[1][1][bidx["forearm"]], t3.TWIST_BONE_AXIS),
            -60.0, places=3)
        # 폴백 트랙(회전 채널 없음)은 항상 유한한 값으로 떨어지고 메타데이터가 폴백이다
        old = t3.parse_bvh(Path(m["files"]["bvh"][1]["path"]).read_text(encoding="utf-8"))
        self.assertEqual(src["Old"], "reconstructed_from_positions")
        for row in old["rows"]:
            self.assertTrue(all(math.isfinite(v) for v in row))

    def test_bvh_only_and_pass_normalization(self):
        spec = make_scene_spec([0])
        m = pb.build_previz_bundle(spec, self.out, passes=["bvh"])
        self.assertEqual(m["passes"], ["bvh"])
        self.assertEqual(len(m["files"]["bvh"]), 2)
        self.assertEqual(m["files"]["openpose"], [])
        self.assertEqual(m["occlusion_stats"], {})
        self.assertEqual(m["skipped"], [])
        self.assertEqual(pb.normalize_passes(None), ["openpose", "depth", "normal", "bvh"])
        self.assertEqual(pb.normalize_passes(""), ["openpose", "depth", "normal", "bvh"])
        self.assertEqual(pb.normalize_passes('["depth", "bvh", "depth"]'), ["depth", "bvh"])
        with self.assertRaises(ValueError):
            pb.normalize_passes("openpose,sonar")
        with self.assertRaises(ValueError):
            pb.build_previz_bundle(spec, self.out, passes="nope")
        # spec 안의 passes 로 대체 가능
        m2 = pb.build_previz_bundle({**spec, "passes": ["bvh"]}, self.out)
        self.assertEqual(m2["passes"], ["bvh"])

    def test_single_track_shorthand_and_track_path(self):
        track = t3.make_sway_track(frames=2)
        track_path = os.path.join(self.td.name, "track.json")
        Path(track_path).write_text(json.dumps(track), encoding="utf-8")
        m = pb.build_previz_bundle({"track_path": track_path, "frames": [0]},
                                   os.path.join(self.td.name, "single"), passes="bvh")
        self.assertTrue(m["ok"])
        self.assertEqual(m["entity_names"], ["gnm"])
        self.assertEqual(len(m["files"]["bvh"]), 1)
        self.assertTrue(m["files"]["bvh"][0]["path"].endswith("bvh_gnm.bvh"))
        # 인라인 track + offset 이 BVH 루트 위치에 반영된다 (physical: +x 그대로, z 부호 반전)
        m0 = pb.build_previz_bundle({"track": track, "frames": [0]},
                                    os.path.join(self.td.name, "s0"), passes="bvh")
        m1 = pb.build_previz_bundle({"track": track, "offset": [1.0, 0.0, 0.0], "frames": [0]},
                                    os.path.join(self.td.name, "s1"), passes="bvh")
        w0 = t3.evaluate_bvh(t3.parse_bvh(Path(m0["files"]["bvh"][0]["path"]).read_text()))
        w1 = t3.evaluate_bvh(t3.parse_bvh(Path(m1["files"]["bvh"][0]["path"]).read_text()))
        self.assertAlmostEqual(w1[0][0][0] - w0[0][0][0], 100.0, delta=0.05)   # +1m → +100cm

    def test_entity_missing_frame_warning_and_all_frames(self):
        t_long = t3.make_sway_track(frames=4)
        t_short = t3.make_sway_track(frames=2)
        spec = {"entities": [{"name": "Long", "track": t_long},
                             {"name": "Short", "track": t_short}],
                "frames": [0, 3]}
        m = pb.build_previz_bundle(spec, self.out, passes="bvh", width=64, height=36)
        self.assertTrue(m["ok"])
        self.assertEqual(m["frames"], [0, 3])
        self.assertTrue(any("Short" in w and "frame 3" in w for w in m["warnings"]),
                        m["warnings"])
        # frames "all" → 가장 긴 트랙 길이
        m_all = pb.build_previz_bundle({**spec, "frames": "all"},
                                       os.path.join(self.td.name, "all"), passes="bvh")
        self.assertEqual(m_all["frames"], [0, 1, 2, 3])
        # 모든 프레임이 범위 밖 → ok False
        m_bad = pb.build_previz_bundle({**spec, "frames": [99]},
                                       os.path.join(self.td.name, "bad"), passes="bvh")
        self.assertFalse(m_bad["ok"])
        self.assertIn("no frame", m_bad["error"])

    def test_blade_pass_without_blade_is_skipped_with_reason(self):
        spec = make_scene_spec([0])
        m = pb.build_previz_bundle(spec, self.out, passes="blade", width=64, height=36)
        self.assertTrue(m["ok"])
        skipped = {s["pass"]: s["reason"] for s in m["skipped"]}
        self.assertEqual(skipped.get("blade"), "no blade in scene")
        self.assertEqual(m["files"]["blade_layer"], [])

    def test_spec_errors(self):
        with self.assertRaises(ValueError):
            pb.build_previz_bundle("", self.out)
        with self.assertRaises(ValueError):
            pb.build_previz_bundle("{not json", self.out)
        with self.assertRaises(ValueError):
            pb.build_previz_bundle(make_scene_spec(), "")
        with self.assertRaises(ValueError):
            pb.build_previz_bundle({}, self.out)
        with self.assertRaises(ValueError):
            pb.build_previz_bundle({"entities": []}, self.out)
        with self.assertRaises(ValueError):
            pb.build_previz_bundle({"entities": [{"name": "x"}]}, self.out)
        with self.assertRaises(ValueError):
            pb.build_previz_bundle({**make_scene_spec(), "frames": [-1]}, self.out)
        with self.assertRaises(ValueError):
            pb.build_previz_bundle(make_scene_spec(), self.out, format="mpi")
        with self.assertRaises(ValueError):
            pb.build_previz_bundle(make_scene_spec(), self.out, camera_convention="mirror")
        with self.assertRaises(ValueError):
            pb.build_previz_bundle(make_scene_spec(), self.out, width=-5)


@unittest.skipUnless(HAS_MCP, "mcp package not installed")
class TestServerPrevizBundleTool(unittest.TestCase):
    def setUp(self):
        import server
        self.server = server
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)

    def test_tool_registered_and_stateless_manifest(self):
        import asyncio
        tools = [t.name for t in asyncio.run(self.server.mcp.list_tools())]
        self.assertIn("choreo_previz_bundle", tools)
        self.assertIn("eval", tools)             # 기존 도구들 그대로
        self.assertEqual(tools.count("choreo_previz_bundle"), 1)

        spec = make_scene_spec([0])
        before_state = json.dumps(self.server.state, sort_keys=True)
        self.assertEqual(self.server.state, {"dsl": None, "result": None, "snapshots": {}})
        self.assertEqual(self.server.inspect(), json.dumps({"empty": True}, ensure_ascii=False))
        raw = self.server.choreo_previz_bundle(
            json.dumps(spec), self.td.name, passes='["openpose","depth","normal","id_mask","bvh"]',
            width=160, height=90)
        m = json.loads(raw)
        self.assertEqual(m["schema"], pb.BUNDLE_SCHEMA)
        self.assertTrue(m["ok"])
        self.assertEqual(m["frame_count"], 1)
        self.assertEqual(m["resolution"], [160, 90])
        self.assertEqual(m["camera_convention"], "physical")
        self.assertEqual(len(m["files"]["bvh"]), 2)
        self.assertIn("occlusion_stats", m)
        self.assertGreater(m["occlusion_stats"]["openpose"]["occluded_total"], 0)
        self.assertIn("warnings", m)
        self.assertIn("skipped", m)
        # 무상태: 기존 커밋 상태·inspect 는 그대로, 도구는 state 를 만들지도 않는다
        self.assertEqual(json.dumps(self.server.state, sort_keys=True), before_state)
        self.assertEqual(self.server.inspect(), json.dumps({"empty": True}, ensure_ascii=False))

    def test_tool_default_passes_and_error_manifest(self):
        spec = make_scene_spec([0])
        m = json.loads(self.server.choreo_previz_bundle(json.dumps(spec), self.td.name,
                                                        width=160, height=90))
        self.assertTrue(m["ok"])
        self.assertEqual(m["passes"], ["openpose", "depth", "normal", "bvh"])
        bad = json.loads(self.server.choreo_previz_bundle("{not json", self.td.name))
        self.assertFalse(bad["ok"])
        self.assertIn("error", bad)
        bad2 = json.loads(self.server.choreo_previz_bundle(json.dumps(spec), ""))
        self.assertFalse(bad2["ok"])
        bad3 = json.loads(self.server.choreo_previz_bundle(json.dumps(spec), self.td.name,
                                                           passes="what"))
        self.assertFalse(bad3["ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
