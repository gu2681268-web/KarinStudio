# -*- coding: utf-8 -*-
"""Smoke test: configure + NeDO simulate every garment of every project."""
import glob
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "karin_studio", "addons"))

import karin_anim_assistant as kaa  # noqa: E402
from karin_anim_assistant import cloth_run, project  # noqa: E402

ok = True
for blend in sorted(glob.glob(os.path.join(ROOT, "karin_studio", "projects", "*", "*.blend"))):
    bpy.ops.wm.open_mainfile(filepath=blend)
    scene = bpy.context.scene
    m = project.load_manifest()
    pid = m.get("id", "?")
    scene.frame_start = 0
    scene.frame_end = 0
    for g in m.get("garments") or []:
        try:
            _, _, vals = cloth_run.current(garment=g["name"], scene=scene)
            vals = dict(vals)
            vals["substeps"] = 2
            vals["iterations"] = 2
            vals["settle_steps"] = 1
            target_ok = g.get("pin_target") in bpy.data.objects
            res = cloth_run.simulate(bpy.context, g, vals, bake=False, measure=True)
            met = res["metrics"]
            print("[multi]", pid, g["name"], "pin_target", g.get("pin_target"), target_ok,
                  "pins", met.get("pinned_vertices"), "pen", met.get("max_penetration_mm"),
                  "collider", met.get("collider"), "frames", met.get("frames"))
            if not target_ok or met.get("pinned_vertices", 0) <= 0 or not met.get("collider"):
                ok = False
                print("[multi] FAIL", pid, g["name"])
        except Exception as e:
            ok = False
            print("[multi] EXC", pid, g["name"], type(e).__name__, e)
print("MULTI_CLOTH_OK" if ok else "MULTI_CLOTH_FAIL")
if not ok:
    sys.exit(1)
