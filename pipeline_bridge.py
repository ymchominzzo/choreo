"""Pipeline bridge: consumers/converters between declaration stages.

Closes interface gaps that were document-only: law references, dialogue
stage, shot->camera, clip transitions, previz->stillframe projection,
identity chain, coordinate/unit table. Deterministic, no model calls.
All numeric tables are ASSUMED starting values, not measured standards.
"""
from __future__ import annotations
import math

# --- coordinates / units (횡단2) ---
COORDINATE_SYSTEMS = {
 "world": {"unit":"m","origin":"scene origin","axes":"x right, y up, z away from camera (+z depth)","depth_sign":"+z farther"},
 "stillframe": {"unit":"normalized 0..1 (x,y), z=depth distance","origin":"x left=0, y bottom=0","axes":"x right, y up","depth_sign":"larger z farther; at(0.5,0.55,1.0) z=1.0 depth unit"},
 "screen_px": {"unit":"px","origin":"top-left","axes":"x right, y down","depth_sign":"depth_m separate"},
 "time": {"unit":"s / ms / frames@fps / beats@bpm","conversion":"frames=s*fps; beat_s=60/bpm"},
}
def convert_time(value, src, dst, fps=24, bpm=120):
    to_s={"s":lambda v:v,"ms":lambda v:v/1000,"frames":lambda v:v/fps,"beats":lambda v:v*60/bpm,"bars":lambda v:v*4*60/bpm}
    from_s={"s":lambda v:v,"ms":lambda v:v*1000,"frames":lambda v:v*fps,"beats":lambda v:v*bpm/60,"bars":lambda v:v*bpm/240}
    return from_s[dst](to_s[src](float(value)))

# --- law ID check (1-1) ---
def check_law_refs(laws, beats):
    """laws:[{id,cannot:[...],choreo_dial}], beats:[{id,law_refs:[],actions:[]}]
    Returns verdict/1-like dict. cannot match is exact action-name match;
    semantic violation judgement remains human/agent."""
    ids={l["id"] for l in laws}; errors=[]; warnings=[]
    cannot={l["id"]:set(l.get("cannot",[])) for l in laws}
    for b in beats:
        for ref in b.get("law_refs",[]):
            if ref not in ids: errors.append({"rule":"law_ref_unknown","beat":b.get("id"),"law":ref})
            else:
                hit=cannot[ref]&set(b.get("actions",[]))
                for h in sorted(hit): errors.append({"rule":"law_cannot_violated","beat":b.get("id"),"law":ref,"action":h})
        if not b.get("law_refs"): warnings.append({"rule":"law_ref_missing","beat":b.get("id")})
    return {"schema":"verdict/1","tool":"choreo.pipeline_bridge","passed":not errors,"errors":errors,"warnings":warnings,
            "limit":"exact action-name match only; semantic cannot judgement is human/agent"}

# --- dialogue stage (3-2) ---
def dialogue_stage(voice, knowledge, lines):
    """Consumer for characterskill dialogue-voice. Does not write dialogue;
    validates declared lines against voice + knowledge timeline.
    voice:{character,habit_phrases,max_sentence_chars,formality}
    knowledge:{character:[{at,knows:[...]}]} lines:[{character,at,text,uses_knowledge:[]}]"""
    errors=[]; warnings=[]
    for ln in lines:
        v=voice.get(ln["character"])
        if not v: errors.append({"rule":"voice_undeclared","character":ln["character"]}); continue
        if v.get("max_sentence_chars") and len(ln["text"])>v["max_sentence_chars"]:
            warnings.append({"rule":"sentence_too_long","character":ln["character"],"len":len(ln["text"])})
        known=set()
        for k in knowledge.get(ln["character"],[]):
            if k["at"]<=ln["at"]: known|=set(k.get("knows",[]))
        for u in ln.get("uses_knowledge",[]):
            if u not in known: errors.append({"rule":"future_knowledge","character":ln["character"],"at":ln["at"],"knowledge":u})
    return {"schema":"verdict/1","tool":"choreo.pipeline_bridge","passed":not errors,"errors":errors,"warnings":warnings,
            "stage":"dialogue: voice+knowledge declared -> lines validated; line writing is human/agent/model, not this tool"}

# --- shot -> camera (5-1) ASSUMED table ---
SHOT_SCALE={"extreme_wide":{"distance_m":30,"focal_mm":24},"wide":{"distance_m":15,"focal_mm":35},
 "full":{"distance_m":8,"focal_mm":35},"medium":{"distance_m":4,"focal_mm":50},
 "close_up":{"distance_m":1.5,"focal_mm":85},"extreme_close_up":{"distance_m":0.6,"focal_mm":85}}
ANGLE={"eye_level":{"height_m":1.6,"pitch_deg":0},"low":{"height_m":0.6,"pitch_deg":15},
 "high":{"height_m":3.0,"pitch_deg":-20},"overhead":{"height_m":8.0,"pitch_deg":-80},"dutch":{"height_m":1.6,"pitch_deg":0,"roll_deg":12}}
def shot_to_camera(scale, angle="eye_level", subject=(0,0,0), lead_room=0.0, facing=1):
    s=SHOT_SCALE[scale]; a=ANGLE[angle]
    # lead room: shift subject opposite facing in normalized frame coords
    return {"camera_at":[subject[0], a["height_m"], subject[2]-s["distance_m"]],
      "focus_m":s["distance_m"],"focal_mm":s["focal_mm"],"pitch_deg":a["pitch_deg"],"roll_deg":a.get("roll_deg",0),
      "subject_frame_x":round(0.5-lead_room*facing,4),
      "basis":"assumed conversion table, not measured; override per production"}

# --- clip transitions (5-3) ---
def clip_transition(kind, prev_clip, next_clip, audio_offset_ms=0, carry=None):
    if kind not in ("hard","j_cut","l_cut","match","action"): raise ValueError(kind)
    errors=[]
    if kind in ("j_cut","l_cut") and audio_offset_ms==0: errors.append("j/l cut needs nonzero audio_offset_ms")
    if kind=="match" and not carry: errors.append("match cut needs carry (shape/motion/sound carried across)")
    if kind=="action" and not carry: errors.append("action cut needs carry (action continued across)")
    return {"kind":kind,"prev":prev_clip,"next":next_clip,"audio_offset_ms":audio_offset_ms,"carry":carry,
      "passed":not errors,"errors":errors,
      "limit":"interface declaration only; actual audio/clip assembly is editor/model"}

# --- previz -> stillframe (7-1) ---
def previz_to_stillframe(entity, frame_w=1920, frame_h=1080):
    """entity: choreo export frame entity {screen:[px,py],depth_m,size_m?,id}
    screen px origin top-left,y down -> stillframe x 0..1 left, y 0..1 bottom."""
    px,py=entity["screen"]; depth=float(entity.get("depth_m",1.0))
    size_m=float(entity.get("size_m",0.5))
    # size as frame-width ratio, pinhole approx with 35mm/36mm sensor assumed
    size=round(size_m/max(depth,0.01)*(35/36),4)
    depth_label="near" if depth<3 else "mid" if depth<10 else "far"
    return {"id":entity.get("id"),"at":[round(px/frame_w,4),round(1-py/frame_h,4),depth],
      "size":size,"depth":depth_label,
      "dsl":f"object {entity.get('id','obj')} at({px/frame_w:.3f}, {1-py/frame_h:.3f}, {depth:g}) size={size} depth={depth_label}",
      "basis":"pinhole approx, 35mm focal/36mm sensor assumed"}

# --- identity chain (횡단1) ---
def identity_chain(character_md_id, visual_sheet_id, object_id, check_id=None):
    links=[character_md_id,visual_sheet_id,object_id]
    errors=[f"missing link {i}" for i,v in enumerate(links) if not v]
    return {"identity_id":character_md_id,"chain":{"character_md":character_md_id,"visual_sheet":visual_sheet_id,
      "stillframe_object":object_id,"framecheck":check_id},"passed":not errors,"errors":errors,
      "limit":"chain linkage only; same-person judgement is human/framecheck proxy, not identity proof"}
