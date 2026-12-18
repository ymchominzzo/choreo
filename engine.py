#!/usr/bin/env python3
"""Choreo MVP engine: DSL subset parser + momentum sim + lint + lens output layer.
Physics is computed in world coordinates (2D x-y, z is depth attribute only).
Lens projection is applied only at frame/export time, never in physics.
All default constants are assumptions, not measurements.
"""
import math, re

PRESETS = {
    # restitution, shake_threshold(m/s), exaggerate_mult, gravity, lint severity map
    "realistic": dict(e=0.2, threshold=0.5, mult=1.0, g=9.81,
                      severity={"momentum":"error","causality":"error","ground":"error","threshold":"error","interference":"error"}),
    "cinematic": dict(e=0.35, threshold=0.35, mult=1.5, g=9.81,
                      severity={"momentum":"warn","causality":"error","ground":"error","threshold":"warn","interference":"warn"}),
    "cartoon":   dict(e=0.6, threshold=0.15, mult=3.0, g=7.0,
                      severity={"momentum":"warn","causality":"warn","ground":"warn","threshold":"warn","interference":"warn"}),
}
# attach propagation coefficients (assumptions from sim)
STIFFNESS = {"rider":0.6, "bowl":0.8}   # by entity name fallback 0.8
SLOSH = 1.2

# --- Lens output layer (projection only; never feeds back into physics) ---
# Sensor assumption: 36 x 20.25 mm (16:9 crop of full frame), image 1920x1080.
# Distortion: Brown-Conrady radial on focal-normalized coords (xn=X/Z, yn=Y/Z),
# factor = 1 + k1*r^2 + k2*r^4. k1<0 barrel, k1>0 pincushion.
# Note: true fisheye uses equidistant projection; fisheye preset here is a
# strong-barrel approximation, not a fisheye model.
# Preset numbers are illustrative assumptions, not measured lens data.
SENSOR_MM = (36.0, 20.25)
IMAGE_PX = (1920, 1080)
LENS_PRESETS = {
    "wide24":     dict(focal_mm=24.0, k1=-0.18, k2=0.04, aperture=2.8),
    "standard35": dict(focal_mm=35.0, k1=-0.05, k2=0.01, aperture=2.0),
    "tele85":     dict(focal_mm=85.0, k1=0.01,  k2=0.0,  aperture=1.8),
    "fisheye":    dict(focal_mm=10.0, k1=-0.45, k2=0.10, aperture=2.8),
}
DEFAULT_CAMERA = dict(pos=(0.0, 2.0, -20.0), focus_m=None)  # focus None = dist to origin

def resolve_lens(spec=None):
    """spec: None | preset name | dict(focal_mm,k1,k2,aperture[,preset]) -> lens dict."""
    if spec is None:
        return {"preset": "standard35", **LENS_PRESETS["standard35"]}
    if isinstance(spec, str):
        if spec not in LENS_PRESETS:
            raise ValueError(f"unknown lens preset {spec}; known={sorted(LENS_PRESETS)}")
        return {"preset": spec, **LENS_PRESETS[spec]}
    base = dict(LENS_PRESETS[spec["preset"]]) if spec.get("preset") in LENS_PRESETS else {}
    base.update({k: float(v) for k, v in spec.items()
                 if k in ("focal_mm", "k1", "k2", "aperture")})
    if "focal_mm" not in base:
        raise ValueError("lens spec needs preset or focal_mm")
    base.setdefault("k1", 0.0); base.setdefault("k2", 0.0); base.setdefault("aperture", 2.8)
    return {"preset": spec.get("preset", "custom"), **base}

def project(point, lens, camera=None):
    """World (x,y,z) m -> screen px. Camera looks along +z, y up.
    Returns dict(screen=[px,py], blur_radius_px, depth_m, in_frame, normalized)."""
    cam = {**DEFAULT_CAMERA, **(camera or {})}
    cx, cy, cz = cam["pos"]
    x, y, z = (list(point) + [0.0])[:3]
    xc, yc, zc = x - cx, y - cy, z - cz
    if zc <= 0.01:
        return dict(screen=None, blur_radius_px=None, depth_m=round(zc, 3),
                    in_frame=False, behind_camera=True)
    f = lens["focal_mm"]
    xn, yn = xc / zc, yc / zc               # focal-normalized coords
    r2 = xn * xn + yn * yn
    factor = 1 + lens["k1"] * r2 + lens["k2"] * r2 * r2
    ud = (f * xn * factor) / (SENSOR_MM[0] / 2)   # horizontal edge = 1
    vd = (f * yn * factor) / (SENSOR_MM[1] / 2)
    px = (ud + 1) / 2 * IMAGE_PX[0]
    py = (1 - vd) / 2 * IMAGE_PX[1]
    # circle of confusion (thin-lens approx): c = f^2/(N*(s-f)) * |Z-s|/Z  [mm]
    focus = cam["focus_m"] or math.dist(cam["pos"], (0.0, 0.0, 0.0))
    f_m = f / 1000.0
    coc_mm = (f_m * f_m / (lens["aperture"] * max(focus - f_m, 0.01))
              * abs(zc - focus) / zc * 1000.0)
    blur_px = coc_mm / SENSOR_MM[0] * IMAGE_PX[0] / 2  # diameter -> radius
    return dict(screen=[round(px, 1), round(py, 1)],
                blur_radius_px=round(blur_px, 2), depth_m=round(zc, 3),
                in_frame=bool(0 <= px <= IMAGE_PX[0] and 0 <= py <= IMAGE_PX[1]),
                normalized=[round(ud, 4), round(vd, 4)])

def build_frames(result, lens_spec=None, camera=None):
    """Frame JSON from a committed result: trajectory entity moves, others at
    declared world pos. Screen coords + blur added here, at output time only."""
    lens = resolve_lens(lens_spec if lens_spec is not None else result.get("lens"))
    cam = camera or result.get("camera")
    positions = result.get("positions", {})
    traj = result.get("trajectory", [])
    mover = result.get("trajectory_entity")
    frames = []
    times = [p["t"] for p in traj] or [0.0]
    for i, t in enumerate(times):
        ents = {}
        for name, pos in positions.items():
            world = list(pos)
            if name == mover and traj:
                world = [traj[i]["x"], traj[i]["y"], traj[i].get("z", pos[2])]
            proj = project(world, lens, cam)
            ents[name] = dict(world=[round(w, 3) for w in world], **proj)
        frames.append(dict(t=t, entities=ents))
    return dict(lens={**lens, "sensor_mm": list(SENSOR_MM), "image_px": list(IMAGE_PX)},
                camera={"pos": list((cam or DEFAULT_CAMERA)["pos"]),
                        "focus_m": (cam or {}).get("focus_m")},
                frames=frames)

def _params(s):
    out={}
    for kv in re.findall(r"(\w+)\s*=\s*([^,\)]+)", s or ""):
        k,v=kv[0],kv[1].strip()
        try: out[k]=float(v)
        except ValueError: out[k]=v.strip("'\"")
    return out

class Scene:
    def __init__(self):
        self.preset="realistic"; self.overrides={}
        self.entities={}   # name -> dict(kind,preset,mass,scale,exaggerate,break_at,pos,vel)
        self.attachments=[] # (child,parent)
        self.moves={}       # name -> (t0,t1,dir,speed)
        self.collide=None   # (a,b)
        self.jump=None      # (entity, vy, vx_rel, height)
        self.reach=None     # (actor,target,window,run,speed)
        self.dive=None      # (actor,target,(w0,w1),speed)
        self.lens=None      # declared lens spec (output layer only)
        self.camera=None    # declared camera dict(pos,focus_m)
        self.unsupported=[]

def parse(dsl):
    sc=Scene()
    for raw in dsl.splitlines():
        line=raw.split("#")[0].strip().rstrip(";")
        if not line or line in ("}",) or line.startswith("scene "):
            continue
        m=re.match(r"physics\s+(.*)",line)
        if m:
            p=_params(m.group(1))
            if "preset" in p: sc.preset=str(p.pop("preset"))
            sc.overrides=p; continue
        m=re.match(r"lens\s+(.*)",line)
        if m:
            p=_params(m.group(1))
            if not p and m.group(1).strip() in LENS_PRESETS:
                sc.lens=m.group(1).strip()
            else:
                if "preset" in p: p["preset"]=str(p["preset"])
                sc.lens=p
            continue
        m=re.match(r"camera\s+at\(([-\d.]+)\s*,\s*([-\d.]+)\s*,\s*([-\d.]+)\)(.*)",line)
        if m:
            p=_params(m.group(4))
            sc.camera=dict(pos=(float(m.group(1)),float(m.group(2)),float(m.group(3))),
                           focus_m=p.get("focus"))
            continue
        m=re.match(r"(actor|prop)\s+(\w+)\s*=\s*(\w+)\((.*)\)",line)
        if m:
            p=_params(m.group(4))
            sc.entities[m.group(2)]=dict(kind=m.group(1),preset=m.group(3),
                mass=p.get("mass"),scale=p.get("scale",1.0),
                exaggerate=p.get("exaggerate",1.0),break_at=p.get("break_at"),
                pos=(0.0,0.0,p.get("z",0.0)),vel=0.0)
            continue
        m=re.match(r"attach\((\w+),\s*(\w+)(?:\.[\w.]+)?\)",line)
        if m: sc.attachments.append((m.group(1),m.group(2))); continue
        m=re.match(r"(\w+)\s+at\(([-\d.]+)\s*,\s*([-\d.]+)(?:\s*,\s*([-\d.]+))?\)",line)
        if m and m.group(1) in sc.entities:
            z=float(m.group(4)) if m.group(4) else sc.entities[m.group(1)]["pos"][2]
            sc.entities[m.group(1)]["pos"]=(float(m.group(2)),float(m.group(3)),z); continue
        m=re.match(r"over\(([-\d.]+)\.\.([-\d.]+)\)\s+(\w+)\s*\|\s*move\(dir=([+-]x),\s*speed=([-\d.]+)\)",line)
        if m:
            name=m.group(3); speed=float(m.group(5))*(1 if m.group(4)=="+x" else -1)
            sc.moves[name]=(float(m.group(1)),float(m.group(2)),speed)
            if name in sc.entities: sc.entities[name]["vel"]=speed
            continue
        m=re.match(r"on\s+collide\((\w+),\s*(\w+)\)",line)
        if m: sc.collide=(m.group(1),m.group(2)); continue
        m=re.match(r"(\w+)\s*\|\s*jump_out\((.*)\)",line)
        if m:
            p=_params(m.group(2))
            sc.jump=(m.group(1),p.get("vy",2.2),p.get("vx_rel",-0.7),p.get("height",4.4)); continue
        if re.match(r"\w+\s*\|\s*shake",line): continue  # shake is implicit in propagation
        m=re.match(r"(\w+)\s*\|\s*reach\((\w+)(?:,(.*))?\)",line)
        if m:
            p=_params(m.group(3) or "")
            sc.reach=(m.group(1),m.group(2),p.get("window",1.5),
                      str(p.get("run","false")).lower()=="true",p.get("speed",3.0)); continue
        m=re.match(r"(\w+)\s*\|\s*dive\((.*)\)",line)
        if m:
            p=_params(m.group(2))
            w=re.search(r"window=([-\d.]+)\.\.([-\d.]+)",m.group(2))
            sc.dive=(m.group(1),str(p.get("target","")),
                     (float(w.group(1)),float(w.group(2))) if w else (0.3,1.2),
                     p.get("speed",15.0)); continue
        sc.unsupported.append(line)
    return sc

def _chain_to(sc, root, target):
    """attach path root->...->target following parent->child edges."""
    children={}
    for c,p in sc.attachments: children.setdefault(p,[]).append(c)
    stack=[(root,[root])]
    while stack:
        node,path=stack.pop()
        if node==target: return path
        for c in children.get(node,[]): stack.append((c,path+[c]))
    return None

def evaluate(sc):
    if sc.preset not in PRESETS: raise ValueError(f"unknown preset {sc.preset}")
    P=dict(PRESETS[sc.preset]); sev=P.pop("severity")
    if "restitution" in sc.overrides: P["e"]=sc.overrides["restitution"]
    if "shake_threshold" in sc.overrides: P["threshold"]=sc.overrides["shake_threshold"]
    lint=[]; events=[]; result={"preset":sc.preset,"entities":list(sc.entities),
                                "attachments":sc.attachments,"unsupported":sc.unsupported,
                                "positions":{n:list(e["pos"]) for n,e in sc.entities.items()},
                                "lens":sc.lens,"camera":sc.camera}
    def add(rule,ok,detail):
        lint.append(dict(rule=rule,ok=bool(ok),severity=sev[rule],detail=detail))
    if not sc.collide:
        result.update(events=events,lint=lint,passed=True); return result
    a,b=sc.collide; ea,eb=sc.entities[a],sc.entities[b]
    m1,v1,m2,v2=ea["mass"],ea["vel"],eb["mass"],eb["vel"]; e=P["e"]
    v1p=(m1*v1+m2*v2+m2*e*(v2-v1))/(m1+m2)
    v2p=(m1*v1+m2*v2+m1*e*(v1-v2))/(m1+m2)
    J=m2*(v2p-v2); t_col=max(sc.moves.get(a,(0,0,0))[1],sc.moves.get(b,(0,0,0))[1])
    p_before,p_after=m1*v1+m2*v2,m1*v1p+m2*v2p
    mom_err=abs(p_after-p_before)/abs(p_before) if p_before else 0.0
    events.append(dict(t=t_col,type="collide",a=a,b=b,impulse=round(J,1),
                       v={a:[v1,round(v1p,3)],b:[v2,round(v2p,3)]}))
    add("momentum",mom_err<=1e-6,f"rel_err={mom_err:.2e}")
    for name,ent in ((a,ea),(b,eb)):
        if ent.get("break_at"):
            events.append(dict(t=t_col,type="break_check",entity=name,impulse=round(abs(J),1),
                               break_at=ent["break_at"],broken=abs(J)>=ent["break_at"]))
    # propagation root=a -> jump entity
    dv=v1p-v1; rel=dv; path=None
    if sc.jump:
        path=_chain_to(sc,a,sc.jump[0])
        if path:
            for node in path[1:-1]:  # intermediate holders only; target gets slosh
                rel*=STIFFNESS.get(node,0.8)
            rel*=SLOSH
        ex=sc.entities[sc.jump[0]]["exaggerate"]*P["mult"]
        eff=abs(rel)*ex; margin=eff/P["threshold"] if P["threshold"] else 9e9
        triggered=eff>=P["threshold"]
        events.append(dict(t=t_col,type="shake",path=path,rel_velocity=round(rel,4),
                           effective=round(eff,4),threshold=P["threshold"],
                           margin_ratio=round(margin,3),triggered=triggered))
        add("threshold",triggered,
            f"effective={eff:.4f} threshold={P['threshold']} margin_ratio={margin:.3f}"
            +("" if triggered else " jump_out NOT triggered"))
        # projectile (conditional on trigger; computed regardless, flagged)
        _,vy,vx_rel,height=sc.jump; g=P["g"]
        vx=v1p+vx_rel
        t_fly=(vy+math.sqrt(vy*vy+2*g*height))/g
        x_land=vx*t_fly; t_land=t_col+t_fly
        jump_z=sc.entities[sc.jump[0]]["pos"][2]
        traj=[dict(t=round(t_col+0.1*i,2),x=round(vx*0.1*i,3),
                   y=round(height+vy*0.1*i-0.5*g*(0.1*i)**2,3),z=jump_z)
              for i in range(int(t_fly/0.1)+1)]
        traj.append(dict(t=round(t_land,3),x=round(x_land,3),y=0.0,z=jump_z))
        result["trajectory_entity"]=sc.jump[0]
        events.append(dict(t=round(t_land,3),type="land",entity=sc.jump[0],
                           x=round(x_land,3),flight_s=round(t_fly,3),conditional=not triggered))
        add("ground",all(p["y"]>=-1e-9 for p in traj),"min_y=0.0")
        result["trajectory"]=traj; result["landing"]=dict(t=round(t_land,3),x=round(x_land,3))
        # reach (picker)
        if sc.reach:
            who,target,window,run,speed=sc.reach
            px=sc.entities[who]["pos"][0]; dist=abs(x_land-px)
            deadline=t_land+window
            if run:
                contact=max(t_col+dist/speed,t_land)+0.5
            else:
                contact=t_land+window if dist<=0.8 else None
            ok=contact is not None and contact<=deadline+1e-9
            events.append(dict(t=round(contact,3) if contact else round(deadline,3),
                               type="reach",actor=who,target=target,dist_m=round(dist,3),
                               contact_t=round(contact,3) if contact else None,ok=ok))
            add("causality",ok,f"reach {who}->{target} dist={dist:.2f}m contact={contact} deadline={deadline:.2f}")
        # dive (bird intercept of moving bowl = root a trajectory)
        if sc.dive:
            who,target,(w0,w1),speed=sc.dive
            bx,by=sc.entities[who]["pos"][:2]; t0,t1=t_land+w0,t_land+w1
            contact=None; t=t0
            bowl_y=sc.jump[3]
            while t<=t1:
                if math.hypot(v1p*(t-t_col)-bx,bowl_y-by)<=speed*(t-t0):
                    contact=t; break
                t+=0.001
            ok=contact is not None
            events.append(dict(t=round(contact,3) if contact else round(t1,3),type="dive",
                               actor=who,target=target,contact_t=round(contact,3) if contact else None,ok=ok))
            add("causality",ok,f"dive {who}->{target} window={t0:.2f}..{t1:.2f} contact={contact}")
            if contact is not None:
                foot_x=v1p*(contact-t_col)
                d=math.hypot(foot_x-x_land,bowl_y)
                add("interference",d>=0.5,f"hand_foot_dist={d:.2f}m min=0.5")
            else:
                add("interference",False,"no contact; interference unresolvable")
    result["events"]=sorted(events,key=lambda x:x["t"]); result["lint"]=lint
    result["passed"]=all(l["ok"] or l["severity"]!="error" for l in lint)
    result["warnings"]=[l for l in lint if not l["ok"] and l["severity"]=="warn"]
    result["errors"]=[l for l in lint if not l["ok"] and l["severity"]=="error"]
    return result
