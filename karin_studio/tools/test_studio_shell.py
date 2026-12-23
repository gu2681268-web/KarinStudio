# -*- coding: utf-8 -*-
"""Pure-python self-check for card -> params -> motion tuning (no bpy)."""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "karin_studio", "addons"))

import types
_pkg = types.ModuleType("kaa_pure")
_pkg.__path__ = [os.path.join(ROOT, "karin_studio", "addons", "karin_anim_assistant")]
sys.modules["kaa_pure"] = _pkg
import importlib
P = importlib.import_module("kaa_pure.params")
M = importlib.import_module("kaa_pure.motion_engine")

CARDS = os.path.join(ROOT, "角色卡")
METRICS = {"karin": {"leg_len_m": 0.5687, "arm_len_m": 0.3881, "hips_height_m": 0.7494},
           "azuki": {"leg_len_m": 0.3748, "arm_len_m": 0.2451, "hips_height_m": 0.4480},
           "cornet": {"leg_len_m": 0.3748, "arm_len_m": 0.2451, "hips_height_m": 0.3803},
           "kikyo_pb": {"leg_len_m": 0.6385, "arm_len_m": 0.4269, "hips_height_m": 0.8210},
           "siska_v1": {"leg_len_m": 0.3155, "arm_len_m": 0.2479, "hips_height_m": 0.4183}}
GARMENTS = {
    "karin": [{"name": "skirt", "kind": "PLEATED_SKIRT"}],
    "azuki": [{"name": "hoodie", "kind": "LOOSE_HOODIE"}, {"name": "armwarmers", "kind": "LOOSE_SLEEVE"}],
    "cornet": [{"name": "gown", "kind": "LAYERED_DRESS"}],
    "kikyo_pb": [{"name": "coat", "kind": "COAT"}, {"name": "skirt", "kind": "PLEATED_SKIRT"}],
    "siska_v1": [{"name": "skirt", "kind": "PLEATED_SKIRT"}],
}
FILES = {"karin": "Karin.md", "azuki": "Azuki.md", "cornet": "Cornet.md", "kikyo_pb": "Kikyo_PB.md", "siska_v1": "Siska_v1.md"}
EXPECT = {"karin": 16, "azuki": 14, "cornet": 14, "kikyo_pb": 16, "siska_v1": 14}

def main():
    for cid, fname in FILES.items():
        card = os.path.join(CARDS, fname)
        text = open(card, encoding="utf-8").read()
        assert not any(ch.isdigit() for ch in text), "%s card contains digits" % cid
        pf = P.generate_param_file(card, cid, GARMENTS[cid], METRICS[cid])
        assert not P.validate_param_file(pf), P.validate_param_file(pf)
        vals = P.motion_values(pf, "Run")
        assert vals["frames"] == EXPECT[cid], (cid, vals["frames"], EXPECT[cid])
        sample = M.sample_motion(vals, METRICS[cid]["leg_len_m"], METRICS[cid]["arm_len_m"])
        assert sample, cid
        res = M.tune_motion(pf, clip="Run", mode="ai", rounds=3)
        tuned = res["param_file"]
        tv = P.motion_values(tuned, "Run")
        assert tv["fps"] == vals["fps"], (cid, "fps")
        assert 10 <= tv["frames"] <= 24, (cid, tv["frames"])
        assert not P.validate_param_file(tuned), P.validate_param_file(tuned)
        print("OK", cid, "frames", vals["frames"], "tuned", {k: round(v, 3) if isinstance(v, float) else v for k, v in tv.items() if k in ("step_ratio", "lift_ratio", "lean_deg")})
    print("STUDIO_SHELL_OK")

if __name__ == "__main__":
    main()
