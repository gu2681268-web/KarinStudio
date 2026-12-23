# -*- coding: utf-8 -*-
"""Apply procedural Run motion (motion_engine) to an ordinary humanoid armature.

Works on imported GLB skeletons without a control rig: two-bone analytic IK is
solved in armature space for legs/arms, the resulting absolute bone rotations
are converted into Blender pose-bone basis rotations.  All numbers come from
the parameter file; bone names come from the project manifest / humanoid
adapter.
"""
import json
import math

import bpy
from mathutils import Quaternion, Vector

from . import motion_engine, project, walk_gait
from .adapters import humanoid


def _q_axis(axis, deg):
    return Quaternion(Vector(axis).normalized(), math.radians(deg))


def _rest_info(arm):
    q = {}
    pos = {}
    for b in arm.data.bones:
        q[b.name] = b.matrix_local.to_quaternion().normalized()
        pos[b.name] = b.head_local.copy()
    return q, pos


def _solve_ik(A, T, L1, L2, pole):
    dv = T - A
    d0 = dv.length
    if d0 < 1e-9:
        dv = Vector((0.0, -1.0, 0.0))
        d0 = 1.0
    u = dv / d0
    dmax = (L1 + L2) * 0.999
    dmin = abs(L1 - L2) + 1e-4
    d = min(max(d0, dmin), dmax)
    p = Vector(pole) - u * Vector(pole).dot(u)
    if p.length < 1e-6:
        p = u.cross(Vector((1.0, 0.0, 0.0)))
        if p.length < 1e-6:
            p = u.cross(Vector((0.0, 1.0, 0.0)))
    p.normalize()
    cos_a = max(-1.0, min(1.0, (L1 * L1 + d * d - L2 * L2) / (2.0 * L1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a * cos_a))
    B = A + L1 * (cos_a * u + sin_a * p)
    C = A + d * u
    return B, C


def resolve_roles(arm, manifest=None):
    m = manifest or project.load_manifest()
    roles = dict(m.get("roles") or {})
    need = set(humanoid.REQUIRED_ROLES)
    if not need.issubset({k for k, v in roles.items() if v and arm.data.bones.get(v)}):
        res = humanoid.resolve_roles([b.name for b in arm.data.bones])
        for k, v in res["roles"].items():
            if v and arm.data.bones.get(v):
                roles.setdefault(k, v)
    return {k: v for k, v in roles.items() if v and arm.data.bones.get(v)}


def measure(arm, roles):
    q, pos = _rest_info(arm)

    def d(a, b):
        return (pos[a] - pos[b]).length

    leg = 0.5 * ((d(roles["left_upper_leg"], roles["left_lower_leg"]) + d(roles["left_lower_leg"], roles["left_foot"])) +
                 (d(roles["right_upper_leg"], roles["right_lower_leg"]) + d(roles["right_lower_leg"], roles["right_foot"])))
    arm_len = 0.5 * ((d(roles["left_upper_arm"], roles["left_lower_arm"]) + d(roles["left_lower_arm"], roles["left_hand"])) +
                     (d(roles["right_upper_arm"], roles["right_lower_arm"]) + d(roles["right_lower_arm"], roles["right_hand"])))
    h = d(roles["hips"], roles["left_foot"])
    sc = 0.0
    try:
        sc = sum(abs(c) for c in arm.matrix_world.to_scale()) / 3.0
    except Exception:
        sc = 0.0
    if sc <= 1e-6:
        sc = 1.0
    return {"leg_len_m": leg * sc, "arm_len_m": arm_len * sc, "hips_height_m": h * sc, "armature_scale": sc}


def build_run_action(context, clip="Run"):
    """Generate/replace the Run action from the active project's parameter file."""
    from . import params as param_mod

    scene = context.scene
    m = project.load_manifest()
    if not m:
        raise RuntimeError("当前 .blend 没有项目（STUDIO_PROJECT.json）")
    arm = project.armature(scene)
    if arm is None:
        raise RuntimeError("项目清单里的骨架不存在")
    pf = param_mod.load_param_file(project.params_path(m))
    vals = param_mod.motion_values(pf, clip)
    if not vals:
        raise RuntimeError("参数文件缺少动作 %s" % clip)
    roles = resolve_roles(arm, m)
    missing = [r for r in humanoid.REQUIRED_ROLES if r not in roles]
    if missing:
        raise RuntimeError("人形角色缺少骨骼: %s" % ", ".join(missing))
    metrics = measure(arm, roles)
    leg_len = float(metrics["leg_len_m"])
    arm_len = float(metrics["arm_len_m"])
    uscale = float(metrics.get("armature_scale", 1.0)) or 1.0
    inv_s = 1.0 / uscale
    leg_u = leg_len / uscale
    arm_u = arm_len / uscale
    smp = motion_engine.sample_motion(vals, leg_len, arm_len)
    frames = smp["frames"]
    N = smp["frames_n"]
    fps = float(vals["fps"])
    primary_names = [roles[r] for r in humanoid.REQUIRED_ROLES]
    sec_entries = list(m.get("secondary") or [])
    animated_names = list(dict.fromkeys(primary_names + [e["bone"] for e in sec_entries if arm.data.bones.get(e.get("bone", ""))]))

    # --- rest info
    restq = {b.name: b.matrix_local.to_quaternion().normalized() for b in arm.data.bones}
    restp = {b.name: b.head_local.copy() for b in arm.data.bones}

    def rest_local_rel(name):
        b = arm.data.bones[name]
        if b.parent is None:
            return restq[name].copy()
        return restq[b.parent.name].inverted() @ restq[name]

    # Clear pose
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.location = (0.0, 0.0, 0.0)
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)
    for name in animated_names:
        arm.pose.bones[name].rotation_mode = "QUATERNION"

    ad = arm.animation_data_create()
    old = bpy.data.actions.get(clip)
    if old is not None:
        if ad.action == old:
            ad.action = None
        try:
            bpy.data.actions.remove(old)
        except Exception:
            pass
    act = bpy.data.actions.new(clip)
    act.use_fake_user = True
    ad.action = act
    try:
        if len(act.slots) and ad.action_slot is None:
            ad.action_slot = act.slots[0]
    except Exception:
        pass

    # --- initial metrics for reach clamp
    hip_rest = restp[roles["hips"]]
    ankle_rest = {s: restp[roles["%s_foot" % s]].copy() for s in ("left", "right")}
    upper_leg_pos = {s: restp[roles["%s_upper_leg" % s]].copy() for s in ("left", "right")}
    L_leg = {s: ((restp[roles["%s_lower_leg" % s]] - restp[roles["%s_upper_leg" % s]]).length,
                 (restp[roles["%s_foot" % s]] - restp[roles["%s_lower_leg" % s]]).length) for s in ("left", "right")}
    L_arm = {s: ((restp[roles["%s_lower_arm" % s]] - restp[roles["%s_upper_arm" % s]]).length,
                 (restp[roles["%s_hand" % s]] - restp[roles["%s_lower_arm" % s]]).length) for s in ("left", "right")}
    leg_dir = {}
    arm_dir = {}
    for s in ("left", "right"):
        leg_dir[s] = (
            (restp[roles["%s_lower_leg" % s]] - restp[roles["%s_upper_leg" % s]]).normalized(),
            (restp[roles["%s_foot" % s]] - restp[roles["%s_lower_leg" % s]]).normalized(),
        )
        arm_dir[s] = (
            (restp[roles["%s_lower_arm" % s]] - restp[roles["%s_upper_arm" % s]]).normalized(),
            (restp[roles["%s_hand" % s]] - restp[roles["%s_lower_arm" % s]]).normalized(),
        )
    reach_len = float(vals["reach_ratio"]) * leg_len / uscale
    arm_out = float(vals["arm_out"])
    arm_drop = float(vals["arm_drop"])
    sec_scale = float(vals.get("secondary_scale", 1.0))

    # Motion vectors are authored in Y-up / +Z-forward / +X-left space, while armature
    # bone data can be Y-up (Karin, rotated control rig) or Z-up (glTF-imported GLB
    # armatures).  Map motion space -> Blender world (Z-up, character facing -Y) ->
    # armature space so the same IK and pose math works for every project.
    from mathutils import Matrix
    W = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))
    C = arm.matrix_world.to_3x3().normalized().inverted() @ W
    up_arm = C @ Vector((0.0, 1.0, 0.0))

    def qm(axis, deg):
        return Quaternion((C @ Vector(axis)).normalized(), math.radians(deg))

    # Procedural Run drives bones directly: Karin's control rig still has Follow_COM
    # (COPY_TRANSFORMS on Hips) etc. which would override the generated action.
    for pb in arm.pose.bones:
        for con in pb.constraints:
            con.mute = True

    def set_abs_rotation(name, D):
        """Set a bone so its armature-space rotation equals quaternion D."""
        b = arm.data.bones[name]
        pb = arm.pose.bones[name]
        if b.parent is not None:
            Dp = arm.pose.bones[b.parent.name].matrix.to_quaternion()
        else:
            Dp = Quaternion()
        rel = rest_local_rel(name)
        denom = Dp @ rel
        pb.rotation_quaternion = (denom.inverted() @ D).normalized()

    def set_secondary(smpf, ph):
        for e in sec_entries:
            name = e.get("bone")
            if not name or arm.data.bones.get(name) is None:
                continue
            kind = str(e.get("kind", "hair"))
            amp = float(e.get("amp_deg", 5.0)) * sec_scale
            freq = int(e.get("freq", 2))
            lag = float(e.get("lag", 1.0)) / float(N)
            shift = float(e.get("shift", 0.0))
            axis = e.get("axis", "X")
            if kind in ("ear",):
                ang = amp * math.cos(freq * 2.0 * math.pi * (ph - lag))
            elif kind in ("tail",):
                ang = amp * math.cos(freq * 2.0 * math.pi * (ph - lag - shift))
            elif kind in ("cuff",):
                ang = amp * math.cos(1.0 * 2.0 * math.pi * (ph - lag))
            else:
                ang = amp * math.cos(freq * 2.0 * math.pi * (ph - lag - shift))
            a_world = C @ {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}[axis]
            a_local = restq[name].inverted() @ a_world
            dq = Quaternion(a_local.normalized(), math.radians(ang))
            ysign = float(e.get("side", 1.0))
            if kind == "tail" and e.get("sway_deg"):
                ay = restq[name].inverted() @ (C @ Vector((0, 1, 0)))
                dq = dq @ Quaternion(ay.normalized(), math.radians(float(e["sway_deg"]) * sec_scale * ysign * math.sin(freq * 2.0 * math.pi * (ph - lag))))
            pb = arm.pose.bones[name]
            pb.rotation_quaternion = (pb.rotation_quaternion @ dq).normalized()

    prev_q = {}
    for f in range(N + 1):
        smp = frames[f]
        ph = smp["phase"]
        # reset all
        for name in animated_names:
            arm.pose.bones[name].rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
        for pb in arm.pose.bones:
            pb.location = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()

        # ---- hips translation clamped by leg reach
        dy = smp["hips_y_m"] / uscale
        for s in ("left", "right"):
            tgt = ankle_rest[s] + (C @ Vector((0.0, smp["foot_%s_y_m" % s], smp["foot_%s_z_m" % s]))) / uscale
            A = upper_leg_pos[s]
            v = tgt - A
            v_up = v.dot(up_arm)
            h2 = v.length_squared - v_up * v_up
            vmax = math.sqrt(max(0.0, reach_len * reach_len - h2))
            dy = min(dy, v_up + vmax)
        delta = up_arm * dy
        hb = arm.data.bones[roles["hips"]]
        pb = arm.pose.bones[roles["hips"]]
        if hb.parent is not None:
            Dp = arm.pose.bones[hb.parent.name].matrix.to_quaternion()
        else:
            Dp = Quaternion()
        rel = rest_local_rel(roles["hips"])
        pb.location = (Dp @ rel).inverted() @ delta
        bpy.context.view_layer.update()

        # ---- torso / hips rotations (absolute armature-space deltas)
        Hd = qm((0, 1, 0), smp["hips_yaw_deg"]) @ qm((0, 0, 1), smp["hips_roll_deg"])
        R_h = restq[roles["hips"]]
        set_abs_rotation(roles["hips"], Hd @ R_h)
        set_abs_rotation(roles["spine"], Hd @ qm((1, 0, 0), smp["lean_deg"] * 0.67) @ qm((0, 1, 0), 0.65 * smp["torso_twist_deg"]) @ restq[roles["spine"]])
        set_abs_rotation(roles["chest"], Hd @ qm((1, 0, 0), smp["lean_deg"]) @ qm((0, 1, 0), smp["torso_twist_deg"]) @ restq[roles["chest"]])
        bpy.context.view_layer.update()
        set_abs_rotation(roles["head"], qm((1, 0, 0), smp["lean_deg"] * 0.33 + smp["head_nod_deg"]) @ restq[roles["head"]])
        bpy.context.view_layer.update()

        # ---- arms IK
        for s, sgn in (("left", 1.0), ("right", -1.0)):
            ua, la, hd = roles["%s_upper_arm" % s], roles["%s_lower_arm" % s], roles["%s_hand" % s]
            A = arm.pose.bones[ua].head.copy()
            arm_z = float(smp["arm_%s_z_m" % s]) * inv_s
            denom = max(1e-6, arm_drop * arm_u)
            sin_phi = max(-0.95, min(0.95, arm_z / denom))
            cos_phi = math.sqrt(max(0.0, 1.0 - sin_phi * sin_phi))
            drop = arm_drop * cos_phi * arm_u
            Tgt = A + C @ Vector((sgn * arm_out * arm_u, -drop, arm_z))
            B, Ck = _solve_ik(A, Tgt, L_arm[s][0], L_arm[s][1], C @ Vector((sgn * 0.35, 0.05, -1.0)))
            dir1 = (B - A).normalized()
            dir2 = (Ck - B).normalized()
            arc1 = arm_dir[s][0].rotation_difference(dir1)
            arc2 = arm_dir[s][1].rotation_difference(dir2)
            set_abs_rotation(ua, arc1 @ restq[ua])
            bpy.context.view_layer.update()
            set_abs_rotation(la, arc2 @ restq[la])
            bpy.context.view_layer.update()

        # ---- legs IK, flat foot
        for s in ("left", "right"):
            ul, ll, ft = roles["%s_upper_leg" % s], roles["%s_lower_leg" % s], roles["%s_foot" % s]
            A = arm.pose.bones[ul].head.copy()
            Tgt = ankle_rest[s] + (C @ Vector((0.0, smp["foot_%s_y_m" % s], smp["foot_%s_z_m" % s]))) / uscale
            B, Ck = _solve_ik(A, Tgt, L_leg[s][0], L_leg[s][1], C @ Vector((0.0, 0.0, 1.0)))
            dir1 = (B - A).normalized()
            dir2 = (Ck - B).normalized()
            set_abs_rotation(ul, leg_dir[s][0].rotation_difference(dir1) @ restq[ul])
            bpy.context.view_layer.update()
            set_abs_rotation(ll, leg_dir[s][1].rotation_difference(dir2) @ restq[ll])
            bpy.context.view_layer.update()
            set_abs_rotation(ft, restq[ft])
            bpy.context.view_layer.update()

        # ---- secondary motion
        set_secondary(smp, ph)

        # ---- keyframes
        for name in animated_names:
            pb = arm.pose.bones[name]
            pb.keyframe_insert("rotation_quaternion", frame=f)
        arm.pose.bones[roles["hips"]].keyframe_insert("location", frame=f)

    # linear interpolation, exact loop already guaranteed by f%N sampling
    fcurves = []
    try:
        fcurves = list(act.fcurves)
    except Exception:
        pass
    if not fcurves:
        for layer in getattr(act, "layers", []):
            for strip in layer.strips:
                for cb in strip.channelbags:
                    fcurves.extend(cb.fcurves)
    for fc in fcurves:
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"
    profile = walk_gait.profile_from_params(
        {"frames": N, "fps": fps, "duty": float(vals["duty"]), "step_ratio": float(vals["step_ratio"]),
         "step_len_m": smp["step_len_m"], "cycle_m": smp["cycle_m"], "lift_m": smp["lift_m"],
         "arm_swing_m": smp["arm_swing_m"], "hip_bob_m": float(vals["hip_bob_m"]),
         "torso_twist_deg": float(vals["torso_twist_deg"]), "reach_ratio": float(vals["reach_ratio"]),
         "leg_len_m": leg_len, "arm_len_m": arm_len, "contact_phase": motion_engine.CONTACT,
         "gait_version": 2}, clip=clip, source_hips_height_m=metrics["hips_height_m"])
    act["ks_mode"] = "LOCAL_IK"
    act["ks_params"] = json.dumps({k: vals[k] for k in vals if isinstance(vals[k], (int, float))})
    act["ks_profile"] = json.dumps(profile)
    scene.frame_start = 0
    scene.frame_end = N
    scene.render.fps = int(round(fps))
    scene.frame_set(0)
    bpy.context.view_layer.update()
    return act
