# -*- coding: utf-8 -*-
"""Core functions for Karin Anim Assistant (Blender 4.4+/5.x)."""
import bpy
import math
import json
import datetime
import hashlib
import importlib
import re
from mathutils import Matrix, Vector

from .adapters import humanoid

PREVIEW_NAME = "KarinStudio_WalkPreview"
VERSIONS_KEY = "karin_studio_versions"
LAST_PARAMS_KEY = "karin_studio_last_params"
SWITCHES = ("Leg_IK_L", "Leg_IK_R", "Arm_IK_L", "Arm_IK_R")
POLE_FOLLOW_PROP = "Pole_Follow_COM"
POLE_DISTANCE = 35.0
LIMBS = {
    "leg_l": {"name": "左腿", "switch": "Leg_IK_L",
              "chain": ("LeftUpperLeg", "LeftLowerLeg", "LeftFoot"),
              "target": "IK_Foot.L", "pole": "Pole_Knee.L"},
    "leg_r": {"name": "右腿", "switch": "Leg_IK_R",
              "chain": ("RightUpperLeg", "RightLowerLeg", "RightFoot"),
              "target": "IK_Foot.R", "pole": "Pole_Knee.R"},
    "arm_l": {"name": "左臂", "switch": "Arm_IK_L",
              "chain": ("LeftUpperArm", "LeftLowerArm", "LeftHand"),
              "target": "IK_Hand.L", "pole": "Pole_Elbow.L"},
    "arm_r": {"name": "右臂", "switch": "Arm_IK_R",
              "chain": ("RightUpperArm", "RightLowerArm", "RightHand"),
              "target": "IK_Hand.R", "pole": "Pole_Elbow.R"},
}
LIMB_ORDER = ("leg_l", "leg_r", "arm_l", "arm_r")
LOC_BONES = ["COM", "IK_Foot.L", "IK_Foot.R", "IK_Hand.L", "IK_Hand.R"]
ROT_BONES = ["IK_Foot.L", "IK_Foot.R", "IK_Hand.L", "IK_Hand.R", "Spine", "Chest", "Neck", "Head"]
NEDO_MODULE = "bl_ext.user_default.nedo_sim"
CLOTH_SIM_ACTION = "KarinClothSim"
CLOTH_SIM_KEY_PREFIX = "KarinClothSim_f"
CLOTH_SETTLE_STEPS = 10
CLOTH_SIM_VERSION = 3
# For cyclic clips: run one warm-up loop so the cloth reaches a periodic state,
# then blend the last frames into frame 0 so the loop seam is exactly continuous.
CLOTH_LOOP_WARMUP = 1
CLOTH_LOOP_BLEND_MAX = 6
# Cloth parameters exposed in the N-panel. Key = NeDO property name.
# Templates come from upstream nedo-blender/nedo_sim/properties.py:
#   CLOTH_PRESETS (material) + QUALITY_PRESETS (substeps/iterations).
# nedo_sim defaults are used for the remaining knobs (contact 0.004, preserve_rest_angles False).
# settle_steps=10 is our Karin harness addition (prevents first-frame cloth damage).
CLOTH_TEMPLATES = {
    "NEDO_COTTON_LIVE": {
        "label": "NeDO 棉布 · LIVE（快）",
        "desc": "上游 COTTON 材质 + LIVE 4×5；最接近 nedo_sim 插件默认速度档",
        "params": {
            "density": 0.20, "tri_ke": 12.0, "tri_ka": 24.0, "edge_ke": 0.0010,
            "friction": 0.60, "cloth_friction": 0.65,
            "substeps": 4, "iterations": 5, "body_contact_radius": 0.004,
            "settle_steps": 10, "preserve_rest_angles": False,
        },
    },
    "NEDO_COTTON_BALANCED": {
        "label": "NeDO 棉布 · BALANCED（推荐）",
        "desc": "上游 COTTON 材质 + BALANCED 6×8；更稳、少抖，适合百褶裙",
        "params": {
            "density": 0.20, "tri_ke": 12.0, "tri_ka": 24.0, "edge_ke": 0.0010,
            "friction": 0.60, "cloth_friction": 0.65,
            "substeps": 6, "iterations": 8, "body_contact_radius": 0.004,
            "settle_steps": 10, "preserve_rest_angles": False,
        },
    },
    "NEDO_COTTON_HIGH": {
        "label": "NeDO 棉布 · HIGH（细腻）",
        "desc": "上游 COTTON 材质 + HIGH 10×15；最接近论文精度，耗时最长",
        "params": {
            "density": 0.20, "tri_ke": 12.0, "tri_ka": 24.0, "edge_ke": 0.0010,
            "friction": 0.60, "cloth_friction": 0.65,
            "substeps": 10, "iterations": 15, "body_contact_radius": 0.004,
            "settle_steps": 10, "preserve_rest_angles": False,
        },
    },
    "NEDO_DENIM_BALANCED": {
        "label": "NeDO 牛仔布 · BALANCED（偏稳）",
        "desc": "上游 DENIM 材质 + BALANCED 6×8；更重更硬，摆动更小",
        "params": {
            "density": 0.40, "tri_ke": 25.0, "tri_ka": 45.0, "edge_ke": 0.0040,
            "friction": 0.75, "cloth_friction": 0.80,
            "substeps": 6, "iterations": 8, "body_contact_radius": 0.004,
            "settle_steps": 10, "preserve_rest_angles": False,
        },
    },
    "NEDO_CANVAS_BALANCED": {
        "label": "NeDO 帆布 · BALANCED（更硬挺）",
        "desc": "上游 CANVAS 材质 + BALANCED 6×8；最硬挺的一档",
        "params": {
            "density": 0.50, "tri_ke": 35.0, "tri_ka": 60.0, "edge_ke": 0.0080,
            "friction": 0.70, "cloth_friction": 0.75,
            "substeps": 6, "iterations": 8, "body_contact_radius": 0.004,
            "settle_steps": 10, "preserve_rest_angles": False,
        },
    },
}
CLOTH_DEFAULT_TEMPLATE = "NEDO_COTTON_BALANCED"
CLOTH_PARAM_DEFAULTS = dict(CLOTH_TEMPLATES[CLOTH_DEFAULT_TEMPLATE]["params"])
CLOTH_PARAM_ATTRS = {
    "density": "cloth_density", "tri_ke": "cloth_stretch", "tri_ka": "cloth_bend",
    "edge_ke": "cloth_edge", "friction": "cloth_friction_body",
    "cloth_friction": "cloth_self_friction", "substeps": "cloth_substeps",
    "iterations": "cloth_iterations", "body_contact_radius": "cloth_contact_radius",
    "settle_steps": "cloth_settle", "preserve_rest_angles": "cloth_preserve_rest",
}
CLOTH_INT_KEYS = ("substeps", "iterations", "settle_steps")
CLOTH_BOOL_KEYS = ("preserve_rest_angles",)

BASE_ORDER = ["Walk", "HighKnee", "Squat", "Sway", "Kick"]
DEFAULT_PARAMS = {
    "stride_cm": 14.0, "lift_cm": 8.0, "arm_swing_cm": 15.0,
    "hip_bob_cm": 2.0, "torso_twist_deg": 5.0,
}


# --------------------------------------------------------------------------- model config
def model_config():
    """Model adapter config embedded in the .blend (KARIN_LAYERS.json)."""
    txt = bpy.data.texts.get("KARIN_LAYERS.json")
    if txt:
        try:
            data = json.loads(txt.as_string())
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def garment_config():
    cfg = model_config().get("garments") or {}
    if isinstance(cfg.get("skirt"), dict):
        return cfg["skirt"]
    for g in cfg.values():
        if isinstance(g, dict) and g.get("rule") == "cloth_solver":
            return g
    return {}


# --------------------------------------------------------------------------- helpers
def get_armature(scene=None):
    scene = scene or bpy.context.scene
    name = model_config().get("armature") or "Karin_Armature"
    arm = bpy.data.objects.get(name) if scene else None
    if arm is not None and arm.type == "ARMATURE":
        return arm
    if scene is not None:
        for o in scene.objects:
            if o.type == "ARMATURE":
                return o
    return next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)


def get_cloth(scene=None):
    scene = scene or bpy.context.scene
    name = garment_config().get("cloth_object") or "skirt_cloth"
    if scene is not None:
        o = scene.objects.get(name)
        if o is not None:
            return o
    return bpy.data.objects.get(name)


def get_skinned_garment(scene=None):
    scene = scene or bpy.context.scene
    name = garment_config().get("source_object") or "skirt"
    if scene is not None:
        o = scene.objects.get(name)
        if o is not None:
            return o
    return bpy.data.objects.get(name)


def cloth_display_name(scene=None):
    cloth = get_cloth(scene)
    return cloth.name if cloth is not None else (garment_config().get("cloth_object") or "skirt_cloth")


def use_skinned_preview(scene=None):
    """Show the original weighted garment (moves with the rig); hide the sim cloth clone."""
    scene = scene or bpy.context.scene
    skirt = get_skinned_garment(scene)
    cloth = get_cloth(scene)
    if skirt is not None:
        skirt.hide_viewport = False
        skirt.hide_render = False
        try:
            skirt.hide_set(False)
        except Exception:
            pass
    if cloth is not None:
        cloth.hide_viewport = True
        cloth.hide_render = True
        try:
            cloth.hide_set(True)
        except Exception:
            pass
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass


def use_cloth_preview(scene=None):
    """Show the NeDO cloth clone and hide the skinned garment (used while simulating)."""
    scene = scene or bpy.context.scene
    skirt = get_skinned_garment(scene)
    cloth = get_cloth(scene)
    if skirt is not None:
        skirt.hide_viewport = True
        skirt.hide_render = True
        try:
            skirt.hide_set(True)
        except Exception:
            pass
    if cloth is not None:
        cloth.hide_viewport = False
        cloth.hide_render = False
        try:
            cloth.hide_set(False)
        except Exception:
            pass
    try:
        bpy.context.view_layer.update()
    except Exception:
        pass


def _parse_params(raw):
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}
    return {}


def action_params(act):
    out = dict(DEFAULT_PARAMS)
    raw = act.get("ks_params") if act is not None else None
    for k, v in _parse_params(raw).items():
        if k in out and isinstance(v, (int, float)):
            out[k] = float(v)
    return out


def apply_params_to_settings(scene, params=None):
    s = getattr(scene, "karin_studio", None)
    if s is None:
        return
    p = dict(DEFAULT_PARAMS)
    if params:
        for k, v in params.items():
            if k in p and isinstance(v, (int, float)):
                p[k] = float(v)
    for k, v in p.items():
        try:
            setattr(s, k, v)
        except Exception:
            pass


def reset_preview_params(context):
    """Restore the panel sliders to defaults; if a preview exists, rebuild it too."""
    scene = context.scene
    apply_params_to_settings(scene, DEFAULT_PARAMS)
    scene[LAST_PARAMS_KEY] = json.dumps(DEFAULT_PARAMS)
    msg = "已恢复默认参数"
    if bpy.data.actions.get(PREVIEW_NAME) is not None:
        build_walk_preview(context, **DEFAULT_PARAMS)
        msg = "已恢复默认参数并刷新预览"
    return msg


def all_fcurves(act):
    try:
        out = list(act.fcurves)
        if out:
            return out
    except Exception:
        pass
    out = []
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            for cb in strip.channelbags:
                out.extend(cb.fcurves)
    return out


def action_bounds(act):
    mn, mx = 1e9, -1e9
    for fc in all_fcurves(act):
        for kp in fc.keyframe_points:
            x = kp.co[0]
            mn = min(mn, x)
            mx = max(mx, x)
    if mn > mx:
        return 0.0, 0.0
    return mn, mx


def studio_info():
    txt = bpy.data.texts.get("KARIN_STUDIO_INFO.json")
    if txt:
        try:
            return json.loads(txt.as_string())
        except Exception:
            pass
    try:
        sc = bpy.context.scene
        if sc is not None and sc.get("karin_studio_info"):
            return json.loads(sc["karin_studio_info"])
    except Exception:
        pass
    return {}


def layer_config():
    return model_config()


def _action_mode(act):
    if act is None:
        return "IK"
    m = act.get("ks_mode")
    if m:
        return str(m)
    info = studio_info()
    modes = (info.get("rig", {}) or {}).get("action_modes", {})
    if act.name in modes:
        return modes[act.name]
    name = act.get("ks_source") or act.name
    if name in modes:
        return modes[name]
    return "FK" if name == "Walk" else "IK"


def _is_visible_action(act):
    if act.name.startswith("KarinVer_"):
        return False
    if act.name == PREVIEW_NAME:
        return False
    return len(all_fcurves(act)) > 0


def action_enum_items():
    acts = [a for a in bpy.data.actions if _is_visible_action(a)]
    names = [a.name for a in acts]
    ordered = [n for n in BASE_ORDER if n in names] + sorted(n for n in names if n not in BASE_ORDER)
    if not ordered:
        return [("NONE", "(没有动作)", "")]
    return [(n, n, "") for n in ordered]


def read_versions(scene=None):
    scene = scene or bpy.context.scene
    try:
        data = json.loads(scene.get(VERSIONS_KEY, "[]"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def version_enum_items():
    versions = read_versions()
    out = [("NONE", "(还没有版本快照)" if not versions else "(选择版本)", "")]
    for v in reversed(versions):
        label = "%03d %s %s" % (v["index"], v.get("source", ""), v.get("time", "")[11:])
        out.append((v["name"], label, v.get("note", "")))
    return out


# --------------------------------------------------------------------------- pose helpers
def R(axis, deg):
    return Matrix.Rotation(math.radians(deg), 3, axis)


def _rest_rot(arm, name):
    return arm.data.bones[name].matrix_local.to_3x3()


def q_for(arm, name, r_world):
    r = _rest_rot(arm, name)
    return (r.transposed() @ r_world @ r).to_quaternion()


def loc_delta(arm, name, v):
    arm.pose.bones[name].location = _rest_rot(arm, name).inverted() @ Vector(v)


def rot_world(arm, name, r_world):
    pb = arm.pose.bones[name]
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = q_for(arm, name, r_world)


def apply_ik_switches(arm, mode):
    root = arm.pose.bones.get("ROOT")
    if root is None:
        return
    val = 0.0 if str(mode).upper() == "FK" else 1.0
    for k in SWITCHES:
        root[k] = val


def reset_pose(arm):
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)
    root = arm.pose.bones.get("ROOT")
    if root is not None:
        for k in SWITCHES:
            root[k] = 1.0
    bpy.context.view_layer.update()


def _limb_spec(limb):
    spec = LIMBS.get(limb)
    if spec is None:
        raise RuntimeError("未知肢体: %s" % limb)
    return spec


def _root_and_limb(arm, limb):
    spec = _limb_spec(limb)
    root = arm.pose.bones.get("ROOT") if arm is not None else None
    if root is None:
        raise RuntimeError("没有找到骨架控制器 ROOT")
    missing = [n for n in spec["chain"] + (spec["target"], spec["pole"]) if arm.pose.bones.get(n) is None]
    if missing:
        raise RuntimeError("骨架缺少控制器骨骼: %s" % ", ".join(missing))
    return spec, root


def ik_switch_on(arm, limb):
    spec, root = _root_and_limb(arm, limb)
    try:
        return float(root[spec["switch"]]) > 0.5
    except Exception:
        return True


def toggle_ik_switch(scene, limb):
    arm = get_armature(scene)
    spec, root = _root_and_limb(arm, limb)
    on = ik_switch_on(arm, limb)
    root[spec["switch"]] = 0.0 if on else 1.0
    arm.update_tag()
    bpy.context.view_layer.update()
    bpy.context.view_layer.update()
    return "%s IK %s" % (spec["name"], "关" if on else "开")


def pole_follow_enabled(scene=None):
    arm = get_armature(scene)
    root = arm.pose.bones.get("ROOT") if arm is not None else None
    if root is None:
        return False
    try:
        return bool(root[POLE_FOLLOW_PROP])
    except Exception:
        return False


def toggle_pole_follow(scene):
    arm = get_armature(scene)
    root = arm.pose.bones.get("ROOT") if arm is not None else None
    if root is None:
        raise RuntimeError("没有找到骨架控制器 ROOT")
    new = not pole_follow_enabled(scene)
    root[POLE_FOLLOW_PROP] = new
    arm.update_tag()
    bpy.context.view_layer.update()
    bpy.context.view_layer.update()
    return "极向量跟随 COM：%s" % ("开" if new else "关")


def _limb_pose(arm, spec):
    return {n: arm.pose.bones[n].matrix.copy() for n in spec["chain"]}


def _matrix_diff(a, b):
    return max(abs(a[i][j] - b[i][j]) for i in range(4) for j in range(4))


def snap_to_fk(arm, limb):
    """IK -> FK: keep the evaluated pose, turn the switch off, write rotations."""
    spec, root = _root_and_limb(arm, limb)
    bpy.context.view_layer.update()
    captured = _limb_pose(arm, spec)
    root[spec["switch"]] = 0.0
    bpy.context.view_layer.update()
    for n in spec["chain"]:
        arm.pose.bones[n].matrix = captured[n]
        bpy.context.view_layer.update()
    after = _limb_pose(arm, spec)
    return max(_matrix_diff(captured[n], after[n]) for n in spec["chain"])


def snap_to_ik(arm, limb):
    """FK -> IK: put the IK target on the current end pose and the pole in the
    current bend plane, then turn the switch on. Returns (end_error, bend_dot)."""
    spec, root = _root_and_limb(arm, limb)
    pb = arm.pose.bones
    up, low, end = spec["chain"]
    bpy.context.view_layer.update()
    end_mat = pb[end].matrix.copy()
    root_pos = pb[up].head.copy()
    bend = pb[up].tail.copy()
    end_pos = pb[end].head.copy()
    axis = end_pos - root_pos
    if axis.length < 1e-6:
        axis = Vector((0.0, -1.0, 0.0))
    else:
        axis.normalize()
    d = bend - root_pos
    d = d - axis * d.dot(axis)
    if d.length < 1e-3:
        d = pb[spec["pole"]].head - root_pos
        d = d - axis * d.dot(axis)
    if d.length < 1e-6:
        d = Vector((0.0, 0.0, 1.0))
        d = d - axis * d.dot(axis)
    d.normalize()
    pole_pos = bend + d * POLE_DISTANCE
    pm = pb[spec["pole"]].matrix.copy()
    pm.translation = pole_pos
    pb[spec["pole"]].matrix = pm
    pb[spec["target"]].matrix = end_mat
    root[spec["switch"]] = 1.0
    bpy.context.view_layer.update()
    # The IK solver offsets the bend plane from the pole plane by the chain's
    # roll/pole-angle, which is pose dependent (arms land a few degrees off).
    # Measure that residual once around the root->end axis and rotate the pole
    # by the same angle so the solved elbow lands on the captured FK elbow.
    d1 = pb[up].tail.copy() - root_pos
    d1 = d1 - axis * d1.dot(axis)
    if d1.length > 1e-6:
        d1.normalize()
        ang = math.atan2(d1.cross(d).dot(axis), d1.dot(d))
        if abs(ang) > 1e-4:
            rel = pole_pos - root_pos
            along = axis * rel.dot(axis)
            perp = rel - along
            pole_pos = root_pos + along + (Matrix.Rotation(ang, 3, axis) @ perp)
            pm = pb[spec["pole"]].matrix.copy()
            pm.translation = pole_pos
            pb[spec["pole"]].matrix = pm
            bpy.context.view_layer.update()
    err = (pb[low].tail - pb[spec["target"]].head).length
    after = pb[up].tail.copy() - root_pos
    after = after - axis * after.dot(axis)
    bend_dot = 0.0 if after.length < 1e-6 else after.normalized().dot(d)
    return err, bend_dot


def snap_limb(scene, limb):
    """Snap across the limb's current mode (IK->FK or FK->IK), independent per limb."""
    arm = get_armature(scene)
    spec, _root = _root_and_limb(arm, limb)
    bpy.context.view_layer.update()
    if ik_switch_on(arm, limb):
        err = snap_to_fk(arm, limb)
        return "%s 已对齐切换 → FK（姿态误差 %.4f cm）" % (spec["name"], err)
    err, bend_dot = snap_to_ik(arm, limb)
    return "%s 已对齐切换 → IK（末端误差 %.4f cm，弯曲方向 %.3f）" % (spec["name"], err, bend_dot)


def arms_relaxed(arm, swing_l=0.0, swing_r=0.0, depth=31.0, inward=26.0, zrot=75.0):
    loc_delta(arm, "IK_Hand.L", (-inward, -depth, swing_l))
    rot_world(arm, "IK_Hand.L", R("Z", -zrot))
    loc_delta(arm, "IK_Hand.R", (inward, -depth, swing_r))
    rot_world(arm, "IK_Hand.R", R("Z", zrot))


# --------------------------------------------------------------------------- actions
def ensure_action_slot(arm, act):
    ad = arm.animation_data or arm.animation_data_create()
    if act is None or not len(act.slots):
        return
    slot = None
    for s in act.slots:
        if s.identifier == "OB" + arm.name:
            slot = s
            break
    if slot is None:
        slot = act.slots[0]
    try:
        ad.action_slot = slot
    except Exception:
        pass


def assign_action(context, name):
    scene = context.scene
    arm = get_armature(scene)
    if arm is None:
        return False, "没有找到骨架"
    act = bpy.data.actions.get(name)
    if act is None:
        return False, "找不到动作 %s" % name
    ad = arm.animation_data_create()
    ad.action = act
    ensure_action_slot(arm, act)
    mn, mx = action_bounds(act)
    scene.frame_start = int(math.floor(mn))
    scene.frame_end = int(math.ceil(mx))
    # Clear channels the new action does not key; otherwise a previous action's
    # pose (e.g. IK controls or skirt chains) leaks into the new action.
    reset_pose(arm)
    mode = _action_mode(act)
    apply_ik_switches(arm, mode)
    # Sync the parametric panel with the loaded action: baked/preview walking
    # actions carry ks_params; base actions without params fall back to defaults.
    p = action_params(act)
    apply_params_to_settings(scene, p)
    scene[LAST_PARAMS_KEY] = json.dumps(p)
    use_skinned_preview(scene)
    scene.frame_set(scene.frame_start)
    context.view_layer.update()
    return True, "已加载 %s（%s，帧 %d–%d）" % (name, mode, scene.frame_start, scene.frame_end)


def build_walk_preview(context, stride_cm=14.0, lift_cm=8.0, arm_swing_cm=15.0,
                       hip_bob_cm=2.0, torso_twist_deg=5.0):
    """Generate a parameterised 24f IK walk preview action on the control rig."""
    scene = context.scene
    arm = get_armature(scene)
    if arm is None:
        raise RuntimeError("没有找到骨架")
    needed = LOC_BONES + ROT_BONES + ["ROOT"]
    missing = [n for n in needed if arm.data.bones.get(n) is None]
    if missing:
        raise RuntimeError("这不是带控制绑定的 Karin 骨架，缺少: %s" % ", ".join(missing))
    scene.render.fps = 24
    scene.render.fps_base = 1.0
    N = 24
    ad = arm.animation_data_create()
    old = bpy.data.actions.get(PREVIEW_NAME)
    if old is not None:
        ad.action = None
        bpy.data.actions.remove(old)
    act = bpy.data.actions.new(PREVIEW_NAME)
    act.use_fake_user = True
    ad.action = act
    reset_pose(arm)
    for f in range(N + 1):
        ph = 2.0 * math.pi * (f % N) / N
        c, s = math.cos(ph), math.sin(ph)
        reset_pose(arm)
        # hip bob: lowest at double support (contact), highest at passing
        bob = -hip_bob_cm * 0.5 * (1.0 + math.cos(2.0 * ph))
        loc_delta(arm, "COM", (0.0, bob, 0.0))
        # feet: stance slides backward relative to body; swing lifts and moves forward
        loc_delta(arm, "IK_Foot.L", (0.0, lift_cm * max(0.0, -s), stride_cm * c))
        loc_delta(arm, "IK_Foot.R", (0.0, lift_cm * max(0.0, s), -stride_cm * c))
        # arms swing opposite to legs
        arms_relaxed(arm, swing_l=-arm_swing_cm * c, swing_r=arm_swing_cm * c)
        # torso twist and head counter-twist
        tw = torso_twist_deg * s
        rot_world(arm, "Spine", R("Y", tw * 0.65))
        rot_world(arm, "Chest", R("Y", tw * 0.35))
        rot_world(arm, "Head", R("Y", -tw * 0.5))
        for n in LOC_BONES:
            arm.pose.bones[n].keyframe_insert("location", frame=f)
        for n in ROT_BONES:
            arm.pose.bones[n].keyframe_insert("rotation_quaternion", frame=f)
        if ad.action_slot is None and len(act.slots):
            ad.action_slot = act.slots[0]
    for fc in all_fcurves(act):
        for kp in fc.keyframe_points:
            kp.interpolation = "BEZIER"
            kp.handle_left_type = "AUTO_CLAMPED"
            kp.handle_right_type = "AUTO_CLAMPED"
    params = {
        "stride_cm": float(stride_cm), "lift_cm": float(lift_cm),
        "arm_swing_cm": float(arm_swing_cm), "hip_bob_cm": float(hip_bob_cm),
        "torso_twist_deg": float(torso_twist_deg),
    }
    act["ks_mode"] = "IK"
    act["ks_preview"] = True
    act["ks_params"] = json.dumps(params)
    act.use_fake_user = True
    ensure_action_slot(arm, act)
    apply_ik_switches(arm, "IK")
    scene.frame_start = 0
    scene.frame_end = N
    scene.frame_set(0)
    scene[LAST_PARAMS_KEY] = json.dumps(params)
    apply_params_to_settings(scene, params)
    use_skinned_preview(scene)
    context.view_layer.update()
    return act


def bake_current_action(context):
    scene = context.scene
    arm = get_armature(scene)
    ad = arm.animation_data or arm.animation_data_create()
    act = ad.action
    if act is None:
        raise RuntimeError("当前没有激活动作")
    base = act.name
    if base == PREVIEW_NAME:
        base = "Walk"
    elif base.startswith("KarinStudio_"):
        base = base[len("KarinStudio_"):]
    for prefix in ("KarinVer_",):
        if base.startswith(prefix):
            base = base[len(prefix):]
    base = re.sub(r"_v\d+$", "", base)
    idx = 1
    while True:
        nm = "KarinStudio_%s_v%02d" % (base, idx)
        if bpy.data.actions.get(nm) is None:
            break
        idx += 1
    cp = act.copy()
    cp.name = nm
    cp.use_fake_user = True
    cp["ks_mode"] = _action_mode(act)
    cp["ks_source"] = act.name
    if not cp.get("ks_params") and act.get("ks_params"):
        cp["ks_params"] = act.get("ks_params")
    ad.action = cp
    ensure_action_slot(arm, cp)
    apply_ik_switches(arm, cp["ks_mode"])
    mn, mx = action_bounds(cp)
    scene.frame_start = int(math.floor(mn))
    scene.frame_end = int(math.ceil(mx))
    scene.frame_set(scene.frame_start)
    context.view_layer.update()
    return nm


def discard_preview(context):
    scene = context.scene
    arm = get_armature(scene)
    ad = arm.animation_data_create() if arm else None
    act = bpy.data.actions.get(PREVIEW_NAME)
    if act is None:
        return "当前没有预览动作"
    if ad is not None and ad.action == act:
        ad.action = None
    try:
        bpy.data.actions.remove(act)
    except Exception as e:
        return "丢弃预览失败: %s" % e
    if ad is not None:
        fallback = bpy.data.actions.get("Walk") or next(iter([a for a in bpy.data.actions if _is_visible_action(a)]), None)
        if fallback is not None:
            ad.action = fallback
            ensure_action_slot(arm, fallback)
            apply_ik_switches(arm, _action_mode(fallback))
            mn, mx = action_bounds(fallback)
            scene.frame_start = int(math.floor(mn))
            scene.frame_end = int(math.ceil(mx))
            scene.frame_set(scene.frame_start)
            apply_params_to_settings(scene, action_params(fallback))
    use_skinned_preview(scene)
    context.view_layer.update()
    return "已丢弃预览动作"


# --------------------------------------------------------------------------- versions
def snapshot_current(context, note=""):
    scene = context.scene
    arm = get_armature(scene)
    ad = arm.animation_data or arm.animation_data_create()
    act = ad.action
    if act is None:
        raise RuntimeError("当前没有可保存的动作")
    versions = read_versions(scene)
    idx = max([v.get("index", 0) for v in versions], default=0) + 1
    while True:
        name = "KarinVer_%03d" % idx
        if bpy.data.actions.get(name) is None:
            break
        idx += 1
    cp = act.copy()
    cp.name = name
    cp.use_fake_user = True
    cp["ks_mode"] = _action_mode(act)
    cp["ks_source"] = act.get("ks_source", act.name)
    if act.get("ks_params") and not cp.get("ks_params"):
        cp["ks_params"] = act.get("ks_params")
    entry = {
        "index": idx,
        "name": name,
        "source": act.name,
        "note": note,
        "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "params": cp.get("ks_params", ""),
        "frame_start": int(scene.frame_start),
        "frame_end": int(scene.frame_end),
    }
    versions.append(entry)
    while len(versions) > 30:
        old = versions.pop(0)
        oa = bpy.data.actions.get(old.get("name", ""))
        if oa is not None:
            try:
                bpy.data.actions.remove(oa)
            except Exception:
                pass
    scene[VERSIONS_KEY] = json.dumps(versions, ensure_ascii=False)
    scene["karin_studio_last_version"] = name
    return name, entry


def restore_version(context, name):
    scene = context.scene
    arm = get_armature(scene)
    versions = read_versions(scene)
    entry = next((v for v in versions if v.get("name") == name), None)
    if entry is None:
        raise RuntimeError("找不到版本 %s" % name)
    act = bpy.data.actions.get(name)
    if act is None:
        raise RuntimeError("版本动作数据 %s 已丢失" % name)
    ad = arm.animation_data_create()
    ad.action = act
    ensure_action_slot(arm, act)
    apply_ik_switches(arm, _action_mode(act))
    mn, mx = action_bounds(act)
    scene.frame_start = int(entry.get("frame_start", math.floor(mn)))
    scene.frame_end = int(entry.get("frame_end", math.ceil(mx)))
    stored = _parse_params(entry.get("params"))
    apply_params_to_settings(scene, stored if stored else action_params(act))
    scene[LAST_PARAMS_KEY] = json.dumps(stored if stored else action_params(act))
    use_skinned_preview(scene)
    scene.frame_set(scene.frame_start)
    context.view_layer.update()
    return entry


# --------------------------------------------------------------------------- cloth simulation
def _ensure_nedo():
    prefs = bpy.context.preferences.addons
    if (NEDO_MODULE not in prefs) or (not hasattr(bpy.types.Object, "nedo_obj")) or (not hasattr(bpy.types.Scene, "nedo_scene")):
        # The Python package can be importable while its add-on is not enabled.
        # Importing bridge.py alone does NOT register Object.nedo_obj / Scene.nedo_scene.
        res = bpy.ops.preferences.addon_enable(module=NEDO_MODULE)
        if "FINISHED" not in res:
            raise RuntimeError("NeDO 插件启用失败：%r（请在偏好设置中确认已安装 NeDO 扩展）" % (res,))
    importlib.invalidate_caches()
    bridge = importlib.import_module(NEDO_MODULE + ".bridge")
    if not hasattr(bpy.types.Object, "nedo_obj") or not hasattr(bpy.types.Scene, "nedo_scene"):
        raise RuntimeError("NeDO 插件已导入但属性未注册，请在偏好设置 > 插件 中启用 NeDO Simulation")
    return bridge


def normalize_cloth_params(params=None):
    out = dict(CLOTH_PARAM_DEFAULTS)
    if isinstance(params, dict):
        for k, v in params.items():
            if k not in out:
                continue
            if k in CLOTH_BOOL_KEYS:
                out[k] = bool(v)
            elif isinstance(v, (int, float)):
                out[k] = int(v) if k in CLOTH_INT_KEYS else float(v)
    return out


def cloth_params_from_settings(scene=None):
    scene = scene or bpy.context.scene
    s = getattr(scene, "karin_studio", None) if scene is not None else None
    out = dict(CLOTH_PARAM_DEFAULTS)
    if s is not None:
        for k, attr in CLOTH_PARAM_ATTRS.items():
            if hasattr(s, attr):
                v = getattr(s, attr)
                if k in CLOTH_BOOL_KEYS:
                    out[k] = bool(v)
                elif k in CLOTH_INT_KEYS:
                    out[k] = int(v)
                else:
                    out[k] = float(v)
    return out


def cloth_template_items():
    items = [("CUSTOM", "自定义（当前滑块）", "保留下面滑块的当前数值，可直接改完点『重算布料』")]
    for tid, meta in CLOTH_TEMPLATES.items():
        items.append((tid, meta["label"], meta["desc"]))
    return items


def cloth_template_params(template):
    meta = CLOTH_TEMPLATES.get(template)
    if meta is None:
        raise RuntimeError("未知布料模板：%s" % template)
    return normalize_cloth_params(meta["params"])


def apply_cloth_template(context, template=None):
    """Fill the editable cloth sliders from a template. 'CUSTOM' changes nothing."""
    scene = context.scene
    s = getattr(scene, "karin_studio", None)
    if s is None:
        raise RuntimeError("场景缺少 Karin Studio 设置")
    tid = template or getattr(s, "cloth_template", "CUSTOM")
    if tid == "CUSTOM":
        s.cloth_template = "CUSTOM"
        return "自定义模板：保留当前滑块参数（修改后直接点『重算布料』）"
    p = cloth_template_params(tid)
    for k, attr in CLOTH_PARAM_ATTRS.items():
        setattr(s, attr, p[k])
    if str(getattr(s, "cloth_template", "")) != tid:
        s.cloth_template = tid
    return "已套用模板 %s；滑块可继续微调；点『重算布料』将用当前滑块重算" % CLOTH_TEMPLATES[tid]["label"]


def reset_cloth_params(context):
    """Restore cloth parameter sliders to the recommended tested template."""
    scene = context.scene
    s = getattr(scene, "karin_studio", None)
    if s is not None:
        for k, attr in CLOTH_PARAM_ATTRS.items():
            try:
                setattr(s, attr, CLOTH_PARAM_DEFAULTS[k])
            except Exception:
                pass
        try:
            s.cloth_template = CLOTH_DEFAULT_TEMPLATE
        except Exception:
            pass
    return "已恢复推荐默认布料参数（%s；点『重算布料』后生效）" % CLOTH_TEMPLATES[CLOTH_DEFAULT_TEMPLATE]["label"]


def ensure_nedo_config(scene, cloth, params=None):
    params = normalize_cloth_params(params if params is not None else cloth_params_from_settings(scene))
    cfg = garment_config()
    # Object names come from the model adapter config; nothing here is Karin-specific.
    for o in scene.objects:
        if o.type == "MESH" and hasattr(o, "nedo_obj"):
            try:
                o.nedo_obj.role = "NONE"
            except Exception:
                pass
    for nm in (cfg.get("colliders") or ["body_2", "knee-socks"]):
        o = bpy.data.objects.get(nm)
        if o is not None:
            o.nedo_obj.role = "COLLIDER"
    cloth.nedo_obj.role = "CLOTH"
    cloth.nedo_obj.cloth_preset = (cfg.get("params") or {}).get("cloth_preset", "COTTON")
    cloth.nedo_obj.density = params["density"]
    cloth.nedo_obj.tri_ke = params["tri_ke"]
    cloth.nedo_obj.tri_ka = params["tri_ka"]
    cloth.nedo_obj.edge_ke = params["edge_ke"]
    cloth.nedo_obj.friction = params["friction"]
    cloth.nedo_obj.cloth_friction = params["cloth_friction"]
    cloth.nedo_obj.preserve_rest_angles = bool(params["preserve_rest_angles"])
    cloth.nedo_obj.pin_group = cfg.get("pin_group") or "Support"
    pin_target = bpy.data.objects.get(cfg.get("pin_target") or "body_2")
    if pin_target is not None:
        cloth.nedo_obj.pin_target_object = pin_target
    cloth.nedo_obj.pin_mode = cfg.get("pin_mode") or "HARD"
    s = scene.nedo_scene
    s.sync_timeline = False
    s.quality_preset = "BALANCED"
    s.substeps = params["substeps"]
    s.iterations = params["iterations"]
    s.enable_self_collision = False
    s.enable_dat = True
    s.enable_joint_body_dat = True
    s.body_contact_radius = params["body_contact_radius"]
    s.damping_rate = 0.5
    s.gravity = 9.81
    s.filter_rings = 2
    s.backend = "AUTO"
    s.initialization = "adaptive"
    s.bake_mode = "POINT_CACHE"
    return params


def _flat_coords(vertices):
    return [c for v in vertices for c in (v.co if hasattr(v, "co") else v)]


def canonical_cloth_rest(cloth):
    """Return (and cache) the immutable rest coordinates of the cloth object."""
    n = len(cloth.data.vertices) * 3
    raw = cloth.get("ks_rest_co")
    if raw is not None:
        try:
            if len(raw) == n:
                return [(float(raw[i]), float(raw[i + 1]), float(raw[i + 2])) for i in range(0, n, 3)]
        except Exception:
            pass
    if cloth.data.shape_keys and len(cloth.data.shape_keys.key_blocks):
        basis = cloth.data.shape_keys.key_blocks[0]
        rest = [tuple(v.co) for v in basis.data]
    else:
        rest = [tuple(v.co) for v in cloth.data.vertices]
    try:
        cloth["ks_rest_co"] = [float(c) for t in rest for c in t]
    except Exception:
        pass
    return rest


def clear_cloth_animation(cloth, rest=None):
    """Remove our baked cloth shape keys/action and restore rest vertex positions."""
    if rest is None:
        rest = canonical_cloth_rest(cloth)
    old = bpy.data.actions.get(CLOTH_SIM_ACTION)
    if old is not None:
        try:
            bpy.data.actions.remove(old)
        except Exception:
            pass
    if cloth.data.shape_keys:
        cloth.shape_key_clear()
    cloth.data.vertices.foreach_set("co", _flat_coords(rest))
    cloth.data.update()
    return rest


def _bake_cloth_keys(cloth, rest, frames):
    """Create one shape key per simulated frame and animate their values linearly."""
    if cloth.data.shape_keys:
        cloth.shape_key_clear()
    cloth.data.vertices.foreach_set("co", _flat_coords(rest))
    cloth.data.update()
    cloth.shape_key_add(name="Basis", from_mix=False)
    keys = []
    for f, coords in frames:
        kb = cloth.shape_key_add(name=CLOTH_SIM_KEY_PREFIX + "%03d" % f, from_mix=False)
        kb.data.foreach_set("co", _flat_coords(coords))
        kb.value = 0.0
        keys.append((f, kb))
    key = cloth.data.shape_keys
    # One key is active at each integer frame; zero at its neighbours.
    for j, (f, kb) in enumerate(keys):
        kb.value = 1.0
        kb.keyframe_insert("value", frame=f)
        nb_frames = []
        if j > 0:
            nb_frames.append(keys[j - 1][0])
        if j + 1 < len(keys):
            nb_frames.append(keys[j + 1][0])
        for nf in nb_frames:
            kb.value = 0.0
            kb.keyframe_insert("value", frame=nf)
    for _, kb in keys:
        kb.value = 0.0
    keys[0][1].value = 1.0
    ad = key.animation_data
    act = ad.action if ad is not None else None
    if act is not None:
        act.name = CLOTH_SIM_ACTION
        act.use_fake_user = True
        for fc in all_fcurves(act):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
    return len(keys)


# ---- cloth cache identity -------------------------------------------------
def _action_signature(act):
    if act is None:
        return ""
    parts = []
    try:
        fcs = sorted(all_fcurves(act), key=lambda fc: (fc.data_path, int(fc.array_index)))
        for fc in fcs:
            pts = []
            for kp in fc.keyframe_points:
                pts.append("%.4f,%.5f" % (float(kp.co[0]), float(kp.co[1])))
            parts.append("%s[%d]:%s" % (fc.data_path, int(fc.array_index), "|".join(pts)))
    except Exception:
        return "sig-error"
    return hashlib.sha1(";".join(parts).encode("utf-8")).hexdigest()[:20]


def _rounded_cloth_params(params):
    p = normalize_cloth_params(params)
    out = {}
    for k in sorted(CLOTH_PARAM_DEFAULTS):
        if k in CLOTH_BOOL_KEYS:
            out[k] = bool(p[k])
        elif k in CLOTH_INT_KEYS:
            out[k] = int(p[k])
        else:
            out[k] = round(float(p[k]), 6)
    return out


def _is_cyclic_action(act, f0=None, f1=None, tol=2e-3):
    """True when every fcurve of the action evaluates to the same value at f0 and f1."""
    if act is None:
        return False
    if f0 is None or f1 is None:
        a0, a1 = action_bounds(act)
        f0, f1 = int(round(a0)), int(round(a1))
    f0, f1 = int(f0), int(f1)
    if f1 <= f0:
        return False
    fcs = all_fcurves(act)
    if not fcs:
        return False
    maxd = 0.0
    for fc in fcs:
        try:
            v0 = float(fc.evaluate(f0))
            v1 = float(fc.evaluate(f1))
        except Exception:
            return False
        if math.isfinite(v0) and math.isfinite(v1):
            maxd = max(maxd, abs(v1 - v0))
            if maxd > tol:
                return False
    return True


def _loop_blend_count(f0, f1):
    n = int(f1) - int(f0)
    if n < 1:
        return 0
    return max(1, min(CLOTH_LOOP_BLEND_MAX, n // 4))


def smooth_loop_frames(frames, blend_frames):
    """Blend the last frames of a cyclic cloth bake toward frame 0 (pure function)."""
    if not frames or int(blend_frames) <= 0:
        return frames
    n = len(frames) - 1
    k = min(int(blend_frames), n)
    if n <= 0 or k <= 0:
        return frames
    first = [tuple(float(c) for c in pt) for pt in frames[0][1]]
    out = []
    for i, (f, coords) in enumerate(frames):
        if i == n:
            new = [tuple(pt) for pt in first]
        elif i > n - k:
            w = (i - (n - k)) / float(k)
            w = w * w * (3.0 - 2.0 * w)
            new = []
            for j, pt in enumerate(coords):
                p0 = first[j]
                new.append(tuple(float(a) + (float(b) - float(a)) * w for a, b in zip(pt, p0)))
        else:
            new = [tuple(float(c) for c in pt) for pt in coords]
        out.append((f, new))
    return out


def expected_cloth_cache(scene=None, params=None, arm=None, act=None):
    scene = scene or bpy.context.scene
    arm = arm or get_armature(scene)
    if act is None and arm is not None and arm.animation_data is not None:
        act = arm.animation_data.action
    f0, f1 = int(scene.frame_start), int(scene.frame_end)
    cyclic = _is_cyclic_action(act, f0, f1)
    data = {
        "source_action": act.name if act is not None else "",
        "frame_start": f0,
        "frame_end": f1,
        "action_sig": _action_signature(act),
        "params": _rounded_cloth_params(params if params is not None else cloth_params_from_settings(scene)),
        "sim_version": CLOTH_SIM_VERSION,
        "loop_smooth": bool(cyclic),
        "loop_warmup": CLOTH_LOOP_WARMUP if cyclic else 0,
        "loop_blend_frames": _loop_blend_count(f0, f1) if cyclic else 0,
    }
    data["fingerprint"] = hashlib.sha1(json.dumps(data, sort_keys=True, ensure_ascii=True).encode("utf-8")).hexdigest()
    return data


def cloth_cache_info(scene=None):
    scene = scene or bpy.context.scene
    try:
        info = json.loads(scene.get("karin_cloth_sim", "{}"))
        return info if isinstance(info, dict) else {}
    except Exception:
        return {}


def cloth_cache_summary(scene=None):
    scene = scene or bpy.context.scene
    info = cloth_cache_info(scene)
    if not info:
        return "布料缓存：无（点『重算布料』生成）"
    src = info.get("source_action", "?")
    base = "缓存：%s｜帧 %s–%s｜%s 形态帧｜沉降 %s" % (
        src, info.get("frame_start", "?"), info.get("frame_end", "?"),
        info.get("frames", "?"), info.get("settle_steps", "?"))
    if info.get("loop_smooth"):
        base += "｜循环首尾平滑"
    if not info.get("fingerprint"):
        return base + "｜旧格式（需重算）"
    if int(info.get("sim_version", 0)) != CLOTH_SIM_VERSION:
        return base + "｜旧算法缓存（需重算）"
    cur = current_action_name(get_armature(scene))
    same_range = ((int(scene.frame_start), int(scene.frame_end)) ==
                  (int(info.get("frame_start", -1)), int(info.get("frame_end", -1))))
    if not same_range:
        return base + "｜当前帧范围不同（需重算）"
    if cur != src:
        return base + "｜当前动作 %s 不同（需重算）" % (cur or "无")
    p_old = info.get("params")
    same_params = isinstance(p_old, dict) and (
        _rounded_cloth_params(p_old) == _rounded_cloth_params(cloth_params_from_settings(scene)))
    if not same_params:
        return base + "｜参数已修改（需重算）"
    return base + "｜可点『加载已烘焙布料』播放"


def load_cloth_cache(context):
    """Show the already baked cloth result without recomputing anything."""
    scene = context.scene
    cloth = get_cloth(scene)
    info = cloth_cache_info(scene)
    if not info:
        raise RuntimeError("没有已烘焙的布料缓存；请先点『重算布料』")
    act_sim = bpy.data.actions.get(CLOTH_SIM_ACTION)
    if (act_sim is None or cloth is None or not cloth.data.shape_keys or
            len(cloth.data.shape_keys.key_blocks) < 2):
        raise RuntimeError("布料缓存数据不完整（缺少形态键或 KarinClothSim 动作），请点『重算布料』")
    if not info.get("fingerprint"):
        raise RuntimeError("布料缓存是旧版本格式，请点『重算布料』重新生成")
    arm = get_armature(scene)
    exp = expected_cloth_cache(scene, cloth_params_from_settings(scene), arm=arm)
    if info.get("fingerprint") != exp["fingerprint"]:
        raise RuntimeError(
            "已烘焙缓存与当前动作/帧范围/参数不一致（缓存：%s 帧%s–%s；当前：%s 帧%d–%d，参数或动作可能已变）；"
            "请切回缓存对应的动作/参数，或点『重算布料』" % (
                info.get("source_action") or "无", info.get("frame_start"), info.get("frame_end"),
                exp.get("source_action") or "无", exp.get("frame_start"), exp.get("frame_end")))
    if arm is not None and arm.animation_data is not None and arm.animation_data.action is not None:
        ensure_action_slot(arm, arm.animation_data.action)
        apply_ik_switches(arm, _action_mode(arm.animation_data.action))
    use_cloth_preview(scene)
    scene.frame_set(int(info.get("frame_start", scene.frame_start)))
    context.view_layer.update()
    return "已加载布料缓存（未重算）：%s 帧 %s–%s，%s 形态帧，沉降 %s" % (
        info.get("source_action", "?"), info.get("frame_start", "?"), info.get("frame_end", "?"),
        info.get("frames", "?"), info.get("settle_steps", "?"))


def clear_cloth_cache(scene=None):
    scene = scene or bpy.context.scene
    cloth = get_cloth(scene)
    if cloth is not None:
        clear_cloth_animation(cloth)
    use_skinned_preview(scene)
    try:
        if "karin_cloth_sim" in scene:
            del scene["karin_cloth_sim"]
    except Exception:
        pass
    return "已清除布料缓存并切回蒙皮预览"


# ---- resumable cloth simulation (used by modal progress operator + sync API) ----
def prepare_cloth_simulation(context, params=None):
    scene = context.scene
    arm = get_armature(scene)
    cloth = get_cloth(scene)
    if cloth is None:
        raise RuntimeError("场景里没有布料对象 %s（检查 KARIN_LAYERS.json 的 garments 配置）" % (
            garment_config().get("cloth_object") or "skirt_cloth"))
    bridge = _ensure_nedo()
    session = bridge.get_session()
    p = normalize_cloth_params(params if params is not None else cloth_params_from_settings(scene))
    p = ensure_nedo_config(scene, cloth, p)
    act = None
    if arm is not None and arm.animation_data is not None and arm.animation_data.action is not None:
        act = arm.animation_data.action
        ensure_action_slot(arm, act)
        apply_ik_switches(arm, _action_mode(act))
    f0, f1 = int(scene.frame_start), int(scene.frame_end)
    if f1 < f0:
        raise RuntimeError("场景帧范围无效：%d–%d" % (f0, f1))
    expected = expected_cloth_cache(scene, p, arm=arm, act=act)
    rest = clear_cloth_animation(cloth)
    try:
        if "karin_cloth_sim" in scene:
            del scene["karin_cloth_sim"]
    except Exception:
        pass
    use_cloth_preview(scene)
    try:
        scene.frame_set(f0)
        context.view_layer.update()
        session.reset(scene, restore_meshes=True)
        session.initialize(scene, context.evaluated_depsgraph_get())
    except Exception:
        clear_cloth_animation(cloth, rest)
        use_skinned_preview(scene)
        raise
    settle = int(p["settle_steps"])
    cyclic = _is_cyclic_action(act, f0, f1)
    warmup_cycles = CLOTH_LOOP_WARMUP if cyclic else 0
    loop_blend = _loop_blend_count(f0, f1) if cyclic else 0
    main_frames = f1 - f0 + 1
    return {
        "scene_name": scene.name, "cloth_name": cloth.name,
        "session": session, "rest": rest, "frames": [],
        "f0": f0, "f1": f1, "frame_cursor": f0,
        "settle_done": 0, "settle_steps": settle,
        "cyclic": cyclic, "warmup_left": warmup_cycles, "warmup_total": warmup_cycles,
        "loop_blend": loop_blend, "main_frames": main_frames,
        "total": settle + (warmup_cycles + 1) * main_frames, "done": 0,
        "params": p, "expected": expected, "stage": "准备",
    }


def advance_cloth_simulation(job, steps=1):
    scene = bpy.data.scenes.get(job["scene_name"]) or bpy.context.scene
    cloth = bpy.data.objects.get(job["cloth_name"])
    session = job["session"]
    for _ in range(max(1, int(steps))):
        if job["done"] >= job["total"]:
            break
        if job["settle_done"] < job["settle_steps"]:
            scene.frame_set(job["f0"])
            bpy.context.view_layer.update()
            session.step_frame(bpy.context)
            job["settle_done"] += 1
            job["done"] += 1
            job["stage"] = "沉降 %d/%d" % (job["settle_done"], job["settle_steps"])
        elif job.get("warmup_left", 0) > 0:
            f = job["frame_cursor"]
            scene.frame_set(f)
            bpy.context.view_layer.update()
            session.step_frame(bpy.context)
            if f >= job["f1"]:
                job["warmup_left"] -= 1
                job["frame_cursor"] = job["f0"]
            else:
                job["frame_cursor"] = f + 1
            job["done"] += 1
            job["stage"] = "循环预热 %d/%d" % (
                job.get("warmup_total", 0) - job["warmup_left"], job.get("warmup_total", 0))
        elif job["frame_cursor"] <= job["f1"]:
            f = job["frame_cursor"]
            scene.frame_set(f)
            bpy.context.view_layer.update()
            session.step_frame(bpy.context)
            job["frames"].append((f, [tuple(v.co) for v in cloth.data.vertices]))
            job["frame_cursor"] += 1
            job["done"] += 1
            job["stage"] = "帧 %d/%d" % (f + 1 - job["f0"], job["f1"] - job["f0"] + 1)
    return job


def finish_cloth_simulation(job):
    scene = bpy.data.scenes.get(job["scene_name"]) or bpy.context.scene
    cloth = bpy.data.objects.get(job["cloth_name"])
    try:
        frames = job["frames"]
        if job.get("cyclic"):
            frames = smooth_loop_frames(frames, int(job.get("loop_blend", 0)))
        _bake_cloth_keys(cloth, job["rest"], frames)
        scene.frame_set(job["f0"])
        bpy.context.view_layer.update()
    except Exception:
        try:
            clear_cloth_animation(cloth, job["rest"])
            use_skinned_preview(scene)
        except Exception:
            pass
        raise
    meta = dict(job["expected"])
    meta.update({
        "action": CLOTH_SIM_ACTION, "frames": len(job["frames"]),
        "settle_steps": job["settle_steps"], "params": _rounded_cloth_params(job["params"]),
        "cloth": job["cloth_name"], "sim_version": CLOTH_SIM_VERSION,
        "loop_smooth": bool(job.get("cyclic")),
        "loop_warmup": int(job.get("warmup_total", 0)),
        "loop_blend_frames": int(job.get("loop_blend", 0)),
    })
    scene["karin_cloth_sim"] = json.dumps(meta, ensure_ascii=False)
    entry = job["session"].entries.get(job["cloth_name"])
    backend = ""
    if entry is not None:
        solver = getattr(entry, "solver", None)
        backend = getattr(solver, "backend_name", "") or getattr(entry, "backend", "") or ""
    loop_msg = ""
    if job.get("cyclic"):
        loop_msg = "，循环首尾平滑（预热 %d 循环，末段融合 %d 帧）" % (
            int(job.get("warmup_total", 0)), int(job.get("loop_blend", 0)))
    return "布料模拟完成（重算）：帧 %d–%d，[%s] 布料，已烘焙可播放形态键 %s（%d 帧 + %d 帧沉降）%s，backend=%s" % (
        job["f0"], job["f1"], job["cloth_name"], CLOTH_SIM_ACTION, len(job["frames"]),
        job["settle_steps"], loop_msg, backend)


def abort_cloth_simulation(job):
    scene = bpy.data.scenes.get(job.get("scene_name", "")) or bpy.context.scene
    cloth = bpy.data.objects.get(job.get("cloth_name", ""))
    try:
        if cloth is not None:
            clear_cloth_animation(cloth, job.get("rest"))
        use_skinned_preview(scene)
        try:
            if "karin_cloth_sim" in scene:
                del scene["karin_cloth_sim"]
        except Exception:
            pass
    except Exception:
        pass
    return "已取消布料重算并恢复蒙皮预览"


def simulate_cloth(context, progress=None, params=None):
    """Synchronous recompute API. progress(done, total, stage) is optional."""
    job = prepare_cloth_simulation(context, params)
    try:
        total = job["total"]
        if progress is not None:
            progress(0, total, "准备")
        while job["done"] < total:
            advance_cloth_simulation(job, 1)
            if progress is not None:
                progress(job["done"], total, job.get("stage", ""))
        return finish_cloth_simulation(job)
    except Exception:
        abort_cloth_simulation(job)
        raise


# --------------------------------------------------------------------------- UI helpers
def studio_summary(scene=None):
    scene = scene or bpy.context.scene
    arm = get_armature(scene)
    cloth = get_cloth(scene)
    if arm is None:
        return "未找到骨架"
    cfg = layer_config()
    overrides = (cfg.get("humanoid", {}) or {}).get("overrides")
    res = humanoid.resolve_roles([b.name for b in arm.data.bones], overrides)
    acts = [a for a in bpy.data.actions if _is_visible_action(a)]
    cloth_txt = ("布料 " + cloth.name) if cloth is not None else "无布料"
    return "%s · %d 骨 · %d 动作 · %s · %s" % (
        arm.name, len(arm.data.bones), len(acts), cloth_txt, humanoid.summary(res))


def current_action_name(arm=None):
    arm = arm or get_armature()
    if arm is None or arm.animation_data is None or arm.animation_data.action is None:
        return ""
    return arm.animation_data.action.name
