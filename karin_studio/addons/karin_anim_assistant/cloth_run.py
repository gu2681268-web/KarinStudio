# -*- coding: utf-8 -*-
"""Generic NeDO cloth pipeline driven by STUDIO_PROJECT.json + parameter file.

Works for every garment listed in the manifest: sets NeDO roles from the
garment entry, simulates on the current armature action, measures penetration
/ stretch / pin drift and optionally tunes the garment's cloth parameters.
"""
import json
import math
import random

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from . import core, params as params_mod, project

_LAST_RESULTS = {}


def current(values=None, garment=None, scene=None):
    scene = scene or bpy.context.scene
    m = project.load_manifest()
    if isinstance(garment, str):
        g = next((x for x in (m.get("garments") or []) if x.get("name") == garment), None)
    elif isinstance(garment, dict):
        g = garment
    else:
        g = project.current_garment(scene)
    if g is None or not m:
        raise RuntimeError("当前 .blend 没有项目服装配置")
    if values is None:
        pf = params_mod.load_param_file(project.params_path(m))
        values = params_mod.cloth_values(pf, g["name"])
    return m, g, core.normalize_cloth_params(values)


def _show(scene, g, cloth_side):
    cloth = bpy.data.objects.get(g.get("cloth_object", ""))
    src = bpy.data.objects.get(g.get("source_object", ""))
    for o, hide in ((src, cloth_side), (cloth, not cloth_side)):
        if o is None:
            continue
        o.hide_viewport = hide
        o.hide_render = hide
        try:
            o.hide_set(hide)
        except Exception:
            pass
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass


def configure(scene, g, values):
    p = core.normalize_cloth_params(values)
    cloth = bpy.data.objects.get(g.get("cloth_object", ""))
    if cloth is None:
        raise RuntimeError("布料对象不存在: %s" % g.get("cloth_object"))
    core._ensure_nedo()
    for o in scene.objects:
        if o.type == "MESH" and hasattr(o, "nedo_obj"):
            try:
                o.nedo_obj.role = "NONE"
            except Exception:
                pass
    for nm in g.get("colliders") or []:
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.nedo_obj.role = "COLLIDER"
    cloth.nedo_obj.role = "CLOTH"
    cloth.nedo_obj.cloth_preset = g.get("cloth_preset", "COTTON")
    cloth.nedo_obj.density = p["density"]
    cloth.nedo_obj.tri_ke = p["tri_ke"]
    cloth.nedo_obj.tri_ka = p["tri_ka"]
    cloth.nedo_obj.edge_ke = p["edge_ke"]
    cloth.nedo_obj.friction = p["friction"]
    cloth.nedo_obj.cloth_friction = p["cloth_friction"]
    cloth.nedo_obj.preserve_rest_angles = bool(p["preserve_rest_angles"])
    cloth.nedo_obj.pin_group = g.get("pin_group", "Support")
    tgt = bpy.data.objects.get(g.get("pin_target", ""))
    if tgt is not None:
        cloth.nedo_obj.pin_target_object = tgt
    cloth.nedo_obj.pin_mode = g.get("pin_mode", "HARD")
    s = scene.nedo_scene
    s.sync_timeline = False
    s.quality_preset = "BALANCED"
    s.substeps = p["substeps"]
    s.iterations = p["iterations"]
    s.enable_self_collision = False
    s.enable_dat = True
    s.enable_joint_body_dat = True
    s.body_contact_radius = p["body_contact_radius"]
    s.damping_rate = 0.5
    s.gravity = 9.81
    s.filter_rings = 2
    s.backend = "AUTO"
    s.initialization = "adaptive"
    s.bake_mode = "POINT_CACHE"
    return p


def _evaluated_world_mesh(obj, dg):
    ev = obj.evaluated_get(dg)
    try:
        me = ev.to_mesh()
    except Exception:
        return None, None
    me.calc_loop_triangles()
    vs = [ev.matrix_world @ v.co for v in me.vertices]
    tris = [tuple(t.vertices) for t in me.loop_triangles]
    return vs, tris


def _measure_steps(context, g, rest, frames, scene):
    cloth = bpy.data.objects.get(g["cloth_object"])
    colliders = [bpy.data.objects[n] for n in (g.get("colliders") or []) if n in bpy.data.objects]
    body = max(colliders, key=lambda o: len(o.data.vertices)) if colliders else None
    me = cloth.data
    edges = [(e.vertices[0], e.vertices[1]) for e in me.edges]
    def edge_len(coords, a, b):
        return (Vector(coords[a]) - Vector(coords[b])).length
    rest_lens = [edge_len(rest, a, b) for a, b in edges]
    step = max(1, len(rest) // 420)
    pin_idx = []
    gi = cloth.vertex_groups.get(g.get("pin_group", "Support"))
    if gi is not None:
        for v in me.vertices:
            for ge in v.groups:
                if ge.group == gi.index and ge.weight > 0.5:
                    pin_idx.append(v.index)
                    break
    max_pen = 0.0
    pen_total = 0.0
    pen_count = 0
    max_stretch = 0.0
    max_pin = 0.0
    nb = 0
    total = max(1, len(frames))
    for n_i, (f, coords) in enumerate(frames):
        scene.frame_set(int(f))
        bpy.context.view_layer.update()
        dg = context.evaluated_depsgraph_get()
        mw = cloth.matrix_world
        pts = [mw @ Vector(c) for c in coords]
        if body is not None:
            vs, tris = _evaluated_world_mesh(body, dg)
            if vs and tris:
                tree = BVHTree.FromPolygons(vs, tris)
                for i in range(0, len(pts), step):
                    p = pts[i]
                    loc, nrm, idx, dist = tree.find_nearest(p)
                    if loc is None:
                        continue
                    d = (p - loc).dot(nrm)
                    if d < 0.0:
                        pen = -d * 1000.0
                        max_pen = max(max_pen, pen)
                        pen_total += pen
                        pen_count += 1
                nb += 1
        for (a, b), l0 in zip(edges, rest_lens):
            if l0 <= 1e-7:
                continue
            l = (Vector(coords[a]) - Vector(coords[b])).length
            r = abs(l / l0 - 1.0)
            if r > max_stretch:
                max_stretch = r
        for vi in pin_idx:
            d = (Vector(coords[vi]) - Vector(rest[vi])).length * 1000.0
            if d > max_pin:
                max_pin = d
        yield ("测量", n_i + 1, total)
    return {
        "max_penetration_mm": round(max_pen, 3),
        "mean_penetration_mm": round(pen_total / max(1, pen_count), 3),
        "penetration_vertices": pen_count,
        "max_stretch_ratio": round(max_stretch, 4),
        "max_pin_drift_mm": round(max_pin, 3),
        "pinned_vertices": len(pin_idx),
        "frames": len(frames),
        "collider": body.name if body is not None else "",
    }


def simulate_steps(context, g, values, bake=False, measure=True):
    """Generator-driven simulate(): yields (stage, done, total) after every NeDO step,
    so a modal UI operator can show progress and stay responsive; returns the result dict."""
    scene = context.scene
    m = project.load_manifest()
    arm = project.armature(scene)
    if arm is None:
        raise RuntimeError("项目骨架不存在")
    cloth = bpy.data.objects.get(g["cloth_object"])
    if cloth is None:
        raise RuntimeError("布料对象不存在: %s" % g["cloth_object"])
    yield ("准备", 0, 1)
    p = configure(scene, g, values)
    bridge = core._ensure_nedo()
    session = bridge.get_session()
    act = arm.animation_data.action if (arm.animation_data and arm.animation_data.action) else None
    if act is not None:
        core.ensure_action_slot(arm, act)
        if project.load_manifest().get("rig", {}).get("control_rig"):
            try:
                core.apply_ik_switches(arm, core._action_mode(act))
            except Exception:
                pass
    f0, f1 = int(scene.frame_start), int(scene.frame_end)
    if f1 < f0:
        f1 = f0
    cyclic = core._is_cyclic_action(act, f0, f1)
    rest = core.canonical_cloth_rest(cloth)
    core.clear_cloth_animation(cloth, rest)
    _show(scene, g, True)
    scene.frame_set(f0)
    context.view_layer.update()
    dg = context.evaluated_depsgraph_get()
    n = f1 - f0 + 1
    warm = max(0, int(core.CLOTH_LOOP_WARMUP)) if cyclic else 0
    settle = max(0, int(p["settle_steps"]))
    total = max(1, settle + warm * n + n + (n if measure else 0) + (1 if bake else 0))
    done = 0
    yield ("初始化 NeDO", 0, total)
    session.reset(scene, restore_meshes=True)
    session.initialize(scene, dg)
    yield ("初始化 NeDO", done, total)
    for _ in range(settle):
        scene.frame_set(f0)
        context.view_layer.update()
        session.step_frame(context)
        done += 1
        yield ("稳定", done, total)
    if cyclic:
        for _ in range(int(core.CLOTH_LOOP_WARMUP)):
            for f in range(f0, f1 + 1):
                scene.frame_set(f)
                context.view_layer.update()
                session.step_frame(context)
                done += 1
                yield ("循环预热", done, total)
    frames = []
    for f in range(f0, f1 + 1):
        scene.frame_set(f)
        context.view_layer.update()
        session.step_frame(context)
        frames.append((f, [tuple(v.co) for v in cloth.data.vertices]))
        done += 1
        yield ("模拟", done, total)
    metrics = {}
    if measure:
        mg = _measure_steps(context, g, rest, frames, scene)
        try:
            while True:
                next(mg)
                done += 1
                yield ("测量", done, total)
        except StopIteration as stop:
            metrics = stop.value
    out = {"frames": frames, "rest": rest, "params": p, "metrics": metrics, "cyclic": cyclic, "f0": f0, "f1": f1}
    if bake:
        yield ("烘焙形态键", done, total)
        bake_frames = frames
        blend = core._loop_blend_count(f0, f1) if cyclic else 0
        if cyclic and blend > 0:
            bake_frames = core.smooth_loop_frames(frames, blend)
        core._bake_cloth_keys(cloth, rest, bake_frames)
        scene.frame_set(f0)
        context.view_layer.update()
        info = {"cloth": g["cloth_object"], "garment": g["name"], "source_action": act.name if act else "",
                "frame_start": f0, "frame_end": f1, "frames": len(frames), "settle_steps": int(p["settle_steps"]),
                "params": {k: p[k] for k in p}, "metrics": metrics, "sim_version": core.CLOTH_SIM_VERSION}
        scene["karin_cloth_sim"] = json.dumps(info, ensure_ascii=False)
        _show(scene, g, True)
        done += 1
        yield ("完成", total, total)
    return out


def simulate(context, g, values, bake=False, measure=True, progress=None):
    gen = simulate_steps(context, g, values, bake=bake, measure=measure)
    try:
        while True:
            item = next(gen)
            if progress is not None:
                progress(item)
    except StopIteration as stop:
        return stop.value


def _thresholds(param_file, name):
    g = (param_file.get("cloth") or {}).get(name) or {}
    th = g.get("metrics") or {}
    return {"pen": float(th.get("max_penetration_mm", 2.0)),
            "stretch": float(th.get("max_stretch_ratio", 0.35)),
            "drift": float(th.get("max_pin_drift_mm", 1.0))}


def score_of(metrics, th):
    if not metrics:
        return 0.0
    pen = metrics.get("max_penetration_mm", 0.0) / max(1e-6, th["pen"])
    st = metrics.get("max_stretch_ratio", 0.0) / max(1e-6, th["stretch"])
    dr = metrics.get("max_pin_drift_mm", 0.0) / max(1e-6, th["drift"])
    return max(pen, st, dr)


def _labeled(gen, label):
    """Wrap a progress generator, prefixing stage labels with a round tag."""
    result = None
    while True:
        try:
            item = next(gen)
        except StopIteration as stop:
            result = stop.value
            break
        stage, done, total = item
        yield (label + " " + stage, done, total)
    return result


def tune_steps(context, mode="ai", rounds=3, garment=None):
    """Generator version of tune(): yields progress for every NeDO step, returns the report."""
    scene = context.scene
    m, g, _ = current(garment=garment)
    path = project.params_path(m)
    pf = params_mod.load_param_file(path)
    th = _thresholds(pf, g["name"])
    defs = (pf.get("cloth") or {}).get(g["name"], {}).get("parameters", {})
    tunables = [k for k, d in defs.items() if isinstance(d, dict) and d.get("tunable")]
    best_vals = {k: d.get("value") for k, d in defs.items() if isinstance(d, dict)}
    rng = random.Random(7)
    result = yield from _labeled(simulate_steps(context, g, best_vals, bake=False, measure=True), "第 0 轮 评估")
    best = (score_of(result["metrics"], th), dict(best_vals), dict(result["metrics"]))
    history = [{"round": 0, "metrics": best[2], "score": round(best[0], 4), "params": best[1]}]
    max_rounds = 20 if mode == "ai" else int(rounds)
    no_improve = 0
    reason = "max_rounds"
    for r in range(1, max_rounds + 1):
        cand = dict(best[1])
        for k in tunables:
            d = defs[k]
            lo, hi, st = float(d.get("min", 0.0)), float(d.get("max", 1.0)), float(d.get("step", 0.05))
            cur = float(cand.get(k, d.get("value", lo)))
            if rng.random() < 0.75:
                step = st * rng.choice((-2, -1, 1, 2))
                cand[k] = round(min(hi, max(lo, cur + step)), 6)
        res = yield from _labeled(simulate_steps(context, g, cand, bake=False, measure=True), "第 %d 轮 评估" % r)
        sc = score_of(res["metrics"], th)
        history.append({"round": r, "metrics": res["metrics"], "score": round(sc, 4), "params": cand})
        if sc + 1e-4 < best[0]:
            best = (sc, cand, res["metrics"])
            no_improve = 0
        else:
            no_improve += 1
        if sc <= 1.0 + 1e-9:
            reason = "metrics_passed"
            break
        if mode == "ai" and no_improve >= 2:
            reason = "converged"
            break
    # write best back
    for k, v in best[1].items():
        if k in defs and isinstance(defs[k], dict):
            defs[k]["value"] = v
    params_mod.save_param_file(path, pf)
    # bake with best parameters
    baked = yield from _labeled(simulate_steps(context, g, best[1], bake=True, measure=True), "烘焙最佳结果")
    _show(scene, g, True)
    report = {"garment": g["name"], "mode": mode, "rounds_run": len(history) - 1, "reason": reason,
              "pass": score_of(best[2], th) <= 1.0 + 1e-9, "thresholds": th,
              "score": round(score_of(best[2], th), 4), "metrics": best[2], "params": best[1],
              "history": history, "baked_frames": len(baked["frames"])}
    _LAST_RESULTS[g["name"]] = report
    try:
        scene["karin_cloth_last_report"] = json.dumps(report, ensure_ascii=False)
    except Exception:
        pass
    return report


def tune(context, mode="ai", rounds=3, garment=None):
    """Iteratively tune one garment's cloth parameters; writes best back to params file."""
    gen = tune_steps(context, mode=mode, rounds=rounds, garment=garment)
    try:
        while True:
            next(gen)
    except StopIteration as stop:
        return stop.value


def bake_current(context, garment=None):
    scene = context.scene
    m, g, vals = current(garment=garment)
    res = simulate(context, g, vals, bake=True, measure=True)
    _show(scene, g, True)
    return res


def show_skinned(scene, garment=None):
    g = garment or project.current_garment(scene)
    if g:
        _show(scene, g, False)
