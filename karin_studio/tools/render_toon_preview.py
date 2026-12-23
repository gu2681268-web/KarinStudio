# -*- coding: utf-8 -*-
"""Render front 3/4 EEVEE previews of the built projects (toon materials + outline)."""
import importlib.util
import json
import math
import os
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PROJECTS = os.path.join(ROOT, "karin_studio", "projects")
OUT = os.path.join(HERE, "_tex_renders")
ADDON_DIR = os.path.join(ROOT, "karin_studio", "addons", "karin_anim_assistant")
spec = importlib.util.spec_from_file_location("kaa_render", os.path.join(ADDON_DIR, "__init__.py"),
                                              submodule_search_locations=[ADDON_DIR])
pkg = importlib.util.module_from_spec(spec)
sys.modules["kaa_render"] = pkg
spec.loader.exec_module(pkg)
liltoon = importlib.import_module("kaa_render.liltoon_material")

os.makedirs(OUT, exist_ok=True)
engines = [e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items]
ENGINE = next((e for e in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE") if e in engines), engines[0])
ids = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else ["karin", "azuki", "cornet", "kikyo_pb", "siska_v1"]

for cid in ids:
    bpy.ops.wm.open_mainfile(filepath=os.path.join(PROJECTS, cid, cid + ".blend"))
    sc = bpy.context.scene
    sc.frame_set(0)
    bpy.context.view_layer.update()
    arm = next((o for o in sc.objects if o.type == "ARMATURE"), None)
    txt = bpy.data.texts.get("STUDIO_PROJECT.json")
    m = json.loads(txt.as_string()) if txt else {}
    fwd, left, up = liltoon.character_axes(arm, m.get("roles", {}))
    pts = []
    for o in sc.objects:
        if o.type == "MESH" and o.visible_get():
            dg = bpy.context.evaluated_depsgraph_get()
            ev = o.evaluated_get(dg)
            pts += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    H = hi.z - lo.z
    ct = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z + H * 0.55))
    cd = bpy.data.cameras.new("KL_Cam")
    cd.lens = 50
    cam = bpy.data.objects.new("KL_Cam", cd)
    sc.collection.objects.link(cam)
    # in front of the character, slightly to its left, eye height
    loc = ct + fwd * (2.1 * H) + left * (0.45 * H) + up * (0.10 * H)
    cam.location = loc
    cam.rotation_euler = (ct - loc).to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam
    # even light for the ground plane; toon materials are emission (unlit)
    if sc.world is None:
        sc.world = bpy.data.worlds.new("KL_World")
    sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get("Background")
    if bg is not None:
        bg.inputs[0].default_value = (0.22, 0.24, 0.27, 1.0)
        bg.inputs[1].default_value = 1.0
    sc.render.engine = ENGINE
    sc.render.resolution_x = 720
    sc.render.resolution_y = 720
    sc.view_settings.view_transform = "Standard"
    sc.render.image_settings.file_format = "PNG"
    out = os.path.join(OUT, cid + "_toon.png")
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)
    print("RENDERED", cid, out)
