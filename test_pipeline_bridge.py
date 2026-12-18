from pipeline_bridge import *
assert convert_time(24,"frames","s")==1.0
assert convert_time(1,"beats","s",bpm=120)==0.5
r=check_law_refs([{"id":"law:no-magic","cannot":["cast_spell"]}],[{"id":"b1","law_refs":["law:no-magic"],"actions":["cast_spell"]},{"id":"b2","law_refs":["law:x"],"actions":[]}])
assert not r["passed"] and len(r["errors"])==2, r
r=dialogue_stage({"A":{"max_sentence_chars":10}},{"A":[{"at":2,"knows":["secret"]}]},
 [{"character":"A","at":1,"text":"hi","uses_knowledge":["secret"]}])
assert not r["passed"]
c=shot_to_camera("close_up","low",lead_room=0.1); assert c["focal_mm"]==85 and c["subject_frame_x"]==0.4
assert not clip_transition("j_cut","a","b")["passed"]
assert clip_transition("match","a","b",carry="circle")["passed"]
p=previz_to_stillframe({"id":"cat","screen":[960,270],"depth_m":5,"size_m":0.5})
assert p["at"]==[0.5,0.75,5.0] and p["depth"]=="mid", p
assert identity_chain("char:a","sheet:a","obj:a")["passed"]
assert not identity_chain("char:a",None,"obj:a")["passed"]
print("ALL PASS")
