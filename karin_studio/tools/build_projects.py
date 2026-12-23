# -*- coding: utf-8 -*-
"""Build per-character .blend projects with STUDIO_PROJECT.json + params file.

Run:  blender -b --python karin_studio/tools/build_projects.py -- [--ids id,id]
Karin copies Karin_studio.blend; the other four import the current pack GLBs
(skeleton + skinned meshes, textures embedded) and get cloth clones for their
garments.  Every project gets a Run action generated from its parameter file.
"""
import importlib
import json
import os
import re
import shutil
import sys
import types

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
import importlib.util

ADDON_PARENT = os.path.join(ROOT, "karin_studio", "addons")
ADDON_DIR = os.path.join(ADDON_PARENT, "karin_anim_assistant")
_PKG_NAME = "kaa_studio_dev"
if _PKG_NAME not in sys.modules:
    _spec = importlib.util.spec_from_file_location(
        _PKG_NAME, os.path.join(ADDON_DIR, "__init__.py"),
        submodule_search_locations=[ADDON_DIR])
    _pkg = importlib.util.module_from_spec(_spec)
    sys.modules[_PKG_NAME] = _pkg
    _spec.loader.exec_module(_pkg)

project = importlib.import_module(_PKG_NAME + ".project")
humanoid = importlib.import_module(_PKG_NAME + ".adapters.humanoid")
params_mod = importlib.import_module(_PKG_NAME + ".params")
bmotion = importlib.import_module(_PKG_NAME + ".blender_motion")
liltoon = importlib.import_module(_PKG_NAME + ".liltoon_material")

_GODOT_ROOT = os.path.dirname(ROOT)
PACKS = os.environ.get("KARIN_PACKS", os.path.join(_GODOT_ROOT, "packs_batch"))
SOURCES = os.environ.get(
    "KARIN_SOURCES", os.path.join(_GODOT_ROOT, "avatar", "unity_bridge", "batch", "ready_all"))
KARIN_BLEND = os.path.join(ROOT, "Karin_studio.blend")
CARD_DIR = os.path.join(ROOT, "角色卡")
PROJECTS = os.path.join(ROOT, "karin_studio", "projects")

CHARS = {
    "karin": {"name": "Karin", "card": "Karin.md", "import": None, "pin_target": "body_2",
              "garments_extra": [("pullover", "LOOSE_HOODIE", "NEDO_COTTON_BALANCED", "pullover", ["body_2", "knee-socks"])],
              "colliders": ["body_2", "knee-socks"]},
    "azuki": {"name": "Azuki", "card": "Azuki.md", "import": "azuki", "pin_target": "Body2_baked",
              "garments": [("hoodie", "LOOSE_HOODIE", "NEDO_COTTON_BALANCED", "Wear_Outer_Hoodie_baked"),
                           ("armwarmers", "LOOSE_SLEEVE", "NEDO_CANVAS_BALANCED", "Wear_Inner_ArmWarmers_baked")],
              "colliders": ["Body2_baked", "Wear_Inner_Shorts_baked", "Wear_Inner_Socks_baked", "Wear_Inner_TankTop_baked"]},
    "cornet": {"name": "Cornet", "card": "Cornet.md", "import": "cornet", "pin_target": "Body2_baked",
               "garments": [("gown", "LAYERED_DRESS", "NEDO_CANVAS_BALANCED", "Gown_baked"),
                            ("dress", "LAYERED_DRESS", "NEDO_COTTON_BALANCED", "Dress_baked")],
               "colliders": ["Body2_baked", "Shoes_baked"]},
    "kikyo_pb": {"name": "Kikyo_PB", "card": "Kikyo_PB.md", "import": "kikyo_pb", "pin_target": "Kikyo_Body_Base_baked",
                 "garments": [("coat", "COAT", "NEDO_DENIM_BALANCED", "Kikyo_Coat_baked"),
                              ("skirt", "PLEATED_SKIRT", "NEDO_COTTON_BALANCED", "Kikyo_Skirt_baked"),
                              ("blouse", "BLOUSE", "NEDO_COTTON_BALANCED", "Kikyo_Blouse_baked")],
                 "colliders": ["Kikyo_Body_Base_baked", "Kikyo_Shorts_baked", "Kikyo_Boots_baked"]},
    "siska_v1": {"name": "Siska_v1", "card": "Siska_v1.md", "import": "siska_v1", "pin_target": "Body_Base_baked",
                 "garments": [("skirt", "PLEATED_SKIRT", "NEDO_COTTON_BALANCED", "Outfit_Skirt_baked"),
                              ("sleeves", "LOOSE_SLEEVE", "NEDO_CANVAS_BALANCED", "Outfit_Trackjacket_baked"),
                              ("cape", "CAPE", "NEDO_COTTON_BALANCED", "Outfit_Scapular__baked")],
                 "colliders": ["Body_Base_baked", "Swim_Pants_baked", "Outfit_Socks_baked"]},
}

def pack_dir_for(cid):
    imp = CHARS[cid]["import"] or cid
    for folder in os.listdir(PACKS):
        p = os.path.join(PACKS, folder, imp, "high")
        if os.path.isdir(p):
            return p
    raise RuntimeError("pack not found: %s" % imp)


def source_glb_for(cid):
    imp = CHARS[cid]["import"] or cid
    glb = os.path.join(SOURCES, imp, "model.glb")
    if not os.path.isfile(glb):
        raise RuntimeError("skinned source GLB not found: %s" % glb)
    return glb


ARM_ATTACH = {"chest", "spine", "spine1", "spine2", "spine3", "neck", "shoulder.l", "shoulder.r",
              "leftshoulder", "rightshoulder", "shoulder_l", "shoulder_r"}
SKIRT_ATTACH = {"hips", "pelvis", "spine", "spine1", "spine2", "chest"}


def dominant_groups(obj):
    names = [g.name for g in obj.vertex_groups]
    out = []
    for v in obj.data.vertices:
        best, bw = "", 0.0
        for ge in v.groups:
            if ge.weight > bw:
                bw = ge.weight
                best = names[ge.group] if ge.group < len(names) else ""
        out.append((best, bw))
    return out


def boundary_verts(mesh):
    from collections import Counter
    cnt = Counter()
    for p in mesh.polygons:
        vs = list(p.vertices)
        for i in range(len(vs)):
            a, b = vs[i], vs[(i + 1) % len(vs)]
            cnt[(a, b) if a < b else (b, a)] += 1
    out = set()
    for (a, b), c in cnt.items():
        if c == 1:
            out.add(a)
            out.add(b)
    return out


def make_cloth_clone(src, name, kind):
    clone = src.copy()
    clone.data = src.data.copy()
    src.users_collection[0].objects.link(clone)
    clone.parent = None
    clone.matrix_world = src.matrix_world.copy()
    for m in list(clone.modifiers):
        clone.modifiers.remove(m)
    clone.name = name
    clone.data.name = name
    dom = dominant_groups(src)
    mw = clone.matrix_world
    zs = [(mw @ v.co).z for v in clone.data.vertices]
    zmin, zmax = min(zs), max(zs)
    h = max(1e-6, zmax - zmin)
    bverts = boundary_verts(clone.data)
    k = str(kind).upper()
    pins = []
    if "SLEEVE" in k or "ARM" in k:
        for i, (bone, w) in enumerate(dom):
            bl = bone.lower()
            if w > 0.25 and ("upperarm" in bl or "upper_arm" in bl or "shoulder" in bl):
                pins.append(i)
        if not pins:
            pins = [i for i in bverts if dom[i][0].lower() in ARM_ATTACH]
    else:
        attach = SKIRT_ATTACH if ("SKIRT" in k or "DRESS" in k or "GOWN" in k) else (ARM_ATTACH | {"upperarm.l", "upperarm.r", "upper_arm.l", "upper_arm.r", "leftupperarm", "rightupperarm"})
        band = 0.35 if ("SKIRT" in k or "DRESS" in k or "GOWN" in k) else 0.45
        for i in bverts:
            zb = (zs[i] - zmin) / h
            if zb >= 1.0 - band and dom[i][0].lower() in attach:
                pins.append(i)
        if len(pins) < 6:
            pins = [i for i in bverts if dom[i][0].lower() in attach]
        if len(pins) < 6:
            pins = [i for i in range(len(zs)) if (zs[i] - zmin) / h >= 0.92]
    pins = sorted(set(pins))
    for vg in list(clone.vertex_groups):
        clone.vertex_groups.remove(vg)
    vg = clone.vertex_groups.new(name="Support")
    if pins:
        vg.add(pins, 1.0, "REPLACE")
    return clone, pins


def make_garment(gid, kind, template, src_name, colliders, existing_cloth=None, pin_target="body_2"):
    src = bpy.data.objects.get(src_name)
    if src is None:
        raise RuntimeError("garment source not found: %s" % src_name)
    if existing_cloth:
        cloth = bpy.data.objects.get(existing_cloth)
        if cloth is None:
            raise RuntimeError("existing cloth not found: %s" % existing_cloth)
        pins = []
        vg = cloth.vertex_groups.get("Support")
        if vg is not None:
            for v in cloth.data.vertices:
                for ge in v.groups:
                    if ge.group == vg.index and ge.weight > 0.5:
                        pins.append(v.index)
                        break
        # make sure hidden by default until preview
        cloth.hide_viewport = True
    else:
        cloth, pins = make_cloth_clone(src, gid + "_cloth", kind)
    return {
        "name": gid, "kind": kind, "template": template, "rule": "cloth_solver",
        "source_object": src.name, "cloth_object": cloth.name,
        "pin_group": "Support", "pin_target": pin_target, "pin_mode": "HARD",
        "colliders": list(colliders), "cloth_preset": "COTTON",
        "pins": len(pins),
    }


def build_secondary(arm, roles):
    primary = set(v for v in roles.values() if v)
    entries = []
    counts = {}
    for b in arm.data.bones:
        if b.name in primary:
            continue
        low = b.name.lower()
        kind, amp, sway = "", 0.0, 0.0
        if "ear" in low and "forearm" not in low and "upperarm" not in low:
            kind, amp = "ear", 5.5
        elif "tail" in low:
            kind, amp, sway = "tail", 4.5, 3.5
        elif "ribbon" in low or "bow" in low or "choker" in low:
            kind, amp = "ribbon", 4.5
        elif any(x in low for x in ("hair", "bang", "ahoge", "braid", "side", "fringe")):
            kind, amp = "hair", 3.5
        elif "cheek" in low:
            kind, amp = "cheek", 2.0
        elif "cuff" in low or ("ribbon" in low and "hand" in low):
            kind, amp = "cuff", 5.0
        if not kind:
            continue
        idx = counts.get(kind, 0)
        counts[kind] = idx + 1
        side = 1.0
        if ".l" in low or "_l" in low or low.startswith("left"):
            side = 1.0
        elif ".r" in low or "_r" in low or low.startswith("right"):
            side = -1.0
        entries.append({"bone": b.name, "kind": kind, "amp_deg": round(amp * (0.55 + 0.45 * min(1.0, idx / 6.0)), 2),
                        "freq": 2, "lag": round(1.0 + 0.35 * (idx % 8), 2),
                        "shift": round(0.11 * (idx % 5), 2), "axis": "X", "side": side,
                        "sway_deg": sway if kind == "tail" else 0.0})
        if len(entries) >= 56:
            break
    return entries


def _image_bytes(img):
    """Raw file bytes of a packed image, or None when the packed data is not a real image."""
    try:
        pf = img.packed_file
        data = bytes(pf.data) if pf and pf.data else None
    except Exception:
        data = None
    if not data:
        return None
    if data[:8] == b"\x89PNG\r\n\x1a\n" or data[:2] == b"\xff\xd8" or data[:4] in (b"RIFF", b"DDS "):
        return data
    return None


def _copy_image_storage(img, tex_dir, filename, extra_candidates=()):
    os.makedirs(tex_dir, exist_ok=True)
    tgt = os.path.join(tex_dir, filename)
    data = _image_bytes(img)
    if data is None:
        for cand in extra_candidates:
            if cand and os.path.exists(cand):
                try:
                    data = open(cand, "rb").read()
                    break
                except Exception:
                    data = None
    if data is None:
        # last resort: let Blender write the pixel buffer out
        old = img.filepath_raw
        try:
            img.filepath_raw = tgt
            img.file_format = "PNG"
            img.save()
        except Exception as e:
            print("[tex] save fail", filename, e)
        finally:
            img.filepath_raw = old
    elif not os.path.exists(tgt) or os.path.getsize(tgt) != len(data):
        with open(tgt, "wb") as f:
            f.write(data)
    if not os.path.exists(tgt):
        return ""
    rel = "//export/textures/" + filename
    img.filepath = rel
    img.filepath_raw = rel
    if img.packed_file is None:
        try:
            img.reload()
            img.pack()
        except Exception as e:
            print("[tex] pack fail", filename, e)
    return filename


def pack_assets(cid, pdir, arm, roles):
    """Portable assets + lilToon materials (definition.json is the single source of truth)."""
    cfg = CHARS[cid]
    pack_dir = pack_dir_for(cid)
    tex_dir = os.path.join(pdir, "export", "textures")
    os.makedirs(tex_dir, exist_ok=True)
    defn = json.load(open(os.path.join(pack_dir, "definition.json"), encoding="utf-8"))
    def_mats = defn.get("materials") or {}
    env = ((defn.get("defaults") or {}).get("environment") or {})
    light_dir = liltoon.light_direction(arm, roles, env)

    # 1) copy every texture the definition references into <project>/export/textures
    wanted = {}
    for key, info in def_mats.items():
        rel_tex = str((info or {}).get("texture") or "")
        if not rel_tex:
            continue
        src = os.path.normpath(os.path.join(pack_dir, rel_tex.replace("/", os.sep)))
        if not os.path.exists(src):
            print("[tex] missing source", cid, key, src)
            continue
        fn = os.path.basename(rel_tex.replace("\\", "/"))
        tgt = os.path.join(tex_dir, fn)
        if not os.path.exists(tgt) or os.path.getsize(tgt) != os.path.getsize(src):
            shutil.copy2(src, tgt)
        wanted[fn] = tgt
    for old in os.listdir(tex_dir):
        if old not in wanted:
            try:
                os.remove(os.path.join(tex_dir, old))
            except OSError:
                pass
    img_cache = {}

    def get_img(fn):
        if fn in img_cache:
            return img_cache[fn]
        tgt = wanted.get(fn) or os.path.join(tex_dir, fn)
        if not os.path.exists(tgt):
            return None
        img = bpy.data.images.get(fn)
        if img is None:
            img = bpy.data.images.load(tgt, check_existing=True)
        if img.packed_file is None:
            try:
                img.filepath = tgt
                img.pack()
            except Exception as e:
                print("[tex] pack fail", fn, e)
        img.filepath = "//export/textures/" + fn
        img.filepath_raw = img.filepath
        img.colorspace_settings.name = "sRGB"
        img_cache[fn] = img
        return img

    # 2) rebuild every scene material from its definition entry
    alias_path = os.path.join(pack_dir, "material_aliases.json")
    aliases = json.load(open(alias_path, encoding="utf-8")) if os.path.exists(alias_path) else {}
    by_lower = {k.lower(): k for k in def_mats}
    extra_aliases = {
        "cornet": {"Body_Trans": "Cheek", "Eyebrow": "Body", "Body2": "Body"},
        "siska_v1": {"Siska_Costume": "SIska_Costume1"},
    }.get(cid, {})
    textures, mat_defs, mat_info = {}, {}, {}
    for mat in list(bpy.data.materials):
        if mat.name.startswith(liltoon.OUTLINE_PREFIX):
            continue
        base = re.sub(r"\.\d{3}$", "", mat.name)
        key = None
        for cand in (base, aliases.get(base), aliases.get(mat.name), extra_aliases.get(base)):
            if cand and cand in def_mats:
                key = cand
                break
        if key is None:
            key = by_lower.get(base.lower())
        if key is None:
            print("[liltoon] unmapped material", cid, mat.name)
            continue
        info = def_mats[key]
        if key == "Cheek" and mat.name != "Cheek":
            mat.name = "Cheek"
        rel_tex = str(info.get("texture") or "")
        fn = os.path.basename(rel_tex.replace("\\", "/")) if rel_tex else ""
        img = get_img(fn) if fn else None
        mode = liltoon.build_toon_material(mat, info, img, rel_tex, light_dir)
        mat_defs[mat] = info
        textures[mat.name] = ("export/textures/" + fn) if fn else ""
        mat_info[mat.name] = {
            "definition": key, "texture": textures[mat.name],
            "alpha_mode": liltoon.alpha_mode_name(mode), "alpha_mode_id": int(mode),
            "outline_width_m": round(liltoon.outline_world_width(info), 6),
        }
    for img in list(bpy.data.images):
        if img.name not in img_cache and img.type not in ("RENDER_RESULT", "COMPOSITING"):
            try:
                bpy.data.images.remove(img)
            except Exception:
                pass
    outlined = liltoon.apply_outlines(bpy.context.scene, mat_defs, light_dir)
    print("[liltoon]", cid, "materials=%d outlined_meshes=%d" % (len(mat_defs), outlined))
    return textures, mat_defs, mat_info


def write_project_texts(manifest, param_data, base_dir):
    project.save_manifest(manifest)
    disk_manifest = dict(manifest)
    with open(os.path.join(base_dir, "STUDIO_PROJECT.json"), "w", encoding="utf-8") as f:
        json.dump(disk_manifest, f, ensure_ascii=False, indent=2)
    # params.json on disk is the single source of truth; drop any stale embedded copy
    stale = bpy.data.texts.get("STUDIO_PARAMS.json")
    if stale is not None:
        bpy.data.texts.remove(stale)


def export_glb(cid, blend_dir):
    out_dir = os.path.join(blend_dir, "export")
    os.makedirs(out_dir, exist_ok=True)
    arm = project.armature(bpy.context.scene)
    if arm is None:
        return ""
    # keep only the Run clip in the runtime GLB (the blend keeps everything)
    for act in list(bpy.data.actions):
        if act.name != "Run":
            try:
                bpy.data.actions.remove(act)
            except Exception:
                pass
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    arm.select_set(True)
    for o in bpy.context.scene.objects:
        if o.type == "MESH" and not o.name.endswith("_cloth") and not o.name.startswith("WGT_") and o.name != "Icosphere":
            if o.parent == arm:
                o.select_set(True)
    bpy.context.view_layer.objects.active = arm
    path = os.path.join(out_dir, cid + "_run.glb")
    try:
        bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True,
                                  export_animations=True, export_animation_mode="ACTIONS",
                                  export_nla_strips=False, export_force_sampling=True)
    except Exception as e:
        print("[export] FAIL %s: %s" % (cid, e))
        return ""
    return path


def build_char(cid):
    cfg = CHARS[cid]
    pdir = os.path.join(PROJECTS, cid)
    os.makedirs(pdir, exist_ok=True)
    garments = []
    if cid == "karin":
        bpy.ops.wm.open_mainfile(filepath=KARIN_BLEND)
        arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
        cfg_json = {}
        txt = bpy.data.texts.get("KARIN_LAYERS.json")
        if txt:
            cfg_json = json.loads(txt.as_string())
        ov = (cfg_json.get("humanoid") or {}).get("overrides") or {}
        roles = {k: v for k, v in humanoid.resolve_roles([b.name for b in arm.data.bones], ov)["roles"].items() if v}
        garments.append(make_garment("skirt", "PLEATED_SKIRT", "NEDO_COTTON_BALANCED", "skirt",
                                     ["body_2", "knee-socks"], existing_cloth="skirt_cloth", pin_target=cfg["pin_target"]))
        bpy.data.objects["skirt"].hide_viewport = True
        for (gid, kind, tpl, src, colliders) in cfg.get("garments_extra", []):
            garments.append(make_garment(gid, kind, tpl, src, colliders, pin_target=cfg["pin_target"]))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        glb = source_glb_for(cid)
        bpy.ops.import_scene.gltf(filepath=glb)
        need = {g[3] for g in cfg["garments"]} | set(cfg["colliders"]) | {cfg["pin_target"]}
        norm_need = {}
        for k in need:
            norm_need.setdefault(k.replace("__", "_"), k)
        for o in bpy.data.objects:
            if o.type == "MESH":
                nm = o.name.strip()
                if nm in need:
                    continue
                cand = nm.replace(" ", "_") + "_baked"
                if cand in norm_need:
                    o.name = norm_need[cand]
                elif (nm + "_baked") in need:
                    o.name = nm + "_baked"
        arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
        for o in list(bpy.data.objects):
            if o.type == "MESH" and o.name.startswith("Icosphere"):
                bpy.data.objects.remove(o, do_unlink=True)
        roles = {k: v for k, v in humanoid.resolve_roles([b.name for b in arm.data.bones])["roles"].items() if v}
        for (gid, kind, tpl, src) in cfg["garments"]:
            garments.append(make_garment(gid, kind, tpl, src, cfg["colliders"], pin_target=cfg["pin_target"]))
    missing = [r for r in humanoid.REQUIRED_ROLES if r not in roles]
    if missing:
        raise RuntimeError("%s missing roles %s" % (cid, missing))
    metrics = bmotion.measure(arm, roles)
    secondary = build_secondary(arm, roles)
    # --- portable assets: card + textures all live under <project>/export ---
    card_out_dir = os.path.join(pdir, "export", "card")
    os.makedirs(card_out_dir, exist_ok=True)
    shutil.copy2(os.path.join(CARD_DIR, cfg["card"]), os.path.join(card_out_dir, cfg["card"]))
    card_rel = "export/card/" + cfg["card"]
    textures, mat_defs, mat_info = pack_assets(cid, pdir, arm, roles)
    manifest = project.build_manifest_template(cid, cfg["name"], arm.name, metrics, roles, garments,
                                               card_rel, "params.json", rig_kind="local_ik", secondary=secondary)
    manifest.pop("base_dir", None)
    manifest["export_dir"] = "export"
    manifest["textures_dir"] = "export/textures"
    manifest["textures"] = textures
    manifest["materials"] = mat_info
    manifest["export_glb"] = "export/%s_run.glb" % cid
    param_data = params_mod.generate_param_file(os.path.join(CARD_DIR, cfg["card"]), cfg["name"], garments, metrics)
    params_mod.save_param_file(os.path.join(pdir, "params.json"), param_data)
    write_project_texts(manifest, param_data, pdir)
    # ensure cloth + source hidden appropriately: default skinned preview
    for g in garments:
        src = bpy.data.objects.get(g["source_object"])
        if src:
            src.hide_viewport = False
            src.hide_render = False
        cl = bpy.data.objects.get(g["cloth_object"])
        if cl:
            cl.hide_viewport = True
            cl.hide_render = True
    bpy.context.scene["karin_active_garment"] = garments[0]["name"]
    bpy.context.scene.frame_start = 0
    bpy.context.scene.frame_end = int(param_data["motions"]["Run"]["parameters"]["frames"]["value"])
    blend = os.path.join(pdir, cid + ".blend")
    # save first so project_dir()/params_path() resolve from the new .blend location
    bpy.ops.wm.save_as_mainfile(filepath=blend, check_existing=False, relative_remap=False)
    # action
    act = bmotion.build_run_action(bpy.context, "Run")
    bpy.ops.wm.save_as_mainfile(filepath=blend, check_existing=False, relative_remap=False)
    glb_out = export_glb(cid, pdir)
    return {"id": cid, "blend": blend, "glb": glb_out, "actions": [a.name for a in bpy.data.actions][:20],
            "garments": garments, "pins": {g["name"]: g["pins"] for g in garments},
            "secondary": len(secondary), "roles": len(roles), "metrics": metrics,
            "textures": textures,
            "run": {k: param_data["motions"]["Run"]["parameters"][k]["value"] for k in
                    ("frames", "duty", "step_ratio", "lift_ratio", "arm_swing_ratio")}}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ids = list(CHARS.keys())
    if "--ids" in argv:
        ids = argv[argv.index("--ids") + 1].split(",")
    os.makedirs(PROJECTS, exist_ok=True)
    report = {}
    for cid in ids:
        try:
            report[cid] = build_char(cid)
            print("[build] OK", cid, json.dumps(report[cid], ensure_ascii=False)[:400])
        except Exception as e:
            import traceback
            traceback.print_exc()
            report[cid] = {"error": str(e)}
            print("[build] FAIL", cid, e)
    with open(os.path.join(HERE, "_build_projects_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("BUILD_DONE")


if __name__ == "__main__":
    main()
