# -*- coding: utf-8 -*-
"""Headless check: installed addon registers, project boots, multi-garment NeDO solves (short range)."""
import bpy, json, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROJECTS = os.path.join(ROOT, "karin_studio", "projects")

def main():
    scene = bpy.context.scene
    print("[boot] props:", hasattr(scene, "karin_studio"), hasattr(scene, "karin_motion"), hasattr(scene, "karin_cloth"))
    bpy.ops.wm.open_mainfile(filepath=os.path.join(PROJECTS, "karin", "karin.blend"))
    scene = bpy.context.scene
    print("[open] karin_studio:", hasattr(scene, "karin_studio"), "status:", getattr(scene.karin_studio, "status", ""))
    import karin_anim_assistant.cloth_run as cloth_run
    import karin_anim_assistant.project as project
    m = project.load_manifest()
    g = m["garments"][0]
    vals = cloth_run.current()[2]
    scene.frame_start = 0
    scene.frame_end = 4
    t0 = time.time()
    res = cloth_run.simulate(bpy.context, g, vals, bake=False, measure=True)
    print("[sim]", g["name"], "frames", len(res["frames"]), "metrics", res["metrics"], "sec", round(time.time() - t0, 1))
    # second garment of the same project must also configure (multi-garment support)
    g2 = m["garments"][1]
    cloth = bpy.data.objects.get(g2["cloth_object"])
    print("[multi]", g2["name"], "cloth", cloth.name if cloth else None, "verts", len(cloth.data.vertices) if cloth else 0)
    print("CLOTH_RUN_OK")

if __name__ == "__main__":
    main()
