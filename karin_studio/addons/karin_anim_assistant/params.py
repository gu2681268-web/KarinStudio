# -*- coding: utf-8 -*-
"""Parameter files: the single source of truth for motion and cloth tuning.

A parameter file is generated from a pure-text character card plus measured
skeleton metrics.  It holds each tunable's initial value, unit, range, step,
group and whether the tuner may modify it, together with the metric thresholds
used to stop an AI-mode tuning run.  No bpy dependency: pure Python so it can
be tested headlessly.
"""
import copy
import json
import math
import os
import re

PARAMS_SCHEMA = "karin-studio/params-v1"

# Base set for a Run clip.  Keyword rules below adjust the initial values from
# the prose card; values stay ordinary JSON numbers so both humans and AI can
# edit or extend them.
_RUN_BASE = {
    "frames": {"value": 16, "unit": "frames", "min": 10, "max": 24, "step": 1, "integer": True, "tunable": True, "group": "timing", "desc": "一个跑步循环的帧数"},
    "fps": {"value": 24, "unit": "fps", "min": 12, "max": 60, "step": 1, "integer": True, "tunable": False, "group": "timing", "desc": "采样帧率"},
    "duty": {"value": 0.42, "unit": "1", "min": 0.30, "max": 0.48, "step": 0.01, "integer": False, "tunable": True, "group": "timing", "desc": "单脚支撑占周期的比例；越小腾空越长"},
    "step_ratio": {"value": 0.85, "unit": "leg_len", "min": 0.55, "max": 1.0, "step": 0.01, "integer": False, "tunable": True, "group": "stride", "desc": "半步长 / 腿长"},
    "lift_ratio": {"value": 0.24, "unit": "leg_len", "min": 0.10, "max": 0.42, "step": 0.01, "integer": False, "tunable": True, "group": "stride", "desc": "摆动脚抬脚高度 / 腿长"},
    "arm_swing_ratio": {"value": 0.45, "unit": "arm_len", "min": 0.15, "max": 0.70, "step": 0.01, "integer": False, "tunable": True, "group": "upper_body", "desc": "手臂前后摆幅 / 臂长"},
    "hip_bob_m": {"value": 0.014, "unit": "m", "min": 0.0, "max": 0.040, "step": 0.001, "integer": False, "tunable": True, "group": "upper_body", "desc": "重心上下弹动幅度"},
    "stance_sink_m": {"value": 0.010, "unit": "m", "min": 0.0, "max": 0.035, "step": 0.001, "integer": False, "tunable": True, "group": "stride", "desc": "支撑中期屈膝下沉"},
    "torso_twist_deg": {"value": 10.0, "unit": "deg", "min": 0.0, "max": 20.0, "step": 0.5, "integer": False, "tunable": True, "group": "upper_body", "desc": "躯干扭转幅度"},
    "lean_deg": {"value": 7.0, "unit": "deg", "min": 0.0, "max": 16.0, "step": 0.5, "integer": False, "tunable": True, "group": "upper_body", "desc": "躯干前倾角"},
    "hip_yaw_deg": {"value": 6.0, "unit": "deg", "min": 0.0, "max": 12.0, "step": 0.5, "integer": False, "tunable": True, "group": "upper_body", "desc": "骨盆左右摆转幅度"},
    "hip_roll_deg": {"value": 3.0, "unit": "deg", "min": 0.0, "max": 8.0, "step": 0.25, "integer": False, "tunable": True, "group": "upper_body", "desc": "骨盆侧倾幅度"},
    "arm_out": {"value": 0.30, "unit": "arm_len", "min": 0.15, "max": 0.45, "step": 0.01, "integer": False, "tunable": True, "group": "upper_body", "desc": "手臂 IK 目标向外偏移 / 臂长"},
    "arm_drop": {"value": 0.70, "unit": "arm_len", "min": 0.45, "max": 0.95, "step": 0.01, "integer": False, "tunable": False, "group": "upper_body", "desc": "手臂 IK 目标向下偏移 / 臂长"},
    "reach_ratio": {"value": 0.995, "unit": "1", "min": 0.96, "max": 0.999, "step": 0.001, "integer": False, "tunable": False, "group": "stride", "desc": "腿最大伸展占腿长比例"},
    "secondary_scale": {"value": 1.0, "unit": "1", "min": 0.0, "max": 1.5, "step": 0.05, "integer": False, "tunable": True, "group": "secondary", "desc": "耳朵/头发/尾巴等次级运动整体缩放"},
}

_RUN_THRESHOLDS = {
    "foot_slip_mm": 2.0,
    "air_time_ratio_min": 0.08,
    "air_time_ratio_max": 0.35,
    "swing_clearance_min_m": 0.03,
    "stance_ground_mm": 1.0,
    "stance_lift_mm": 1.5,
    "symmetry_max_ratio": 0.12,
    "smoothness_max": 0.35,
    "reach_margin_m": 0.0,
    "min_fps": 12.0,
}

# Prose keyword rules.  The AI that fills a card writes descriptive words, not
# numbers; these rules (or a later model-driven initializer) seed numeric values.
_RUN_RULES = [
    (("元气", "活泼", "街头", "冲劲", "猫"), {"frames": 14, "duty": 0.40, "step_ratio": 0.90, "lift_ratio": 0.28,
                                            "arm_swing_ratio": 0.55, "torso_twist_deg": 12.0, "lean_deg": 9.0,
                                            "hip_yaw_deg": 7.0, "hip_roll_deg": 3.5, "hip_bob_m": 0.020,
                                            "stance_sink_m": 0.014}),
    (("甜点", "童话", "软萌", "轻盈", "少女"), {"frames": 14, "duty": 0.42, "step_ratio": 0.82, "lift_ratio": 0.22,
                                             "arm_swing_ratio": 0.38, "torso_twist_deg": 8.0, "lean_deg": 5.0,
                                             "hip_yaw_deg": 4.0, "hip_roll_deg": 2.0, "hip_bob_m": 0.012,
                                             "stance_sink_m": 0.010}),
    (("清冷", "学院", "知性", "学姐", "利落"), {"frames": 16, "duty": 0.40, "step_ratio": 0.90, "lift_ratio": 0.24,
                                              "arm_swing_ratio": 0.48, "torso_twist_deg": 10.0, "lean_deg": 7.0,
                                              "hip_yaw_deg": 6.0, "hip_roll_deg": 3.0, "hip_bob_m": 0.016,
                                              "stance_sink_m": 0.012}),
    (("慵懒", "安静", "记录", "女仆", "沉稳"), {"frames": 14, "duty": 0.42, "step_ratio": 0.88, "lift_ratio": 0.20,
                                             "arm_swing_ratio": 0.40, "torso_twist_deg": 9.0, "lean_deg": 6.0,
                                             "hip_yaw_deg": 5.0, "hip_roll_deg": 2.5, "hip_bob_m": 0.012,
                                             "stance_sink_m": 0.010}),
    (("温柔", "清爽", "标准", "看板"), {"frames": 16, "duty": 0.42, "step_ratio": 0.85, "lift_ratio": 0.22,
                                     "arm_swing_ratio": 0.42, "torso_twist_deg": 10.0, "lean_deg": 6.0,
                                     "hip_yaw_deg": 5.5, "hip_roll_deg": 2.5, "hip_bob_m": 0.014,
                                     "stance_sink_m": 0.010}),
]

# Cloth tuning template per garment type keyword (template id -> params from core templates).
_CLOTH_TEMPLATE_DEFAULTS = {
    "NO_CLOTH": None,
    "WRAP_SKIRT": "NEDO_COTTON_BALANCED",
    "LOOSE_HOODIE": "NEDO_COTTON_BALANCED",
    "LAYERED_DRESS": "NEDO_CANVAS_BALANCED",
    "PLEATED_SKIRT": "NEDO_COTTON_BALANCED",
    "COAT": "NEDO_DENIM_BALANCED",
    "LOOSE_SLEEVE": "NEDO_CANVAS_BALANCED",
    "CAPE": "NEDO_COTTON_BALANCED",
}

_CLOTH_TEMPLATE_VALUES = {
    "NEDO_COTTON_LIVE": {"density": 0.20, "tri_ke": 12.0, "tri_ka": 24.0, "edge_ke": 0.0010, "friction": 0.60,
                         "cloth_friction": 0.65, "substeps": 4, "iterations": 5, "body_contact_radius": 0.004,
                         "settle_steps": 10, "preserve_rest_angles": False},
    "NEDO_COTTON_BALANCED": {"density": 0.20, "tri_ke": 12.0, "tri_ka": 24.0, "edge_ke": 0.0010, "friction": 0.60,
                             "cloth_friction": 0.65, "substeps": 6, "iterations": 8, "body_contact_radius": 0.004,
                             "settle_steps": 10, "preserve_rest_angles": False},
    "NEDO_COTTON_HIGH": {"density": 0.20, "tri_ke": 12.0, "tri_ka": 24.0, "edge_ke": 0.0010, "friction": 0.60,
                         "cloth_friction": 0.65, "substeps": 10, "iterations": 15, "body_contact_radius": 0.004,
                         "settle_steps": 10, "preserve_rest_angles": False},
    "NEDO_DENIM_BALANCED": {"density": 0.40, "tri_ke": 25.0, "tri_ka": 45.0, "edge_ke": 0.0040, "friction": 0.75,
                            "cloth_friction": 0.80, "substeps": 6, "iterations": 8, "body_contact_radius": 0.004,
                            "settle_steps": 10, "preserve_rest_angles": False},
    "NEDO_CANVAS_BALANCED": {"density": 0.50, "tri_ke": 35.0, "tri_ka": 60.0, "edge_ke": 0.0080, "friction": 0.70,
                             "cloth_friction": 0.75, "substeps": 6, "iterations": 8, "body_contact_radius": 0.004,
                             "settle_steps": 10, "preserve_rest_angles": False},
}


def _copy_defs(defs):
    return copy.deepcopy(defs)


def card_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except Exception:
        return ""


def derive_motion_defs(card, model_metrics=None, clip="Run"):
    """Build the Run parameter-definition block from prose + measured metrics."""
    defs = _copy_defs(_RUN_BASE)
    for keywords, values in _RUN_RULES:
        if any(k in card for k in keywords):
            for name, v in values.items():
                defs[name]["value"] = v
            break
    # Scale body-relative values are kept relative; absolute bob/sink are clamped to
    # remain sensible for small avatars (the tuner can still move them in range).
    leg = float((model_metrics or {}).get("leg_len_m") or 0.0)
    if leg > 0.0:
        defs["hip_bob_m"]["value"] = round(min(max(defs["hip_bob_m"]["value"], 0.03 * leg), 0.040), 4)
        defs["stance_sink_m"]["value"] = round(min(max(defs["stance_sink_m"]["value"], 0.02 * leg), 0.035), 4)
    return {
        "clip": clip,
        "parameters": defs,
        "metrics": copy.deepcopy(_RUN_THRESHOLDS),
        "generator": "procedural_run_v1",
    }


def derive_cloth_defs(garments, card=""):
    """Build cloth parameter blocks for each garment entry in the manifest."""
    out = {}
    for g in garments or []:
        name = g.get("name") or g.get("cloth_object") or "cloth"
        kind = str(g.get("kind") or g.get("cloth_object") or "").upper()
        template = g.get("template")
        if template is None:
            template = "NEDO_COTTON_BALANCED"
            for key, tid in _CLOTH_TEMPLATE_DEFAULTS.items():
                if key != "NO_CLOTH" and key in kind:
                    template = tid
                    break
        params = dict(_CLOTH_TEMPLATE_VALUES.get(template, _CLOTH_TEMPLATE_VALUES["NEDO_COTTON_BALANCED"]))
        tunable = {
            "density": {"min": 0.05, "max": 0.80, "step": 0.05},
            "tri_ke": {"min": 1.0, "max": 200.0, "step": 1.0},
            "tri_ka": {"min": 1.0, "max": 200.0, "step": 1.0},
            "friction": {"min": 0.0, "max": 1.5, "step": 0.05},
            "cloth_friction": {"min": 0.0, "max": 1.5, "step": 0.05},
        }
        out[name] = {
            "template": template,
            "parameters": {k: {"value": v, "tunable": k in tunable, "group": "cloth",
                               **({"min": tunable[k]["min"], "max": tunable[k]["max"], "step": tunable[k]["step"]} if k in tunable else {})}
                           for k, v in params.items()},
            "metrics": {"max_penetration_mm": 2.0, "max_stretch_ratio": 0.35, "max_pin_drift_mm": 1.0},
        }
    return out


def generate_param_file(card_path, character, garments, model_metrics=None, motions=("Run",)):
    """Create a fresh parameter-file dict from a pure-text card and model data."""
    card = card_text(card_path)
    pf = {
        "schema": PARAMS_SCHEMA,
        "character": character,
        "card": os.path.basename(card_path),
        "model_metrics": dict(model_metrics or {}),
        "motions": {},
        "cloth": derive_cloth_defs(garments, card),
    }
    for clip in motions:
        if clip == "Run":
            pf["motions"]["Run"] = derive_motion_defs(card, model_metrics, clip="Run")
    return pf


def load_param_file(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if data.get("schema") != PARAMS_SCHEMA:
        raise ValueError("参数文件 schema 不符: %s" % data.get("schema"))
    return data


def save_param_file(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def motion_values(param_file, clip="Run"):
    """Extract {name: value} for a clip from a parameter file (legacy flat values accepted)."""
    m = (param_file.get("motions") or {}).get(clip) or {}
    out = {}
    for k, v in (m.get("parameters") or {}).items():
        out[k] = v.get("value") if isinstance(v, dict) else v
    return out


def set_motion_value(param_file, clip, name, value):
    block = (param_file.get("motions") or {}).get(clip)
    if not block:
        return False
    p = block.get("parameters", {}).get(name)
    if not isinstance(p, dict):
        return False
    if p.get("integer"):
        p["value"] = int(round(float(value)))
    else:
        p["value"] = round(float(value), 6)
    return True


def cloth_values(param_file, garment):
    g = (param_file.get("cloth") or {}).get(garment) or {}
    out = {}
    for k, v in (g.get("parameters") or {}).items():
        if isinstance(v, dict):
            out[k] = v.get("value")
        else:
            out[k] = v
    return out


def validate_param_file(data):
    errs = []
    if data.get("schema") != PARAMS_SCHEMA:
        errs.append("schema")
    for clip, block in (data.get("motions") or {}).items():
        for name, p in (block.get("parameters") or {}).items():
            if not isinstance(p, dict) or "value" not in p:
                errs.append("%s.%s missing value" % (clip, name))
                continue
            v = p.get("value")
            lo, hi = p.get("min"), p.get("max")
            if isinstance(v, (int, float)):
                if lo is not None and v < lo:
                    errs.append("%s.%s below min" % (clip, name))
                if hi is not None and v > hi:
                    errs.append("%s.%s above max" % (clip, name))
    return errs
