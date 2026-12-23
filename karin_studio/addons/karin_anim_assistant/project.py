# -*- coding: utf-8 -*-
"""Project discovery & manifest helpers (Blender side).

The add-on ships empty: a .blend without a STUDIO_PROJECT.json text block has
no armature, actions, parameters or garments.  Opening a project .blend (or
attaching an external manifest) boots every editor section from the manifest
and its parameter file.
"""
import json
import os

import bpy

PROJECT_TEXT = "STUDIO_PROJECT.json"
SCHEMA = "karin-studio/project-v2"


def manifest_text():
    return bpy.data.texts.get(PROJECT_TEXT)


def load_manifest():
    txt = manifest_text()
    if txt is None:
        return {}
    try:
        data = json.loads(txt.as_string())
    except Exception:
        return {}
    return data if isinstance(data, dict) and data.get("schema") == SCHEMA else {}


def save_manifest(data):
    txt = manifest_text()
    if txt is None:
        txt = bpy.data.texts.new(PROJECT_TEXT)
    txt.clear()
    txt.write(json.dumps(data, ensure_ascii=False, indent=2))
    return data


def has_project():
    return bool(load_manifest())


def project_dir(manifest=None):
    m = manifest or load_manifest()
    try:
        blend_dir = os.path.dirname(bpy.data.filepath) if bpy.data.filepath else ""
    except Exception:
        blend_dir = ""
    if blend_dir:
        return blend_dir
    base = (m.get("base_dir") or "").strip()
    return base or os.getcwd()


def resolve(path, manifest=None):
    """Resolve a project-relative path (absolute paths pass through)."""
    if not path:
        return ""
    if os.path.isabs(path):
        return path
    return os.path.normpath(os.path.join(project_dir(manifest), path))


def params_path(manifest=None):
    m = manifest or load_manifest()
    return resolve(m.get("params_file") or ("参数/%s.json" % (m.get("name") or m.get("id") or "character")), m)


def card_path(manifest=None):
    m = manifest or load_manifest()
    return resolve(m.get("character_card") or "", m)


def export_dir(manifest=None):
    m = manifest or load_manifest()
    return resolve(m.get("export_dir") or "export", m)


def textures_dir(manifest=None):
    m = manifest or load_manifest()
    return resolve(m.get("textures_dir") or "export/textures", m)


def current_garment(scene=None):
    scene = scene or bpy.context.scene
    m = load_manifest()
    gs = m.get("garments") or []
    if not gs:
        return None
    want = ""
    try:
        want = str(scene.get("karin_active_garment", ""))
    except Exception:
        pass
    for g in gs:
        if g.get("name") == want:
            return g
    return gs[0]


def armature(scene=None):
    scene = scene or bpy.context.scene
    m = load_manifest()
    name = ((m.get("rig") or {}).get("armature")) or ""
    obj = bpy.data.objects.get(name) if name else None
    if obj is not None and obj.type == "ARMATURE":
        return obj
    if scene is not None and m:
        for o in scene.objects:
            if o.type == "ARMATURE":
                return o
    return None


def empty_blend():
    """Create a truly empty project scene (used by tests / new project)."""
    bpy.ops.wm.read_factory_settings(use_empty=True)


def build_manifest_template(cid, name, armature_name, metrics, roles, garments,
                            card_rel, params_rel, rig_kind="local_ik", secondary=None):
    return {
        "schema": SCHEMA,
        "id": cid,
        "name": name,
        "character_card": card_rel,
        "params_file": params_rel,
        "rig": {"kind": rig_kind, "armature": armature_name, "control_rig": rig_kind == "control_rig"},
        "metrics": dict(metrics or {}),
        "roles": dict(roles or {}),
        "actions": {"clips": ["Run"], "base_order": ["Run", "Walk"]},
        "garments": garments or [],
        "secondary": secondary or [],
    }
