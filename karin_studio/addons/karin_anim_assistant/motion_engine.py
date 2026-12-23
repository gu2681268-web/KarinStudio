# -*- coding: utf-8 -*-
"""Pure-Python procedural run motion: sampling, metrics, coordination tuner.

No bpy dependency.  Character space: +X = left, +Y = up, +Z = forward, metres.
Left foot contacts at phase 0.0, right foot at 0.5.  Stance foot moves back at
constant body speed, swing foot moves forward with smoothstep + sin lift; hips
height is clamped by leg reach.  All editable numbers come from a parameter
file (params.py), never from module defaults.
"""
import copy
import json
import math
import random

CONTACT = {"left": 0.0, "right": 0.5}


def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def foot_track(phase, contact, duty, step_len, lift):
    p = (phase - contact) % 1.0
    if p < duty:
        return step_len * (duty - 2.0 * p), 0.0
    s = (p - duty) / (1.0 - duty)
    z = step_len * duty * (2.0 * smoothstep(s) - 1.0)
    return z, lift * math.sin(math.pi * s)


def arm_track(phase, contact, arm_swing):
    return -arm_swing * math.cos(2.0 * math.pi * (phase - contact))


def _sample_cycle(vals, leg_len, arm_len):
    """Return per-frame sample dicts for f=0..N-1 at uniform phase."""
    N = max(2, int(round(vals["frames"])))
    fps = float(vals["fps"])
    duty = float(vals["duty"])
    step_len = float(vals["step_ratio"]) * leg_len
    lift = float(vals["lift_ratio"]) * leg_len
    arm_swing = float(vals["arm_swing_ratio"]) * arm_len
    bob = float(vals["hip_bob_m"])
    sink = float(vals["stance_sink_m"])
    reach = float(vals["reach_ratio"]) * leg_len
    frames = []
    for f in range(N + 1):
        ph = (f % N) / float(N)
        zl, yl = foot_track(ph, CONTACT["left"], duty, step_len, lift)
        zr, yr = foot_track(ph, CONTACT["right"], duty, step_len, lift)
        hip_free = -bob + bob * math.cos(4.0 * math.pi * (ph - 0.45))
        for c in (CONTACT["left"], CONTACT["right"]):
            p = (ph - c) % 1.0
            if p < duty:
                hip_free -= sink * math.sin(math.pi * p / duty) ** 2
        # hips height clamped by both legs' reach
        dy = hip_free
        for z, y in ((zl, yl), (zr, yr)):
            h = abs(z)
            vmax = math.sqrt(max(0.0, reach * reach - min(h, reach * 0.999) ** 2))
            # ankle target height above ground = y, hip height fixed at 0 -> need hip<=ankle+vmax
            dy = min(dy, y + vmax - leg_len)
        frames.append({
            "phase": ph,
            "foot_left_z_m": zl, "foot_left_y_m": yl,
            "foot_right_z_m": zr, "foot_right_y_m": yr,
            "hips_y_m": dy, "hip_y_free_m": hip_free,
            "arm_left_z_m": arm_track(ph, CONTACT["left"], arm_swing),
            "arm_right_z_m": arm_track(ph, CONTACT["right"], arm_swing),
            "arm_swing_m": arm_swing, "step_len_m": step_len, "cycle_m": 2.0 * step_len,
            "lift_m": lift, "duty": duty,
            "hips_yaw_deg": -float(vals["hip_yaw_deg"]) * math.cos(2.0 * math.pi * ph),
            "hips_roll_deg": float(vals["hip_roll_deg"]) * math.sin(2.0 * math.pi * ph),
            "torso_twist_deg": float(vals["torso_twist_deg"]) * math.cos(2.0 * math.pi * ph),
            "lean_deg": float(vals["lean_deg"]),
            "head_nod_deg": 2.0 * math.cos(4.0 * math.pi * (ph - 1.0 / N)),
        })
    frames[-1] = {k: (v if k == "phase" else frames[0][k]) for k, v in frames[-1].items()}
    frames[-1]["phase"] = 1.0
    return frames


def sample_motion(vals, leg_len, arm_len):
    frames = _sample_cycle(vals, leg_len, arm_len)
    N = len(frames) - 1
    fps = float(vals["fps"])
    duration = N / fps
    v = frames[0]["cycle_m"] / duration
    return {"frames": frames, "fps": fps, "duration_s": duration, "speed_m_s": v,
            "cadence_steps_s": 2.0 / duration,
            "frames_n": N}


def evaluate_run(vals, leg_len, arm_len, thresholds=None):
    """Compute coordination metrics and threshold failures (pure, deterministic)."""
    th = dict(thresholds or {})
    smp = sample_motion(vals, leg_len, arm_len)
    fr = smp["frames"]
    N = smp["frames_n"]
    fps = smp["fps"]
    duty = float(vals["duty"])
    dt = 1.0 / fps
    v = smp["speed_m_s"]
    air = max(0.0, 1.0 - 2.0 * duty)
    lift = fr[0]["lift_m"]
    # Stance slip: within each contact window, foot z should move at -v*dt per frame.
    slips = []
    for side, c in (("left", CONTACT["left"]), ("right", CONTACT["right"])):
        zs = []
        for f in range(N):
            p = ((f / N) - c) % 1.0
            if p < duty - 1e-9:
                zs.append((f, fr[f]["foot_%s_z_m" % side]))
        for (f0, z0), (f1, z1) in zip(zs, zs[1:]):
            if f1 == f0 + 1:
                slips.append(abs((z0 - z1) - v * dt) * 1000.0)
    slip = (sum(slips) / len(slips)) if slips else 0.0
    # Ground clearance errors at stance frames
    ground = []
    for f in range(N):
        for side, c in (("left", CONTACT["left"]), ("right", CONTACT["right"])):
            p = ((f / N) - c) % 1.0
            if p < duty - 1e-9:
                ground.append(abs(fr[f]["foot_%s_y_m" % side]) * 1000.0)
    ground_mm = max(ground) if ground else 0.0
    # Symmetry: right trajectories must equal left shifted by half a cycle.
    asym = 0.0
    for f in range(N):
        g = fr[(f + N // 2) % N]
        asym = max(asym, abs(fr[f]["foot_left_z_m"] - g["foot_right_z_m"]) / max(leg_len, 1e-6))
    # Smoothness: max second difference of foot height / hips height / arm swing, scaled by leg_len
    def second(key):
        m = 0.0
        for f in range(1, N):
            a = fr[f - 1][key] - 2.0 * fr[f][key] + fr[f + 1][key]
            m = max(m, abs(a))
        return m
    smooth = max(second("hips_y_m"), second("foot_left_y_m"), second("foot_right_y_m")) / max(leg_len, 1e-6)
    # Loop closure |first-last| over all tracked channels
    seam = 0.0
    for k, val in fr[0].items():
        if k == "phase":
            continue
        if isinstance(val, (int, float)):
            seam = max(seam, abs(float(fr[-1][k]) - float(val)))
    # Reach margin: stance leg distance from hip height budget cannot exceed leg len
    reach_ratio = float(vals["reach_ratio"])
    # Hip-to-ankle max distance during stance: leg_len - hip_y_m vs horizontal footprint
    overreach = 0.0
    for f in range(N):
        hip_y = fr[f]["hips_y_m"]
        for side, c in (("left", CONTACT["left"]), ("right", CONTACT["right"])):
            p = ((f / N) - c) % 1.0
            if p < duty - 1e-9:
                z = fr[f]["foot_%s_z_m" % side]
                dist = math.hypot(z, leg_len + hip_y)
                overreach = max(overreach, dist - reach_ratio * leg_len)
    m = {
        "foot_slip_mm": round(slip, 4),
        "air_time_ratio": round(air, 4),
        "swing_clearance_m": round(lift, 4),
        "stance_ground_mm": round(ground_mm, 4),
        "symmetry_ratio": round(asym, 6),
        "smoothness": round(smooth, 4),
        "overreach_m": round(overreach, 6),
        "seam_error": round(seam, 8),
        "speed_m_s": round(v, 4),
        "cadence_steps_s": round(smp["cadence_steps_s"], 4),
        "duration_s": round(smp["duration_s"], 4),
        "step_len_m": round(fr[0]["step_len_m"], 4),
        "cycle_m": round(fr[0]["cycle_m"], 4),
    }
    fails = []
    def chk(name, ok, msg):
        if not ok:
            fails.append(msg)
    if th:
        chk("slip", m["foot_slip_mm"] <= th.get("foot_slip_mm", 2.0), "foot_slip %.2f>%.2f" % (m["foot_slip_mm"], th.get("foot_slip_mm", 2.0)))
        air_min, air_max = th.get("air_time_ratio_min", 0.0), th.get("air_time_ratio_max", 1.0)
        chk("air", air_min <= m["air_time_ratio"] <= air_max, "air_time %.3f outside [%.3f,%.3f]" % (m["air_time_ratio"], air_min, air_max))
        chk("clear", m["swing_clearance_m"] >= th.get("swing_clearance_min_m", 0.0), "clearance %.3f" % m["swing_clearance_m"])
        chk("ground", m["stance_ground_mm"] <= th.get("stance_ground_mm", 1.0), "ground %.2fmm" % m["stance_ground_mm"])
        chk("sym", m["symmetry_ratio"] <= th.get("symmetry_max_ratio", 0.12), "sym %.3f" % m["symmetry_ratio"])
        chk("smooth", m["smoothness"] <= th.get("smoothness_max", 0.35), "smooth %.3f" % m["smoothness"])
        chk("reach", m["overreach_m"] <= th.get("reach_margin_m", 0.0) + 1e-6, "overreach %.4fm" % m["overreach_m"])
    score = 0.0
    if th:
        score += 3.0 * max(0.0, m["foot_slip_mm"] - th.get("foot_slip_mm", 2.0))
        score += 2.0 * abs(m["air_time_ratio"] - 0.5 * (th.get("air_time_ratio_min", 0.08) + th.get("air_time_ratio_max", 0.35)))
        score += 5.0 * max(0.0, th.get("swing_clearance_min_m", 0.03) - m["swing_clearance_m"])
        score += 20.0 * max(0.0, m["smoothness"] - th.get("smoothness_max", 0.35))
        score += 10.0 * max(0.0, m["overreach_m"])
        score += 5.0 * max(0.0, m["stance_ground_mm"] - th.get("stance_ground_mm", 1.0))
    else:
        # generic naturalness objective when no thresholds are supplied
        score = m["foot_slip_mm"] + 10.0 * m["smoothness"] + 20.0 * max(0.0, m["overreach_m"])
    # Regularize toward comfortable mid-range motion: too small lift/stride is penalized
    score += 2.0 * max(0.0, 0.18 - float(vals["lift_ratio"]))
    score += 1.0 * max(0.0, 0.70 - float(vals["step_ratio"]))
    return {"metrics": m, "pass": not fails, "fails": fails, "score": round(score, 6), "sample": smp}


def _clamp(p, v):
    lo, hi = p.get("min"), p.get("max")
    if p.get("integer"):
        v = int(round(v))
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def tune_motion(param_file, clip="Run", mode="ai", rounds=4, seed=1):
    """Tune Run parameters in-place inside param_file['motions'][clip].

    mode='manual': run exactly `rounds` iterations.
    mode='ai': stop when every threshold passes or score stops improving
               (patience 2), capped at 20 rounds regardless of `rounds`.
    Returns a dict with history and stop reason; caller saves the file.
    """
    pf = copy.deepcopy(param_file)
    block = (pf.get("motions") or {}).get(clip)
    if not block:
        raise ValueError("参数文件缺少动作 %s" % clip)
    params = block["parameters"]
    th = block.get("metrics") or {}
    leg_len = float((pf.get("model_metrics") or {}).get("leg_len_m") or 0.4)
    arm_len = float((pf.get("model_metrics") or {}).get("arm_len_m") or 0.3)

    def values():
        return {k: (v.get("value") if isinstance(v, dict) else v) for k, v in params.items()}

    def evaluate(vals):
        return evaluate_run(vals, leg_len, arm_len, th)

    rng = random.Random(int(seed))
    cur = evaluate(values())
    best = {"values": dict(values()), "result": cur}
    history = [{"round": 0, "score": cur["score"], "pass": cur["pass"], "fails": cur["fails"], "metrics": cur["metrics"]}]
    tunable = [k for k, p in params.items() if isinstance(p, dict) and p.get("tunable")]
    max_rounds = 20 if mode == "ai" else int(rounds)
    no_improve = 0
    reason = "rounds"
    for rnd in range(1, max_rounds + 1):
        base = best["values"]
        cand = dict(base)
        # perturb a random subset of tunables; shrink step as rounds progress
        for name in tunable:
            p = params[name]
            if rng.random() < 0.6:
                step = float(p.get("step") or 0.01)
                span = (float(p.get("max", 1.0)) - float(p.get("min", 0.0))) * 0.12
                delta = max(step, span) * rng.gauss(0.0, 0.5) * (0.75 ** (rnd - 1))
                cand[name] = _clamp(p, float(base[name]) + delta)
        res = evaluate(cand)
        improved = res["score"] < best["result"]["score"] - 1e-9
        if improved or res["pass"] and not best["result"]["pass"]:
            if improved:
                no_improve = 0
            best = {"values": cand, "result": res}
            for k, v in cand.items():
                if k in params and isinstance(params[k], dict):
                    params[k]["value"] = v
        else:
            no_improve += 1
        history.append({"round": rnd, "score": best["result"]["score"], "pass": best["result"]["pass"],
                        "fails": best["result"]["fails"], "metrics": best["result"]["metrics"],
                        "trial_score": res["score"]})
        if mode == "ai":
            if best["result"]["pass"]:
                reason = "metrics_passed"
                break
            if no_improve >= 2:
                reason = "converged"
                break
    return {"mode": mode, "clip": clip, "rounds_run": len(history) - 1, "reason": reason,
            "pass": best["result"]["pass"], "fails": best["result"]["fails"],
            "metrics": best["result"]["metrics"], "history": history,
            "param_file": pf}


def _self_check():
    # leg/arm lengths only, everything else comes from params defaults via params.py
    pf = {
        "schema": "karin-studio/params-v1", "model_metrics": {"leg_len_m": 0.3747818, "arm_len_m": 0.2450644},
        "motions": {"Run": {"parameters": {
            "frames": {"value": 14, "min": 10, "max": 24, "step": 1, "integer": True, "tunable": True},
            "fps": {"value": 24, "min": 12, "max": 60, "step": 1, "integer": True, "tunable": False},
            "duty": {"value": 0.40, "min": 0.30, "max": 0.48, "step": 0.01, "tunable": True},
            "step_ratio": {"value": 0.90, "min": 0.55, "max": 1.0, "step": 0.01, "tunable": True},
            "lift_ratio": {"value": 0.28, "min": 0.10, "max": 0.42, "step": 0.01, "tunable": True},
            "arm_swing_ratio": {"value": 0.55, "min": 0.15, "max": 0.70, "step": 0.01, "tunable": True},
            "hip_bob_m": {"value": 0.020, "min": 0.0, "max": 0.040, "step": 0.001, "tunable": True},
            "stance_sink_m": {"value": 0.014, "min": 0.0, "max": 0.035, "step": 0.001, "tunable": True},
            "torso_twist_deg": {"value": 12.0, "min": 0.0, "max": 20.0, "step": 0.5, "tunable": True},
            "lean_deg": {"value": 9.0, "min": 0.0, "max": 16.0, "step": 0.5, "tunable": True},
            "hip_yaw_deg": {"value": 7.0, "min": 0.0, "max": 12.0, "step": 0.5, "tunable": True},
            "hip_roll_deg": {"value": 3.5, "min": 0.0, "max": 8.0, "step": 0.25, "tunable": True},
            "arm_out": {"value": 0.30, "min": 0.15, "max": 0.45, "step": 0.01, "tunable": True},
            "arm_drop": {"value": 0.70, "min": 0.45, "max": 0.95, "step": 0.01, "tunable": False},
            "reach_ratio": {"value": 0.995, "min": 0.96, "max": 0.999, "step": 0.001, "tunable": False},
            "secondary_scale": {"value": 1.0, "min": 0.0, "max": 1.5, "step": 0.05, "tunable": True},
        }, "metrics": {"foot_slip_mm": 2.0, "air_time_ratio_min": 0.08, "air_time_ratio_max": 0.35,
                      "swing_clearance_min_m": 0.03, "stance_ground_mm": 1.0, "symmetry_max_ratio": 0.12,
                      "smoothness_max": 0.35, "reach_margin_m": 0.0}}},
    }
    vals = {k: v["value"] for k, v in pf["motions"]["Run"]["parameters"].items()}
    res = evaluate_run(vals, 0.3747818, 0.2450644, pf["motions"]["Run"]["metrics"])
    m = res["metrics"]
    assert abs(m["cycle_m"] - 2.0 * 0.9 * 0.3747818) < 1e-4
    assert abs(m["foot_slip_mm"]) < 1e-3 and m["air_time_ratio"] == 0.2
    assert m["seam_error"] == 0.0, m
    out = tune_motion(pf, "Run", mode="manual", rounds=3, seed=7)
    assert out["rounds_run"] == 3 and "history" in out
    assert out["metrics"]["foot_slip_mm"] < 2.0
    print("motion_engine self-check ok: score=%.4f smooth=%.4f pass=%s" % (res["score"], m["smoothness"], res["pass"]))


if __name__ == "__main__":
    _self_check()
