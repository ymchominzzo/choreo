#!/usr/bin/env python3
"""pose_sheet — gnm-pose-track/1 → 2D 투영 관절 nodes/edges + 포즈시트 PNG (2026-12-22).

`gnm_bridge.fk_track()` 이 만든 `gnm-pose-track/1` 트랙을 choreo 의 렌즈
출력 층(`engine.project()`, 센서 36×20.25mm·1920×1080, 기본 카메라 (0,2,−20))
그대로 투영해 2D 관절 `nodes`/`edges` 를 만든다. 이 모듈은 표준 라이브러리만
쓰며, PNG 렌더링 함수만 선택적 Pillow(`pip install pillow`)를 쓴다.

- `project_track(track, lens_spec=None, camera=None, frames=None)` → 2D nodes/edges
  (`engine.build_previz()` 의 `skeleton` 패스와 같은 모양: 노드 `{id, entity,
  joint, screen}`, 엣지 `[parent_id, child_id]`). 트랙 좌표는 GNM 월드라서
  `gnm_bridge.gnm_to_choreo_point()` 로 180° 요 회전 `(-x, y, -z)` 후 투영한다.
- `auto_camera(track, lens_spec=None)` — 몸 전체가 화면의 ~72% 를 차지하도록
  카메라 위치를 잡는다(기본 카메라 (0,2,−20) 는 20m 거리라 인물이 작다).
- `render_frame_png(...)` — 단일 프레임 포즈시트(스틱맨 + 선택적 실루엣).
- `render_pose_sheet(...)` — 다중 키프레임 그리드 포즈시트.

실루엣은 GNM 전체 메시 정점(37,105)과 삼각형(74,000)을 넘기면 삼각형 폴리곤
채우기로 그린다(`gnm_bridge.load_full_model()` + `posed_vertices()`). 삼각형이
없으면 정점 점찍기로 대신한다.

좌표 규약 `camera_convention="legacy"|"physical"` (2026-12-24 추가, 기본값은 기존
동작 보존을 위해 "legacy"):
- "legacy": 기존 `gnm_to_choreo_point()` 그대로 `(-x, y, -z)`. choreo 화면 규약
  (+x=화면 오른쪽, `engine.project()`)과 맞물려 물리 카메라 대비 좌우가 반전된다
  (카메라를 마주 본 인물의 왼손이 화면 왼쪽에 온다 — 거울상).
- "physical": `gnm_to_choreo_point()` 후 X 를 한 번 더 부정 `(x, y, -z)` — 물리
  핀홀 카메라로 본 상. 카메라를 마주 본 인물의 왼손(GNM +x)이 화면 오른쪽
  (`screen_x > IMAGE_PX[0]/2`)에 온다. ControlNet·Blender·glTF 출력용.
  카메라 x=0 이면 legacy 화면의 정확한 좌우 반전(px_physical = 1920 − px_legacy),
  깊이·세로 좌표는 같다. 모든 공개 함수가 같은 인자를 받는다.
"""

from __future__ import annotations

import math
import os

import engine
from gnm_bridge import gnm_to_choreo_point

__all__ = [
    "SHEET_SCHEMA", "CAMERA_CONVENTIONS", "to_choreo_point",
    "project_track", "auto_camera", "pick_frames",
    "project_vertices", "render_frame_png", "render_pose_sheet",
]

SHEET_SCHEMA = "gnm-pose-sheet/1"
CAMERA_CONVENTIONS = ("legacy", "physical")


def check_camera_convention(camera_convention):
    """camera_convention 검증 — 모르는 값이면 ValueError."""
    if camera_convention not in CAMERA_CONVENTIONS:
        raise ValueError(
            f"camera_convention must be one of {CAMERA_CONVENTIONS}, "
            f"got {camera_convention!r}")
    return camera_convention


def to_choreo_point(point, camera_convention="legacy"):
    """GNM 월드 점 (x,y,z) → 화면 투영에 쓰는 choreo 월드 점.

    "legacy"   : gnm_to_choreo_point 그대로 (-x, y, -z) — 기존 동작.
    "physical" : 그 X 를 한 번 더 부정 (+x, y, -z) — 물리 핀홀 카메라.
    """
    check_camera_convention(camera_convention)
    x, y, z = gnm_to_choreo_point(point)
    if camera_convention == "physical":
        x = -x
    return (x, y, z)

_BG = (16, 17, 21)
_SILHOUETTE = (74, 80, 96)
_BONE = (234, 237, 246)
_JOINT = (255, 196, 84)
_BLADE = (140, 200, 255)

PIL_MISSING_MESSAGE = (
    "pose_sheet PNG 렌더링에는 Pillow(선택 의존성)가 필요합니다.\n"
    "  pip install pillow\n"
    "2D nodes/edges 투영(project_track)은 Pillow 없이 표준 라이브러리만으로 동작합니다.")


def _require_pil():
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:  # noqa: TRY003
        raise ImportError(PIL_MISSING_MESSAGE) from exc
    return Image, ImageDraw, ImageFont


def _track_parts(track):
    """(joint_names, joint_parents, world_joints, fps, frames_total) 검증."""
    if not isinstance(track, dict):
        raise TypeError("track must be a gnm-pose-track/1 dict")
    if track.get("schema") != "gnm-pose-track/1":
        raise ValueError(
            f"track schema must be 'gnm-pose-track/1', got {track.get('schema')!r}")
    frame = track.get("coordinate_frame", "gnm_world")
    if frame != "gnm_world":
        raise ValueError(
            f"track coordinate_frame must be 'gnm_world' (+x left, +y up, +z "
            f"front), got {frame!r}")
    names = track.get("joint_names")
    parents = track.get("joint_parents")
    world = track.get("world_joints")
    if not isinstance(names, list) or not names:
        raise ValueError("track has no joint_names")
    if not isinstance(parents, list) or len(parents) != len(names):
        raise ValueError("track joint_parents must match joint_names length")
    if not isinstance(world, list) or not world:
        raise ValueError("track has no world_joints frames")
    fps = track.get("fps")
    if not isinstance(fps, (int, float)) or isinstance(fps, bool) \
            or not math.isfinite(fps) or fps <= 0:
        raise ValueError(f"track fps must be a positive number, got {fps!r}")
    for k, joints in enumerate(world):
        if not isinstance(joints, list) or len(joints) != len(names):
            raise ValueError(f"world_joints[{k}] must list {len(names)} joints")
    return names, parents, world, float(fps), len(world)


def project_track(track, lens_spec=None, camera=None, frames=None, entity="gnm",
                  camera_convention="legacy"):
    """gnm-pose-track/1 → 2D 투영 관절 nodes/edges (engine.project() 규격 호환).

    반환:: {schema: 'gnm-pose-sheet/1', fps, lens, camera, camera_convention,
            frames: [{frame: k, t: k/fps, skeleton: {nodes, edges}, links}]}
    각 노드: {id: '<entity>.<joint>', entity, joint, screen: [px, py] | None,
              depth_m, in_frame}. 좌표는 engine.project() 와 같은 1920×1080 px.
    엣지: [부모 id, 자식 id] — joint_parents 의 부모→자식 본(루트 제외).
    links: 링크 대표점(예: blade_tip 가상 칼끝)의 화면 좌표 [px, py] | None.
    frames: None → 전체 프레임, 아니면 프레임 인덱스 목록.
    camera_convention: "legacy"(기본, 기존 동작) | "physical"(물리 카메라 — 좌우
    반전, `to_choreo_point()` 참고).
    """
    check_camera_convention(camera_convention)
    names, parents, world, fps, total = _track_parts(track)
    lens = engine.resolve_lens(lens_spec)
    cam = {**engine.DEFAULT_CAMERA, **(camera or {})}
    if frames is None:
        frames = list(range(total))
    else:
        frames = [int(k) for k in frames]
        for k in frames:
            if not 0 <= k < total:
                raise IndexError(f"frame {k} out of range 0..{total - 1}")
    id_of = {j: f"{entity}.{name}" for j, name in enumerate(names)}
    edges = []
    for j, parent in enumerate(parents):
        if isinstance(parent, bool) or not isinstance(parent, int):
            raise ValueError(f"joint_parents[{j}] must be an int, got {parent!r}")
        if parent < 0 or parent == j:
            continue
        if not 0 <= parent < len(names):
            raise ValueError(f"joint_parents[{j}]={parent} out of range")
        edges.append([id_of[parent], id_of[j]])

    links = track.get("links") or {}
    out_frames = []
    for k in frames:
        nodes = []
        for j, name in enumerate(names):
            w = world[k][j]
            proj = engine.project(to_choreo_point(w, camera_convention), lens, cam)
            nodes.append({
                "id": id_of[j], "entity": entity, "joint": name,
                "screen": proj["screen"], "depth_m": proj["depth_m"],
                "in_frame": proj["in_frame"],
            })
        link2d = {}
        for link, entry in links.items():
            pts = entry.get("points") if isinstance(entry, dict) else None
            if not isinstance(pts, list) or k >= len(pts):
                continue
            proj = engine.project(to_choreo_point(pts[k], camera_convention), lens, cam)
            link2d[link] = proj["screen"]
        out_frames.append({
            "frame": k, "t": round(k / fps, 6),
            "skeleton": {"nodes": nodes, "edges": [list(e) for e in edges]},
            "links": link2d,
        })
    return {
        "schema": SHEET_SCHEMA,
        "fps": fps,
        "lens": {**lens, "sensor_mm": list(engine.SENSOR_MM),
                 "image_px": list(engine.IMAGE_PX)},
        "camera": {"pos": list(cam["pos"]), "focus_m": cam.get("focus_m")},
        "camera_convention": camera_convention,
        "frames": out_frames,
    }


def pick_frames(total, count=4):
    """total 프레임 중 count 장을 균등 간격으로 고른다(중복 제거, 첫·끝 포함)."""
    total = int(total)
    count = int(count)
    if total < 1:
        raise ValueError("total frames must be >= 1")
    if count < 1:
        raise ValueError("count must be >= 1")
    if count == 1:
        return [0]
    if count >= total:
        return list(range(total))
    idx = sorted({round(i * (total - 1) / (count - 1)) for i in range(count)})
    return idx


def auto_camera(track, lens_spec=None, frames=None, fill=0.72, camera_convention="legacy"):
    """몸(관절 + 링크 점)이 세로/가로 화면의 `fill` 비율을 채우도록 카메라 위치 결정.

    choreo 카메라 규약(위치만, +z 시선)을 그대로 쓰므로 화면 중앙 정렬은
    카메라 x·y 를 몸 중심에 맞추는 것으로 한다.
    camera_convention 은 project_track 과 같은 뜻이며, 같은 값을 넘겨야 카메라가
    그 규약의 몸 중심(x)에 맞는다.
    """
    check_camera_convention(camera_convention)
    names, _parents, world, _fps, total = _track_parts(track)
    lens = engine.resolve_lens(lens_spec)
    if frames is None:
        frames = list(range(total))
    xs, ys, zs = [], [], []
    for k in frames:
        for w in world[k]:
            x, y, z = to_choreo_point(w, camera_convention)
            xs.append(x); ys.append(y); zs.append(z)
    for entry in (track.get("links") or {}).values():
        pts = entry.get("points") if isinstance(entry, dict) else None
        if not isinstance(pts, list):
            continue
        for k in frames:
            if k < len(pts):
                x, y, z = to_choreo_point(pts[k], camera_convention)
                xs.append(x); ys.append(y); zs.append(z)
    if not xs:
        raise ValueError("track has no points to frame")
    cx = (min(xs) + max(xs)) / 2.0
    cy = (min(ys) + max(ys)) / 2.0
    height = max(max(ys) - min(ys), 0.5)
    width = max(max(xs) - min(xs), 0.5)
    if not 0 < fill <= 1:
        raise ValueError(f"fill must be in (0, 1], got {fill!r}")
    focal = float(lens["focal_mm"])
    dist_v = height / fill * focal / engine.SENSOR_MM[1]
    dist_h = width / fill * focal / engine.SENSOR_MM[0]
    dist = max(dist_v, dist_h, 0.5)
    return {"pos": [round(cx, 4), round(cy, 4), round(min(zs) - dist, 4)],
            "focus_m": None}


def project_vertices(vertices, lens_spec=None, camera=None, camera_convention="legacy"):
    """GNM 월드 정점 목록 [(x,y,z), …] → 화면 좌표 [(px, py) | None, …] (1920×1080).

    engine.project() 를 정점마다 그대로 쓴다(실루엣용 — 37k 정점 ~0.12s).
    camera_convention 은 project_track 과 같은 뜻.
    """
    check_camera_convention(camera_convention)
    lens = engine.resolve_lens(lens_spec)
    cam = {**engine.DEFAULT_CAMERA, **(camera or {})}
    out = []
    for v in vertices:
        proj = engine.project(to_choreo_point(v, camera_convention), lens, cam)
        out.append(proj["screen"])
    return out


# ------------------------------------------------------------------ PIL render

def _draw_cell(draw, track, frame_index, lens, cam, ox, oy, scale, *,
               width, height, silhouette=None, triangles=None,
               joint_radius=6.0, line_width=None, draw_links=True, label=True,
               font=None, colors=None, entity="gnm", camera_convention="legacy"):
    """한 프레임을 (ox, oy) 에서 scale 배율(1920×1080 px 기준)로 그린다."""
    colors = colors or {}
    sil_fill = colors.get("silhouette", _SILHOUETTE)
    bone_color = colors.get("bone", _BONE)
    joint_color = colors.get("joint", _JOINT)
    blade_color = colors.get("blade", _BLADE)
    lw = line_width if line_width is not None else max(1, round(2.0 * scale / 0.5))

    # 실루엣(선택): 전체 메시 정점 → 삼각형 채우기(또는 점).
    if silhouette is not None:
        pts2d = project_vertices(silhouette, lens, cam,
                                 camera_convention=camera_convention)
        if triangles is not None:
            for tri in triangles:
                a, b, c = pts2d[int(tri[0])], pts2d[int(tri[1])], pts2d[int(tri[2])]
                if a is None or b is None or c is None:
                    continue
                draw.polygon([
                    (ox + a[0] * scale, oy + a[1] * scale),
                    (ox + b[0] * scale, oy + b[1] * scale),
                    (ox + c[0] * scale, oy + c[1] * scale)], fill=sil_fill)
        else:
            r = max(1, round(2.0 * scale / 0.5))
            for p in pts2d:
                if p is None:
                    continue
                x, y = ox + p[0] * scale, oy + p[1] * scale
                draw.ellipse([x - r, y - r, x + r, y + r], fill=sil_fill)

    sheet = project_track(track, lens, cam, frames=[frame_index], entity=entity,
                          camera_convention=camera_convention)
    frame = sheet["frames"][0]
    nodes = frame["skeleton"]["nodes"]
    by_id = {n["id"]: n for n in nodes}

    # 뼈대(관절 엣지)
    for a_id, b_id in frame["skeleton"]["edges"]:
        a, b = by_id[a_id]["screen"], by_id[b_id]["screen"]
        if a is None or b is None:
            continue
        draw.line([(ox + a[0] * scale, oy + a[1] * scale),
                   (ox + b[0] * scale, oy + b[1] * scale)],
                  fill=bone_color, width=lw)

    # 무기(blade_tip 링크): 손 관절 → 가상 칼끝 선
    if draw_links:
        for link, entry in (track.get("links") or {}).items():
            spec = entry.get("point") if isinstance(entry, dict) else None
            if not isinstance(spec, dict) or spec.get("kind") != "blade_tip":
                continue
            tip = frame["links"].get(link)
            hand_id = f"{entity}.{spec.get('hand')}"
            hand = by_id.get(hand_id, {}).get("screen")
            if tip is None or hand is None:
                continue
            draw.line([(ox + hand[0] * scale, oy + hand[1] * scale),
                       (ox + tip[0] * scale, oy + tip[1] * scale)],
                      fill=blade_color, width=max(lw + 1, round(4.0 * scale / 0.5)))

    # 관절 점
    r = max(2.0, joint_radius * scale / 0.5)
    for n in nodes:
        s = n["screen"]
        if s is None:
            continue
        x, y = ox + s[0] * scale, oy + s[1] * scale
        draw.ellipse([x - r, y - r, x + r, y + r], fill=joint_color)

    if label:
        text = f"t={frame['t']:.3f}s  f{frame_index}"
        tx, ty = ox + max(6, round(16 * scale / 0.5)), oy + max(4, round(10 * scale / 0.5))
        if font is not None:
            draw.text((tx + 1, ty + 1), text, fill=(0, 0, 0), font=font)
            draw.text((tx, ty), text, fill=bone_color, font=font)
        else:
            draw.text((tx, ty), text, fill=bone_color)
    return frame


def _silhouette_for(silhouette, frame_index):
    """silhouette: None | 정점 목록(단일 프레임) | {frame_index: 정점 목록}."""
    if silhouette is None:
        return None
    if isinstance(silhouette, dict):
        return silhouette.get(frame_index)
    return silhouette


def _load_font(ImageFont, px):
    try:
        return ImageFont.load_default(size=int(px))
    except TypeError:  # Pillow < 10.1 — 크기 인자 없음
        return ImageFont.load_default()


def render_frame_png(track, frame_index, out_path, *, lens_spec=None, camera=None,
                     width=960, height=540, silhouette=None, triangles=None,
                     joint_radius=6.0, line_width=None, draw_links=True,
                     label=True, colors=None, camera_convention="legacy"):
    """단일 프레임 포즈시트 PNG. 반환: out_path.

    track: gnm-pose-track/1. frame_index: 그릴 프레임.
    camera: None → `auto_camera(track, lens_spec, frames=[frame_index])`.
    silhouette: 그 프레임의 GNM 전체 메시 정점 목록(또는 {frame_index: 정점}).
    triangles: 메시 삼각형 인덱스 (74,000, 3). 없으면 실루엣은 점찍기.
    camera_convention: "legacy"(기본) | "physical" — project_track 참고.
    """
    check_camera_convention(camera_convention)
    Image, ImageDraw, ImageFont = _require_pil()
    _names, _parents, world, _fps, total = _track_parts(track)
    k = int(frame_index)
    if not 0 <= k < total:
        raise IndexError(f"frame {k} out of range 0..{total - 1}")
    if lens_spec is None and track.get("lens"):
        lens_spec = track.get("lens")
    lens = engine.resolve_lens(lens_spec)
    cam = camera or auto_camera(track, lens, frames=[k],
                                camera_convention=camera_convention)
    cam = {**engine.DEFAULT_CAMERA, **cam}
    scale = width / float(engine.IMAGE_PX[0])
    img = Image.new("RGB", (int(width), int(height)),
                    (colors or {}).get("background", _BG))
    draw = ImageDraw.Draw(img)
    font = _load_font(ImageFont, max(12, round(20 * scale / 0.5))) if label else None
    _draw_cell(draw, track, k, lens, cam, 0.0, 0.0, scale,
               width=width, height=height,
               silhouette=_silhouette_for(silhouette, k), triangles=triangles,
               joint_radius=joint_radius, line_width=line_width,
               draw_links=draw_links, label=label, font=font, colors=colors,
               camera_convention=camera_convention)
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


def render_pose_sheet(track, out_path, *, frames=None, count=4, cols=None,
                      cell_width=480, cell_height=270, lens_spec=None, camera=None,
                      silhouette=None, triangles=None, joint_radius=6.0,
                      line_width=None, draw_links=True, label=True, colors=None,
                      camera_convention="legacy"):
    """다중 키프레임 그리드 포즈시트 PNG. 반환: out_path.

    frames: 그릴 프레임 인덱스 목록. None → `pick_frames(frames, count)`.
    cols: 그리드 열 수. None → 4장 이하 2열, 그 이상 4열.
    silhouette: {frame_index: GNM 전체 메시 정점 목록} (선택).
    camera: None → 선택 프레임 전체를 담는 `auto_camera()`.
    camera_convention: "legacy"(기본) | "physical" — project_track 참고.
    """
    check_camera_convention(camera_convention)
    Image, ImageDraw, ImageFont = _require_pil()
    names, _parents, world, _fps, total = _track_parts(track)
    if frames is None:
        frames = pick_frames(total, count)
    frames = [int(k) for k in frames]
    if not frames:
        raise ValueError("frames must not be empty")
    for k in frames:
        if not 0 <= k < total:
            raise IndexError(f"frame {k} out of range 0..{total - 1}")
    if cols is None:
        cols = 2 if len(frames) <= 4 else 4
    cols = int(cols)
    if cols < 1:
        raise ValueError("cols must be >= 1")
    rows = (len(frames) + cols - 1) // cols
    if lens_spec is None and track.get("lens"):
        lens_spec = track.get("lens")
    lens = engine.resolve_lens(lens_spec)
    cam = camera or auto_camera(track, lens, frames=frames,
                                camera_convention=camera_convention)
    cam = {**engine.DEFAULT_CAMERA, **cam}
    scale = cell_width / float(engine.IMAGE_PX[0])
    sheet_w = int(cols * cell_width)
    sheet_h = int(rows * cell_height)
    img = Image.new("RGB", (sheet_w, sheet_h), (0, 0, 0))
    draw = ImageDraw.Draw(img)
    font = _load_font(ImageFont, max(11, round(18 * scale / 0.5))) if label else None
    for i, k in enumerate(frames):
        r, c = divmod(i, cols)
        ox, oy = c * cell_width, r * cell_height
        draw.rectangle([ox, oy, ox + cell_width - 1, oy + cell_height - 1],
                       fill=(colors or {}).get("background", _BG),
                       outline=(48, 52, 62), width=1)
        _draw_cell(draw, track, k, lens, cam, ox, oy, scale,
                   width=sheet_w, height=sheet_h,
                   silhouette=_silhouette_for(silhouette, k), triangles=triangles,
                   joint_radius=joint_radius, line_width=line_width,
                   draw_links=draw_links, label=label, font=font, colors=colors,
                   camera_convention=camera_convention)
    _ensure_parent(out_path)
    img.save(out_path)
    return str(out_path)


def _ensure_parent(path):
    parent = os.path.dirname(os.path.abspath(str(path)))
    if parent:
        os.makedirs(parent, exist_ok=True)
