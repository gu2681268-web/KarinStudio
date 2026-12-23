# -*- coding: utf-8 -*-
"""Headless end-to-end check of the installed add-on UI operators on the Karin project."""
import bpy, json, os, shutil, struct, tempfile, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = tempfile.mkdtemp(prefix="karin_ui_ops_")
PROJ = os.path.join(TMP, "karin")
shutil.copytree(os.path.join(ROOT, "karin_studio", "projects", "karin"), PROJ)
EXP = os.path.join(PROJ, "export", "karin_run.glb")


def glb_anims(path):
    b = open(path, "rb").read()
    ln = struct.unpack_from("<I", b, 12)[0]
    g = json.loads(b[20:20 + ln])
    return [a.get("name") for a in g.get("animations", [])]


def main():
    bpy.ops.wm.open_mainfile(filepath=os.path.join(PROJ, "karin.blend"))
    scene = bpy.context.scene
    bpy.ops.mo_studio.load_current()
    print("[ui] clip", scene.karin_studio.clip_name, "frames", scene.karin_motion.frames,
          "density", round(scene.karin_cloth.density, 3), "garment", scene.karin_studio.garment,
          "frame_end", scene.frame_end, "project", bool(scene.karin_studio))

    # motion tuning, manual 1 round
    scene.karin_studio.tune_mode = "manual"
    scene.karin_studio.motion_rounds = 1
    t0 = time.time()
    r = bpy.ops.mo_studio.tune_motion()
    rep = json.loads(scene.get("karin_last_motion_report", "{}"))
    print("[motion tune]", r, "rounds", rep.get("rounds_run"), "reason", rep.get("reason"), "sec", round(time.time() - t0, 1))
    assert r == {"FINISHED"} and rep.get("rounds_run") == 1
    r = bpy.ops.mo_studio.generate_action()
    print("[generate]", r, "frame_end", scene.frame_end)
    assert r == {"FINISHED"}

    # cloth tuning on a short range, manual 1 round (baseline + trial + bake)
    if os.environ.get("KARIN_TEST_NO_CLOTH") != "1":
        scene.frame_start = 0
        scene.frame_end = 2
        scene.karin_studio.cloth_rounds = 1
        t0 = time.time()
        r = bpy.ops.mo_studio.tune_cloth()
        crep = json.loads(scene.get("karin_cloth_last_report", "{}"))
        print("[cloth tune]", r, "reason", crep.get("reason"), "rounds", crep.get("rounds_run"),
              "metrics", crep.get("metrics"), "sec", round(time.time() - t0, 1))
        assert r == {"FINISHED"} and crep.get("rounds_run") == 1

    # export via UI operator: only the active clip may appear
    r = bpy.ops.mo_studio.export_glb()
    print("[export]", r, "anims", glb_anims(EXP), "size", os.path.getsize(EXP))
    assert r == {"FINISHED"} and glb_anims(EXP) == ["Run"]
    print("UI_OPS_OK")


if __name__ == "__main__":
    try:
        main()
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
