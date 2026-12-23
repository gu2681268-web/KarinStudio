# -*- coding: utf-8 -*-
"""Open copied character projects in a fresh temp directory and prove they are self-contained.

Run: blender -b --addons karin_anim_assistant --python karin_studio/tools/test_fresh_env_blender.py
Every requested asset (character card, textures, export) lives inside <project>/export;
textures are packed AND keep a project-relative //export/textures/ path.
"""
import os
import shutil
import sys
import tempfile

import bpy

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJECTS = os.path.join(ROOT, "karin_studio", "projects")


def check_project(cid):
    src = os.path.join(PROJECTS, cid)
    tmp_root = tempfile.mkdtemp(prefix="karin_fresh_%s_" % cid)
    dst = os.path.join(tmp_root, cid)
    shutil.copytree(src, dst)
    print("[fresh] copied", cid, "->", dst)
    blend = os.path.join(dst, cid + ".blend")
    bpy.ops.wm.open_mainfile(filepath=blend)
    txt = bpy.data.texts.get("STUDIO_PROJECT.json")
    assert txt is not None, "manifest text missing"
    import json
    m = json.loads(txt.as_string())
    assert not m.get("base_dir"), "manifest must not carry absolute base_dir: %r" % m.get("base_dir")
    card_rel = m.get("character_card", "")
    assert card_rel.startswith("export/"), card_rel
    card = os.path.normpath(os.path.join(dst, card_rel))
    assert os.path.isfile(card), "card missing in copied project: " + card
    params_rel = m.get("params_file", "params.json")
    assert not os.path.isabs(params_rel)
    params = os.path.normpath(os.path.join(dst, params_rel))
    assert os.path.isfile(params), "params missing in copied project: " + params
    textures = m.get("textures") or {}
    assert textures, "no textures recorded"
    for rel in textures.values():
        assert rel.startswith("export/textures/") and not os.path.isabs(rel), rel
        assert os.path.isfile(os.path.join(dst, rel)), "texture missing: " + rel
    imgs = [i for i in bpy.data.images if i.source == "FILE" or i.packed_file]
    assert imgs, "no images loaded"
    for img in imgs:
        assert img.packed_file is not None, "image not packed: " + img.name
        assert img.filepath.replace("\\", "/").startswith("//export/textures/"), img.filepath
        assert os.path.isfile(os.path.join(dst, "export", "textures", os.path.basename(img.filepath))), img.filepath
    glb = os.path.join(dst, "export", cid + "_run.glb")
    assert os.path.isfile(glb) and os.path.getsize(glb) > 10000, "export glb missing"
    # regenerate Run through the installed add-on, purely from the copied files
    bpy.ops.mo_studio.load_current()
    scene = bpy.context.scene
    r = bpy.ops.mo_studio.generate_action()
    assert r == {"FINISHED"}, r
    assert bpy.data.actions.get("Run") is not None, "Run action not regenerated"
    print("[fresh]", cid, "images", len(imgs), "textures", len(textures), "materials",
          sum(1 for mat in bpy.data.materials if any(n.type == "TEX_IMAGE" and n.name == "ProjectTexture" for n in (mat.node_tree.nodes if mat.node_tree else []))),
          "card", os.path.basename(card), "frame_end", scene.frame_end)
    # UI export must write into the copied project's own export dir, not the original workspace
    import hashlib
    orig_glb = os.path.join(src, "export", cid + "_run.glb")
    orig_hash = hashlib.sha256(open(orig_glb, "rb").read()).hexdigest() if os.path.isfile(orig_glb) else ""
    os.remove(glb)  # force the UI export to recreate it; if it pointed at the workspace, this would stay missing
    r = bpy.ops.mo_studio.export_glb()
    assert r == {"FINISHED"}, r
    assert os.path.isfile(glb) and os.path.getsize(glb) > 10000, "export wrote to the wrong project: %s" % glb
    if orig_hash:
        assert hashlib.sha256(open(orig_glb, "rb").read()).hexdigest() == orig_hash, "original workspace glb was modified"
    shutil.rmtree(tmp_root, ignore_errors=True)
    print("[fresh] OK", cid)


def main():
    for cid in ("azuki", "karin"):
        check_project(cid)
    print("FRESH_ENV_OK")


if __name__ == "__main__":
    main()
