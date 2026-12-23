# -*- coding: utf-8 -*-
"""Headless Blender verification of all built character projects."""
import bpy, json, math, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PROJECTS = os.path.join(ROOT, "karin_studio", "projects")
sys.path.insert(0, os.path.join(ROOT, "karin_studio", "addons"))

import importlib.util
SPEC = importlib.util.spec_from_file_location(
    "kaa_verify_pkg", os.path.join(ROOT, "karin_studio", "addons", "karin_anim_assistant", "__init__.py"),
    submodule_search_locations=[os.path.join(ROOT, "karin_studio", "addons", "karin_anim_assistant")])
PKG = importlib.util.module_from_spec(SPEC)
sys.modules["kaa_verify_pkg"] = PKG
SPEC.loader.exec_module(PKG)
import kaa_verify_pkg.params as params_mod
import importlib
project = importlib.import_module("kaa_verify_pkg.project")


def check_one(cid):
    path = os.path.join(PROJECTS, cid, cid + ".blend")
    bpy.ops.wm.open_mainfile(filepath=path)
    scene = bpy.context.scene
    txt = bpy.data.texts.get("STUDIO_PROJECT.json")
    checks = []
    checks.append(("manifest", txt is not None))
    m = json.loads(txt.as_string()) if txt else {}
    checks.append(("schema", m.get("schema") == "karin-studio/project-v2"))
    checks.append(("roles>=17", len([v for v in m.get("roles", {}).values() if v]) >= 17))
    pdir = os.path.dirname(path)
    params_rel = m.get("params_file", "params.json")
    checks.append(("params_rel", bool(params_rel) and not os.path.isabs(params_rel)))
    pfile = project.resolve(params_rel, m)
    checks.append(("params_in_project", os.path.normpath(pfile).startswith(os.path.normpath(pdir))))
    pf = json.load(open(pfile, encoding="utf-8"))
    checks.append(("params_schema", pf.get("schema") == "karin-studio/params-v1"))
    # --- portable assets: card + textures + export all inside <project>/export ---
    checks.append(("no_abs_base_dir", not m.get("base_dir")))
    card_rel = m.get("character_card", "")
    checks.append(("card_rel", bool(card_rel) and not os.path.isabs(card_rel) and card_rel.startswith("export/")))
    card = project.resolve(card_rel, m)
    checks.append(("card_out_exists", card_rel and os.path.isfile(card)))
    textures = m.get("textures") or {}
    checks.append(("textures_recorded", len(textures) >= 1))
    checks.append(("textures_rel", all((not os.path.isabs(v)) and v.startswith("export/textures/") for v in textures.values())))
    checks.append(("textures_exist", all(os.path.isfile(os.path.join(pdir, v)) for v in textures.values())))
    imgs = [i for i in bpy.data.images if i.source == "FILE" or i.packed_file]
    checks.append(("images_loaded", len(imgs) >= 1))
    checks.append(("images_packed", all(i.packed_file is not None for i in imgs)))
    checks.append(("images_rel", all(i.filepath.replace("\\", "/").startswith("//export/textures/") for i in imgs if i.filepath)))
    checks.append(("images_files", all(i.packed_file is not None and os.path.isfile(os.path.join(pdir, "export", "textures", os.path.basename(i.filepath))) for i in imgs)))
    # lilToon material checks: KL_LilToon group drives every visible material,
    # textures are linked + packed, alpha render method matches the classified mode,
    # and no legacy Principled (bogus-emission) nodes remain.
    used_mats = set()
    for ob in scene.objects:
        if ob.type == "MESH" and not ob.hide_render and not ob.name.startswith(("WGT_", "Icosphere")):
            for sl in ob.material_slots:
                if sl.material:
                    used_mats.add(sl.material.name)
    toon_ok, tex_ok, alpha_ok, principled_none = True, True, True, True
    mat_info = m.get("materials") or {}
    all_mats = {mm.name: mm for mm in bpy.data.materials}
    for mat in bpy.data.materials:
        if not mat.use_nodes or not mat.node_tree:
            continue
        nodes = mat.node_tree.nodes
        if any(n.type == "BSDF_PRINCIPLED" for n in nodes):
            principled_none = False
        if mat.name.startswith("KL_Outline__"):
            continue
        grp = next((n for n in nodes if n.type == "GROUP" and n.node_tree and n.node_tree.name == "KL_LilToon"), None)
        if grp is None:
            if mat.name in used_mats:
                toon_ok = False
            continue
        if not any(n.type == "OUTPUT_MATERIAL" and n.inputs.get("Surface") is not None and n.inputs["Surface"].is_linked for n in nodes):
            toon_ok = False
        mode = int(mat.get("kl_alpha_mode", 0))
        if mode not in (0, 1, 2):
            alpha_ok = False
        if hasattr(mat, "surface_render_method") and mat.surface_render_method != ("BLENDED" if mode == 2 else "DITHERED"):
            alpha_ok = False
        if mat.get("kl_texture", ""):
            tn = next((n for n in nodes if n.type == "TEX_IMAGE" and n.image is not None), None)
            if tn is None or tn.image.packed_file is None:
                tex_ok = False
            else:
                tex_ok = tex_ok and any(l.from_node.name == "ProjectTexture" for l in grp.inputs["Texture Color"].links)
    expected_blend = {"karin": {"Karin_Alpha"}, "azuki": {"Azuki_Body_T", "Azuki_Hair_Shadow"},
                      "cornet": {"Cheek"}, "kikyo_pb": set(), "siska_v1": set()}.get(cid, set())
    for name, mm in all_mats.items():
        if name.startswith("KL_Outline__"):
            continue
        if int(mm.get("kl_alpha_mode", 0)) == 2 and name not in expected_blend:
            alpha_ok = False
    for n_exp in expected_blend:
        if n_exp not in all_mats:
            alpha_ok = False
    checks.append(("materials_toon_group", toon_ok))
    checks.append(("materials_texture_link", tex_ok))
    checks.append(("materials_alpha_modes", alpha_ok))
    checks.append(("no_principled", principled_none))
    outlined = [o for o in scene.objects if o.type == "MESH" and not o.hide_render and any(m.name == "KL_Outline" for m in o.modifiers)]
    checks.append(("outline_modifiers", len(outlined) >= 1))
    checks.append(("outline_widths", all(o.modifiers["KL_Outline"].thickness > 0.0 for o in outlined)))
    checks.append(("outline_materials", all(
        any(m is not None and m.name.startswith("KL_Outline__") for m in o.data.materials) for o in outlined)))
    glb = os.path.join(pdir, m.get("export_glb", "export/%s_run.glb" % cid))
    checks.append(("export_glb", os.path.isfile(glb) and os.path.getsize(glb) > 10000))
    export_rel = m.get("export_glb", "")
    checks.append(("export_rel", bool(export_rel) and not os.path.isabs(export_rel) and export_rel.startswith("export/")))
    act_names = []
    if os.path.isfile(glb):
        import struct
        with open(glb, "rb") as f:
            magic, version, total = struct.unpack("<III", f.read(12))
            clen, ctype = struct.unpack("<II", f.read(8))
            gj = json.loads(f.read(clen).decode("utf-8"))
            act_names = [a.get("name") for a in gj.get("animations", [])]
    checks.append(("glb_run_only", act_names == ["Run"]))
    act = bpy.data.actions.get("Run")
    checks.append(("run_action", act is not None))
    if act:
        n = int(params_mod.motion_values(pf, "Run")["frames"])
        o = act.layers[0].strips[0].channelbags[0]
        fcs = list(o.fcurves)
        checks.append(("fcurves", len(fcs) >= 40))
        rng = act.frame_range
        checks.append(("frame_range", abs(rng[0]) < 1e-6 and abs(rng[1] - n) < 1e-6))
        # loop closure: value at frame 0 == frame n for every fcurve
        worst = 0.0
        for fc in fcs:
            worst = max(worst, abs(fc.evaluate(0.0) - fc.evaluate(float(n))))
        checks.append(("loop_closure", worst < 1e-4))
        # pose sanity: evaluate foot positions at mid-stance; feet must not go far below ground
        arm = next((ob for ob in scene.objects if ob.type == "ARMATURE"), None)
        if arm is not None and m.get("rig", {}).get("armature") == arm.name:
            ro = m.get("roles", {})
            scene.frame_set(int(n // 4))
            bpy.context.view_layer.update()
            mx = arm.matrix_world
            ank = [mx @ arm.pose.bones[ro[k]].head for k in ("left_foot", "right_foot")]
            checks.append(("pose_eval", all(math.isfinite(a.x) and a.z > -0.5 for a in ank)))
    gs = m.get("garments") or []
    checks.append(("garments", len(gs) >= 1))
    for g in gs:
        cloth = bpy.data.objects.get(g.get("cloth_object", ""))
        src = bpy.data.objects.get(g.get("source_object", ""))
        checks.append(("cloth_" + g["name"], cloth is not None and cloth.type == "MESH" and len(cloth.data.vertices) >= 20))
        checks.append(("cloth_hidden_" + g["name"], cloth.hide_viewport and cloth.hide_render))
        checks.append(("src_" + g["name"], src is not None and not src.hide_viewport))
    bad = [c for c in checks if not c[1]]
    print("[verify]", cid, "pass=%d fail=%d" % (len(checks) - len(bad), len(bad)), "bad=", bad)
    return len(bad) == 0


def main():
    ok = True
    for cid in ("karin", "azuki", "cornet", "kikyo_pb", "siska_v1"):
        try:
            ok = check_one(cid) and ok
        except Exception as e:
            import traceback
            traceback.print_exc()
            print("[verify] FAIL", cid, e)
            ok = False
    print("VERIFY_PROJECTS", "OK" if ok else "FAIL")
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
