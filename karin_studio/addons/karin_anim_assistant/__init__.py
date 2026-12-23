# -*- coding: utf-8 -*-
"""Karin Anim Assistant (studio shell).

The add-on ships empty.  Opening a project .blend that carries a
STUDIO_PROJECT.json text block boots the whole panel from that manifest and
its parameter file; everything editable lives in the parameter file.
"""
import json
import os
import subprocess
import sys
import time

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty, StringProperty

from . import cloth_run, core, motion_engine, params as params_mod, project

bl_info = {
    "name": "Karin Anim Assistant",
    "author": "AI School",
    "version": (0, 2, 0),
    "blender": (5, 3, 0),
    "location": "View3D > Sidebar > Karin",
    "description": "Empty-by-default procedural motion + NeDO cloth studio shell driven by project manifest and parameter files",
    "category": "Animation",
}

_MOTION_FIELDS = [
    ("frames", IntProperty, {"default": 16, "min": 4, "max": 60, "name": "帧数 Frames"}),
    ("fps", IntProperty, {"default": 24, "min": 8, "max": 60, "name": "帧率 FPS"}),
    ("duty", FloatProperty, {"default": 0.42, "min": 0.2, "max": 0.6, "name": "支撑占比 Duty"}),
    ("step_ratio", FloatProperty, {"default": 0.85, "min": 0.3, "max": 1.2, "name": "步幅比 Step Ratio"}),
    ("lift_ratio", FloatProperty, {"default": 0.24, "min": 0.05, "max": 0.6, "name": "抬脚比 Lift Ratio"}),
    ("arm_swing_ratio", FloatProperty, {"default": 0.45, "min": 0.05, "max": 1.0, "name": "摆臂幅度 Arm Swing"}),
    ("hip_bob_m", FloatProperty, {"default": 0.014, "min": 0.0, "max": 0.1, "name": "重心起伏 Hip Bob (m)"}),
    ("stance_sink_m", FloatProperty, {"default": 0.010, "min": 0.0, "max": 0.1, "name": "支撑下沉 Stance Sink (m)"}),
    ("torso_twist_deg", FloatProperty, {"default": 10.0, "min": 0.0, "max": 45.0, "name": "躯干扭转 Torso Twist (°)"}),
    ("lean_deg", FloatProperty, {"default": 7.0, "min": 0.0, "max": 30.0, "name": "前倾 Lean (°)"}),
    ("hip_yaw_deg", FloatProperty, {"default": 6.0, "min": 0.0, "max": 30.0, "name": "骨盆偏航 Hip Yaw (°)"}),
    ("hip_roll_deg", FloatProperty, {"default": 3.0, "min": 0.0, "max": 20.0, "name": "骨盆侧倾 Hip Roll (°)"}),
    ("arm_out", FloatProperty, {"default": 0.30, "min": 0.0, "max": 0.6, "name": "手臂外展 Arm Out"}),
    ("arm_drop", FloatProperty, {"default": 0.70, "min": 0.2, "max": 0.99, "name": "手臂下垂 Arm Drop"}),
    ("reach_ratio", FloatProperty, {"default": 0.995, "min": 0.9, "max": 1.0, "name": "腿部伸展 Reach Ratio"}),
    ("secondary_scale", FloatProperty, {"default": 1.0, "min": 0.0, "max": 2.0, "name": "次级运动幅度 Secondary Scale"}),
]

_CLOTH_FIELDS = [
    ("density", FloatProperty, {"default": 0.2, "min": 0.0, "max": 2.0, "name": "布料密度 Density"}),
    ("tri_ke", FloatProperty, {"default": 12.0, "min": 0.0, "max": 500.0, "name": "拉伸刚度 Stretch (tri_ke)"}),
    ("tri_ka", FloatProperty, {"default": 24.0, "min": 0.0, "max": 500.0, "name": "弯曲刚度 Bend (tri_ka)"}),
    ("edge_ke", FloatProperty, {"default": 0.001, "min": 0.0, "max": 0.1, "name": "边缘刚度 Edge (edge_ke)"}),
    ("friction", FloatProperty, {"default": 0.6, "min": 0.0, "max": 3.0, "name": "身体摩擦 Friction"}),
    ("cloth_friction", FloatProperty, {"default": 0.65, "min": 0.0, "max": 3.0, "name": "布料自摩擦 Cloth Friction"}),
    ("substeps", IntProperty, {"default": 6, "min": 1, "max": 20, "name": "子步数 Substeps"}),
    ("iterations", IntProperty, {"default": 8, "min": 1, "max": 30, "name": "迭代次数 Iterations"}),
    ("body_contact_radius", FloatProperty, {"default": 0.004, "min": 0.0, "max": 0.05, "name": "身体接触半径 Body Contact Radius (m)"}),
    ("settle_steps", IntProperty, {"default": 10, "min": 0, "max": 40, "name": "稳定步数 Settle Steps"}),
    ("preserve_rest_angles", BoolProperty, {"default": False, "name": "保持初始角度 Preserve Rest Angles"}),
]

_GARMENT_LABELS = {
    "hoodie": "连帽外套 Hoodie", "armwarmers": "袖套 Armwarmers", "gown": "礼服裙 Gown",
    "dress": "连衣裙 Dress", "skirt": "裙摆 Skirt", "pullover": "套头卫衣 Pullover",
    "coat": "外套 Coat", "blouse": "衬衫 Blouse", "sleeves": "大袖 Sleeves", "cape": "披风 Cape",
}


def _garment_items(self, context):
    m = project.load_manifest()
    gs = m.get("garments") or []
    items = []
    for g in gs:
        if not isinstance(g, dict):
            continue
        nm = g.get("name", "?")
        items.append((nm, _GARMENT_LABELS.get(nm, nm), g.get("kind", "")))
    return items or [("NONE", "（无服装 None）", "")]


_LOADING_CLOTH = False


def _on_garment_change(self, context):
    context.scene["karin_active_garment"] = self.garment
    if _LOADING_CLOTH:
        return
    _load_cloth_into_ui(context.scene)


class MO_STUDIO_settings(bpy.types.PropertyGroup):
    clip_name: StringProperty(name="动作 Clip", default="Run")
    tune_mode: EnumProperty(name="调参模式 Mode", items=[("ai", "AI 自动", "达到指标或收敛后自动停止"),
                                                  ("manual", "人工轮数", "严格按指定轮数执行")], default="ai")
    motion_rounds: IntProperty(name="动作调参轮数 Motion Rounds", default=4, min=1, max=20)
    cloth_rounds: IntProperty(name="穿模调参轮数 Cloth Rounds", default=3, min=1, max=12)
    garment: EnumProperty(name="服装 Garment", items=_garment_items, update=_on_garment_change)


def _make_group(name, fields):
    ann = {}
    for fname, kind, kw in fields:
        kw = dict(kw)
        kw.setdefault("name", fname)
        ann[fname] = kind(**kw)
    return type(name, (bpy.types.PropertyGroup,), {"__annotations__": ann})


MotionValues = _make_group("MO_STUDIO_motion_values", _MOTION_FIELDS)
ClothValues = _make_group("MO_STUDIO_cloth_values", _CLOTH_FIELDS)


def _load_motion_into_ui(scene):
    m = project.load_manifest()
    if not m:
        return False
    path = project.params_path(m)
    if not os.path.exists(path):
        return False
    pf = params_mod.load_param_file(path)
    clip = pf.get("_clip_default") or "Run"
    if clip not in (pf.get("motions") or {}):
        clip = next(iter((pf.get("motions") or {})), "")
    try:
        scene.karin_studio.clip_name = clip
    except Exception:
        pass
    vals = params_mod.motion_values(pf, clip)
    for name, v in vals.items():
        if hasattr(scene.karin_motion, name):
            try:
                setattr(scene.karin_motion, name, v)
            except Exception:
                pass
    return True


def _load_cloth_into_ui(scene):
    m = project.load_manifest()
    if not m:
        return False
    path = project.params_path(m)
    if not os.path.exists(path):
        return False
    pf = params_mod.load_param_file(path)
    g = project.current_garment(scene)
    if g is None:
        return False
    global _LOADING_CLOTH
    _LOADING_CLOTH = True
    try:
        scene.karin_studio.garment = g["name"]
    except Exception:
        pass
    finally:
        _LOADING_CLOTH = False
    vals = params_mod.cloth_values(pf, g["name"])
    for name, v in vals.items():
        if hasattr(scene.karin_cloth, name):
            try:
                setattr(scene.karin_cloth, name, v)
            except Exception:
                pass
    return True


def load_project_into_ui(scene=None):
    scene = scene or bpy.context.scene
    m = project.load_manifest()
    if not m:
        return "未加载项目"
    ok = _load_motion_into_ui(scene)
    _load_cloth_into_ui(scene)
    if not ok:
        return "项目已加载，但参数文件缺失：%s" % project.params_path(m)
    try:
        clip = scene.karin_studio.clip_name or "Run"
        arm = project.armature(scene)
        act = bpy.data.actions.get(clip)
        if arm is not None and act is not None:
            if arm.animation_data is None:
                arm.animation_data_create()
            arm.animation_data.action = act
            core.ensure_action_slot(arm, act)
            scene.frame_start = 0
            scene.frame_end = int(params_mod.motion_values(params_mod.load_param_file(project.params_path(m)), clip).get("frames", scene.frame_end))
    except Exception:
        pass
    return "项目 %s 已就绪" % m.get("name", m.get("id", "?"))


def _write_ui_to_params(scene):
    m = project.load_manifest()
    if not m:
        raise RuntimeError("当前 .blend 未加载项目（缺少 STUDIO_PROJECT.json）")
    path = project.params_path(m)
    pf = params_mod.load_param_file(path)
    clip = scene.karin_studio.clip_name or "Run"
    for name in params_mod.motion_values(pf, clip):
        if hasattr(scene.karin_motion, name):
            params_mod.set_motion_value(pf, clip, name, getattr(scene.karin_motion, name))
    g = project.current_garment(scene)
    if g is not None:
        block = ((pf.get("cloth") or {}).get(g["name"]) or {}).get("parameters") or {}
        for name, d in block.items():
            if hasattr(scene.karin_cloth, name):
                v = getattr(scene.karin_cloth, name)
                if isinstance(d, dict):
                    d["value"] = bool(v) if isinstance(d.get("value"), bool) else (float(v) if isinstance(d.get("value"), float) else int(v) if isinstance(d.get("value"), int) else v)
                else:
                    block[name] = v
    params_mod.save_param_file(path, pf)
    return pf


def _report_lines(report):
    lines = []
    if not report:
        return lines
    lines.append("pass=%s reason=%s rounds=%s" % (report.get("pass"), report.get("reason", ""), report.get("rounds_run", "")))
    met = report.get("metrics") or {}
    if met:
        lines.append("score=%s" % report.get("score", ""))
    return lines


class MO_STUDIO_OT_open_project(bpy.types.Operator):
    bl_idname = "mo_studio.open_project"
    bl_label = "打开项目 .blend"
    bl_description = "选择带 STUDIO_PROJECT.json 的角色项目 .blend"

    filepath: StringProperty(subtype="FILE_PATH")
    filter_glob: StringProperty(default="*.blend", options={"HIDDEN"})

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        bpy.ops.wm.open_mainfile(filepath=self.filepath)
        msg = load_project_into_ui(bpy.context.scene)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MO_STUDIO_OT_load_current(bpy.types.Operator):
    bl_idname = "mo_studio.load_current"
    bl_label = "从项目读取"
    bl_description = "重新从 STUDIO_PROJECT.json 与参数文件读取全部内容"

    def execute(self, context):
        msg = load_project_into_ui(context.scene)
        self.report({"INFO"}, msg)
        return {"FINISHED"}


class MO_STUDIO_OT_open_card(bpy.types.Operator):
    bl_idname = "mo_studio.open_card"
    bl_label = "打开角色卡"
    bl_description = "用系统默认编辑器打开当前项目的角色卡 Markdown 文件"

    def execute(self, context):
        m = project.load_manifest()
        if not m:
            self.report({"ERROR"}, "当前 .blend 未加载项目")
            return {"CANCELLED"}
        card = project.card_path(m)
        if not card or not os.path.exists(card):
            self.report({"ERROR"}, "角色卡不存在：%s" % (card or "<未知路径>"))
            return {"CANCELLED"}
        try:
            if os.name == "nt":
                os.startfile(card)
            elif sys.platform == "darwin":
                subprocess.Popen(["open", card])
            else:
                subprocess.Popen(["xdg-open", card])
        except Exception as e:
            self.report({"ERROR"}, "打开角色卡失败：%s" % e)
            return {"CANCELLED"}
        self.report({"INFO"}, "已打开角色卡：%s" % card)
        return {"FINISHED"}


def _require_card(manifest=None):
    m = manifest or project.load_manifest()
    if not m:
        raise RuntimeError("当前 .blend 未加载项目")
    card = project.card_path(m)
    if not card or not os.path.exists(card) or not open(card, encoding="utf-8").read().strip():
        raise RuntimeError("角色卡缺失或为空，先填写 %s 再生成动作" % (card or "<角色卡>"))
    return card


class MO_STUDIO_OT_generate_action(bpy.types.Operator):
    bl_idname = "mo_studio.generate_action"
    bl_label = "生成 / 刷新动作"
    bl_description = "按参数文件生成当前动作（帧范围按参数设置）"

    def execute(self, context):
        from . import blender_motion
        try:
            clip = context.scene.karin_studio.clip_name or "Run"
            m = project.load_manifest()
            _require_card(m)
            _write_ui_to_params(context.scene)
            pf = params_mod.load_param_file(project.params_path(m))
            vals = params_mod.motion_values(pf, clip)
            if clip == "Run":
                blender_motion.build_run_action(context, clip)
            else:
                raise RuntimeError("当前只实现了 Run 生成器")
            context.scene.frame_end = int(vals.get("frames", 16))
            context.scene["karin_last_action"] = clip
            self.report({"INFO"}, "已生成动作 %s" % clip)
        except Exception as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class MO_STUDIO_OT_tune_motion(bpy.types.Operator):
    bl_idname = "mo_studio.tune_motion"
    bl_label = "动作协调性调参"
    bl_description = "按指标自动/手动迭代动作参数，把最佳参数回写参数文件并刷新动作"

    def execute(self, context):
        from . import blender_motion
        try:
            scene = context.scene
            _require_card()
            pf = _write_ui_to_params(scene)
            s = scene.karin_studio
            clip = s.clip_name or "Run"
            mode = s.tune_mode
            rounds = s.motion_rounds
            res = motion_engine.tune_motion(pf, clip=clip, mode=mode, rounds=rounds)
            rep = {k: v for k, v in res.items() if k != "param_file"}
            path = project.params_path()
            params_mod.save_param_file(path, res["param_file"])
            # write the tuned values back into UI fields
            _load_motion_into_ui(scene)
            blender_motion.build_run_action(context, clip)
            blend = json.load(open(path, encoding="utf-8"))
            scene.frame_end = int(params_mod.motion_values(blend, clip).get("frames", scene.frame_end))
            scene["karin_last_motion_report"] = json.dumps(rep or {}, ensure_ascii=False)
            self.report({"INFO"}, "动作调参完成: %s" % ("通过" if (rep or {}).get("pass") else "未完全达标（已取最佳）"))
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


_CLOTH_MODAL = {"state": None}


def _cloth_modal_cleanup(context, state):
    wm = bpy.context.window_manager
    timer = state.get("timer")
    if timer is not None:
        try:
            wm.event_timer_remove(timer)
        except Exception:
            pass
    try:
        wm.progress_end()
    except Exception:
        pass
    try:
        context.scene["karin_cloth_running"] = False
        context.scene["karin_cloth_progress"] = ""
        context.workspace.status_text_set(None)
    except Exception:
        pass


def _cloth_modal_start(op, context, gen, label, on_done, report):
    wm = bpy.context.window_manager
    wm.progress_begin(0, 100)
    state = {"gen": gen, "label": label, "on_done": on_done, "report": report,
             "timer": wm.event_timer_add(0.05, window=context.window)}
    _CLOTH_MODAL["state"] = state
    context.scene["karin_cloth_running"] = True
    context.scene["karin_cloth_progress"] = label + " 启动中…"
    return {"RUNNING_MODAL"}


def _cloth_modal_common(op, context, event):
    state = _CLOTH_MODAL.get("state")
    if state is None:
        return {"CANCELLED"}
    if event.type == "ESC":
        try:
            state["gen"].close()
        except Exception:
            pass
        _cloth_modal_cleanup(context, state)
        _CLOTH_MODAL["state"] = None
        op.report({"WARNING"}, "已取消布料模拟")
        return {"CANCELLED"}
    wm = bpy.context.window_manager
    t0 = time.time()
    while time.time() - t0 < 0.05:
        try:
            stage, done, total = next(state["gen"])
        except StopIteration as stop:
            res = stop.value
            _cloth_modal_cleanup(context, state)
            _CLOTH_MODAL["state"] = None
            try:
                if state.get("on_done"):
                    state["on_done"](context, res)
                if state.get("report"):
                    state["report"](op, context, res)
            except Exception as e:
                import traceback
                traceback.print_exc()
                op.report({"ERROR"}, str(e))
                return {"CANCELLED"}
            return {"FINISHED"}
        except Exception as e:
            import traceback
            traceback.print_exc()
            _cloth_modal_cleanup(context, state)
            _CLOTH_MODAL["state"] = None
            op.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        pct = 0.0 if total <= 0 else 100.0 * done / total
        try:
            wm.progress_update(pct)
        except Exception:
            pass
        text = "%s | %s %d/%d" % (state["label"], stage, done, total)
        try:
            context.scene["karin_cloth_progress"] = text
            context.workspace.status_text_set(text)
        except Exception:
            pass
        try:
            for area in context.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
        except Exception:
            pass
    return {"RUNNING_MODAL"}


def _cloth_report_bake(op, context, res):
    met = res.get("metrics") or {}
    op.report({"INFO"}, "布料完成: pen=%.2fmm stretch=%.3f drift=%.2fmm" % (
        met.get("max_penetration_mm", 0.0), met.get("max_stretch_ratio", 0.0), met.get("max_pin_drift_mm", 0.0)))


class MO_STUDIO_OT_bake_cloth(bpy.types.Operator):
    bl_idname = "mo_studio.bake_cloth"
    bl_label = "模拟并烘焙当前服装"
    bl_description = "用当前服装滑块参数执行 NeDO 模拟并烘焙形态键"

    def _generator(self, context):
        _write_ui_to_params(context.scene)
        gname = project.current_garment(context.scene)["name"]
        _m, g, vals = cloth_run.current(garment=gname)
        return cloth_run._labeled(cloth_run.simulate_steps(context, g, vals, bake=True, measure=True), "烘焙当前服装"), g

    def invoke(self, context, event):
        try:
            gen, _g = self._generator(context)
            return _cloth_modal_start(self, context, gen, "烘焙当前服装", None, _cloth_report_bake)
        except Exception as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}

    def modal(self, context, event):
        return _cloth_modal_common(self, context, event)

    def execute(self, context):
        try:
            _write_ui_to_params(context.scene)
            res = cloth_run.bake_current(context, garment=project.current_garment(context.scene)["name"])
            _cloth_report_bake(self, context, res)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class MO_STUDIO_OT_tune_cloth(bpy.types.Operator):
    bl_idname = "mo_studio.tune_cloth"
    bl_label = "穿模调参"
    bl_description = "按穿模/拉伸/钉点指标自动或手动迭代当前服装参数，回写参数文件并烘焙最佳结果"

    def _generator(self, context):
        scene = context.scene
        _write_ui_to_params(scene)
        s = scene.karin_studio
        g = project.current_garment(scene)
        return cloth_run.tune_steps(context, mode=s.tune_mode, rounds=s.cloth_rounds, garment=g["name"])

    def _done(self, context, rep):
        _load_cloth_into_ui(context.scene)

    def _report(self, op, context, rep):
        op.report({"INFO"}, "穿模调参: %s (%s)" % ("通过" if rep.get("pass") else "已取最佳", rep.get("reason", "")))

    def invoke(self, context, event):
        try:
            gen = self._generator(context)
            return _cloth_modal_start(self, context, gen, "穿模调参", self._done, self._report)
        except Exception as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}

    def modal(self, context, event):
        return _cloth_modal_common(self, context, event)

    def execute(self, context):
        try:
            scene = context.scene
            _write_ui_to_params(scene)
            s = scene.karin_studio
            g = project.current_garment(scene)
            rep = cloth_run.tune(context, mode=s.tune_mode, rounds=s.cloth_rounds, garment=g["name"])
            _load_cloth_into_ui(scene)
            self._report(self, context, rep)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


def _rename_glb_single_animation(path, name):
    """Blender 5.3 labels ACTIVE_ACTIONS exports 'Animation'; rename the single clip to the action name."""
    import json
    import struct
    with open(path, "rb") as f:
        data = f.read()
    magic, version, total = struct.unpack_from("<III", data, 0)
    clen, ctype = struct.unpack_from("<II", data, 12)
    gj = json.loads(data[20:20 + clen].decode("utf-8"))
    anims = gj.get("animations", [])
    if len(anims) != 1 or anims[0].get("name") == name:
        return
    anims[0]["name"] = name
    raw = json.dumps(gj, separators=(",", ":")).encode("utf-8")
    raw += b" " * ((4 - len(raw) % 4) % 4)
    rest = data[20 + clen:]
    out = struct.pack("<III", magic, version, 20 + len(raw) + len(rest)) + struct.pack("<II", len(raw), ctype) + raw + rest
    with open(path, "wb") as f:
        f.write(out)


class MO_STUDIO_OT_export_glb(bpy.types.Operator):
    bl_idname = "mo_studio.export_glb"
    bl_label = "导出当前项目 GLB"
    bl_description = "把项目骨架、蒙皮网格与动作导出为 GLB"

    def execute(self, context):
        try:
            m = project.load_manifest()
            cid = m.get("id", "character")
            out_dir = project.export_dir(m)
            os.makedirs(out_dir, exist_ok=True)
            arm = project.armature(context.scene)
            for o in context.view_layer.objects:
                o.select_set(False)
            arm.select_set(True)
            for o in context.scene.objects:
                if o.type == "MESH" and not o.name.endswith("_cloth") and not o.name.startswith("WGT_") and o.name != "Icosphere" and o.parent == arm:
                    o.select_set(True)
            context.view_layer.objects.active = arm
            clip = context.scene.karin_studio.clip_name or "Run"
            act = bpy.data.actions.get(clip)
            if act is not None:
                if arm.animation_data is None:
                    arm.animation_data_create()
                arm.animation_data.action = act
                core.ensure_action_slot(arm, act)
            path = os.path.join(out_dir, cid + "_run.glb")
            bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", use_selection=True,
                                      export_animations=True, export_animation_mode="ACTIVE_ACTIONS",
                                      export_nla_strips=False, export_force_sampling=True)
            _rename_glb_single_animation(path, clip)
            self.report({"INFO"}, "已导出 %s" % path)
        except Exception as e:
            self.report({"ERROR"}, str(e))
            return {"CANCELLED"}
        return {"FINISHED"}


class MO_STUDIO_PT_panel(bpy.types.Panel):
    bl_label = "Karin Anim Studio"
    bl_idname = "MO_STUDIO_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Karin"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.karin_studio
        m = project.load_manifest()
        if not m:
            layout.label(text="未加载项目（插件为空壳）", icon="INFO")
            layout.operator("mo_studio.open_project", icon="FILE_FOLDER")
            layout.operator("mo_studio.load_current", icon="FILE_REFRESH")
            return
        box = layout.box()
        box.label(text="项目: %s (%s)" % (m.get("name", "?"), m.get("id", "?")), icon="FILE_BLEND")
        arm = project.armature(scene)
        box.label(text="骨架: %s | 骨 %d | 服装 %d" % (arm.name if arm else "无", len(arm.data.bones) if arm else 0, len(m.get("garments") or [])))
        box.label(text="参数文件: %s" % os.path.basename(project.params_path(m)))
        row = box.row(align=True)
        row.operator("mo_studio.open_project", icon="FILE_FOLDER")
        row.operator("mo_studio.load_current", icon="FILE_REFRESH")
        box.operator("mo_studio.open_card", icon="TEXT")

        # motion parameters
        box = layout.box()
        box.label(text="动作参数 (%s)" % (s.clip_name or "Run"), icon="ARMATURE_DATA")
        mv = scene.karin_motion
        grid = box.grid_flow(row_major=True, columns=1, even_columns=True)
        for name, _kind, _kw in _MOTION_FIELDS:
            if hasattr(mv, name):
                grid.prop(mv, name, slider=True)
        box.operator("mo_studio.generate_action", icon="PLAY")

        box = layout.box()
        box.label(text="动作调参", icon="SORT_DESC")
        row = box.row(align=True)
        row.prop(s, "tune_mode", text="")
        row.prop(s, "motion_rounds", text="轮数")
        box.operator("mo_studio.tune_motion", icon="FILE_REFRESH")
        rep = scene.get("karin_last_motion_report", "")
        if rep:
            try:
                r = json.loads(rep)
                box.label(text="结果: %s | 轮数 %s | %s" % ("通过" if r.get("pass") else "未达标取最佳",
                                                            r.get("rounds_run", "-"), r.get("reason", "")))
            except Exception:
                pass

        box = layout.box()
        box.label(text="服装布料", icon="MOD_CLOTH")
        box.prop(s, "garment")
        cv = scene.karin_cloth
        grid = box.grid_flow(row_major=True, columns=1, even_columns=True)
        for name, _kind, _kw in _CLOTH_FIELDS:
            if hasattr(cv, name):
                grid.prop(cv, name, slider=True)
        running = bool(scene.get("karin_cloth_running", False))
        if running:
            box.label(text="布料模拟运行中… 按 ESC 取消", icon="TIME")
            box.label(text=str(scene.get("karin_cloth_progress", "")))
        col = box.column(align=True)
        col.enabled = not running
        col.operator("mo_studio.bake_cloth", icon="MOD_CLOTH")
        row = box.row(align=True)
        row.enabled = not running
        row.label(text="穿模调参")
        row.prop(s, "cloth_rounds", text="轮数")
        op_row = box.row()
        op_row.enabled = not running
        op_row.operator("mo_studio.tune_cloth", icon="FILE_REFRESH")

        box = layout.box()
        box.operator("mo_studio.export_glb", icon="EXPORT")


_CLASSES = (
    MO_STUDIO_settings, MotionValues, ClothValues,
    MO_STUDIO_OT_open_project, MO_STUDIO_OT_load_current, MO_STUDIO_OT_open_card, MO_STUDIO_OT_generate_action,
    MO_STUDIO_OT_tune_motion, MO_STUDIO_OT_bake_cloth, MO_STUDIO_OT_tune_cloth,
    MO_STUDIO_OT_export_glb, MO_STUDIO_PT_panel,
)


def _on_load_post(*_args):
    try:
        load_project_into_ui(bpy.context.scene)
    except Exception:
        pass


def register():
    for cls in _CLASSES:
        try:
            bpy.utils.register_class(cls)
        except Exception as e:
            print("[karin_anim_assistant] register %s: %s" % (cls.__name__, e))
    for prop, group in (("karin_studio", MO_STUDIO_settings), ("karin_motion", MotionValues), ("karin_cloth", ClothValues)):
        try:
            setattr(bpy.types.Scene, prop, PointerProperty(type=group))
        except Exception as e:
            print("[karin_anim_assistant] register prop %s: %s" % (prop, e))
    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    try:
        if bpy.context and bpy.context.scene:
            load_project_into_ui(bpy.context.scene)
    except Exception:
        pass


def unregister():
    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    for cls in reversed(_CLASSES):
        try:
            bpy.utils.unregister_class(cls)
        except Exception:
            pass
    for prop in ("karin_studio", "karin_motion", "karin_cloth"):
        try:
            delattr(bpy.types.Scene, prop)
        except Exception:
            pass


if __name__ == "__main__":
    register()
