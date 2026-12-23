# -*- coding: utf-8 -*-
"""参数化行走的步态数学（纯 Python，无 bpy，可单独单测）。

角色空间约定：+X=左、+Y=上、+Z=前，单位米。
归一化相位 p∈[0,1)：左腿 p=0 触地（脚在最前），右腿 p=0.5 触地。

实现要点：
- 支撑相：脚贴地、位置随相位匀速后移（z = step_len/2 - 2*step_len*p_local）；
  前进速度 v = cycle_m/cycle_len = 2*step_len*fps/frames，与 Player.walk_speed 对齐。
- 摆动相：smoothstep 前提 + sin² 抬脚，起止速度与高度一阶连续（不抖动）。
- 重心：按支撑腿几何自动下沉，保证脚够得着地：drop = leg_len - sqrt((reach*leg_len)^2 - z^2)，
  z 取两脚里离髋最远的那个（连续、无跳变）；hip_bob 是额外的向下压（接触时最大）。
- 摆臂：与同侧腿反相（-A*cos(2π(p-contact))）。
"""
import math

FRAMES = 24
FPS = 24.0
DUTY = 0.55
STEP_RATIO = 0.65
LIFT_RATIO = 0.12
ARM_SWING_RATIO = 0.25
TORSO_TWIST_DEG = 6.0
REACH_RATIO = 0.995
GAIT_VERSION = 2
CONTACT_PHASE = {"left": 0.0, "right": 0.5}


def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def foot_track(phase, contact, duty, step_len, lift):
    """一脚的 (z, y) 偏移（米）：支撑段贴地匀速后移，摆动段平滑前摆抬起。"""
    p = (phase - contact) % 1.0
    if p < duty:
        return step_len * 0.5 - 2.0 * step_len * p, 0.0
    s = (p - duty) / (1.0 - duty)
    z0 = step_len * (0.5 - 2.0 * duty)
    z = z0 + (step_len * 0.5 - z0) * smoothstep(s)
    return z, lift * math.sin(math.pi * s) ** 2


def hips_drop(phase, duty, step_len, leg_len, reach=REACH_RATIO):
    """自动重心下沉（米，>=0）：两脚中离髋最远的那个决定髋要降多少才够得着地。"""
    reach_len = reach * leg_len
    drop = 0.0
    for contact in (CONTACT_PHASE["left"], CONTACT_PHASE["right"]):
        z, _ = foot_track(phase, contact, duty, step_len, 0.0)
        az = min(abs(z), reach_len * 0.999)
        drop = max(drop, leg_len - math.sqrt(reach_len * reach_len - az * az))
    return drop


def arm_track(phase, contact, arm_swing):
    """同侧手臂 z 偏移（米）：腿在前时手在后。"""
    return -arm_swing * math.cos(2.0 * math.pi * (phase - contact))


def torso_twist(phase, twist_deg):
    return twist_deg * math.sin(2.0 * math.pi * phase)


def gait_params(leg_len_m, arm_len_m, stride_cm=None, lift_cm=None, arm_swing_cm=None,
                hip_bob_cm=0.0, torso_twist_deg=TORSO_TWIST_DEG,
                duty=DUTY, step_ratio=STEP_RATIO, frames=FRAMES, fps=FPS):
    """解析并校验参数；None → 按实测腿长/臂长推导，显式 cm 值覆盖。

    stride_cm 语义：半步步长 step_len/2（脚在髋前最远的距离，cm）。
    """
    if not (leg_len_m > 0.0 and arm_len_m > 0.0):
        raise ValueError("leg_len_m / arm_len_m 必须为正: %r %r" % (leg_len_m, arm_len_m))
    if not (0.5 <= duty <= 0.8):
        raise ValueError("duty 超出 0.5..0.8: %r" % duty)
    if not (0.3 <= step_ratio <= 0.9):
        raise ValueError("step_ratio 超出 0.3..0.9: %r" % step_ratio)
    if int(frames) < 2:
        raise ValueError("frames 至少为 2: %r" % (frames,))
    if not fps > 0.0:
        raise ValueError("fps 必须为正: %r" % (fps,))
    for label, val in (("stride_cm", stride_cm), ("lift_cm", lift_cm),
                       ("arm_swing_cm", arm_swing_cm), ("hip_bob_cm", hip_bob_cm)):
        if val is not None and val < 0.0:
            raise ValueError("%s 不能为负: %r" % (label, val))
    if stride_cm is not None and stride_cm == 0.0:
        raise ValueError("stride_cm 必须为正: %r" % (stride_cm,))
    step_len = (2.0 * stride_cm / 100.0) if stride_cm is not None else step_ratio * leg_len_m
    lift = (lift_cm / 100.0) if lift_cm is not None else LIFT_RATIO * leg_len_m
    arm_swing = (arm_swing_cm / 100.0) if arm_swing_cm is not None else ARM_SWING_RATIO * arm_len_m
    return {
        "duty": float(duty),
        "step_ratio": float(step_len / leg_len_m),
        "step_len_m": float(step_len),
        "cycle_m": float(2.0 * step_len),
        "lift_m": float(lift),
        "arm_swing_m": float(arm_swing),
        "hip_bob_m": float(hip_bob_cm) / 100.0,
        "torso_twist_deg": float(torso_twist_deg),
        "reach_ratio": REACH_RATIO,
        "leg_len_m": float(leg_len_m),
        "arm_len_m": float(arm_len_m),
        "frames": int(frames),
        "fps": float(fps),
        "contact_phase": dict(CONTACT_PHASE),
        "gait_version": GAIT_VERSION,
    }


def sample(phase, params):
    """给归一化相位，返回该帧所有行走通道（米/度）。"""
    phase = phase % 1.0
    duty, step_len = params["duty"], params["step_len_m"]
    zl, yl = foot_track(phase, CONTACT_PHASE["left"], duty, step_len, params["lift_m"])
    zr, yr = foot_track(phase, CONTACT_PHASE["right"], duty, step_len, params["lift_m"])
    drop = hips_drop(phase, duty, step_len, params["leg_len_m"],
                     params.get("reach_ratio", REACH_RATIO))
    extra = params.get("hip_bob_m", 0.0) * 0.5 * (1.0 + math.cos(4.0 * math.pi * phase))
    return {
        "phase": phase,
        "foot_left_z_m": zl, "foot_left_y_m": yl,
        "foot_right_z_m": zr, "foot_right_y_m": yr,
        "hips_drop_m": drop,
        "hips_y_m": -(drop + extra),
        "arm_left_z_m": arm_track(phase, CONTACT_PHASE["left"], params["arm_swing_m"]),
        "arm_right_z_m": arm_track(phase, CONTACT_PHASE["right"], params["arm_swing_m"]),
        "torso_twist_deg": torso_twist(phase, params["torso_twist_deg"]),
    }


def profile_from_params(params, clip="Walk", source_hips_height_m=None):
    """导出 GLB 同目录 walk_profile.json 的内容（供 Godot 侧与校验器读取）。"""
    return {
        "schema": "karin-walk-profile/1",
        "clip": clip,
        "frames": int(params["frames"]),
        "fps": float(params["fps"]),
        "duration_s": params["frames"] / params["fps"],
        "duty": params["duty"],
        "step_ratio": params["step_ratio"],
        "step_len_m": params["step_len_m"],
        "cycle_m": params["cycle_m"],
        "lift_m": params["lift_m"],
        "arm_swing_m": params["arm_swing_m"],
        "hip_bob_m": params["hip_bob_m"],
        "torso_twist_deg": params["torso_twist_deg"],
        "reach_ratio": params["reach_ratio"],
        "source_leg_len_m": params["leg_len_m"],
        "source_arm_len_m": params["arm_len_m"],
        "source_hips_height_m": (float(source_hips_height_m)
                                 if source_hips_height_m is not None else None),
        "contact_phase": dict(params["contact_phase"]),
        "gait_version": params["gait_version"],
    }


def _demo():
    leg, arm = 0.5687, 0.3881
    gp = gait_params(leg, arm)
    assert abs(gp["step_len_m"] - 0.65 * leg) < 1e-12
    assert abs(gp["cycle_m"] - 2.0 * gp["step_len_m"]) < 1e-12
    assert gp["frames"] == 24 and gp["fps"] == 24.0
    # 支撑脚贴地 + 匀速后移；摆动脚抬到 lift 峰值
    z0, y0 = foot_track(0.0, 0.0, DUTY, gp["step_len_m"], gp["lift_m"])
    z1, y1 = foot_track(0.3, 0.0, DUTY, gp["step_len_m"], gp["lift_m"])
    assert y0 == 0.0 and y1 == 0.0
    v_body = gp["cycle_m"] * gp["fps"] / gp["frames"]
    assert abs((z0 - z1) / 0.3 - gp["cycle_m"]) < 1e-9, "支撑脚后移速度应等于 cycle_m/周期"
    zs, ys = foot_track(0.5 + DUTY + 0.5 * (1.0 - DUTY), 0.5, DUTY, gp["step_len_m"], gp["lift_m"])
    assert abs(ys - gp["lift_m"]) < 1e-9
    # 相位 0 与 1 连续
    a = sample(0.0, gp)
    b = sample(1.0, gp)
    for k in a:
        assert abs(a[k] - b[k]) < 1e-12, k
    # 重心下沉：接触点最大、过渡点最小，且始终 >= 0
    assert hips_drop(0.0, DUTY, gp["step_len_m"], leg) > hips_drop(0.3, DUTY, gp["step_len_m"], leg) + 0.01
    for i in range(100):
        assert sample(i / 100.0, gp)["hips_y_m"] <= 1e-12
    # 摆臂：腿在前 -> 手在后；左右反相
    s0 = sample(0.0, gp)
    assert s0["foot_left_z_m"] > 0 and s0["arm_left_z_m"] < 0
    assert abs(s0["arm_left_z_m"] + s0["arm_right_z_m"]) < 1e-12
    # 显式覆盖：stride_cm = step_len/2
    gp2 = gait_params(leg, arm, stride_cm=gp["step_len_m"] * 50.0)
    assert abs(gp2["step_len_m"] - gp["step_len_m"]) < 1e-12
    prof = profile_from_params(gp)
    assert prof["schema"] == "karin-walk-profile/1" and abs(prof["duration_s"] - 1.0) < 1e-12
    print("walk_gait self-check ok: step_len=%.4f cycle=%.4f drop_max=%.4f v=%.3f m/s" % (
        gp["step_len_m"], gp["cycle_m"], hips_drop(0.0, DUTY, gp["step_len_m"], leg), v_body))


if __name__ == "__main__":
    _demo()
