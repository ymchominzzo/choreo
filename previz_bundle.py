#!/usr/bin/env python3
"""previz_bundle — 무상태 3D 프리비즈 번들 빌더 (`choreo_previz_bundle` MCP 도구의 코어).

`server.py` 의 `choreo_previz_bundle` 도구가 부르는 **무상태(stateless)** 함수.
`server.py` 의 기존 커밋 상태(`state`)를 읽지도 바꾸지도 않는다.

장면 스펙(JSON) 한 개와 출력 폴더를 받아 ControlNet 가이드 PNG 세트
(OpenPose · Depth · Normal · ID 마스크 · 가림 블레이드 레이어)와 BVH 파일을
쓰고, 간단한 JSON 매니페스트(경로 · 프레임 수 · 해상도 · 좌우 규약 · 가림 통계 ·
BVH rotation_source · 경고)를 돌려준다.

스펙 (dict 또는 JSON 문자열)::

    {
      "entities": [
        {"name": "A_front",
         "track": {…gnm-pose-track/1…}  |  "track_path": "/path/track.json",
         "offset": [x, y, z],                       // GNM 월드 이동 m (선택)
         "blade": {"start": [x,y,z], "end": [x,y,z], "radius_m": 0.02},  // 선택
         "blade_radius_m": 0.02},                   // 링크 blade_tip 자동 생성 시 굵기
        …
      ],
      // 또는 단일 캐릭터 편의: "track" / "track_path" (+ "name", "offset", "blade")
      "frames": [0, 15, 30],       // 또는 "all"; 생략 → [0]
      "lens": "standard35",        // 또는 {focal_mm, k1, k2, …}
      "camera": {"pos": [x,y,z], "focus_m": null},   // 생략 → 장면 자동 카메라
      "width": 960, "height": 540   // 선택 (인자 width/height 가 우선)
    }

패스 (`passes`, 생략 시 `openpose,depth,normal,bvh`)::
  openpose  → openpose_f0000.png (멀티캐릭터 공유 Z-버퍼 가림 적용)
  depth     → depth_f0000.png    (8-bit, 근거리=흰색)
  normal    → normal_f0000.png   (카메라 공간 법선 RGB)
  id_mask   → id_mask_f0000.png  (엔티티별 L 마스크, 0=배경)
  blade     → blade_layer_f0000.png (앞 엔티티가 가린 무기/칼날 레이어)
  bvh       → bvh_<entity>.bvh   (엔티티별 전체 트랙 BVH, cm·physical; 트랙에
                 local_rotations_xyzw/world_rotations_xyzw 가 있으면 실제 로컬 회전
                 채널을 그대로 오일러로 옮긴다 → manifest files.bvh[i].rotation_source =
                 "native_local_rotations", 없으면 world_joints 위치에서 최단호 복원 =>
                 "reconstructed_from_positions")

선택 의존성(Pillow/NumPy)이 없는 환경에서는 해당 PNG 패스를 `skipped` 에 사유와
함께 적고 나머지를 계속한다(예외로 죽지 않음). 잘못된 스펙·트랙은 예외를 올린다.
"""

from __future__ import annotations

import json
import os
import re
import time

import controlnet_export as ce
import pose_sheet
import previz_3d

__all__ = [
    "BUNDLE_SCHEMA", "ALL_PASSES", "DEFAULT_PASSES",
    "normalize_passes", "parse_spec", "build_previz_bundle",
]

BUNDLE_SCHEMA = "choreo-previz-bundle/1"
ALL_PASSES = ("openpose", "depth", "normal", "id_mask", "bvh", "blade")
DEFAULT_PASSES = ("openpose", "depth", "normal", "bvh")


def normalize_passes(passes):
    """passes: None | JSON 리스트 문자열 | 콤마 구분 문자열 | 리스트 → 정규 패스 목록."""
    if passes is None:
        return list(DEFAULT_PASSES)
    if isinstance(passes, str):
        text = passes.strip()
        if not text:
            return list(DEFAULT_PASSES)
        if text.startswith("["):
            try:
                passes = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"passes is not valid JSON: {exc}") from exc
        else:
            passes = [p.strip() for p in text.split(",") if p.strip()]
    if not isinstance(passes, (list, tuple)) or not passes:
        raise ValueError(f"passes must be a non-empty list, got {passes!r}")
    out = []
    for p in passes:
        key = str(p).strip().lower()
        if key not in ALL_PASSES:
            raise ValueError(f"unknown pass {p!r}; known={ALL_PASSES}")
        if key not in out:
            out.append(key)
    return out


def parse_spec(spec):
    """spec: dict 또는 JSON 문자열 → dict."""
    if isinstance(spec, str):
        text = spec.strip()
        if not text:
            raise ValueError("spec is empty")
        try:
            spec = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"spec is not valid JSON: {exc}") from exc
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object")
    return spec


def _entity_track(item):
    trk = item.get("track")
    if isinstance(trk, dict):
        return trk
    path = item.get("track_path")
    if path:
        with open(str(path), encoding="utf-8") as fh:
            loaded = json.load(fh)
        if not isinstance(loaded, dict):
            raise ValueError(f"track_path {path!r} does not hold a JSON object")
        return loaded
    return None


def _prepare_entities(spec):
    raw = spec.get("entities")
    if raw is None:
        trk = _entity_track(spec)
        if trk is None:
            raise ValueError("spec needs 'entities' (or top-level 'track' / 'track_path')")
        raw = [{"name": spec.get("name", "gnm"), "track": trk,
                "offset": spec.get("offset"), "blade": spec.get("blade"),
                "blade_radius_m": spec.get("blade_radius_m")}]
    if not isinstance(raw, list) or not raw:
        raise ValueError("spec.entities must be a non-empty list")
    ents = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError(f"spec.entities[{i}] must be an object")
        trk = _entity_track(item)
        if trk is None:
            raise ValueError(
                f"spec.entities[{i}] needs 'track' (object) or 'track_path' (JSON file)")
        _names, _parents, _world, _fps, total = pose_sheet._track_parts(trk)
        ent = {"name": str(item.get("name", f"entity_{i}")), "track": trk,
               "offset": item.get("offset") if item.get("offset") is not None
               else [0.0, 0.0, 0.0],
               "total": total}
        if item.get("blade") is not None:
            ent["blade"] = item["blade"]
        if item.get("blade_radius_m") is not None:
            ent["blade_radius_m"] = item["blade_radius_m"]
        ents.append(ent)
    return ents


def _frame_entities(ents, frame):
    out = []
    for e in ents:
        if frame >= e["total"]:
            continue
        item = {"name": e["name"], "track": e["track"], "offset": e["offset"],
                "frame_index": frame}
        if "blade" in e:
            item["blade"] = e["blade"]
        if "blade_radius_m" in e:
            item["blade_radius_m"] = e["blade_radius_m"]
        out.append(item)
    return out


def _resolve_frames(raw_frames, ents):
    if raw_frames is None:
        return [0]
    if raw_frames == "all":
        return list(range(max(e["total"] for e in ents)))
    if not isinstance(raw_frames, list) or not raw_frames:
        raise ValueError("spec.frames must be a non-empty list of ints or 'all'")
    out = []
    seen = set()
    for f in raw_frames:
        if isinstance(f, bool) or not isinstance(f, int) or f < 0:
            raise ValueError(f"spec.frames values must be non-negative ints, got {f!r}")
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def _track_has_blade_tip(track):
    links = track.get("links")
    if not isinstance(links, dict):
        return False
    for entry in links.values():
        if not isinstance(entry, dict):
            continue
        spec = entry.get("point")
        pts = entry.get("points")
        if isinstance(spec, dict) and spec.get("kind") == "blade_tip" \
                and isinstance(pts, list) and pts:
            return True
    return False


def _safe_name(name):
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(name)).strip("._")
    return text or "entity"


def _first_line(exc):
    text = str(exc).strip()
    return text.splitlines()[0] if text else exc.__class__.__name__


def build_previz_bundle(spec, out_dir="", *, passes=None,
                        camera_convention="physical", width=None, height=None,
                        format="coco18",
                        occlusion_margin_m=ce.DEFAULT_OCCLUSION_MARGIN_M):
    """무상태 프리비즈 번들 생성 → JSON 매니페스트 dict.

    spec: 장면 스펙 dict/JSON 문자열 (모듈 docstring 참고).
    out_dir: 출력 폴더(없으면 만든다).
    passes: None(기본 openpose,depth,normal,bvh) | 리스트 | 콤마/JSON 문자열.
    camera_convention: "physical"(기본) | "legacy".
    width/height: None 이면 spec 값 → 960×540.
    """
    t0 = time.time()
    spec_obj = parse_spec(spec)
    if not isinstance(out_dir, str) or not out_dir.strip():
        raise ValueError("out_dir is required")
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    conv = pose_sheet.check_camera_convention(camera_convention)
    if passes is None and spec_obj.get("passes") is not None:
        passes = spec_obj.get("passes")
    pass_list = normalize_passes(passes)
    fmt = ce.normalize_format(format)
    W = int(width if width else (spec_obj.get("width") or 960))
    H = int(height if height else (spec_obj.get("height") or 540))
    if W <= 0 or H <= 0:
        raise ValueError(f"width/height must be positive, got {W}x{H}")
    lens_spec = spec_obj.get("lens")
    camera = spec_obj.get("camera")
    ents = _prepare_entities(spec_obj)
    frames = _resolve_frames(spec_obj.get("frames"), ents)

    warnings = []
    skipped = {}
    files = {"openpose": [], "depth": [], "normal": [], "id_mask": [],
             "blade_layer": [], "bvh": []}
    cameras = []
    openpose_stats = []
    blade_stats = []
    by_entity_totals = {}
    total_kp = 0
    total_occ = 0
    processed = []
    has_blade = any(("blade" in e) or _track_has_blade_tip(e["track"]) for e in ents)

    # ---- BVH: 엔티티별 전체 트랙(프레임 선택과 무관)
    if "bvh" in pass_list:
        used = set()
        for i, e in enumerate(ents):
            fname = f"bvh_{_safe_name(e['name'])}.bvh"
            if fname in used:
                fname = f"bvh_{_safe_name(e['name'])}_{i}.bvh"
            used.add(fname)
            off = pose_sheet.to_choreo_point(e["offset"], conv)
            root_off = off if any(abs(v) > 1e-12 for v in off) else None
            bvh_info = {}
            path = previz_3d.write_bvh(e["track"], os.path.join(out_dir, fname),
                                       camera_convention=conv, root_offset=root_off,
                                       info=bvh_info)
            files["bvh"].append({"entity": e["name"], "path": os.path.abspath(path),
                                 "rotation_source": bvh_info.get("rotation_source")})

    for frame in frames:
        frame_ents = _frame_entities(ents, frame)
        absent = [e["name"] for e in ents if frame >= e["total"]]
        if absent:
            warnings.append(f"frame {frame}: skipped entities without this frame: {absent}")
        if not frame_ents:
            warnings.append(f"frame {frame}: no entity has this frame; skipped")
            continue
        processed.append(frame)
        suffix = f"f{frame:04d}.png"

        # 공유 가림 통계(+카메라) — openpose 또는 blade 패스가 필요로 한다
        if ("openpose" in pass_list) or ("blade" in pass_list):
            data = ce.export_openpose_scene_data(
                frame_ents, lens_spec=lens_spec, camera=camera,
                camera_convention=conv, width=W, height=H, format=fmt,
                occlusion_margin_m=occlusion_margin_m)
            cameras.append({"frame": frame, "pos": data["camera"]["pos"],
                            "focus_m": data["camera"]["focus_m"]})
            oc = data["occlusion"]
            per_ent = {}
            for row in oc["by_entity"]:
                per_ent[row["name"]] = {"keypoints_total": row["keypoints_total"],
                                        "occluded": row["occluded"]}
                acc = by_entity_totals.setdefault(
                    row["name"], {"keypoints_total": 0, "occluded": 0})
                acc["keypoints_total"] += row["keypoints_total"]
                acc["occluded"] += row["occluded"]
            total_kp += oc["keypoints_total"]
            total_occ += oc["keypoints_occluded"]
            openpose_stats.append({"frame": frame,
                                   "keypoints_total": oc["keypoints_total"],
                                   "occluded": oc["keypoints_occluded"],
                                   "by_entity": per_ent})
            blade_stats.append({"frame": frame,
                                "pixels": data["blade"]["pixels"],
                                "entity_ids": data["blade"]["entity_ids"]})
            for w in data["warnings"]:
                if w not in warnings:
                    warnings.append(w)

        blade_written = False
        if "openpose" in pass_list and "openpose" not in skipped:
            blade_path = (os.path.join(out_dir, "blade_layer_" + suffix)
                          if ("blade" in pass_list and has_blade) else None)
            try:
                path = ce.render_openpose_scene_png(
                    frame_ents, os.path.join(out_dir, "openpose_" + suffix),
                    lens_spec=lens_spec, camera=camera, camera_convention=conv,
                    width=W, height=H, format=fmt,
                    occlusion_margin_m=occlusion_margin_m,
                    blade_out_path=blade_path)
                files["openpose"].append(os.path.abspath(path))
                if blade_path is not None:
                    files["blade_layer"].append(os.path.abspath(blade_path))
                    blade_written = True
            except ImportError as exc:
                skipped["openpose"] = _first_line(exc)
                if blade_path is not None:
                    skipped["blade"] = _first_line(exc)

        for pname, fn, prefix in (
                ("depth", ce.render_depth_png, "depth_"),
                ("normal", ce.render_normal_png, "normal_"),
                ("id_mask", ce.render_id_mask_png, "id_mask_")):
            if pname not in pass_list or pname in skipped:
                continue
            try:
                path = fn(None, 0, os.path.join(out_dir, prefix + suffix),
                          entities=frame_ents, lens_spec=lens_spec, camera=camera,
                          camera_convention=conv, width=W, height=H)
                files[pname].append(os.path.abspath(path))
            except ImportError as exc:
                skipped[pname] = _first_line(exc)

        if "blade" in pass_list and not blade_written and "blade" not in skipped:
            if not has_blade:
                skipped["blade"] = "no blade in scene"
            else:
                try:
                    path = ce.render_blade_layer_occluded_png(
                        None, 0, os.path.join(out_dir, "blade_layer_" + suffix),
                        entities=frame_ents, lens_spec=lens_spec, camera=camera,
                        camera_convention=conv, width=W, height=H)
                    files["blade_layer"].append(os.path.abspath(path))
                except ImportError as exc:
                    skipped["blade"] = _first_line(exc)

    occlusion_stats = {}
    if openpose_stats:
        occlusion_stats["openpose"] = {
            "test": "shared_z_buffer",
            "margin_m": float(occlusion_margin_m),
            "keypoints_total": total_kp,
            "occluded_total": total_occ,
            "by_entity": by_entity_totals,
            "frames": openpose_stats,
        }
    if blade_stats:
        occlusion_stats["blade"] = {
            "pixels_total": sum(s["pixels"] for s in blade_stats),
            "frames": blade_stats,
        }

    manifest = {
        "schema": BUNDLE_SCHEMA,
        "ok": True,
        "out_dir": out_dir,
        "camera_convention": conv,
        "resolution": [W, H],
        "format": fmt,
        "passes": pass_list,
        "entity_names": [e["name"] for e in ents],
        "frames": processed,
        "frame_count": len(processed),
        "files": files,
        "cameras": cameras,
        "occlusion_stats": occlusion_stats,
        "warnings": warnings,
        "skipped": [{"pass": k, "reason": v} for k, v in skipped.items()],
        "elapsed_ms": round((time.time() - t0) * 1000.0, 1),
    }
    if not processed:
        manifest["ok"] = False
        manifest["error"] = "no frame could be rendered (all frames out of range)"
    return manifest
